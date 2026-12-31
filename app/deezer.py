"""Deezer popularity -> Navidrome stars – so that Symfonium sorts a band's top tracks correctly.

Remembers in state/deezer.json which songs have been rated already.
  new     only new songs (seconds)
  missing try again the songs not found on Deezer so far
  refresh the songs unchecked the longest – at night in small portions
  full    check all songs again – resumable: when stopped, the next run continues where it left off
  recalc  recalculate stars from the saved ranks (after the levels changed) – without asking Deezer
Stars changed by hand stay, unless overwriting them is explicitly allowed.
The levels (rank -> stars) can be adjusted under Settings → Deezer stars; the default levels come from dztnr
(github.com/scatolo/dztnr).

Search: a hit only counts if band and title match (spellings, bracketed additions and "feat." are tolerated). If the
search finds nothing, the file's MusicBrainz ID (from Lidarr) leads via MusicBrainz to the ISRC and thus exactly to the
song on Deezer ("i"). A song that had stars and is not found any more loses them again (only if they still come from
Tuttiphon).
Top tracks ("b"): if many songs of a band share its highest star count, up to three clearly most popular ones get one
star more – otherwise apps like Symfonium could not tell them apart from the rest (settings.deezer.topBoost).

ListenBrainz as the second source (settings.deezer.listenbrainz, on by default): for songs Deezer does not find, and
for every song while Deezer does not answer, the number of ListenBrainz listeners of the recording (by the file's
MusicBrainz ID, free and without a key) gives a rank on Deezer's scale ("src": "lb"). Songs Deezer has a rank for are
never rated by ListenBrainz – if Deezer does not answer, they stay as they are until the next run.

Once Deezer has closed its interface (deezerapi.py), every rank and star it gave stays, ListenBrainz rates the rest, and
the step neither fails nor repeats itself because of it.
"""
import difflib
import http.client
import unicodedata
from collections import Counter, defaultdict
import datetime as dt
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import deezerapi, progress
from .config import NO_BAND, STATE_DIR, load_config, rating_users, read_text, user_password, write_atomic
from .i18n import _, _s, _sn, join, said
from .navidrome import NO_SUCH_DATA, Navidrome, NavidromeError

STATE_FILE = STATE_DIR / "deezer.json"
API = "https://api.deezer.com/search"
RATE = 9.0          # requests per second (Deezer allows 50 per 5 s)
WORKERS = 4
LB_API = "https://api.listenbrainz.org/1/popularity/recording"
LB_BATCH = 1000     # recording IDs per request (ListenBrainz' limit)
DOWN = "down"       # lookup result: a service that could have known did not answer
BUSY = deezerapi.BUSY   # Deezer's error codes for "not now"
NO_DATA = 800       # … and for "there is nothing"
MB_GIVE_UP = 5      # MusicBrainz failed this often in a row: left out for the rest of the run
_MBID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


DEFAULT_THRESHOLDS = [10000, 100000, 300000, 600000, 850000]   # like get_rating_from_rank() in dztnr.py


def rank_to_stars(rank, thresholds=None):
    """Deezer rank (0 … ~1 million, higher = more popular) -> 0–5 stars. thresholds[k] = k+1 stars from here on."""
    rank = int(rank)
    for stars, limit in enumerate(thresholds or DEFAULT_THRESHOLDS):
        if rank < limit:
            return stars
    return 5


# ListenBrainz listeners of a song -> rank on Deezer's scale: log-linear between these points. From 100 listeners on
# measured on 141 top songs of 24 bands both services know (median Deezer rank per number of listeners, rank
# correlation 0.59); below that the sample says little (it only has songs Deezer knows well), so fewer listeners give
# fewer stars. Above the last point the rank stays – the stand-in never gives five stars. ListenBrainz has far fewer
# listeners than Deezer, more of them from rock, metal and indie, hardly any from Schlager and children's songs.
LB_ANCHORS = [(1, 10000), (10, 100000), (100, 380000), (1000, 540000), (10000, 600000), (100000, 690000)]


def listeners_to_rank(users):
    """Number of ListenBrainz listeners -> a rank on Deezer's scale (0 … ~1 million) – or None without listeners."""
    if not users or users < 1:
        return None
    x = math.log10(users)
    pts = [(math.log10(u), r) for u, r in LB_ANCHORS]
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, r0), (x1, r1) in zip(pts, pts[1:]):
        if x <= x1:
            return int(round(r0 + (r1 - r0) * (x - x0) / (x1 - x0)))
    return pts[-1][1]


MARGIN = 0.10   # other stars only once the rank is this far past the limit (steady())
REFRESH_PER_RUN = 1500   # songs checked per "refresh" run (at night) – every song gets its turn about every 15 nights


def settings(cfg=None):
    return {"thresholds": DEFAULT_THRESHOLDS, "users": None, "overwriteManual": False, "pipelineMode": "new", "rate": RATE,
            "topBoost": True, "refresh": True, "listenbrainz": True,
            **((cfg or load_config())["settings"].get("deezer") or {})}


def rank_histogram():
    """For the settings: how many songs have which rank (buckets of 10,000)."""
    buckets = [0] * 101
    not_found = 0
    entries = load_state().get("songs", {})
    for e in entries.values():
        r = e.get("r")
        if r:
            buckets[min(100, int(r) // 10000)] += 1
        elif "r" in e:
            not_found += 1
    return {"bucket": 10000, "counts": buckets, "notFound": not_found, "total": len(entries), "perNight": REFRESH_PER_RUN,
            "listenbrainz": sum(1 for e in entries.values() if e.get("r") and e.get("src") == "lb")}


class Stopped(Exception):
    """The run was canceled while a service was being asked."""


def _wait(seconds, stop=None):
    """Pause before a request – a canceled run neither waits nor asks again (Stopped)."""
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise Stopped


class DeezerClient:
    def __init__(self, rate=RATE, stop=None):
        self._interval = 1.0 / rate
        self._next = 0.0
        self._lock = threading.Lock()
        self._stop = stop

    def _throttle(self):
        with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self._interval
        _wait(max(0.0, wait), self._stop)

    def _ask(self, url, one_song=False):
        """Deezer's answer – {} if it has nothing there. No answer, the quota or a busy service does not mean that: it is
        asked again, ConnectionError after six attempts. Any other error counts the same, except with one_song (the
        address of a single song): there it only says something about this song – {}."""
        for attempt in range(6):
            self._throttle()
            try:
                with urllib.request.urlopen(url, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an answer of Deezer")   # i18n-ignore
            except (urllib.error.URLError, TimeoutError, ValueError, ConnectionError, http.client.HTTPException) as e:
                if one_song and isinstance(e, urllib.error.HTTPError) and e.code != 429 and e.code < 500:
                    return {}
                _wait(2 * (attempt + 1), self._stop)
                continue
            if "error" not in data:
                return data
            code = data["error"].get("code") if isinstance(data["error"], dict) else None
            if code == NO_DATA or one_song and code not in BUSY:
                return {}
            _wait(5, self._stop)
        raise ConnectionError(_("Deezer does not respond (tried several times)"))

    def _get(self, query):
        return self._ask(f"{API}?{urllib.parse.urlencode({'q': query})}").get("data") or []

    def best_rank(self, song):
        """Best rank among the hits whose band and title match the song – or None. A hit with exactly this title comes
        before a merely similar one: “Love” must not get the rank of “Love Story”."""
        artists = artist_names(song)
        title = song.get("title") or ""
        clean = _BRACKETS.sub("", title).strip() or title
        core = core_title(title)
        main = artists[0] if artists else ""
        queries = [f'artist:"{main}" track:"{clean}"', f"{main} {title}"]
        if clean != title:
            queries.append(f"{main} {clean}")
        queries += [f'artist:"{a}" track:"{clean}"' for a in artists[1:3]]
        for q in dict.fromkeys(queries):
            answer = self._get(q)   # the most popular first: the exact title may stand far below
            exact = [h for h in answer
                     if core in (core_title(h.get("title")), core_title(h.get("title_short"))) and matches(song, h)]
            hits = [h for h in answer[:10] if matches(song, h)]
            for group in (exact, hits):
                best = max((int(h.get("rank") or 0) for h in group), default=0)
                if best > 0:
                    return best
        return None

    def rank_by_isrc(self, isrc):
        """Rank of the song with exactly this ISRC – or None. ConnectionError if Deezer does not answer."""
        got = self._ask(f"https://api.deezer.com/track/isrc:{urllib.parse.quote(isrc)}", one_song=True)
        return int(got.get("rank") or 0) or None


class MusicBrainz:
    """ISRCs of a recording via its MusicBrainz ID – at most one request per second (MusicBrainz rule)."""

    def __init__(self, stop=None):
        self._lock = threading.Lock()
        self._next = 0.0
        self._stop = stop
        self._failed, self._why = 0, ""   # in a row, and the last error

    @property
    def gone(self):
        return self._failed >= MB_GIVE_UP

    def isrcs(self, mbid):
        """[] if MusicBrainz has none – ConnectionError if it does not answer (from MB_GIVE_UP times on without asking)."""
        if not re.fullmatch(r"[0-9a-f-]{36}", mbid or ""):
            return []
        if self.gone:
            raise ConnectionError(self._why)
        with self._lock:
            _wait(max(0.0, self._next - time.monotonic()), self._stop)
            self._next = time.monotonic() + 1.1
        from .version import VERSION
        req = urllib.request.Request(f"https://musicbrainz.org/ws/2/recording/{mbid}?inc=isrcs&fmt=json",
                                     headers={"User-Agent": f"Tuttiphon/{VERSION} ( https://github.com/seluce/tuttiphon )",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, ConnectionError, http.client.HTTPException) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code != 429 and e.code < 500:   # e.g. 404: does not know it
                self._failed = 0
                return []
            self._failed, self._why = self._failed + 1, str(getattr(e, "reason", None) or e)
            raise ConnectionError(self._why) from e
        self._failed = 0
        return [x for x in (data.get("isrcs") if isinstance(data, dict) else None) or [] if isinstance(x, str)][:3]


class ListenBrainz:
    """Listeners per recording by its MusicBrainz ID – free and without a key, up to 1000 IDs per request
    (ListenBrainz allows 30 requests per 10 s; a run asks once per 200 songs at most)."""

    def __init__(self, attempts=4, stop=None):
        self.attempts, self._stop = attempts, stop
        self._pause = 0   # seconds before the next request

    def listeners(self, mbids):
        """{recording ID: number of listeners} for the IDs ListenBrainz has listeners for. ConnectionError if
        ListenBrainz does not answer."""
        ids = [m for m in dict.fromkeys(mbids) if _MBID.fullmatch(m or "")]
        out = {}
        for k in range(0, len(ids), LB_BATCH):
            for row in self._post(ids[k:k + LB_BATCH]):
                n = row.get("total_user_count") if isinstance(row, dict) else None
                if isinstance(n, int) and not isinstance(n, bool) and n > 0 and row.get("recording_mbid") in ids:
                    out[row["recording_mbid"]] = n
        return out

    def _post(self, ids):
        from .bandinfo import USER_AGENT
        for attempt in range(self.attempts):
            _wait(self._pause, self._stop)
            self._pause = 0
            req = urllib.request.Request(LB_API, data=json.dumps({"recording_mbids": ids}).encode("utf-8"),
                                         headers={"User-Agent": USER_AGENT, "Content-Type": "application/json",
                                                  "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    left, reset = resp.headers.get("X-RateLimit-Remaining"), resp.headers.get("X-RateLimit-Reset-In")
                if str(left or "").isdigit() and int(left) <= 1 and str(reset or "").isdigit():
                    self._pause = min(10, int(reset))
                return data if isinstance(data, list) else []
            except urllib.error.HTTPError as e:
                if e.code == 400:   # an ID ListenBrainz does not accept: nothing to learn from this batch
                    return []
                if e.code not in (429, 500, 502, 503, 504):
                    raise ConnectionError(f"ListenBrainz: HTTP {e.code}") from e
                reset = e.headers.get("X-RateLimit-Reset-In") if e.headers else None
                self._pause = min(10, int(reset)) if str(reset or "").isdigit() else 2 * (attempt + 1)
            except (urllib.error.URLError, TimeoutError, ValueError, ConnectionError, http.client.HTTPException):
                self._pause = 2 * (attempt + 1)
        raise ConnectionError(_("ListenBrainz does not respond (tried several times)"))


# ---------------------------------------------------------------------------- matching: does a hit belong to the song?

_BRACKETS = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_SUFFIX = re.compile(r"\s+-\s+.*$")                      # "Song - Remastered 2011", "Song - Live"
_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.I)
# "and" in the languages of the interface – only between spaces, so "E-Type" or "Y-Titty" stay whole
_AND = r"\s(?:and|und|et|y|e|en|i)\s"   # i18n-ignore: data
_SPLIT = re.compile(r"\s*(?:,|&|\+|/|\bfeat\.?|\bft\.?|\bfeaturing\b|" + _AND + r"|\bx\b|\bvs\.?)\s*", re.I)


# Latin letters that are no letter + accent for Unicode – and "&"
_LETTERS = str.maketrans({"&": "and", "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d", "ð": "d",   # i18n-ignore
                          "þ": "th", "ı": "i"})   # i18n-ignore


def _fold(text):
    """Lower case, without accents, apostrophes and punctuation: “Du wirst mich niemals heulen seh’n” ≈ “… sehn”.
    Letters of every script stay."""
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in text if not unicodedata.combining(c)).translate(_LETTERS))


def core_title(title):
    return _fold(_FEAT.sub("", _SUFFIX.sub("", _BRACKETS.sub("", title or ""))))


def artist_names(song):
    """All names the band could be listed under on Deezer – also just the first one of “A, B & C”."""
    names = [a.get("name") for a in song.get("artists") or []] + [a.get("name") for a in song.get("albumArtists") or []]
    names += [song.get("artist"), song.get("displayArtist")]
    out = []
    for n in names:
        if n and n not in NO_BAND:
            out.append(n)
            first = _SPLIT.split(n)[0].strip()
            if first and first != n:
                out.append(first)
    return list(dict.fromkeys(out))


def _same(a, b):
    if not a or not b:
        return False
    if a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def _alike(a, b, fold):
    """Do two names or titles match? Those without a single letter or digit (“( )”, “???”) only if they are equal."""
    x, y = fold(a), fold(b)
    return _same(x, y) if x or y else bool(a and b) and a.strip().lower() == b.strip().lower()


def matches(song, hit):
    """Does the Deezer hit belong to this song? Band and title have to match."""
    band = (hit.get("artist") or {}).get("name")
    return (any(_alike(n, band, _fold) for n in artist_names(song))
            and any(_alike(song.get("title"), hit.get(k), core_title) for k in ("title", "title_short")))


def main_artist(song):
    aa = song.get("albumArtists") or []
    if aa and aa[0].get("name") and aa[0]["name"] not in NO_BAND:
        return aa[0]["name"]
    return song.get("artist") or song.get("displayArtist") or ""


def top_songs(songs, entries, thresholds=None):
    """Song IDs that get one star more as top tracks of their band: if at least two different songs share the band's
    highest star count (below 5), the up to three most popular ones get one star more – if they have at least 80 % of
    the leader's rank and there are still songs on the same level after them.
    The same title on several albums counts as one song."""
    by = defaultdict(list)
    for s in songs:
        r = (entries.get(s["id"]) or {}).get("r")
        if r:
            by[main_artist(s)].append((int(r), core_title(s.get("title")), s["id"]))
    out = set()
    for items in by.values():
        if len(items) < 4:
            continue
        top = max(rank_to_stars(r, thresholds) for r, _, _ in items)
        if top >= 5:
            continue
        level = [x for x in items if rank_to_stars(x[0], thresholds) == top]
        best = {}
        for r, t, _ in level:
            best[t] = max(best.get(t, 0), r)
        ranked = sorted(best.items(), key=lambda kv: -kv[1])
        if len(ranked) < 2:
            continue
        chosen = {t for t, r in ranked[:3] if r >= 0.8 * ranked[0][1]}
        if len(chosen) == len(ranked):
            continue   # all equally high up – nothing to highlight
        out |= {sid for _, t, sid in level if t in chosen}
    return out


def load_state():
    try:
        return json.loads(read_text(STATE_FILE))
    except (FileNotFoundError, ValueError):
        return {"version": 1, "songs": {}}


def save_state(state):
    write_atomic(STATE_FILE, json.dumps(state, ensure_ascii=False, separators=(",", ":")))


def _load_for_run(log):
    """Like load_state(), but a damaged file is set aside instead of being replaced by an empty state (the ranks and
    the record of the stars Tuttiphon set would be gone) – and the step stops, so that this shows."""
    try:
        data = json.loads(read_text(STATE_FILE))
    except FileNotFoundError:
        return {"version": 1, "songs": {}}
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("songs", {}), dict):
        return data
    broken = STATE_FILE.with_name(f"deezer.defekt-{time.strftime('%Y%m%d-%H%M%S')}.json")   # file name: data
    os.replace(STATE_FILE, broken)
    log(_s("⚠ Deezer: the file with the ranks was damaged – set aside as {name}.", name=broken.name))
    raise RuntimeError(_s("The Deezer file was damaged and has been set aside as {name} – the next run starts with "
                          "fresh ranks.", name=broken.name))


_stats_memo = {"key": None, "out": None, "ids": frozenset(), "given": {}}


def stats(state=None, songs=None):
    """Numbers for the interface. Without state from state/deezer.json – cached until the file changes
    (it is a few MB, and the home page, the library and "to review" ask often)."""
    if state is None:
        try:
            st = STATE_FILE.stat()
            key = (st.st_mtime_ns, st.st_size)
        except OSError:
            key = None
        memo = _stats_memo
        if key is None or memo["key"] != key:
            state = load_state()
            out = stats(state)
            given = {}
            for e in state.get("songs", {}).values():
                for user, stars in (e.get("u") or {}).items():
                    per = given.setdefault(user.lower(), Counter())
                    per[stars] += 1
            memo.update(key=key, out=out, ids=frozenset(state.get("songs", {})), given=given)
        out = {**memo["out"], "closed": deezerapi.since()}
        if songs is not None:
            ids = memo["ids"]
            out["new"] = sum(1 for s in songs if s["id"] not in ids) if ids else None
        return out
    entries = state.get("songs", {})
    full = state.get("full")
    out = {
        "known": len(entries),
        "found": sum(1 for e in entries.values() if e.get("r")),
        "listenbrainz": sum(1 for e in entries.values() if e.get("r") and e.get("src") == "lb"),
        "notFound": sum(1 for e in entries.values() if "r" in e and not e.get("r")),
        "lastRun": state.get("lastRun"),
        "lastFull": state.get("lastFull"),
        "fullRun": None,
    }
    if full:
        done = sum(1 for e in entries.values() if (e.get("t") or 0) >= full["started"])
        out["fullRun"] = {"since": dt.datetime.fromtimestamp(full["started"]).strftime("%d.%m.%Y %H:%M"),
                          "done": done, "total": full.get("total")}
    if songs is not None:
        out["new"] = sum(1 for s in songs if s["id"] not in entries) if entries else None
    return out


def given(least):
    """How many songs with at least this many stars Tuttiphon has given each account: {account in lower case: n}."""
    stats()   # reads state/deezer.json when it has changed
    return {user: sum(n for stars, n in per.items() if isinstance(stars, int) and stars >= least)
            for user, per in _stats_memo["given"].items()}


def caught_up(state):
    """The accounts that have the stars of the songs rated before – those known before this was remembered count as done."""
    known = state.get("caughtUp")
    return known if isinstance(known, list) else sorted({u for e in state.get("songs", {}).values() for u in (e.get("u") or {})})


def newcomers(env, cfg, created=()):
    """The accounts that are to get stars, have a password and do not have those of the songs rated before yet. created:
    accounts Navidrome has only just got – what is noted under such a name was an earlier one's."""
    users = [u for u in rating_users(env, cfg) if user_password(env, u)]
    known = caught_up(load_state()) if users else ()
    return [u for u in users if u in created or u not in known]


def _created_again(state, users):
    """An account that was removed in Navidrome and created again under its name (the family set up anew) has none of the
    stars noted for it: it counts as new (_catch_up())."""
    for user, (_nav, current) in users.items():
        if user in state["caughtUp"] and current and not any(current.values()):
            noted = [e["u"] for e in state["songs"].values() if user in (e.get("u") or {})]
            for stars in noted:
                del stars[user]
            if noted:
                state["caughtUp"].remove(user)


def _catch_up(songs, done, entries, state, users, dry_run, overwrite_manual, result, log, stop):
    """Accounts new to the stars (a new person, the family's new account – not in state["caughtUp"]): the stars of the
    songs rated before, from the saved ranks – in every run, whatever its mode, until done. A star set by hand in that
    account stays (unless overwrite_manual). The accounts known before this existed count as done."""
    known = state["caughtUp"]
    users = {u: v for u, v in users.items() if u not in known}
    if not users:
        return
    late = [x for x in songs if x["id"] not in done and (entries.get(x["id"]) or {}).get("s")
            and any(u not in (entries[x["id"]].get("u") or {}) for u in users)]
    if not late:
        known += [u for u in users if u not in known]
        return
    log(_sn(len(late), "Stars for accounts that do not have them yet: {n} song",
            "Stars for accounts that do not have them yet: {n} songs"))
    for song in late:
        if stop is not None and stop.is_set():
            result["stopped"] = True
            return
        e = entries[song["id"]]
        mine = e.setdefault("u", {})
        for user, (nav, current) in users.items():
            if user in mine:
                continue
            cur = current.get(song["id"], 0) or 0
            if cur and cur != e["s"] and (cur == 1 or not overwrite_manual):
                result["kept"] += 1   # set by hand there: stays (and is checked again next time)
                continue
            if cur != e["s"] and not dry_run:
                try:
                    nav.set_rating(song["id"], e["s"])
                except NavidromeError as err:   # Navidrome briefly gone: the rest next time
                    if err.code == NO_SUCH_DATA:   # in a library this account does not have: nothing to do there
                        continue
                    log(_s("  ⚠ {artist} – {title}: star for {user} not set ({error})", artist=song.get("artist"),
                           title=song.get("title"), user=user, error=err))
                    return
                current[song["id"]] = e["s"]
                result["set"] += 1
            mine[user] = e["s"]
    known += [u for u in users if u not in known]


def run(env, mode="new", dry_run=False, max_songs=0, log=print, stop=None, overwrite_manual=None, cfg=None):
    cfg = cfg or load_config()
    dz = settings(cfg)
    thresholds = dz["thresholds"]
    if overwrite_manual is None:
        overwrite_manual = bool(dz.get("overwriteManual"))
    from . import stats as accounts
    from .library import CACHE
    lib = CACHE.current()
    songs = lib.songs
    log(_sn(len(songs), "{n} song in Navidrome.", "{n} songs in Navidrome."))

    state = _load_for_run(log)
    state["caughtUp"] = caught_up(state)

    users = {}
    for user in rating_users(env, cfg):
        pw = user_password(env, user)
        if not pw:
            log(_s("⚠ No password for “{user}” – please enter it under Settings → Navidrome.", user=user))
            continue
        try:
            theirs = accounts.account_list(env, user, pw, lib, now=True)
            users[user] = (Navidrome(env["NAV_URL"], user, pw), {s["id"]: s.get("userRating", 0) for s in theirs.songs})
        except NavidromeError as e:
            log("⚠ " + said(e))
            from . import auth
            if auth.wrong_password(e):   # the interface then asks for the password again
                auth.note_password(user, False)
    if not users and not dry_run:
        if rating_users(env, cfg):
            raise RuntimeError(_("No user available for rating – passwords are missing (Settings → Navidrome)."))
        if cfg.get("personen"):   # turned off for everyone
            log(_s("No account gets stars (Settings → Deezer stars) – only the ranks are saved."))
        else:   # a new installation: the first run often comes before the first person
            log(_s("There are no people yet – the ranks are saved, the stars follow as soon as there are people."))
    _created_again(state, users)

    before = {user: dict(current) for user, (_nav, current) in users.items()}
    entries = state["songs"]
    shut = mode != "recalc" and deezerapi.gone()
    if mode == "refresh":
        # first the new songs, if they are rated by themselves: none waits for a click that was missed when it came
        todo = ([s for s in songs if s["id"] not in entries] if rates_new(cfg) else []) + refresh_order(songs, entries)
        max_songs = max_songs or REFRESH_PER_RUN
    elif mode == "new":
        todo = [s for s in songs if s["id"] not in entries]
    elif mode == "recalc":
        todo = [s for s in songs if entries.get(s["id"], {}).get("r")]
    elif mode in ("missing", "both"):   # both: new ones + those not found so far (setting for "update everything")
        todo = [s for s in songs if (s["id"] in entries and "r" in entries[s["id"]] and not entries[s["id"]].get("r"))
                or (mode == "both" and s["id"] not in entries)]
    else:
        full = state.get("full")
        if not full:
            full = {"started": int(time.time()), "total": len(songs)}
            if not dry_run and not shut:   # without Deezer it could never be completed
                state["full"] = full
            log(_s("Full check started – it can be stopped at any time and continued later."))
        else:
            log(_s("Continuing the full check (started {date:%Y-%m-%d %H:%M}).",
                   date=dt.datetime.fromtimestamp(full["started"])))
        todo = [s for s in songs if (entries.get(s["id"], {}).get("t") or 0) < full["started"]]
    if shut:   # songs with a rank from Deezer keep it: at night the others would never get their turn
        log(deezerapi.note())
        todo = [s for s in todo if not _from_deezer(entries.get(s["id"]) or {})]
    if max_songs:
        todo = todo[:max_songs]
    label = {"new": _s("new"), "missing": _s("not found so far"), "both": _s("new or not found so far"),
             "full": _s("not checked yet"), "recalc": _s("recalculate stars from saved ranks"),
             "refresh": _s("unchecked the longest")}[mode]
    if dry_run:
        log(_sn(len(todo), "To rate: {n} song ({label}) – dry run, nothing is saved",
                "To rate: {n} songs ({label}) – dry run, nothing is saved", label=label))
    else:
        log(_sn(len(todo), "To rate: {n} song ({label})", "To rate: {n} songs ({label})", label=label))
    result = {"processed": 0, "found": 0, "notFound": 0, "set": 0, "kept": 0, "cleared": 0, "isrc": 0, "top": 0,
              "lb": 0, "skipped": 0, "away": False, "closed": shut, "stopped": False}

    deezer = DeezerClient(rate=float(dz.get("rate") or RATE), stop=stop)
    mb = MusicBrainz(stop=stop)
    lb = ListenBrainz(stop=stop) if dz.get("listenbrainz", True) is not False and mode != "recalc" else None
    down = {"deezer": shut, "lb": False, "mb": False}   # a service that stopped answering: left out for the rest of the run
    down_lock = threading.Lock()
    native = None
    started = time.time()
    boost_on = bool(dz.get("topBoost", True))
    boosted = top_songs(songs, entries, thresholds) if boost_on else set()

    def mbid_of(song):
        """The recording's MusicBrainz ID or "" – Subsonic does not deliver it, Navidrome's own API does (NavidromeError
        if that does not answer)."""
        nonlocal native
        try:
            if native is None:
                from .navidrome import native_session
                native = native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
            d = native._request("GET", f"/api/song/{urllib.parse.quote(song['id'])}")
            return d.get("mbzRecordingID") or d.get("mbzRecordingId") or ""
        except NavidromeError as e:
            if e.code == 404:   # the song is gone
                return ""
            raise
        except (ValueError, KeyError, TypeError, AttributeError):
            return ""

    def gone(service, error):
        """The first time a service does not answer: say so once – the rest of the run does without it."""
        with down_lock:
            if down[service]:
                return
            if service == "deezer":
                result["closed"] = deezerapi.closed()
            down[service] = True
        if service == "deezer" and result["closed"]:
            log(deezerapi.note())
        elif service == "deezer":
            result["away"] = True
            log(_s("⚠ Deezer does not answer ({error}) – for the rest of this run ListenBrainz rates the songs Deezer "
                   "has no rank for yet; the others stay as they are.", error=error))
        elif service == "mb":
            log(_s("⚠ {source} does not answer – left out for this run: {error}", source="MusicBrainz", error=error))
        else:
            log(_s("⚠ ListenBrainz does not answer ({error}) – it is left out for the rest of this run.", error=error))

    def lookup(song):
        """(song, Deezer rank or None or DOWN or "stop", ISRC, recording ID for ListenBrainz)"""
        if stop is not None and stop.is_set():
            return song, "stop", None, None
        if mode == "recalc":   # look nothing up – take the saved rank, as it was delivered
            entry = entries[song["id"]]
            return song, entry.get("d") or entry["r"], None, None
        try:
            return search(song, entries.get(song["id"]) or {})
        except Stopped:
            return song, "stop", None, None

    def search(song, prev):
        """lookup() for a song with this entry so far. What a service could not be asked about is not "not found": a song
        with a rank stays as it is, a new one comes again in the next run. One that was not found before has nothing to
        lose – it stays not found, otherwise the same songs would come first in every refresh. So does every song without
        a rank from Deezer once that has closed its interface: waiting for it would be for nothing."""
        rank, mbid = DOWN, None
        if not down["deezer"]:
            try:
                rank = deezer.best_rank(song)
            except ConnectionError as e:
                if lb is None and not deezerapi.closed():
                    raise
                gone("deezer", e)
                rank = DOWN
            else:
                if rank:
                    return song, rank, None, None
                known = prev.get("i")   # fallback: exactly via the ISRC
                try:
                    if not known:
                        mbid = ""   # asked for only once
                        mbid = mbid_of(song)
                    for isrc in [known] if known else mb.isrcs(mbid):
                        rank = deezer.rank_by_isrc(isrc)
                        if rank:
                            return song, rank, isrc, None
                except ConnectionError as e:
                    if mb.gone:
                        gone("mb", e)
                    rank = DOWN if prev.get("r") or not prev else None
                except NavidromeError as e:   # a new one comes again only if Navidrome is gone, not without admin access
                    rank = DOWN if prev.get("r") or e.away and not prev else None
                # empty lists for everything are no answer – before a song loses its rank, the control question comes anew
                if rank is None and deezerapi.closed(fresh=0 if _from_deezer(prev) else deezerapi.FRESH):
                    gone("deezer", "")
                    rank = DOWN
        if result["closed"] and not (_from_deezer(prev) or lb is None and prev.get("r")):
            rank = None
        if lb is None or down["lb"] or rank == DOWN and prev.get("r") and prev.get("src") != "lb":
            return song, rank, None, None   # no stand-in for a rank from Deezer
        if mbid is None:
            try:
                mbid = mbid_of(song)
            except NavidromeError as e:
                rank = DOWN if prev.get("r") or e.away and not prev else rank
        return song, rank, None, mbid

    def second(rows):
        """ListenBrainz for the songs of a portion Deezer did not find or could not be asked about – one request."""
        want = [r[3] for r in rows if r[1] in (None, DOWN) and r[3]]
        if not want or lb is None or down["lb"]:
            heard = {}
        else:
            try:
                heard = lb.listeners(want)
            except ConnectionError as e:
                gone("lb", e)
                heard = {}
            except Stopped:   # those it was asked about come again in the next run
                return [(r[0], "stop", None, None) if r[1] in (None, DOWN) and r[3] else (*r[:3], None) for r in rows]
        out = []
        for song, rank, isrc, mbid in rows:
            if rank in (None, DOWN) and mbid in heard:
                out.append((song, listeners_to_rank(heard[mbid]), None, "lb"))
            elif rank is None and down["lb"] and (result["closed"] or (entries.get(song["id"]) or {}).get("src") == "lb"):
                out.append((song, DOWN, None, None))   # ListenBrainz could have known, or rated it before: stays
            else:
                out.append((song, rank, isrc, None))
        return out

    try:
        _process(todo, pool_lookup=lookup, entries=entries, users=users, mode=mode, dry_run=dry_run,
                 overwrite_manual=overwrite_manual, result=result, log=log, state=state, started=started,
                 thresholds=thresholds, boosted=boosted, second=second, lb=lb is not None)
        if boost_on and not result["stopped"]:   # top tracks after the new ranks: only what changes because of them
            boosted = top_songs(songs, entries, thresholds)
            by_id = {s["id"]: s for s in songs}
            for sid, e in list(entries.items()):
                if e.get("r") and sid in by_id and _stars(e["r"], thresholds, sid in boosted) != e.get("s"):
                    _apply(by_id[sid], e["r"], entries, users, "top", dry_run, overwrite_manual, result, log, thresholds,
                           boosted=boosted, isrc=e.get("i"), src=e.get("src"))
        if not result["stopped"]:
            _catch_up(songs, {s["id"] for s in todo}, entries, state, users, dry_run, overwrite_manual, result, log, stop)
    finally:   # also when an error stops the run: save what was done, otherwise our own stars later count as "manual"
        if not dry_run:
            save_state(state)
        for user, (_nav, current) in users.items():
            if current != before[user]:   # the song list in memory gets the new stars – no need to read it again
                accounts.rated(env, user, user_password(env, user), current)

    now = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    state["lastRun"] = now
    if mode == "full" and not (result["stopped"] or result["skipped"] or result["closed"] or max_songs):   # skipped: next time
        state.pop("full", None)
        state["lastFull"] = now
    if not dry_run:
        save_state(state)
    # one translated phrase per number, joined as a list
    if result["isrc"]:
        parts = [_s("{found} found ({isrc} of them via the ISRC)", found=result["found"], isrc=result["isrc"])]
    else:
        parts = [_s("{n} found", n=result["found"])]
    parts += [_s("{n} not found", n=result["notFound"]),
              _sn(result["set"], "{n} rating set", "{n} ratings set"),
              _sn(result["kept"], "{n} manual rating kept", "{n} manual ratings kept")]
    if result["cleared"]:
        parts.append(_sn(result["cleared"], "{n} wrong star removed", "{n} wrong stars removed"))
    if result["lb"]:
        parts.insert(1, _s("{n} of them from ListenBrainz", n=result["lb"]))
    if result["skipped"]:
        parts.append(_sn(result["skipped"], "{n} song left for the next run", "{n} songs left for the next run"))
    if result["top"]:
        parts.append(_sn(result["top"], "{n} top track highlighted", "{n} top tracks highlighted"))
    log(_s("Deezer done: {details}.", details=join(", ", parts)))
    return result


def _from_deezer(entry):
    """Does the song have a rank from Deezer itself?"""
    return bool(entry.get("r")) and entry.get("src") != "lb"


def rates_new(cfg):
    """Do new songs get their stars by themselves? The folder watch rates them as they come (turned on for it), and the night
    does what was left over."""
    st = cfg["settings"]
    watch, night = st.get("watch") or {}, (st.get("analysis") or {}).get("night") or {}
    return bool(watch.get("enabled") and watch.get("deezer", True) and settings(cfg).get("refresh", True) and night.get("enabled", True))


def refresh_order(songs, entries):
    """Refresh: what has been unchecked the longest first."""
    return sorted((s for s in songs if s["id"] in entries), key=lambda s: entries[s["id"]].get("t") or 0)


def steady(rank, before, thresholds=None):
    """Deezer's ranks go up and down all the time – near a limit the stars would change with every check. So a song only
    gets other stars once its rank is clearly past the limit (MARGIN). -> the rank to keep: `rank`, or as far as the
    stars the song has (from `before`) reach."""
    limits = thresholds or DEFAULT_THRESHOLDS
    held, stars = rank_to_stars(before, limits), 0
    for k, limit in enumerate(limits):
        if rank < limit * (1 - MARGIN if k < held else 1 + MARGIN):
            break
        stars = k + 1
    if stars < len(limits):
        rank = min(rank, limits[stars] - 1)
    return max(rank, limits[stars - 1]) if stars else rank


def _stars(rank, thresholds, boost):
    return min(5, rank_to_stars(rank, thresholds) + (1 if boost else 0))


def _process(todo, pool_lookup, entries, users, mode, dry_run, overwrite_manual, result, log, state, started, thresholds=None,
             boosted=frozenset(), second=None, lb=False):
    """pool_lookup(song) -> (song, rank, isrc[, recording ID]); second(rows) -> rows of (song, rank, isrc, source)
    – the second source for a whole portion at once."""
    progress.part("deezer", len(todo))
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for chunk_start in range(0, len(todo), 200):
            chunk = todo[chunk_start:chunk_start + 200]
            rows = []
            for k, row in enumerate(pool.map(pool_lookup, chunk), 1):
                progress.at(chunk_start + k)
                rows.append(tuple(row) + (None,) * (4 - len(row)))
            for song, rank, isrc, src in second(rows) if second else rows:
                if rank == "stop":
                    result["stopped"] = True
                    continue
                old = entries.get(song["id"])
                if rank != DOWN:
                    _apply(song, rank, entries, users, mode, dry_run, overwrite_manual, result, log, thresholds,
                           boosted=boosted, isrc=isrc, src=src, lb=lb)
                # no source could say anything, or Navidrome did not take the star: as it was, comes again next time
                if entries.get(song["id"]) is old:
                    result["skipped"] = result.get("skipped", 0) + 1
                    if old is None:   # the nightly refresh does not know it
                        result["away"] = True
            done = chunk_start + len(chunk)
            if not dry_run:
                save_state(state)
            if result["stopped"]:
                log(_s("Stopped – progress is saved."))
                break
            if len(todo) > 200:
                rate = done / max(1e-6, time.time() - started)
                log(_s("  … {done}/{total} ({rate:.1f} songs/s, about {minutes} min left)", done=done, total=len(todo),
                       rate=rate, minutes=int((len(todo) - done) / rate / 60)))


def _apply(song, rank, entries, users, mode, dry_run, overwrite_manual, result, log, thresholds=None,
           boosted=frozenset(), isrc=None, src=None, lb=False):
    """mode "top": only adjust the stars to the top-track rule (rank as saved, no new check date). src "lb": the rank
    comes from ListenBrainz; lb: ListenBrainz was asked too (for the line of a song not found)."""
    for k in ("cleared", "isrc", "top", "lb"):
        result.setdefault(k, 0)
    artist = song.get("artist") or song.get("displayArtist") or ""
    boost = song["id"] in boosted
    prev = entries.get(song["id"], {})
    delivered = prev.get("d") if mode == "top" else rank
    if rank and prev.get("r") and mode not in ("top", "recalc") and prev.get("src") == (src if src == "lb" else None):
        rank = steady(int(rank), prev["r"], thresholds)
    stars = _stars(rank, thresholds, boost) if rank else None
    if mode in ("top", "recalc"):   # the saved rank – and where it came from
        src = prev.get("src")
    entry = {"r": rank, "s": stars, "t": prev.get("t") if mode == "top" else int(time.time()), "u": dict(prev.get("u", {}))}
    if isrc or prev.get("i"):
        entry["i"] = isrc or prev["i"]
    if src == "lb" and stars is not None:
        entry["src"] = "lb"
    if delivered and stars is not None and delivered != rank:   # held back by steady(): recalculating uses this one
        entry["d"] = delivered
    if boost:
        entry["b"] = 1
    if mode == "top":
        result["top"] += boost
    else:
        result["processed"] += 1
        result["isrc"] += bool(isrc)
        result["lb"] += src == "lb" and stars is not None and mode != "recalc"
    if stars is None:
        result["notFound"] += 1
        if result.get("closed"):
            log(_s("  ?? {artist} – {title} (no rank – Deezer does not answer any more)", artist=artist,
                   title=song.get("title")))
        elif lb:
            log(_s("  ?? {artist} – {title} (neither on Deezer nor on ListenBrainz)", artist=artist,
                   title=song.get("title")))
        else:
            log(_s("  ?? {artist} – {title} (not found on Deezer)", artist=artist, title=song.get("title")))
        if prev.get("s"):   # not found (any more): remove the stars Tuttiphon set
            for user, (nav, current) in users.items():
                cur = current.get(song["id"], 0) or 0
                last_set = prev.get("u", {}).get(user)
                if cur and cur == last_set and not dry_run:
                    try:
                        nav.set_rating(song["id"], 0)
                    except NavidromeError as e:
                        if e.code == NO_SUCH_DATA:   # see below
                            continue
                        log(_s("  ⚠ {artist} – {title}: star for {user} not removed ({error})", artist=artist,
                               title=song.get("title"), user=user, error=e))
                        return
                    current[song["id"]] = 0
                    result["cleared"] += 1
                entry["u"].pop(user, None)
    else:
        result["found"] += mode != "top"
        notes = [_s("top track of the band") if boost else _s("no longer a top track")] if mode == "top" else []
        for user, (nav, current) in users.items():
            cur = current.get(song["id"], 0) or 0
            last_set = prev.get("u", {}).get(user)
            manual = cur and cur != stars and cur != last_set
            if manual and (cur == 1 or not overwrite_manual):   # 1 star by hand: never again – that always stays
                result["kept"] += 1
                notes.append(_s("{user}: {stars}★ by hand, stays", user=user, stars=cur))
                continue
            if cur != stars and not dry_run:
                try:
                    nav.set_rating(song["id"], stars)
                except NavidromeError as e:   # Navidrome briefly gone: this song again in the next run
                    if e.code == NO_SUCH_DATA:   # in a library this account does not have: only the others get it
                        continue
                    log(_s("  ⚠ {artist} – {title}: star for {user} not set ({error})", artist=artist,
                           title=song.get("title"), user=user, error=e))
                    return
                current[song["id"]] = stars
                result["set"] += 1
            entry["u"][user] = stars
        changed = prev.get("s") is not None and prev.get("s") != stars
        if mode not in ("full", "recalc", "refresh", "top") or changed or notes:
            # the annotations in brackets are translated one by one and appended to the line
            log(f"  {'★' * stars}{'☆' * (5 - stars)}  {'lb' if src == 'lb' else 'r'}:{rank:<7} {artist} – {song.get('title')}"
                + ("  " + _s("(before {stars}★)", stars=prev["s"]) if changed else "")
                + ("  (" + join("; ", notes) + ")" if notes else ""))
    entries[song["id"]] = entry

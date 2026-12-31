"""Lyrics like lrcget: look for missing lyrics and put them next to the songs – plus cleanup.

* Providers in an adjustable order: LRCLIB (open, like lrcget) and optionally NetEase (unofficial, many synced
  lyrics). Synced beats "text only": if the first provider only has text, Tuttiphon asks the next ones for a synced
  version.
* synced lyrics -> <song>.lrc, text only -> <song>.txt (Navidrome reads both when scanning)
* instrumental -> .lrc with "[au: instrumental]" (like lrcget), so it is not searched again and again
* fast: LRCLIB's database first (get-cached), new songs first, songs not found only again after X days, the full run
  with a time limit – the rest comes next time
* cleanup: if there is a .lrc with synced lyrics next to a .txt, the .txt goes (not next to an empty .lrc or one
  that only marks the song as instrumental)
"""
import difflib
import errno
import http.client
import json
import os
import random
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import outage, progress
from .config import STATE_DIR, load_to_write, read_bytes, read_text, write_atomic
from .deezer import _BRACKETS, _FEAT, _SPLIT, _SUFFIX
from .i18n import N_, _, _s, _sn
from .version import VERSION
from .opus import SKIP_DIRS, _probe_json, music_dir

USER_AGENT = f"Tuttiphon/{VERSION} ( https://github.com/seluce/tuttiphon )"   # LRCLIB asks for name, version and project page (HTTP header)
STATE_FILE = STATE_DIR / "lyrics.json"
INSTRUMENTAL = "[au: instrumental]\n"
PROVIDERS = {
    "lrclib": N_("LRCLIB – open, free lyrics database"),
    "netease": N_("NetEase – large Chinese music platform, many synced lyrics (unofficial interface)"),
}
DEFAULT_PROVIDERS = [{"id": "lrclib", "on": True}, {"id": "netease", "on": False}]
AUDIO = (".opus", ".mp3", ".flac", ".m4a", ".ogg", ".oga", ".wav", ".wma", ".aac", ".aiff", ".aif", ".wv", ".ape")


def load_state():
    try:
        data = json.loads(read_text(STATE_FILE))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    """-> None or the error (e.g. disk full)."""
    try:
        write_atomic(STATE_FILE, json.dumps(state, ensure_ascii=False))
    except OSError as e:
        return e
    return None


def stats():
    st = load_state()
    return {**(st.get("summary") or {}), "lastRun": st.get("lastRun"), "backlog": st.get("backlog")}


# ---------------------------------------------------------------------------- cleanup

_TIMED_LINE = re.compile(r"^\s*(?:\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]\s*)+(.*)$")


def has_synced_lines(text):
    """Does a .lrc text hold at least one timed line with words? (Not: empty, only header tags like
    "[au: instrumental]" or "[ar: …]", only time stamps without text.)"""
    for line in (text or "").splitlines():
        m = _TIMED_LINE.match(line)
        if m and re.sub(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>", "", m.group(1)).strip():
            return True
    return False


def _synced_file(path):
    try:
        return has_synced_lines(read_bytes(path).decode("utf-8", "replace"))
    except OSError:
        return False   # not readable right now: keep the .txt


def cleanup(root, log=print, dry_run=False, stop=None):
    """Duplicate lyrics: delete a .txt when there is a .lrc with synced lyrics and the same name next to it."""
    deleted = 0
    for dirpath, dirnames, filenames in os.walk(root):
        if stop is not None and stop.is_set():
            break
        dirnames[:] = [d for d in dirnames if not d.startswith(SKIP_DIRS)]
        names = set(filenames)
        for name in filenames:
            if (name.lower().endswith(".txt") and (name[:-4] + ".lrc") in names
                    and _synced_file(Path(dirpath) / (name[:-4] + ".lrc"))):
                path = Path(dirpath) / name
                if dry_run:
                    log(_s("  🗑 {path} (dry run)", path=path.relative_to(root)))
                else:
                    log(f"  🗑 {path.relative_to(root)}")
                if not dry_run:
                    try:
                        path.unlink()
                    except OSError as e:
                        log(f"  ⚠ {e}")
                        continue
                deleted += 1
    log(_sn(deleted, "Cleanup: {n} duplicate .txt file deleted.", "Cleanup: {n} duplicate .txt files deleted."))
    return deleted


# ---------------------------------------------------------------------------- providers

GIVE_UP = 5       # so many songs in a row without an answer from a provider: it is not asked again in this run
MAX_PAUSE = 120   # seconds – a provider asking for a longer pause is not asked again in this run, either
PAUSE = 10        # "too many requests" without saying how long to wait


class NoAnswer(Exception):
    """The provider could not be asked – that says nothing about whether it has the lyrics."""


class GivenUp(NoAnswer):
    """This provider is not asked any more in this run (_Http.problem says why)."""


class NoTime(Exception):
    """Canceled, or the time limit comes before the provider may be asked again."""


class _Http:
    """Requests to one provider: at most `rate` per second (repeats included) and at_once at the same time. A provider
    asking for a pause (Retry-After) gets it from all threads. stop/deadline end the waiting."""

    def __init__(self, rate, at_once=8):
        self._interval = 1.0 / rate
        self._next = 0.0
        self._lock = threading.Lock()
        self._turn = threading.BoundedSemaphore(at_once)
        self._row = 0
        self.problem = None
        self.stop, self.deadline = None, None

    def _wait(self):
        while True:
            if self.stop is not None and self.stop.is_set():
                raise NoTime
            if self.problem:
                raise GivenUp(self.problem)
            with self._lock:
                now = time.time()
                wait = self._next - now
                if wait <= 0:
                    self._next = now + self._interval
                    return
            if self.deadline and now + wait > self.deadline:
                raise NoTime
            if self.stop is not None:
                self.stop.wait(wait)
            else:
                time.sleep(wait)

    def _later(self, seconds, why):
        """No request before that – and none at all any more if it takes too long."""
        with self._lock:
            self._next = max(self._next, time.time() + seconds)
            if seconds > MAX_PAUSE:
                self.problem = why

    def _unanswered(self, why):
        with self._lock:
            self._row += 1
            if self._row >= GIVE_UP:
                self.problem = why
        raise NoAnswer(why)

    def get(self, url):
        """-> JSON, or None if the provider has nothing. NoAnswer: it could not be asked. NoTime: see above."""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        for attempt in range(1, 4):
            with self._turn:
                self._wait()
                try:
                    with urllib.request.urlopen(req, timeout=20) as res:
                        data = json.loads(res.read().decode("utf-8"))
                    self._row = 0
                    return data
                except urllib.error.HTTPError as e:
                    if e.code in (400, 404):
                        self._row = 0
                        return None
                    why, again = f"HTTP {e.code}", e.code in (429, 500, 502, 503, 504)
                    asked = (e.headers.get("Retry-After") or "").strip() if e.headers else ""
                    if asked.isdigit():
                        self._later(int(asked) * random.uniform(1.05, 1.3), why)   # not all clients at the same moment
                    elif again:
                        self._later(PAUSE * attempt if e.code == 429 else 3 * attempt, why)
                except (OSError, ValueError, http.client.HTTPException) as e:   # not reachable, broken off, no JSON
                    why, again = str(getattr(e, "reason", None) or e) or type(e).__name__, True
                    self._later(2 * attempt, why)
            if not again or self.problem:
                break
        self._unanswered(why)


_SIGNS = re.compile(r"[\W_]+")
_NUMBER = re.compile(r"\d+|\b[ivx]{2,}\b|\b[ivx](?=\W*$)")   # Roman ones, too: "Part II", "Rocky V"


def _lower(text):
    """Lower case, no accents – in any script."""
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).casefold().strip()


def _norm(text):
    """Comparable form of a title or name in any script: lower case, no accents, brackets, "feat." or punctuation. One
    of nothing but signs ("÷") stays as it is – never empty for a text that is not."""
    text = _lower(text)
    bare = re.sub(r"\(.*?\)|\[.*?\]|feat\..*$|ft\..*$", "", text)
    return _SIGNS.sub("", bare) or bare.strip() or text


def _title_fit(want, got):
    """Is a hit the same song by its title? 3: the same title, 2: apart from additions (brackets, " - Remastered 2011",
    "feat. …"), 1: spelled a little differently, 0: another song – also a longer title ("Home", "Home Sweet Home") or
    another number ("Part 1", "Part 2")."""
    a, b = (_lower(t).replace("&", " and ") for t in (want, got))
    if not a or not b:
        return 0
    key = lambda t: _SIGNS.sub("", t) or t   # noqa: E731
    if key(a) == key(b):
        return 3
    a, b = (_FEAT.sub("", _SUFFIX.sub("", _BRACKETS.sub("", t))).strip() or t for t in (a, b))
    if key(a) == key(b):
        return 2
    return int(_NUMBER.findall(a) == _NUMBER.findall(b) and difflib.SequenceMatcher(None, key(a), key(b)).ratio() >= 0.85)


def _names(text):
    """The single names in "A feat. B & C", comparable."""
    return {_norm(n) for n in _SPLIT.split((text or "").replace(";", ",")) if n.strip()} or {_norm(text)}


def _result(synced=None, plain=None, instrumental=False):
    """Uniform result: {"synced": str|None, "plain": str|None, "instrumental": bool}"""
    synced = synced if synced and re.search(r"\[\d{1,2}:\d{2}", synced) else None
    plain = plain.strip() if plain and plain.strip() else None
    if not (synced or plain or instrumental):
        return None
    return {"synced": synced, "plain": plain, "instrumental": bool(instrumental and not synced and not plain)}


class Lrclib:
    API = "https://lrclib.net/api"

    def __init__(self):
        self.http = _Http(1.4, at_once=1)   # it allows about 90 requests a minute and wants them one after the other

    def find(self, artist, title, album, duration, first=False):
        """first: artist is only the first of several names in the file."""
        # One request per song: the search also finds exact hits. It looks for the words in title and name, so other
        # songs come back as well: the title and a matching length (±3 s) decide
        results = self.http.get(f"{self.API}/search?{urllib.parse.urlencode({'artist_name': artist, 'track_name': title})}") or []
        best, best_score = None, ()
        own_inst = "instrumental" in (title or "").lower()
        for r in results:
            if duration and r.get("duration") and abs(r["duration"] - duration) > 3:
                continue
            if not own_inst and "instrumental" in (r.get("trackName") or "").lower():
                continue   # "Song (Instrumental)" with the same length is not the vocal version
            fit = _title_fit(title, r["trackName"]) if r.get("trackName") else 1
            kind = 3 if r.get("syncedLyrics") else 2 if r.get("plainLyrics") else 1 if r.get("instrumental") else 0
            if not fit or not kind:
                continue
            if first and r.get("artistName") and not _names(artist) <= _names(r["artistName"]):
                continue   # "Sam & Dave" is not looked for under "Sam Smith"
            # the same title before a similar one, then the kind of lyrics, the same album, the same version
            score = (fit > 1, kind, bool(album) and _norm(r.get("albumName")) == _norm(album), fit)
            if score > best_score:
                best, best_score = r, score
        hit = best
        if not hit and results and duration:   # hits, but none with a matching length -> exact query in the database
            params = {"artist_name": artist, "track_name": title, "duration": int(round(duration)), **({"album_name": album} if album else {})}
            hit = self.http.get(f"{self.API}/get-cached?{urllib.parse.urlencode(params)}")
        if not hit:
            return None
        return _result(hit.get("syncedLyrics"), hit.get("plainLyrics"), hit.get("instrumental"))


class NetEase:
    """Unofficial interface of music.163.com – often synced lyrics, also for western music."""
    API = "https://music.163.com/api"
    CREDITS = re.compile(r"^\[[\d:.]+\]\s*(作词|作曲|编曲|制作人|混音|母带|和声|吉他|贝斯|鼓|录音|监制|出品|发行)\s*[:：]")

    def __init__(self):
        self.http = _Http(2.0)

    def find(self, artist, title, album, duration, first=False):
        q = urllib.parse.urlencode({"s": f"{artist} {title}", "type": 1, "limit": 8})
        res = self.http.get(f"{self.API}/search/get?{q}") or {}
        want_a = _norm(artist)
        if not want_a:
            return None   # nothing to compare the hits with
        best, best_fit = None, 0
        for s in (res.get("result") or {}).get("songs") or []:
            fit = _title_fit(title, s.get("name"))
            if fit <= best_fit:
                continue   # another song, or no better than the one before
            names = [a.get("name") for a in s.get("artists") or []]
            if not (_names(artist) <= set().union(*map(_names, names)) if first
                    else any(n and (want_a in n or n in want_a) for n in map(_norm, names))):
                continue
            if duration and s.get("duration") and abs(s["duration"] / 1000 - duration) > 3:
                continue
            best, best_fit = s, fit
        if not best:
            return None
        data = self.http.get(f"{self.API}/song/lyric?id={best['id']}&lv=1&kv=1&tv=-1") or {}
        if data.get("nolyric") or data.get("uncollected"):
            return None
        text = (data.get("lrc") or {}).get("lyric") or ""
        lines = [line for line in text.splitlines() if not self.CREDITS.match(line)]
        text = "\n".join(lines).strip()
        if re.search(r"\[\d{1,2}:\d{2}", text):
            return _result(synced=text)
        return _result(plain=text)


def _clients(ly, stop=None, deadline=None):
    order = ly.get("providers") or DEFAULT_PROVIDERS
    made = {"lrclib": Lrclib, "netease": NetEase}
    out = [(p["id"], made[p["id"]]()) for p in order if p.get("on") and p.get("id") in made]
    for _name, client in out:
        client.http.stop, client.http.deadline = stop, deadline
    return out


def _tell_given_up(clients, told, log):
    """One warning per provider that is not asked any more. told: those already named."""
    for name, client in clients:
        problem = getattr(getattr(client, "http", None), "problem", None)
        if problem and name not in told:
            told.add(name)
            log(_s("⚠ Lyrics: {provider} does not answer ({error}) – the next run carries on.",
                   provider=PROVIDERS[name].split(" – ")[0], error=problem))


def _clean_artist(name):
    # "A feat. B" is often only found under "A"
    low = name.lower()
    for sep in (" feat. ", " feat ", " ft. ", " featuring ", " & ", ", ", ";"):   # ";": several artist tags in one file
        if sep in low:
            return name[:low.index(sep)]
    return name


def lookup(clients, artist, title, album, duration):
    """Ask the providers one after the other; synced wins, then text, last "instrumental".
    -> (result, provider) or (None, None). NoAnswer if one of them could not be asked and no other has synced lyrics:
    the song stays due."""
    fallback, away = (None, None), None
    rank = lambda r: 2 if r["plain"] else 1 if r["instrumental"] else 0   # noqa: E731
    for name, client in clients:
        for a in dict.fromkeys([artist, _clean_artist(artist)]):
            try:
                res = client.find(a, title, album, duration, first=a != artist)
            except NoAnswer as e:
                if away is None or isinstance(away, GivenUp):
                    away = e
                break
            if res:
                if res["synced"]:
                    return res, name
                if not fallback[0] or rank(res) > rank(fallback[0]):
                    fallback = (res, name)
                break
    if away:
        raise away
    return fallback


# ---------------------------------------------------------------------------- search & save

def _write(ly, audio, stem, res, dry_run):
    """-> kind ("synced"/"plain"/"instrumental"/"none"/"plain-had"/"skip") and whether a .txt was replaced."""
    lrc, txt = audio.parent / f"{stem}.lrc", audio.parent / f"{stem}.txt"
    if res and lrc.exists():
        return "plain-had", False   # saved by someone else during the search: theirs stays
    if res and res["synced"]:
        kind, path, text = "synced", lrc, res["synced"]
    elif res and res["instrumental"]:
        if ly.get("instrumental", "mark") != "mark":
            return "skip", False   # instrumental, but it should not be marked – nothing is written
        if txt.exists():
            return "plain-had", False   # never replace existing text with an instrumental marker
        kind, path, text = "instrumental", lrc, INSTRUMENTAL
    elif res and res["plain"] and ly.get("savePlain", True):
        if txt.exists():
            return "plain-had", False
        kind, path, text = "plain", txt, res["plain"]
    else:
        return "none", False
    had_txt = kind != "plain" and txt.exists()
    if not dry_run:
        write_atomic(path, text if text.endswith("\n") else text + "\n")
        if had_txt and ly.get("cleanup", True) and has_synced_lines(text):
            try:
                txt.unlink()   # synced found -> the duplicate .txt goes
            except OSError:
                pass
    return kind, had_txt


def _plan(cfg, lib, everything):
    """Which songs have to be searched (newest first) + numbers for the overview."""
    ly = cfg["settings"].get("lyrics") or {}
    root = music_dir(cfg=cfg)
    songs_state = load_state().get("songs", {})
    retry = (ly.get("retryDays") or 30) * 86400
    now = time.time()
    listing = {}

    def present(folder):   # one directory listing per folder instead of two queries per song
        if folder not in listing:
            try:
                listing[folder] = set(os.listdir(folder))
            except OSError:
                listing[folder] = None
        return listing[folder]

    embedded = getattr(lib, "embedded_lyrics", lambda: set())()
    todo, have_synced, have_plain, total = [], 0, 0, 0
    for i, s in enumerate(lib.songs):
        rel = lib.real_path(i)
        if not rel:
            continue
        audio = root / rel
        names = present(audio.parent)
        if names is None or audio.name not in names:
            continue   # file not there (any more)
        total += 1
        stem = audio.name.rsplit(".", 1)[0]
        last = songs_state.get(s["id"])
        # spread new attempts over the days (±20 %), so that not everything is due on the same day
        spread = 0.8 + (int.from_bytes(s["id"].encode()[-4:], "big") % 40) / 100
        recent = last and now - last[0] < retry * spread and not everything
        if f"{stem}.lrc" in names or s["id"] in embedded:
            have_synced += 1
            continue
        if f"{stem}.txt" in names:
            have_plain += 1
            if not ly.get("upgradePlain", True) or recent:
                continue
        elif recent:
            continue
        todo.append((s.get("created") or "", i, audio, stem))
    todo.sort(reverse=True)   # new songs first
    return [(i, audio, stem) for _, i, audio, stem in todo], have_synced, have_plain, total


LOCKED = 20   # so many folders that cannot be written to, and nothing saved: the search stops


def fetch(cfg, lib, log=print, stop=None, dry_run=False, everything=False, budget=None):
    """Look for missing lyrics. everything=True: also again those searched without success recently.
    budget: at most this many minutes (None = setting "budgetMinutes", 0 = no limit)."""
    ly = cfg["settings"].get("lyrics") or {}
    if not _clients(ly):
        log(_s("No lyrics provider turned on (Settings → Lyrics)."))
        return {"synced": 0, "plain": 0, "instrumental": 0, "notFound": 0, "errors": 0}
    todo, have_synced, have_plain, total = _plan(cfg, lib, everything)
    minutes = ly.get("budgetMinutes", 5) if budget is None else budget
    deadline = time.time() + minutes * 60 if minutes else None
    clients = _clients(ly, stop, deadline)
    numbers = {"total": total, "synced": have_synced, "plain": have_plain, "without": total - have_synced - have_plain,
               "todo": len(todo), "minutes": minutes, "providers": ", ".join(n for n, _ in clients)}
    if minutes and dry_run:
        log(_s("{total} songs · {synced} with synced lyrics · {plain} with text only · {without} without. To search now: "
               "{todo} (at most {minutes} min) · providers: {providers} – dry run, nothing is saved", **numbers))
    elif minutes:
        log(_s("{total} songs · {synced} with synced lyrics · {plain} with text only · {without} without. To search now: "
               "{todo} (at most {minutes} min) · providers: {providers}", **numbers))
    elif dry_run:
        log(_s("{total} songs · {synced} with synced lyrics · {plain} with text only · {without} without. To search now: "
               "{todo} · providers: {providers} – dry run, nothing is saved", **numbers))
    else:
        log(_s("{total} songs · {synced} with synced lyrics · {plain} with text only · {without} without. To search now: "
               "{todo} · providers: {providers}", **numbers))
    state = load_to_write(STATE_FILE, {})   # not readable just now: the step fails and is repeated
    songs_state = state.setdefault("songs", {})
    result = {"synced": 0, "plain": 0, "instrumental": 0, "notFound": 0, "errors": 0, "upgraded": 0,
              "stopped": False, "later": 0, "by": {}}
    unprocessed = 0
    given_up = set()   # providers
    full = threading.Event()   # what was searched could not be saved: the rest waits for the next run
    error = None   # … and why
    lock = threading.Lock()
    locked = {}   # folder that cannot be written to -> why: nothing more is searched for it

    def one(item):
        i, audio, stem = item
        if stop is not None and stop.is_set():
            return ("stop", i, None, None)
        if full.is_set() or deadline and time.time() > deadline:
            return ("later", i, None, None)
        if audio.parent in locked:
            return ("later", i, None, None)
        s = lib.songs[i]
        try:
            res, by = lookup(clients, s.get("artist") or s.get("displayArtist") or "", s.get("title", ""), s.get("album", ""), s.get("duration"))
            kind, up = _write(ly, audio, stem, res, dry_run)
        except NoTime:
            return ("stop" if stop is not None and stop.is_set() else "later", i, None, None)
        except GivenUp:   # the other providers have nothing synced: the song stays due
            return ("later", i, None, None)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EPERM, errno.EROFS):   # network gone or the like
                return ("error", i, str(e), None)
            locked[audio.parent] = e.strerror
            if len(locked) >= LOCKED and not result["synced"] + result["plain"] + result["instrumental"]:
                full.set()   # the whole music folder, by the look of it
            return ("later", i, None, None)
        except Exception as e:
            return ("error", i, str(e), None)
        return (kind + ("+up" if up else ""), i, by, None)

    progress.part("lyrics", len(todo), until=deadline)
    try:
        with ThreadPoolExecutor(max_workers=max(1, int(ly.get("workers") or 6))) as pool:
            for n, (kind, i, extra, _) in enumerate(pool.map(one, todo), 1):
                progress.at(n)
                _tell_given_up(clients, given_up, log)
                if kind == "stop":
                    result["stopped"] = True
                    unprocessed += 1
                    continue
                if kind == "later":
                    result["later"] += 1
                    continue
                if kind.endswith("+up"):
                    kind = kind[:-3]
                    result["upgraded"] += 1
                s = lib.songs[i]
                label = f"{s.get('artist', '')} – {s.get('title', '')}"
                with lock:
                    if kind == "error":
                        result["errors"] += 1
                        log(f"  ⚠ {label}: {extra}")
                        continue
                    if kind in ("synced", "plain", "instrumental"):
                        result[kind] += 1
                        result["by"][extra] = result["by"].get(extra, 0) + 1
                        if kind == "plain":
                            line = _s("  📝 {song} (text only)", song=label)
                        elif kind == "instrumental":
                            line = _s("  🎻 {song} (instrumental)", song=label)
                        else:
                            line = f"  🎤 {label}"
                        log(line + (f" · {extra}" if len(clients) > 1 else ""))
                    elif kind != "plain-had":   # "plain-had": the text was there already, only nothing synced found
                        result["notFound"] += 1
                    if not dry_run:
                        songs_state[s["id"]] = [int(time.time()), kind]
                    if n % 250 == 0:
                        log(f"  … {n}/{len(todo)}")
                        if not dry_run and save_state(state):
                            full.set()
    finally:
        if not dry_run:
            synced = have_synced + result["synced"] + result["instrumental"]
            plain = have_plain + result["plain"] - result["upgraded"]
            state["lastRun"] = time.strftime("%d.%m.%Y %H:%M")
            state["backlog"] = result["later"] + unprocessed   # what is still due in the next run
            state["summary"] = {"total": total, "synced": synced, "plain": plain, "missing": max(0, total - synced - plain)}
            error = save_state(state)
    if locked:
        result["errors"] += len(locked)
        log("⚠ " + _sn(len(locked), "Lyrics cannot be saved in {n} folder ({error}).",
                       "Lyrics cannot be saved in {n} folders ({error}).", error=next(iter(locked.values()))))
    if error:
        result["problem"] = outage.unsaved(error)
        log(_s("⚠ Lyrics: {error}", error=result["problem"]))
    numbers = {"synced": result["synced"], "plain": result["plain"], "instrumental": result["instrumental"],
               "not_found": result["notFound"], "errors": result["errors"], "later": result["later"]}
    if (given_up or full.is_set() or locked) and result["later"]:
        log(_s("Lyrics: {synced} synced, {plain} text only, {instrumental} instrumental, {not_found} not found, "
               "{errors} errors – {later} more follow in the next run.", **numbers))
    elif result["errors"] and result["later"]:
        log(_s("Lyrics: {synced} synced, {plain} text only, {instrumental} instrumental, {not_found} not found, "
               "{errors} errors – {later} more follow in the next run (time limit).", **numbers))
    elif result["errors"]:
        log(_s("Lyrics: {synced} synced, {plain} text only, {instrumental} instrumental, {not_found} not found, "
               "{errors} errors.", **numbers))
    elif result["later"]:
        log(_s("Lyrics: {synced} synced, {plain} text only, {instrumental} instrumental, {not_found} not found – "
               "{later} more follow in the next run (time limit).", **numbers))
    else:
        log(_s("Lyrics: {synced} synced, {plain} text only, {instrumental} instrumental, {not_found} not found.",
               **numbers))
    return result


def _tags(path):
    """Artist, title, album, duration straight from the file (for new files Navidrome does not know yet)."""
    data = _probe_json(path, "-select_streams", "a:0", "-show_entries", "format=duration:format_tags:stream_tags") or {}
    fmt, tags = data.get("format") or {}, {}
    for part in (*(data.get("streams") or []), fmt):   # Ogg (Opus, Vorbis): the tags belong to the stream
        tags.update({k.lower(): v for k, v in (part.get("tags") or {}).items()})
    if not tags.get("title") or not tags.get("artist"):
        return None
    return tags["artist"], tags["title"], tags.get("album", ""), float(fmt.get("duration") or 0)


def fetch_files(cfg, files, log=print, stop=None, dry_run=False):
    """Lyrics for particular (new) files – reads the tags itself, does not need Navidrome."""
    ly = cfg["settings"].get("lyrics") or {}
    out = {"synced": 0, "plain": 0, "instrumental": 0, "notFound": 0, "errors": 0}
    if not ly.get("fetch", True):
        log(_s("Lyrics search is turned off in the settings."))
        return out
    clients = _clients(ly, stop)
    given_up = set()   # providers
    progress.part("lyrics", len(files))
    for k, audio in enumerate(files):
        progress.at(k)
        if stop is not None and stop.is_set():
            break
        stem = audio.name.rsplit(".", 1)[0]
        if not clients or (audio.parent / f"{stem}.lrc").exists():
            continue
        tags = _tags(audio)
        if not tags:
            continue
        try:
            res, by = lookup(clients, *tags)
            kind, _ = _write(ly, audio, stem, res, dry_run)
        except NoTime:
            break
        except Exception as e:
            if not isinstance(e, GivenUp):
                log(f"  ⚠ {audio.name}: {e}")
            out["errors"] += 1   # the folder watch tries again later
            _tell_given_up(clients, given_up, log)
            continue
        if kind in ("synced", "plain", "instrumental"):
            out[kind] += 1
            log(f"  {'🎤' if kind == 'synced' else '📝' if kind == 'plain' else '🎻'} {tags[0]} – {tags[1]}")
        elif kind in ("none", "skip"):
            out["notFound"] += 1   # "plain-had": the text was there already – neither newly found nor missing
    return out


def run(cfg, lib, log=print, stop=None, dry_run=False, everything=False, budget=None):
    ly = cfg["settings"].get("lyrics") or {}
    root = music_dir(cfg=cfg)
    if not root.exists():
        raise RuntimeError(_("Music folder {path} not found", path=root))
    out = {}
    if ly.get("cleanup", True):
        out["deleted"] = cleanup(root, log, dry_run, stop)
    if ly.get("fetch", True):
        out.update(fetch(cfg, lib, log, stop, dry_run, everything, budget))
    if not ly.get("cleanup", True) and not ly.get("fetch", True):
        log(_s("Lyrics search and cleanup are turned off in the settings."))
    return out

"""Listening statistics per person – from Navidrome's play counters (Symfonium reports every play).

Navidrome only stores "how often" and "last" per song, no complete history. That is enough to show a lot (top bands,
top songs, music worlds, forgotten favorites), but no time series.
"""
import datetime as dt
import functools
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import rules
from .config import load_env, user_password
from .i18n import _, current, said
from .navidrome import PATIENT, Navidrome, NavidromeError, account_session, answering, note_silence, patience, silent
from .rules import ALL, BuildContext, Library

_cache = {}        # account -> {"lib", "base", "marks", "loaded", "checked", "used"} (_put())
_lock = threading.Lock()
_user_locks = {}   # per account: two simultaneous requests load the song list only once
_seen = {}         # account -> (_marks() the prepared pages know, when) – _note()
_revision = [0]
_refusals = {}     # (account, language, patience()) -> (hash of address and password, error, its code, when) – _refused()
_missed = set()    # accounts whose list a page did without because Navidrome did not answer – revision()
MAX_AGE = 10 * 60        # seconds until Navidrome is asked whether the account has played or rated something meanwhile
FULL_AGE = 6 * 3600      # read again at the latest after this
KEEP, KEEP_MAX = 6 * 3600, 8   # released when nobody has needed it this long; at most so many accounts …
IN_USE = 30 * 60         # … besides those needed this recently: the pages would read them again with every visit
PLAYS_EVERY = 3600       # new plays renew the prepared pages at most this often – stars and favorites right away
REFUSED_AGE = 5 * 60     # so long a password Navidrome refused is not tried again
USER_FIELDS = ("userRating", "starred", "playCount", "played")   # what differs per account


def _within(at, seconds):
    """Less than so many seconds ago? In the future: the clock was wrong then (after a start without network time) – no."""
    return 0 <= time.time() - at < seconds


def purge():
    """Release the song lists of other accounts when they have not been needed for a while."""
    with _lock:
        recent = sorted(_cache, key=lambda k: -_cache[k]["used"])
        old = [k for i, k in enumerate(recent) if not _within(_cache[k]["used"], IN_USE if i >= KEEP_MAX else KEEP)]
        for k in old:
            del _cache[k]
    if old:
        from .library import release_memory
        release_memory()


def revision():
    """Counts up when an account turns out to have rated, favored or played something, and when Navidrome answers again
    after a page had to do without an account's list – part of what the prepared pages depend on (web._base_stamp())."""
    with _lock:
        if _missed and answering():
            _missed.clear()
            _revision[0] += 1
        return _revision[0]


def _note(key, marks):
    """What an account looks like now (_marks(); None: not known) – renews the prepared pages if need be. Called under
    _lock."""
    now = time.time()
    known, at = _seen.get(key, (marks, now))
    if marks and known and marks[1] == known[1] and marks[0] == known[0]:
        _seen[key] = (known, at)
    elif (marks and known and marks[1] != known[1]) or not _within(at, PLAYS_EVERY):
        _revision[0] += 1
        _seen[key] = (marks, now)
    else:
        _seen[key] = (known, at)   # plays only, not long after the last time: noticed again the next time


def look():
    """Ask Navidrome whether the accounts in memory have played or rated something, so that the prepared pages follow
    even if nobody has needed the lists meanwhile. A list that is out of date is read when it is needed."""
    env = load_env()
    with _lock:
        due = [(k, e) for k, e in _cache.items() if not _within(e["checked"], MAX_AGE)]
    for key, e in due:
        pw = user_password(env, key)
        try:
            marks = _marks(env, e["lib"].user, pw) if pw and e["marks"] else None
        except NavidromeError:   # nobody answers: the others would not get an answer either
            return
        with _lock:
            if marks or not e["marks"]:
                _note(key, marks)
            if marks and marks == e["marks"]:
                e["checked"] = time.time()


def overlay(base_lib, songs):
    """Song list of another account based on the default list: songs with the same stars, favorites and plays are the
    same entries, the others copies with this account's values (they keep sharing titles, bands, genres). Instead of
    a second full list an account only costs what differs for it."""
    index = base_lib.index_of()
    base = base_lib.songs
    out = []
    for s in songs:
        i = index.get(s["id"])
        if i is None:   # new since the default list was last loaded
            out.append(s)
            continue
        b = base[i]
        if all(s.get(k) == b.get(k) for k in USER_FIELDS):
            out.append(b)
            continue
        d = {k: v for k, v in b.items() if k not in USER_FIELDS}
        for k in USER_FIELDS:
            if k in s:
                d[k] = s[k]
        out.append(d)
    return out


def _marks(env, user, pw, wait=PATIENT):
    """What changes when an account plays, favors or rates a song – asked for in a second instead of reading its whole
    song list: (newest play, (newest favorite, newest star of every level)), each with the number of songs – songs
    whose files are gone included, so only the change of a number means something. None if Navidrome does not say it
    this way (then the list is read as before). wait: seconds for each answer – NavidromeError (away) if none comes."""
    try:
        api = account_session(env["NAV_URL"], user, pw, timeout=wait)

        def ask(what):
            if what == "plays":
                row, _n = api.newest("play_date", timeout=wait)
                return (row or {}).get("playDate") or ""
            if what == "starred":
                row, n = api.newest("starred_at", timeout=wait, starred="true")
                fits, at = row and row.get("starred"), (row or {}).get("starredAt")
            else:   # Navidrome sorts by stars first – so every level on its own
                row, n = api.newest("rated_at", timeout=wait, rating=what)
                fits, at = row and row.get("rating") == what, (row or {}).get("ratedAt")
            if n is None or (row and not fits):
                raise ValueError("filter not known")   # i18n-ignore – never shown
            return n, at
        plays = ask("plays")   # on its own: if nobody answers, the others are not asked
        with ThreadPoolExecutor(max_workers=3) as pool:
            stars = tuple(pool.map(ask, ("starred", 1, 2, 3, 4, 5)))
        return plays, stars
    except NavidromeError as e:
        note_silence(wait, e)
        if e.away:
            raise
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _known_plays(marks, songs):
    """marks, unless the list knows a newer play than Navidrome named as the newest – then its answer is no use."""
    newest = max((s["played"] for s in songs if s.get("played")), default="", key=_moment)
    return marks if marks and _moment(marks[0]) >= _moment(newest) else None


def _moment(iso):
    try:
        return dt.datetime.fromisoformat((iso or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _library(songs, user, base):
    lib = Library(songs, ratings_exact=True, user=user)
    for attr in ("album_meta", "artist_meta"):
        setattr(lib, attr, getattr(base, attr, {}))
    if len(songs) == len(base.songs) and all(a["id"] == b["id"] for a, b in zip(songs, base.songs)):
        # same songs in the same order: bands, genres, titles … are those of the default list (overlay) – its
        # evaluated rules (music worlds), sound features and index count for this account as well
        lib.share_with(base)
    return lib


def _put(key, lib, base, marks, loaded=None, checked=None):
    """base: the number (Library.serial) of the default list it lies on."""
    now = time.time()
    with _lock:
        _cache[key] = {"lib": lib, "base": base, "marks": marks, "loaded": loaded or now, "checked": checked or now,
                       "used": now}
        if not checked:   # asked just now
            _note(key, marks)
    return lib


def _rebased(e, base):
    """The account's list on a newer default list with the same songs (their tags may have changed) – without asking
    Navidrome: what differs per account is known. None if songs were added or are gone."""
    theirs = {s["id"]: s for s in e["lib"].songs}
    if len(theirs) != len(base.songs) or not all(b["id"] in theirs for b in base.songs):
        return None
    return _library(overlay(base, (theirs[b["id"]] for b in base.songs)), e["lib"].user, base)


def _refused(who, what):
    """The error if Navidrome refused this password within the last REFUSED_AGE seconds, or None – then ask. The pages need
    the list for every playlist, and Navidrome limits sign-ins for all accounts together. who: account, language of the
    error, patience() – a run does not rely on what a page was told, it asks once itself."""
    with _lock:
        known, message, code, at = _refusals.get(who, (None, "", None, 0))
    return NavidromeError(message, code) if known == what and 0 <= time.time() - at < REFUSED_AGE else None


def accepted(user):
    """Navidrome accepts the account's password (again), or it is a new one: what _refused() knows is out of date."""
    with _lock:
        for key in [k for k in _refusals if k[0] == user.lower()]:
            del _refusals[key]


def account_list(env, user, pw, base_lib, now=False, wait=None):
    """Song list of an account (songs_for()). As long as it has played and rated nothing since, the one in memory stays.
    now=True: ask Navidrome right away, not only after MAX_AGE – for runs that must not miss a star set by hand – and
    even if it has just refused the password.
    wait: seconds the small questions may take – and none at all if Navidrome did not answer in that time just now."""
    key, base = user.lower(), base_lib.serial

    def in_memory():   # called under _lock
        e = _cache.get(key)
        if e and not now and _within(e["checked"], MAX_AGE) and e["base"] >= base:
            e["used"] = time.time()
            return e["lib"]
        return None
    with _lock:
        if lib := in_memory():
            return lib
        mine = _user_locks.setdefault(key, threading.Lock())
    with mine:
        with _lock:   # loaded by another request in the meantime?
            if lib := in_memory():
                return lib
            e = _cache.get(key)
        if wait and (error := silent(wait)):   # another request has found out while this one waited
            raise error
        who, what = (key, current(), patience()), hash((env.get("NAV_URL"), pw))
        if not now and (error := _refused(who, what)):
            raise error
        ask, marks = functools.partial(_marks, env, user, pw, wait or PATIENT), None
        if e and _within(e["loaded"], FULL_AGE):
            due = now or not _within(e["checked"], MAX_AGE)
            marks = ask() if due and e["marks"] else None
            if not due or (marks and marks == e["marks"]):   # nothing new in the account
                lib = e["lib"] if e["base"] >= base else _rebased(e, base_lib)
                if lib is not None:
                    return _put(key, lib, max(e["base"], base), e["marks"], e["loaded"], None if due else e["checked"])
        marks = marks or ask()   # before the songs: a play while they are read is noticed the next time
        try:
            songs = overlay(base_lib, Navidrome(env["NAV_URL"], user, pw).iter_songs())
        except NavidromeError as e:
            note_silence(PATIENT, e)
            if e.code in REFUSED:
                with _lock:
                    _refusals[who] = what, said(e), e.code, time.time()
            raise
        return _put(key, _library(songs, user, base_lib), base, _known_plays(marks, songs))


def in_memory(user):
    """Song list of an account, if it is in memory – never asks Navidrome (the search runs with every letter typed).
    Otherwise None."""
    with _lock:
        e = _cache.get((user or "").lower())
    return e["lib"] if e else None


def rated(env, user, pw, ratings):
    """A run has set stars for this account ({song ID: stars} – all of them): carry them over into the list in memory
    instead of reading it again. Not if the account did something itself meanwhile: a star set by hand must not get
    lost – the list is then read again when it is needed."""
    key = user.lower()
    with _lock:
        mine = _user_locks.setdefault(key, threading.Lock())
    with mine:
        with _lock:
            e = _cache.get(key)
        if not e:
            return
        songs, more = [], Counter()   # more: how many songs more or fewer every level has now
        for s in e["lib"].songs:
            stars, was = ratings.get(s["id"]) or 0, s.get("userRating") or 0
            if was != stars:
                more[stars] += 1
                more[was] -= 1
                s = {k: v for k, v in s.items() if k != "userRating"}
                if stars:
                    s["userRating"] = stars
            songs.append(s)
        try:
            marks = _marks(env, user, pw) if e["marks"] else None
        except NavidromeError:
            marks = None
        if marks and marks[0] == e["marks"][0] and marks[1][0] == e["marks"][1][0] and all(
                marks[1][n][0] == e["marks"][1][n][0] + more[n] for n in range(1, 6)):
            _put(key, _library(songs, e["lib"].user, e["lib"]), e["base"], marks, e["loaded"])
        else:
            with _lock:
                _cache.pop(key, None)


REFUSED = (40, 41, 50)   # Subsonic: wrong password, sign-in not supported or not allowed for this account


class NotRead(ValueError):
    """The song list of an account could not be read right now (not reachable, an error) – unlike without a password or
    with one Navidrome refuses (Refused), trying again helps."""

    def __init__(self, message, user):
        super().__init__(message)
        self.user = user


class Refused(ValueError):
    """Navidrome refuses the stored password of an account (REFUSED)."""

    def __init__(self, message, user):
        super().__init__(message)
        self.user = user


def songs_for(user, base_lib, old_ok=False):
    """Song list from a user's point of view (their plays, stars, favorites). old_ok (the pages, taste and mixes): if it
    cannot be read right now (NotRead), the list in memory – and a page does not wait for Navidrome for long
    (navidrome.patience(), silent()). Otherwise it says so with an error: the recap has to know that it did not get the
    current one."""
    if base_lib.user and base_lib.user.lower() == (user or "").lower():
        return base_lib
    env = load_env()
    pw = user_password(env, user)
    if not pw:
        e = ValueError(_("No password is stored for “{user}” – personal statistics need one.", user=user))
        e.code = "no-password"   # goes along with the answer (web.Handler): the pages offer to store one
        raise e
    key, wait = user.lower(), patience() if old_ok else None
    try:
        if wait and (error := silent(wait)):
            raise error
        return account_list(env, user, pw, base_lib, wait=wait)
    except NavidromeError as e:
        if e.code in REFUSED:
            raise Refused(said(e), user)
        if old_ok:
            with _lock:
                if kept := _cache.get(key):
                    kept["used"] = time.time()
                    return kept["lib"]
                if e.away:
                    _missed.add(key)
        raise NotRead(said(e), user)


def unread(user, base_lib):
    """The error if a run can use neither the account's current song list nor the one in memory because it cannot be read
    right now – None if it can, and without a password that works (the shared list serves then)."""
    if (base_lib.user or "").lower() == user.lower():
        return None
    try:
        songs_for(user, base_lib)
    except NotRead as e:
        with _lock:
            return None if user.lower() in _cache else e
    except ValueError:
        pass
    return None


def _since(iso):
    if not iso:
        return None
    try:
        return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).days
    except ValueError:
        return None


def compute(cfg, lib):
    songs = lib.songs
    played = [i for i, s in enumerate(songs) if s.get("playCount")]
    plays = {i: songs[i]["playCount"] for i in played}
    total = sum(plays.values())
    seconds = sum((songs[i].get("duration") or 0) * n for i, n in plays.items())
    aid = lib.artist_ids()

    by_artist, songs_by_artist = Counter(), defaultdict(int)
    for i, n in plays.items():
        a = lib._main_artist(songs[i])
        by_artist[a] += n
        songs_by_artist[a] += 1
    by_album = Counter()
    for i, n in plays.items():
        by_album[songs[i].get("albumId")] += n
    albums = lib.albums()

    top_songs = sorted(played, key=lambda i: -plays[i])[:15]
    recent = sorted((i for i, s in enumerate(songs) if s.get("played")), key=lambda i: songs[i]["played"], reverse=True)[:20]

    # music worlds: share of the plays
    ctx = BuildContext(lib)
    welten = []
    for w in cfg["welten"]:
        ids = lib.match(rules.build_nsp(cfg, {"welt": w["id"], "stil": ALL, "person": None, "minRating": 0,
                                              "minDuration": 0}, ctx))
        p = sum(plays.get(i, 0) for i in ids)
        never = sum(1 for i in ids if not songs[i].get("playCount"))
        welten.append({"id": w["id"], "name": w["name"], "icon": w.get("icon"), "plays": p, "songs": len(ids),
                       "neverPlayed": never})
    welten.sort(key=lambda x: -x["plays"])

    decades = Counter()
    for i, n in plays.items():
        y = songs[i].get("year") or 0
        if y >= 1950:
            decades[_("{decade}s", decade=y // 10 * 10)] += n
    genres = Counter()
    for i, n in plays.items():
        for g in songs[i].get("genres") or []:
            genres[g["name"]] += n

    # forgotten favorites: favorites or well-liked hits that have not played for 90 days
    def long_ago(s):
        d = _since(s.get("played"))
        return d is None or d > 90   # never played or not for more than 90 days

    forgotten = [i for i, s in enumerate(songs)
                 if (s.get("starred") or ((s.get("userRating") or 0) >= 4 and s.get("playCount"))) and long_ago(s)]
    forgotten.sort(key=lambda i: (not songs[i].get("starred"), -(songs[i].get("userRating") or 0)))

    def song_row(i):
        d = lib.describe(i)
        d.update(plays=plays.get(i, 0), played=songs[i].get("played"), artistImg=aid.get(lib._main_artist(songs[i])))
        return d

    return {
        "user": lib.user,
        "totals": {"plays": total, "hours": round(seconds / 3600, 1), "songsPlayed": len(played), "songs": len(songs),
                   "loved": sum(1 for s in songs if s.get("starred")),
                   "rated": sum(1 for s in songs if s.get("userRating")),
                   "artists": len(by_artist)},
        "topArtists": [{"name": a, "plays": n, "songs": songs_by_artist[a], "id": aid.get(a)} for a, n in by_artist.most_common(15)],
        "topSongs": [song_row(i) for i in top_songs],
        "topAlbums": [{**albums[a], "plays": n} for a, n in by_album.most_common(12) if a in albums],
        "recent": [song_row(i) for i in recent],
        "welten": welten,
        "decades": sorted(decades.items()),
        "genres": genres.most_common(10),
        "forgotten": {"count": len(forgotten), "sample": [song_row(i) for i in forgotten[:12]]},
        "neverPlayed": sum(1 for s in songs if not s.get("playCount")),
    }

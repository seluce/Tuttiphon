"""Cache the song list from Navidrome (for preview, matrix, suggestions and writing).

After 15 minutes Navidrome is asked in the background whether it has scanned meanwhile (scan_stamp(), one small
request) – only then the list is read again; until then the previous one applies, nobody waits. After a scan, new stars
or credentials (invalidate()), however, the next request waits for the fresh list – unless Navidrome is away: then the
pages keep the previous one (PATIENCE, AWAY_RETRY); a run (old_ok=False, current()) needs the fresh one and fails.
"""
import ctypes
import random
import re
import threading
import time

from .config import load_env, paths as music_paths
from .i18n import _, _s
from .navidrome import Navidrome
from .rules import APPENDED, Library

MAX_AGE = 15 * 60       # seconds until Navidrome is asked whether it has scanned meanwhile
FULL_AGE = 6 * 3600     # read again at the latest after this – for what changes without a scan (average stars, images)
PATIENCE = 20           # the pages wait this long for a fresh list, then the previous one has to do …
AWAY_RETRY = 60         # … and Navidrome is asked for it again after this


def album_meta(env):
    """Album ID -> (has a cover?, main color) from Navidrome's own API (Subsonic does not know this)."""
    from .navidrome import NavidromeError, native_session
    try:
        native = native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
        albums = native._request("GET", "/api/album?_start=0&_end=100000")
    except (NavidromeError, KeyError, ValueError):
        return {}
    return {a["id"]: (bool(a.get("imageHash")), a.get("dominantColor")) for a in albums}


def artist_meta(env):
    """Artist ID -> has an image? (otherwise Navidrome delivers a star as a placeholder)."""
    from .navidrome import NavidromeError, native_session
    try:
        native = native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
        artists = native._request("GET", "/api/artist?_start=0&_end=100000")
    except (NavidromeError, KeyError, ValueError):
        return {}
    return {a["id"]: bool(a.get("imageHash")) for a in artists}


def added_texts(env):
    """What Navidrome appends in brackets in the song list: {tag: its texts in the library, lower case} for the subtitle of
    a title and the version of an album (rules.APPENDED). None: not known."""
    from .navidrome import NavidromeError, native_session
    try:
        native = native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
        return {tag: frozenset(x["tagValue"].strip().lower()
                               for x in native._request("GET", f"/api/tag?tag_name={tag}&_start=0&_end=100000")
                               if x.get("tagName") == tag and x.get("tagValue")) for tag in APPENDED.values()}
    except (NavidromeError, KeyError, ValueError, TypeError, AttributeError):
        return None


def real_paths(env):
    """-> (song ID -> real file path relative to the library, song ID -> embedded lyrics, song ID -> title without the
    subtitle, for songs that have one). Subsonic only delivers a path built from tags; for .m3u mixes Navidrome needs the
    real one. It also appends the subtitle to the title – smart playlist rules compare the title alone (rules.in_files()).
    Takes a few seconds – only when needed."""
    from .navidrome import NavidromeError, native_session
    from .liedtext import embedded_text
    paths, embedded, plain, page, start = {}, {}, {}, 2000, 0
    libraries = {}   # number of the Navidrome library -> (name, its folder as Navidrome sees it, song IDs)
    try:
        native = native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
        while True:   # page by page: a single request for all songs took over 150 MB that Python does not give back
            songs = native._request("GET", f"/api/song?_start={start}&_end={start + page}&_sort=id&_order=ASC")
            for s in songs:
                if s.get("path") and not s.get("missing"):
                    paths[s["id"]] = s["path"]
                    libraries.setdefault(s.get("libraryId"), (s.get("libraryName"), s.get("libraryPath"), []))[2].append(s["id"])
                if s.get("lyrics") not in (None, "", "[]"):   # lyrics embedded in the file (text for the lyrics search)
                    embedded[s["id"]] = embedded_text(s["lyrics"])
                if (s.get("tags") or {}).get("subtitle") and s.get("title"):
                    plain[s["id"]] = s["title"]
            if len(songs) < page:
                break
            start += page
    except (NavidromeError, KeyError, ValueError) as e:   # do not return empty – that would create empty mixes
        raise RuntimeError(_("Could not read file paths from Navidrome: {error}", error=e))
    if len(libraries) > 1:
        _in_music_folder(paths, libraries)
    return paths, embedded, plain


SAMPLE = 40   # songs of a library whose files are looked for
_said = set()


def _in_music_folder(paths, libraries):
    """Several libraries in Navidrome: each names its paths relative to a folder of its own, Tuttiphon knows only the one music
    folder. A library lies in it if most of its files are found there – at the top or in a folder named like the library's.
    The songs of the others have no path here (paths is changed): otherwise a file of the same name would be taken for them. None
    is found (the folder is not mounted right now): everything stays."""
    from . import events
    root, taken, found = music_paths()["music"], set(), {}
    for number, (_name, folder, ids) in sorted(libraries.items(), key=lambda x: (not isinstance(x[0], int), x[0] or 0)):
        sample = random.sample(ids, min(SAMPLE, len(ids)))
        parts = [p for p in re.split(r"[/\\]", folder or "") if p]
        for depth in range(len(parts) + 1):
            prefix = "/".join(parts[len(parts) - depth:])
            if prefix in taken or 2 * sum((root / prefix / paths[sid]).is_file() for sid in sample) < len(sample):
                continue
            taken.add(prefix)
            found[number] = prefix
            break
    if not found:
        return
    for number, (name, _folder, ids) in libraries.items():
        if number in found:
            if found[number]:
                paths.update((sid, f"{found[number]}/{paths[sid]}") for sid in ids)
            continue
        for sid in ids:
            del paths[sid]
        if number not in _said:
            _said.add(number)
            events.say(_s("⚠ The Navidrome library “{name}” is not in the music folder of Tuttiphon: its songs are left out of "
                          "mixes, lyrics and the sound analysis.", name=name or number))


def release_memory():
    """Give freed memory back to the system (glibc). Otherwise Python often keeps it for good – e.g. after reloading the
    song list. Without glibc (another system) nothing happens."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def scan_stamp(env):
    """What Navidrome says about its last scan: as long as it stays the same, so do the songs and their files. None: a
    scan is going on, or Navidrome does not say."""
    status = Navidrome(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS")).scan_status()
    if status.get("scanning") or not status.get("lastScan"):
        return None
    return status["lastScan"], status.get("count"), status.get("folderCount")


def _unchanged(lib):
    """Has Navidrome not scanned since this list was read?"""
    stamp = getattr(lib, "scan_stamp", None)
    return stamp is not None and scan_stamp(load_env()) == stamp


def _load():
    """Song list fresh from Navidrome -> (Library, account of the stars or None). The shared list is neutral: read as
    the Navidrome administrator, but with the average rating only, without the stars, favorites and plays of that account –
    a person's own view is stats.songs_for(), mixer.person_lib()."""
    from .stats import USER_FIELDS   # only here: stats imports the library
    env = load_env()
    nav = Navidrome(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
    stamp = scan_stamp(env)   # before the songs: a scan while they are read is noticed the next time
    songs = nav.all_songs()
    average = any("averageRating" in s for s in songs)   # a Navidrome that does not name it: these stars are all there is
    for s in songs:
        for k in USER_FIELDS:
            if average or k != "userRating":
                s.pop(k, None)
    lib = Library(songs, ratings_exact=False, user=None)
    lib.scan_stamp = stamp
    lib.album_meta = album_meta(env)
    lib.artist_meta = artist_meta(env)
    lib.added = added_texts(env)
    lib.path_loader = lambda env=env: real_paths(env)
    return lib, None


class LibraryCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._lib = None
        self._at = 0.0           # when the list was read …
        self._checked = 0.0      # … and when it was last known to be up to date
        self._gen = 0            # counts every new list and every invalidate() – an outdated reload is dropped
        self._refreshing = False
        self._reading = threading.Lock()   # one full reading at a time – the list in memory stays usable meanwhile
        self._reader = None      # reads for the pages, which wait PATIENCE seconds at most
        self._failed = 0.0       # when Navidrome did not deliver the list
        self.source = None

    def get(self, force=False, old_ok=True):
        """The song list. After invalidate() a fresh one – old_ok: if Navidrome does not deliver it, the previous one."""
        with self._lock:
            if self._lib is not None and self._at and not force:
                if not 0 <= time.time() - self._checked <= MAX_AGE:   # in the future: the clock was wrong then
                    self._refresh_soon()
                return self._lib
            wait = self._lib is not None and old_ok and not force
            if wait:
                if 0 <= time.time() - self._failed < AWAY_RETRY:
                    return self._lib
                if self._reader is None or not self._reader.is_alive():
                    self._reader = threading.Thread(target=self._try_read, daemon=True, name="songliste")
                    self._reader.start()
                reader = self._reader
        if not wait:
            return self._read()
        reader.join(PATIENCE)
        with self._lock:
            if not self._at:   # nothing yet: the next requests do not wait again
                self._failed = time.time()
            return self._lib

    def _read(self):
        """Read the list now – or take the one another request has read since this one asked."""
        asked = time.time()
        with self._reading:
            with self._lock:
                if self._lib is not None and asked < self._at <= time.time():
                    return self._lib
                gen = self._gen
            try:
                lib, source = _load()
            except Exception:
                self._failed = time.time()
                raise
            with self._lock:
                current = self._gen == gen
                self._take(lib, source)
                self._failed = 0.0
                if not current:   # invalidate() meanwhile: good for this request, the next one reads again
                    self._at = 0.0
        release_memory()   # the previous list is free now
        return lib

    def _try_read(self):
        try:
            self._read()
        except Exception:   # noqa: BLE001 – Navidrome away: _failed says so
            pass

    def current(self):
        """The song list as of now: asks Navidrome first and waits for a fresh list if it has scanned – for runs that
        must not miss new songs."""
        with self._lock:
            lib, at, gen = self._lib, self._at, self._gen
        if lib is None or not at or time.time() - at > FULL_AGE or not _unchanged(lib):
            return self.get(force=True)
        with self._lock:
            if self._gen == gen:
                self._checked = time.time()
        return lib

    def _take(self, lib, source):
        """The new list (called under self._lock). Without a scan in between the files are the same – the file paths
        read for the previous list stay (a few seconds and many MB)."""
        old = self._lib
        if (getattr(lib, "scan_stamp", None) is not None and getattr(old, "scan_stamp", None) == lib.scan_stamp
                and getattr(old, "_real_paths", None) is not None):
            lib._plain, lib._real_paths, lib._embedded = old._plain, old._real_paths, old._embedded
        if getattr(lib, "added", None) is None:   # Navidrome did not say: as before, so that no playlist changes for it
            lib.added = getattr(old, "added", None)
        self._lib, self.source = lib, source
        self._at = self._checked = time.time()
        self._gen += 1

    def _refresh_soon(self):
        """Look in the background whether the list is still up to date, reload it if not (called under self._lock)."""
        if self._refreshing:
            return
        self._refreshing = True
        old, gen, expired = self._lib, self._gen, time.time() - self._at > FULL_AGE

        def run():
            lib = source = None
            same = False
            try:
                same = not expired and _unchanged(old)
                if not same:
                    lib, source = _load()
            except Exception:   # noqa: BLE001 – Navidrome briefly away: the previous list still applies
                pass
            with self._lock:
                self._refreshing = False
                if self._gen == gen:
                    if lib is not None:
                        self._take(lib, source)
                    else:   # up to date – or try again in a minute
                        self._checked = time.time() - (0 if same else MAX_AGE - 60)
            if same:
                from . import stats
                stats.look()   # the accounts: their stars and plays need no scan
                return
            del lib
            release_memory()
        threading.Thread(target=run, daemon=True, name="songliste").start()

    def invalidate(self):
        with self._lock:
            self._at = 0.0
            self._gen += 1

    @property
    def loaded_at(self):
        return self._at


CACHE = LibraryCache()

"""Lean Subsonic API client for Navidrome (standard library only)."""
import gzip
import hashlib
import http.client
import json
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import progress
from .config import sandbox
from .i18n import _, _s

CLIENT = "tuttiphon"
RETRY_PAUSE = 0.5   # seconds × attempt before a call that only reads is sent again
NO_SUCH_DATA = 70   # Subsonic error code: not there – or in a library this account does not have
SCAN_AWAY = 40      # so often in a row (3 s apart) Navidrome may not answer while a scan is waited for: it is restarting
PATIENT = 60        # seconds an answer may take – a run needs it, and a busy Navidrome is slow …
QUICK = 15          # … while a page shows what is known instead of waiting for the small questions it asks
AWAY_RETRY = 60     # seconds: Navidrome did not answer – the pages do not ask again before this (silent())


# Song fields Tuttiphon uses (rules, preview, statistics, mixes, maintenance). Everything else in the Subsonic answer
# (channels, ReplayGain, contributors, size, comment …) is dropped while loading.
SONG_FIELDS = frozenset(("id", "title", "album", "albumId", "artist", "artistId", "artists", "albumArtists",
                         "displayArtist", "displayAlbumArtist", "genre", "genres", "year", "duration", "created", "path",
                         "suffix", "userRating", "averageRating", "starred", "playCount", "played", "track",
                         "discNumber", "bitRate", "explicitStatus"))
# Texts many songs share (album, band, genre …): only once in memory
SHARED_TEXT = frozenset(("album", "albumId", "artist", "artistId", "displayArtist", "displayAlbumArtist", "genre",
                         "suffix", "explicitStatus"))
_shared = {}


def _one(key, make):
    """Shared object for key – artist and genre entries with their lists exist only once for all songs this way.
    They are never changed anywhere (only read)."""
    v = _shared.get(key)
    if v is None:
        if len(_shared) > 200_000:   # upper limit in case the collection changes a lot over the years
            _shared.clear()
        v = _shared[key] = make()
    return v


def _artist(a):
    i, n = a.get("id"), a.get("name")
    return _one(("a", i, n), lambda: {"id": sys.intern(i) if isinstance(i, str) else i,
                                      "name": sys.intern(n) if isinstance(n, str) else n})


def _genre(g):
    n = g.get("name")
    return _one(("g", n), lambda: {"name": sys.intern(n) if isinstance(n, str) else n})


def _slim(song):
    """Only the fields from SONG_FIELDS; artists only with name and ID, genres only with name. Repeated values are
    shared by all songs – this way the song list takes about a third of the memory."""
    out = {}
    for k, v in song.items():
        if k not in SONG_FIELDS:
            continue
        if k in SHARED_TEXT and isinstance(v, str):
            v = sys.intern(v)
        elif k in ("artists", "albumArtists") and v:
            v = _one(("A", tuple((a.get("id"), a.get("name")) for a in v)), lambda v=v: [_artist(a) for a in v])
        elif k == "genres" and v:
            v = _one(("G", tuple(g.get("name") for g in v)), lambda v=v: [_genre(g) for g in v])
        out[k] = v
    return out


class NavidromeError(Exception):
    """code: the Subsonic error code when Navidrome answered with an error (40 = wrong username or password) –
    check it instead of the message, which is translated.
    away: Navidrome did not answer at all (not reachable, no answer in time) – it says nothing about a password or an
    image."""

    def __init__(self, message="", code=None, away=False):
        super().__init__(message)
        self.code, self.away = code, away


def _is_away(e):
    """Did nobody answer? An HTTP status is an answer – except those of a proxy without Navidrome behind it."""
    return not isinstance(e, urllib.error.HTTPError) or e.code in (502, 503, 504)


_silence = {"at": 0.0, "waited": 0}   # the last question nobody answered, and for how many seconds – 0 with the next answer
_local = threading.local()


def in_a_run():
    """This thread is a run (tasks.TaskRunner): it waits PATIENT seconds where a page waits QUICK (patience())."""
    _local.run = True


def patience():
    return PATIENT if getattr(_local, "run", False) else QUICK


def silent(wait):
    """An error (in the language of who asks now) if Navidrome did not answer within the last AWAY_RETRY seconds, or
    None – then ask. Only if it was given at least `wait` seconds: a run asks itself when a page lost its patience."""
    if _silence["waited"] < wait or not 0 <= time.time() - _silence["at"] < AWAY_RETRY:
        return None
    return NavidromeError(_("Navidrome cannot be reached right now – please try again later."), away=True)


def note_silence(wait, error):
    """Remember for silent() that a question failed – if nobody answered it (NavidromeError.away)."""
    if getattr(error, "away", False):
        _silence.update(at=time.time(), waited=wait)


def ask_again():
    """The address or the sign-in is a new one: what silent() knows is about the old one."""
    _silence["waited"] = 0


def answering():
    """Has Navidrome answered (anything) since the last question it left without an answer?"""
    return not _silence["waited"]


def _check_url(url):
    if not url:
        raise NavidromeError(_("Navidrome address missing – Settings → Navidrome"))
    if not url.lower().startswith(("http://", "https://")):
        raise NavidromeError(_("Navidrome address invalid ({url}) – it starts with http:// or https://", url=url))


def _read_only(call):
    """Test servers (config.sandbox()) only read Navidrome – a call that would change something there is refused."""
    if sandbox():
        raise NavidromeError(_("Test server: Navidrome is only read here – {call} was not sent", call=call))


class _NotSentOn(urllib.request.HTTPRedirectHandler):
    """A request with a body is not passed on to another address: urllib would turn it into a GET without the body – the
    page there answers that, and what was sent is lost. The redirect is an HTTPError instead (redirect_target())."""

    def redirect_request(self, *_a):
        return None


STRAIGHT = urllib.request.build_opener(_NotSentOn)


def redirect_target(e):
    """Where an answer of STRAIGHT leads to (without what follows "?") – None if it is no redirect."""
    to = e.headers.get("Location") if isinstance(e, urllib.error.HTTPError) and 300 <= e.code < 400 and e.headers else None
    return re.split(r"[?#]", urllib.parse.urljoin(e.filename, to))[0] if to else None


def _elsewhere(url, path=""):
    """The error when not Navidrome but `url` answered a request for `path`: Navidrome itself at another address (the
    proxy leads from http to https), or a page in front of it."""
    if path and url.endswith(path):
        return NavidromeError(_("Navidrome’s address redirects to {url} – please enter that address under Settings → "
                                "Navidrome.", url=url[:-len(path)]))
    return NavidromeError(_("Not Navidrome but another page answers at {url}, e.g. the sign-in page of a proxy – Tuttiphon "
                            "needs direct access to Navidrome.", url=url))


def _fetch(req, timeout, again):
    """-> (headers, body). again: a call that only reads – after a dropped connection, half an answer or a proxy in front
    whose Navidrome is just starting it is sent again (twice at most). Not when nobody answers at all: the interface
    should say so quickly. Every way it can fail is a URLError (HTTPError included)."""
    ask = STRAIGHT.open if getattr(req, "data", None) is not None else urllib.request.urlopen
    for attempt in range(3):
        try:
            with ask(req, timeout=timeout) as resp:
                got = resp.headers, resp.read()
            _silence["waited"] = 0
            return got
        except (OSError, http.client.HTTPException) as e:   # URLError is an OSError, too
            if isinstance(e, http.client.InvalidURL):   # its message contains the whole address with the sign-in
                raise urllib.error.URLError("invalid address") from None   # i18n-ignore – like the reasons of the system
            if isinstance(e, urllib.error.HTTPError):
                e.close()   # status and headers are enough
            reason = getattr(e, "reason", None) or e
            hiccup = (e.code in (502, 503, 504) if isinstance(e, urllib.error.HTTPError)
                      else isinstance(reason, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError,
                                               http.client.HTTPException)))
            if not (again and hiccup) or attempt == 2:
                raise e if isinstance(e, urllib.error.URLError) else urllib.error.URLError(e) from e
            time.sleep(RETRY_PAUSE * (attempt + 1))


class Navidrome:
    def __init__(self, url, user, password):
        _check_url(url)
        if not user or not password:
            raise NavidromeError(_("Credentials incomplete for user '{user}'", user=user or "?"))
        self.url, self.user, self._password = url.rstrip("/"), user, password

    def call(self, endpoint, timeout=60, post=False, **params):
        if not endpoint.startswith(("get", "search", "ping")):   # createPlaylist, setRating, startScan …
            _read_only(endpoint)
        salt = secrets.token_hex(8)
        query = {
            "u": self.user,
            "t": hashlib.md5((self._password + salt).encode()).hexdigest(),
            "s": salt,
            "v": "1.16.1",
            "c": CLIENT,
            "f": "json",
        }
        query.update({k: v for k, v in params.items() if v is not None})
        encoded = urllib.parse.urlencode(query, doseq=True)   # lists -> songId=a&songId=b
        if post:   # long parameter lists (e.g. 100 song IDs) as a form
            req = urllib.request.Request(f"{self.url}/rest/{endpoint}", data=encoded.encode(),
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        else:
            req = f"{self.url}/rest/{endpoint}?{encoded}"
        try:
            data = json.loads(_fetch(req, timeout, again=endpoint.startswith(("get", "search", "ping")))[1].decode("utf-8"))
        except urllib.error.URLError as e:
            if redirect_target(e):
                raise _elsewhere(redirect_target(e), f"/rest/{endpoint}")
            raise NavidromeError(_("Navidrome not reachable ({url}): {reason}", url=self.url,
                                   reason=e.reason if hasattr(e, "reason") else e), away=_is_away(e))
        except ValueError:
            raise NavidromeError(_("The answer from Navidrome is not JSON"))
        body = data.get("subsonic-response", {})
        if body.get("status") != "ok":
            err = body.get("error", {})
            raise NavidromeError(_("Navidrome error {code}: {message} (user {user})", code=err.get("code", "?"),
                                   message=err.get("message", _("unknown")), user=self.user), code=err.get("code"))
        return body

    def ping(self, timeout=60):
        return self.call("ping", timeout=timeout)

    def all_songs(self, page=500):
        """All songs incl. rating/listening statistics as this user sees them (~4 s for 22k songs).
        Only the fields Tuttiphon needs (_slim())."""
        return list(self.iter_songs(page))

    def iter_songs(self, page=500):
        """Like all_songs(), but page by page – so the whole answer never has to be in memory at once."""
        offset = 0
        while True:
            result = self.call("search3", query="", songCount=page, songOffset=offset,
                               artistCount=0, albumCount=0).get("searchResult3", {})
            chunk = result.get("song", [])
            for s in chunk:
                yield _slim(s)
            if len(chunk) < page:
                return
            offset += page

    def scan_status(self, timeout=60):
        return self.call("getScanStatus", timeout=timeout).get("scanStatus", {})

    def start_scan(self, full=False):
        return self.call("startScan", fullScan="true" if full else None).get("scanStatus", {})

    def wait_for_scan(self, log=print, stop=None, timeout=4 * 3600):
        start = time.time()
        time.sleep(2)
        last_count, away = None, 0
        while time.time() - start < timeout:
            if stop is not None and stop.is_set():
                log(_s("Stopped waiting for the scan (the scan continues in Navidrome)."))
                return False
            try:
                status = self.scan_status()
                away = 0
            except NavidromeError as e:
                away += 1
                if e.code is not None or away >= SCAN_AWAY:   # an answer (e.g. wrong password), or gone for good
                    raise
                time.sleep(3)
                continue
            if not status.get("scanning"):
                return True
            count = status.get("count")
            if isinstance(count, int):
                progress.at(count)
            if count != last_count and count is not None:
                log(_s("  … scan running, {count} files processed", count=count))
                last_count = count
            time.sleep(3)
        log(_s("The scan is taking unusually long – not waiting any longer."))
        return False

    def set_rating(self, song_id, rating):
        return self.call("setRating", id=song_id, rating=int(rating))

    def stream(self, song_id, fmt="raw", max_bitrate=192, byte_range=None):
        """Audio of a song for a preview (open answer – the caller reads it piece by piece and closes it).
        fmt "raw": the file as it is (seeking via Range); "mp3": for browsers without Opus. Does not count as a play."""
        salt = secrets.token_hex(8)
        query = {"u": self.user, "t": hashlib.md5((self._password + salt).encode()).hexdigest(), "s": salt,
                 "v": "1.16.1", "c": CLIENT, "id": song_id, "format": fmt}
        if fmt != "raw":
            query["maxBitRate"] = max_bitrate
        req = urllib.request.Request(f"{self.url}/rest/stream?{urllib.parse.urlencode(query)}",
                                     headers={"Range": byte_range} if byte_range else {})
        try:
            resp = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code == 416:
                raise NavidromeError(_("Range not available"))
            raise NavidromeError(_("Song not playable ({code})", code=e.code))
        except urllib.error.URLError as e:
            raise NavidromeError(_("Navidrome not reachable ({url}): {reason}", url=self.url,
                                   reason=e.reason if hasattr(e, "reason") else e))
        ctype = resp.headers.get("Content-Type", "")
        if ctype.startswith(("application/json", "text/xml", "application/xml")):   # Subsonic error instead of audio
            resp.close()
            raise NavidromeError(_("Song not playable"))
        return resp

    def cover_art(self, cover_id, size=None):
        """Raw image (bytes, content type) – getCoverArt does not answer with JSON. Without a size: the image as it is
        (for a playlist: the uploaded file itself)."""
        salt = secrets.token_hex(8)
        query = {"u": self.user, "t": hashlib.md5((self._password + salt).encode()).hexdigest(), "s": salt,
                 "v": "1.16.1", "c": CLIENT, "id": cover_id, **({"size": size} if size else {})}
        try:
            headers, data = _fetch(f"{self.url}/rest/getCoverArt?{urllib.parse.urlencode(query)}", 20, again=True)
            ctype = headers.get("Content-Type", "")
        except urllib.error.URLError as e:
            raise NavidromeError(_("Image not available: {error}", error=e), away=_is_away(e))
        if not ctype.startswith("image/"):   # Subsonic answers an error with 200 and a JSON/XML body
            raise NavidromeError(_("Image not available: {error}", error=ctype or "?"))
        return data, ctype


class NativeApi:
    """Navidrome's own REST API (like its web interface) – for things Subsonic cannot do:
    change owner/name/visibility of playlists, upload covers, album/artist information.

    Navidrome limits logins (HTTP 429). Therefore: reuse one session per user (native_session),
    log in again once when the token has expired, wait briefly on 429."""

    def __init__(self, url, user, password, patient=True, timeout=PATIENT):
        """patient=False: do not wait when Navidrome limits logins right now (account_session). timeout: seconds the
        sign-in may take – like the timeout of the questions below."""
        _check_url(url)
        if not user or not password:
            raise NavidromeError(_("Navidrome admin access missing – Settings → Navidrome"))
        self.url = url.rstrip("/")
        self._user, self._password = user, password
        self.token = None
        self._patient = patient
        self._login(timeout)
        self._patient = True

    def _login(self, timeout=PATIENT):
        body = self._raw("POST", "/auth/login", {"username": self._user, "password": self._password}, auth=False,
                         timeout=timeout)
        self.token = body.get("token") if isinstance(body, dict) else None
        if not self.token:
            raise _elsewhere(self.url + "/auth/login")

    def _raw(self, method, path, body=None, auth=True, data=None, content_type="application/json", total=False,
             timeout=PATIENT):
        """total: answer (data, how many entries there are altogether – Navidrome says so for every list, or None)."""
        if method != "GET" and path != "/auth/login":
            _read_only(f"{method} {path.split('?')[0]}")
        headers = {"Content-Type": content_type, "Accept-Encoding": "gzip"}
        if auth:
            headers["X-ND-Authorization"] = f"Bearer {self.token}"
        payload = data if data is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        for attempt in range(4):
            req = urllib.request.Request(self.url + path, data=payload, method=method, headers=headers)
            try:
                got, raw = _fetch(req, timeout, again=method == "GET")
                fresh = got.get("X-ND-Authorization")
                if auth and fresh:   # Navidrome extends the token with every answer
                    self.token = fresh.replace("Bearer ", "")
                if got.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                count = got.get("X-Total-Count")
                try:
                    raw = raw.decode("utf-8")
                    answer = json.loads(raw) if raw.strip() else {}
                except ValueError:
                    raise _elsewhere(self.url + path.split("?")[0]) from None
                return (answer, int(count) if str(count or "").isdigit() else None) if total else answer
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3 and self._patient:
                    time.sleep(int(e.headers.get("Retry-After") or 0) or 5 * (attempt + 1))
                    continue
                if redirect_target(e):
                    raise _elsewhere(redirect_target(e), path)
                raise NavidromeError(_("Navidrome API {method} {path}: HTTP {code}", method=method, path=path, code=e.code),
                                     code=e.code, away=_is_away(e))
            except urllib.error.URLError as e:
                raise NavidromeError(_("Navidrome not reachable: {reason}", reason=e.reason), away=True)
        raise NavidromeError(_("Navidrome API {method} {path}: too many requests", method=method, path=path))

    def _request(self, method, path, body=None, **kw):
        try:
            return self._raw(method, path, body, **kw)
        except NavidromeError as e:
            if "HTTP 401" not in str(e):
                raise
            self._login(kw.get("timeout", PATIENT))   # token expired -> log in again once
            return self._raw(method, path, body, **kw)

    def newest(self, sort, timeout=PATIENT, **filters):
        """-> (the first song in descending order of `sort`, number of songs) as this account sees them – with
        filters like starred="true". Tiny compared with the song list: enough to notice that something changed."""
        query = urllib.parse.urlencode({"_start": 0, "_end": 1, "_sort": sort, "_order": "DESC", **filters})
        rows, count = self._request("GET", f"/api/song?{query}", total=True, timeout=timeout)
        return (rows[0] if rows else None), count

    def users(self, timeout=PATIENT):
        return self._request("GET", "/api/user", timeout=timeout)

    def create_user(self, user_name, name, password):
        """A new Navidrome account (not an administrator; it gets every library). -> its id. An account name that
        exists already: NavidromeError (HTTP 400, "ra.validation.unique")."""
        got = self._request("POST", "/api/user", {"userName": user_name, "name": name, "password": password,
                                                  "isAdmin": False})
        return (got or {}).get("id")

    def playlists(self, timeout=PATIENT):
        return self._request("GET", "/api/playlist?_start=0&_end=5000&_sort=name&_order=ASC", timeout=timeout)

    def playlist_count(self, playlist_id):
        """Song count of a playlist as Navidrome stored it (for mixes/.m3u). Navidrome evaluates smart playlists fresh only
        for their owner – so the self-check counts them as the owner (selfcheck.owner_count)."""
        self._request("GET", f"/api/playlist/{playlist_id}/tracks?_start=0&_end=1")
        return int(self._request("GET", f"/api/playlist/{playlist_id}").get("songCount") or 0)

    def update_playlist(self, playlist_id, fields):
        # Only the fields sent are changed (rules etc. stay)
        return self._request("PUT", f"/api/playlist/{playlist_id}", fields)

    def delete_playlist(self, playlist_id):
        return self._request("DELETE", f"/api/playlist/{playlist_id}")

    def upload_playlist_image(self, playlist_id, data, filename="cover.jpg", ctype="image/jpeg"):
        boundary = "----tuttiphon" + secrets.token_hex(8)
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        return self._request("POST", f"/api/playlist/{playlist_id}/image", data=body,
                             content_type=f"multipart/form-data; boundary={boundary}")

    def delete_playlist_image(self, playlist_id):
        return self._request("DELETE", f"/api/playlist/{playlist_id}/image")

    def playlist_image(self, playlist_id):
        """The image Navidrome has for a playlist, byte for byte as uploaded (getCoverArt without a size)."""
        return Navidrome(self.url, self._user, self._password).cover_art(f"pl-{playlist_id}")[0]


_sessions = {}
_sessions_lock = threading.Lock()
_signing_in = {}   # key -> [lock, (when, error) of the last failed sign-in]


def native_session(url, user, password, timeout=None):
    """Reusable session (avoids Navidrome's login limit). Signing in holds up only those who want the same session –
    and when it fails, they get its error instead of trying one after the other. timeout: seconds to wait at most, also
    for the sign-in of another request (None: PATIENT for one's own, as long as it takes for the other one)."""
    key = (url, user, hashlib.sha256((password or "").encode()).hexdigest())
    asked = time.monotonic()
    with _sessions_lock:
        sess = _sessions.get(key)
        if sess is not None:
            return sess
        mine = _signing_in.setdefault(key, [threading.Lock(), None])
    if not mine[0].acquire(timeout=-1 if timeout is None else timeout):
        raise NavidromeError(_("Navidrome not reachable: {reason}", reason="timed out"), away=True)
    try:
        with _sessions_lock:
            sess = _sessions.get(key)
        if sess is None:
            if mine[1] and mine[1][0] >= asked:
                raise mine[1][1]
            try:
                sess = NativeApi(url, user, password, timeout=timeout or PATIENT)
            except NavidromeError as e:
                mine[1] = (time.monotonic(), e)
                raise
            with _sessions_lock:
                _sessions[key] = sess
                _signing_in.pop(key, None)
        return sess
    finally:
        mine[0].release()


def account_session(url, user, password, timeout=PATIENT):
    """native_session() for a person's account – without holding up others meanwhile, and without waiting when Navidrome
    limits logins right now (NavidromeError: what it is for works without it, too)."""
    key = (url, user, hashlib.sha256((password or "").encode()).hexdigest())
    with _sessions_lock:
        sess = _sessions.get(key)
    if sess is None:
        sess = NativeApi(url, user, password, patient=False, timeout=timeout)
        with _sessions_lock:
            sess = _sessions.setdefault(key, sess)
    return sess

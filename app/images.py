"""Fetch covers and artist images from Navidrome and cache them on disk.

The interface loads images only through Tuttiphon's /img/<id> – the Navidrome credentials stay in the server.
"""
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict

from .config import STATE_DIR, load_env, read_bytes, read_text, write_atomic
from .i18n import _
from .navidrome import Navidrome, NavidromeError, patience, silent

CACHE_DIR = STATE_DIR / "cache" / "img"
INFO_FILE = STATE_DIR / "cache" / "artist_info.json"
SIZES = (64, 150, 300, 600)
MAX_AGE = 14 * 86400   # after that fetch fresh from Navidrome (a changed cover shows up on its own this way)
VALID_ID = re.compile(r"^[A-Za-z0-9_:.\-]{3,120}$")
_info_lock = threading.Lock()
_info = None


def _client():
    env = load_env()
    return Navidrome(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))


# A page has dozens of images, and waiting for all of them would hold up everything else the browser wants: when Navidrome
AWAY_AFTER = 3   # did not answer this often in a row (one image alone may be slow: Navidrome fetches band photos itself) …
AWAY = 20        # … no image is asked for during this many seconds
_away = {"at": 0.0, "failed": 0}
_no_info = {"at": 0.0}   # the last biography that did not come: none is asked for during AWAY seconds, either


def _within(at, seconds):
    """Less than so many seconds ago? In the future: the clock was wrong then – no."""
    return 0 <= time.time() - at < seconds


def _ask(cover_id, size):
    """The image from Navidrome -> (bytes, content type). NavidromeError.away: it does not answer right now."""
    if _within(_away["at"], AWAY):
        raise NavidromeError(_("Navidrome cannot be reached right now – please try again later."), away=True)
    try:
        image = _client().cover_art(cover_id, size)
        _away["failed"] = 0
        return image
    except NavidromeError as e:
        _away["failed"] = _away["failed"] + 1 if e.away else 0
        if _away["failed"] >= AWAY_AFTER:
            _away.update(at=time.time(), failed=0)
        raise


def get_image(cover_id, size):
    """-> (bytes, content_type) or None if Navidrome has no image. NavidromeError if it does not answer and there is no
    older copy – that is not the same as no image (the browser would remember it)."""
    if not VALID_ID.match(cover_id or ""):
        raise ValueError(_("invalid image ID"))
    size = min(SIZES, key=lambda s: abs(s - int(size or 300)))
    key = hashlib.sha1(f"{cover_id}|{size}".encode()).hexdigest()
    folder = CACHE_DIR / key[:2]
    stale = None
    for ext in ("webp", "jpeg", "png"):
        path = folder / f"{key}.{ext}"
        if path.exists():
            try:
                data = read_bytes(path)
                fresh = _within(path.stat().st_mtime, MAX_AGE)
            except OSError:
                break
            if fresh:
                return data, f"image/{ext}"
            stale = (data, f"image/{ext}", path)
            break
    try:
        data, ctype = _ask(cover_id, size)
    except NavidromeError as e:
        if stale:   # Navidrome gone right now: rather the old image
            return stale[:2]
        if e.away:
            raise
        return None
    if not data or not ctype.startswith("image/"):
        if stale:
            stale[2].unlink(missing_ok=True)   # Navidrome has no image any more
        return None
    ext = "webp" if "webp" in ctype else "png" if "png" in ctype else "jpeg"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if stale and stale[2].suffix != f".{ext}":
            stale[2].unlink(missing_ok=True)
        write_atomic(folder / f"{key}.{ext}", data)
    except OSError:
        pass   # the cache is optional
    return data, f"image/{ext}"


_live = OrderedDict()   # the playlist covers shown last (at most 200)
_live_lock = threading.Lock()   # parallel requests (ThreadingHTTPServer) change _live


def live_image(cover_id, size, version):
    """Images that change (playlist covers): not on disk, only briefly in memory – key with version."""
    if not VALID_ID.match(cover_id or "") or not cover_id.startswith("pl-"):
        raise ValueError(_("invalid image ID"))
    size = min(SIZES, key=lambda s: abs(s - int(size or 300)))
    key = (cover_id, size, version)
    with _live_lock:
        hit = _live.get(key)
        if hit is not None:
            _live.move_to_end(key)
            return hit
    try:
        data, ctype = _ask(cover_id, size)
    except NavidromeError as e:
        if e.away:
            raise
        return None
    if not data or not ctype.startswith("image/"):
        return None
    with _live_lock:
        for k in [k for k in _live if k[:2] == key[:2]]:   # older versions of the same cover
            del _live[k]
        _live[key] = (data, ctype)
        while len(_live) > 200:
            _live.popitem(last=False)
    return data, ctype


def artist_info(artist_id):
    """Biography & similar artists (Navidrome fetches them from Last.fm/Deezer). Cached for a week. The band window waits
    for them, so not for long (navidrome.QUICK) – without an answer it opens without them. That says nothing about the
    images: Navidrome itself may be waiting for Last.fm."""
    global _info
    with _info_lock:
        if _info is None:
            try:
                _info = json.loads(read_text(INFO_FILE))
            except (OSError, ValueError):
                _info = {}
            if not isinstance(_info, dict):
                _info = {}
        hit = _info.get(artist_id)
    if hit and _within(hit.get("t", 0), 7 * 86400):
        return hit
    wait = patience()
    if silent(wait) or _within(_away["at"], AWAY) or _within(_no_info["at"], AWAY):
        return hit or {}
    try:
        raw = _client().call("getArtistInfo2", timeout=wait, id=artist_id, count=12).get("artistInfo2", {})
    except NavidromeError as e:
        if e.away:
            _no_info["at"] = time.time()
        return hit or {}
    bio = re.sub(r"<a [^>]*>.*?</a>", "", raw.get("biography") or "").strip()
    entry = {"t": time.time(), "bio": bio, "url": raw.get("lastFmUrl"),
             "similar": [a.get("name") for a in raw.get("similarArtist", []) if a.get("name")]}
    with _info_lock:
        _info[artist_id] = entry
        try:
            INFO_FILE.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(INFO_FILE, json.dumps(_info, ensure_ascii=False))
        except OSError:
            pass   # only a cache – try again next time
    return entry

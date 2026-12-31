"""Is Deezer's public interface still there? Deezer is reviewing the access to it and may close it one day. Stars, similar
bands and covers then do without Deezer: what came from it stays, the other sources go on, and no night reports or
repeats a failure that will not go away.

Whoever gets no answer, or nothing where there was something before, asks closed(): one control question for a song
Deezer certainly knows. Closed is
* a refusal: an error for the control question, or an answer without this song (empty lists for everything), and
* silence for SILENT_DAYS – shorter, it is only an outage: the run reports it and is repeated as always.
It stays closed until the control question is answered.
state/deezer-api.json remembers since when ({"since", "closed"}). As long as it exists, every run asks the control question
first (gone()) – once Deezer answers again, the file goes and everything is as before.
"""
import datetime as dt
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import events
from .config import STATE_DIR, read_text, write_atomic
from .i18n import N_, _s

STATE_FILE = STATE_DIR / "deezer-api.json"
CONTROL = "https://api.deezer.com/search?" + urllib.parse.urlencode({"q": 'artist:"Queen" track:"Bohemian Rhapsody"'})
BUSY = (4, 700)     # Deezer's error codes for "not now": quota exceeded, service busy – so it is there
SILENT_DAYS = 7
FRESH = 600         # so many seconds an answer to the control question counts
# Texts people see that name Deezer → what takes their place once it is closed (the interface: lib/without-deezer.js)
WITHOUT = {
    "Deezer rating": N_("Star rating"),
    "Deezer: new songs": N_("Stars: new songs"),
    "Deezer: songs not found, once more": N_("Stars: songs not found, once more"),
    "Deezer: full check": N_("Stars: full check"),
    "Deezer: recalculate stars": N_("Stars: recalculate"),
    "Deezer: new + not found": N_("Stars: new + not found"),
    "Deezer: refresh": N_("Stars: refresh"),
    "Refresh Deezer (at night)": N_("Refresh stars (at night)"),
    "Without a password for {users}, Deezer cannot set stars and the preview is only approximate.":
        N_("Without a password for {users}, no stars can be set and the preview is only approximate."),
    "Deezer can rate them in a few seconds.": N_("They can be rated right away."),
    "Only the hits – the most popular songs by Deezer stars": N_("Only the hits – the most popular songs by stars"),
}
_lock = threading.Lock()
_last = {"at": None, "closed": False}   # the last control question


def _ask():
    """-> "open", "refused" or "silent" (no connection, an outage, or a page of somebody else instead of an answer)."""
    try:
        with urllib.request.urlopen(CONTROL, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return "open" if e.code == 429 else "silent" if e.code >= 500 else "refused"
    except (OSError, ValueError, http.client.HTTPException):
        return "silent"
    if not isinstance(data, dict):
        return "silent"
    if "error" in data:
        code = data["error"].get("code") if isinstance(data["error"], dict) else None
        return "open" if code in BUSY else "refused"
    hits = data.get("data")
    return "open" if isinstance(hits, list) and any(isinstance(h, dict) and h.get("rank") for h in hits) else "refused"


def _load():
    try:
        data = json.loads(read_text(STATE_FILE))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("since"), (int, float)) else {}


def closed(fresh=FRESH):
    """Has Deezer closed its interface? Asks the control question, unless its last answer is younger than `fresh` seconds."""
    with _lock:
        if _last["at"] is not None and time.monotonic() - _last["at"] < fresh:
            return _last["closed"]
        answer, state, now = _ask(), _load(), time.time()
        shut = False
        if answer != "open":
            since, last = min(state.get("since", now), now), state.get("last")   # in the future: the clock was wrong back then
            if not isinstance(last, (int, float)):
                last = since
            if not state.get("closed") and now - last > SILENT_DAYS * 86400:
                since = now   # nobody asked for that long: an old outage says nothing about this one
            shut = answer == "refused" or bool(state.get("closed")) or now - since >= SILENT_DAYS * 86400
        try:
            if answer == "open":
                STATE_FILE.unlink(missing_ok=True)
            else:
                write_atomic(STATE_FILE, json.dumps({"since": since, "closed": shut, "last": now}))
        except OSError:   # e.g. disk full: it is found out again in the next run
            pass
        if shut != bool(state.get("closed")):
            events.say(_s("Deezer has closed its interface – what came from it stays.") if shut
                       else _s("Deezer answers again."))
        _last.update(at=time.monotonic(), closed=shut)
        return shut


def gone():
    """The same before a run asks Deezer anything – without a control question as long as Deezer has always answered."""
    return bool(_load()) and closed()


def since():
    """Since when the interface has been closed ("dd.mm.yyyy HH:MM", as the last run in deezer.json) – None: it is not."""
    state = _load()
    return dt.datetime.fromtimestamp(state["since"]).strftime("%d.%m.%Y %H:%M") if state.get("closed") else None


def named(text):
    """A text of WITHOUT as long as Deezer is there, otherwise the one without it – English, for _() and _s()."""
    return WITHOUT[text] if text in WITHOUT and since() else text


def note():
    """For the log of a run."""
    return _s("⚠ Deezer does not answer any more (since {date:%Y-%m-%d}) – it is left out. What came from it stays.",
              date=dt.datetime.fromtimestamp(_load().get("since", time.time())))

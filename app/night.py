"""What the night analysis has done this night – kept in state/night.json, so that a restart in the middle of the night
(say, a backup that stops the container) neither starts everything over nor leaves the rest undone. A step that failed
(Navidrome or the internet away for a moment) gets another try the same night.

{"end": end of the night window, "left": [steps not over yet], "failed": {step: [failures, time of the last one]}} –
nothing left: this night is done.
"""
import json
import threading
import time

from .config import STATE_DIR, read_text, write_atomic

STATE_FILE = STATE_DIR / "night.json"
PAUSES = (600, 1200, 2400, 3600)   # seconds before a failed step is tried again – after that it waits for the next night
ROOM = 600   # seconds that must be left before the night analysis has to end – otherwise nothing starts any more
_lock = threading.RLock()
_state = {"data": None, "mine": None, "asked": ()}   # data: the file; mine: the night a run of this process has worked
#                                                      on; asked: the steps left() named last


def _data():
    if _state["data"] is None:
        try:
            data = json.loads(read_text(STATE_FILE))
        except (OSError, ValueError):
            data = {}
        ok = isinstance(data, dict) and isinstance(data.get("left"), list) and isinstance(data.get("failed", {}), dict)
        _state["data"] = data if ok else {}
    return _state["data"]


def _save(data):
    _state["data"] = data
    try:
        write_atomic(STATE_FILE, json.dumps(data))
    except OSError:   # then it only counts until the next restart
        pass


def left(end):
    """Steps to do now in the night whose window ends at `end`: None = not started yet, [] = nothing (any more, or not
    yet). A step that failed is due again after a pause; one that was interrupted only in a new process – in this one
    the run carries on by itself, and canceled by hand it stays canceled."""
    with _lock:
        data = _data()
        if data.get("end") != end:
            _state["asked"] = ()
            return None
        now, failed = time.time(), data.get("failed") or {}
        _state["asked"] = tuple(s for s in data["left"]
                                if (now >= failed[s][1] + PAUSES[failed[s][0] - 1] if s in failed
                                    else _state["mine"] != end))
        return list(_state["asked"])


def begin(end, steps):
    """A run starts with these steps. What left() did not name (a pause is still going on) stays for later."""
    with _lock:
        data = _data()
        same = data.get("end") == end
        _state["mine"] = end
        later = [s for s in data["left"] if s not in _state["asked"] and s not in steps] if same else []
        failed = {s: n for s, n in (data.get("failed") or {}).items() if s in later or s in steps} if same else {}
        _save({"end": end, "left": list(steps) + later, **({"failed": failed} if failed else {})})


def finished(step):
    """The step is over."""
    with _lock:
        data = _data()
        if step in data.get("left", ()):
            _save({**data, "left": [s for s in data["left"] if s != step],
                   "failed": {s: n for s, n in (data.get("failed") or {}).items() if s != step}})


def _fits(at, until):
    """Does the schedule still start something that is due at `at`? It looks once a minute."""
    return max(at, time.time()) + 60 + ROOM <= (until or 0)


def failed(step, until):
    """The step failed. -> time of the next try – None: there is none any more before `until`, then it is over for this
    night."""
    with _lock:
        data = _data()
        if step not in data.get("left", ()):
            return None
        times = (data.get("failed") or {}).get(step, [0])[0] + 1
        again = time.time() + PAUSES[times - 1] if times <= len(PAUSES) else None
        if again is None or not _fits(again, until):
            finished(step)
            return None
        _save({**data, "failed": {**(data.get("failed") or {}), step: [times, int(time.time())]}})
        return again


def again(until):
    """The run is over. -> does one of its failed steps still get its next try tonight? The analysis after it may have
    taken all the time that was left."""
    with _lock:
        return any(_fits(at + PAUSES[times - 1], until) for times, at in (_data().get("failed") or {}).values())


def close():
    """Someone canceled the run: nothing more this night, not even after a restart."""
    with _lock:
        data = _data()
        if data.get("left"):
            _save({**data, "left": [], "failed": {}})

"""What the night analysis has done this night – kept in state/night.json, so that a restart in the middle of the night
(say, a backup that stops the container) neither starts everything over nor leaves the rest undone.

{"end": end of the night window, "left": [steps not over yet]} – nothing left: this night is done.
"""
import json
import threading

from .config import STATE_DIR, read_text, write_atomic

STATE_FILE = STATE_DIR / "night.json"
_lock = threading.RLock()
_state = {"data": None, "mine": None}   # data: the file; mine: the night a run of this process has worked on


def _data():
    if _state["data"] is None:
        try:
            data = json.loads(read_text(STATE_FILE))
        except (OSError, ValueError):
            data = {}
        _state["data"] = data if isinstance(data, dict) and isinstance(data.get("left"), list) else {}
    return _state["data"]


def _save(data):
    _state["data"] = data
    try:
        write_atomic(STATE_FILE, json.dumps(data))
    except OSError:   # then it only counts until the next restart
        pass


def left(end):
    """Steps still to do in the night whose window ends at `end`: None = not started yet, [] = done – or a run of this
    process has worked on it (it carries on by itself; canceled by hand, it stays canceled)."""
    with _lock:
        data = _data()
        if data.get("end") != end:
            return None
        return [] if _state["mine"] == end else list(data["left"])


def begin(end, steps):
    with _lock:
        _state["mine"] = end
        _save({"end": end, "left": list(steps)})


def finished(step):
    """The step is over – also with an error: it gets its next turn the next night."""
    with _lock:
        data = _data()
        if step in data.get("left", ()):
            _save({**data, "left": [s for s in data["left"] if s != step]})


def close():
    """Someone canceled the run: nothing more this night, not even after a restart."""
    with _lock:
        data = _data()
        if data.get("left"):
            _save({**data, "left": []})

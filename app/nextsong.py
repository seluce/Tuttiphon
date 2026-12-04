"""How the songs the smart queue brought were received – and the next ones chosen accordingly (sonic.py).

Symfonium's smart queue asks about every new song and takes one of the first songs of the answer. note() remembers those
(state/plays/<account>/queue-<YYYY-MM-DD>.jsonl, one line per question, kept as long as the live plays – listen.py):
the song asked about and, per song of the answer, how rough the transition is, how well it fits the taste and whether
the account had never played it. If one of them plays right after the song asked about, the queue brought it –
received() says whether it was skipped (listen.judged()).

learned() compares skipped and kept songs of the last DAYS days: are rough transitions skipped more often, songs that fit
the taste less, songs never played more? Only what is clearly more than chance counts; then the smart queue weighs it
more or less (at most double or half), and songs never played come a little more or less often. Nothing to set – with
"Mixes that learn" off (settings.mixLearn) nothing of it has an effect.
"""
import datetime as dt
import json
import math
import threading
import time

from . import listen
from .config import read_bytes

TOP = 5                # the first songs of an answer – the player takes one of them
ASKED = 3600           # the question came at most this long before the song started
DAYS = 56              # what was skipped in the last eight weeks …
MIN_SONGS = 100        # … of at least so many songs the queue brought …
MIN_SKIPS = 15         # … and so many skips says something
CLEAR = 2.0            # a difference counts from this many standard errors on (below: chance)
ROUGH = 0.5            # from a smooth to a rough transition (mixer.transition_cost())
_lock = threading.Lock()
_days = {}             # (account folder, day) -> (signature of the day files, result) – worked out again when one changed


def _file(user, day):
    return listen._folder(user) / f"queue-{day.isoformat()}.jsonl"


def note(user, asked, songs, now=None):
    """Remember the first songs of an answer. asked: the song asked about; songs: [(song id, transition 0 smooth … 1,
    taste −1 … 1 or None, never played?)], the song most likely taken first."""
    t = int(now or time.time())
    row = {"t": t, "id": asked, "s": [[sid, round(cost, 2), None if like is None else round(like, 2), int(bool(new))]
                                      for sid, cost, like, new in songs[:TOP]]}
    try:
        listen.append(_file(user, dt.date.fromtimestamp(t)), row)
    except OSError:
        pass   # one song less to learn from


def _answers(user, day):
    """The questions of one day: [(time, song asked about, {song id: [transition, taste, never played]})]."""
    try:
        data = read_bytes(_file(user, day))
    except OSError:
        return []
    out = []
    for line in data.splitlines():
        try:
            row = json.loads(line.decode("utf-8"))
            out.append((row["t"], row["id"], {s[0]: s[1:4] for s in row["s"]}))
        except (ValueError, KeyError, TypeError, IndexError):   # cut off while writing, a damaged byte
            continue
    return out


def received(user, day):
    """The songs of this day the queue brought: [(skipped?, transition, taste or None, never played?)]."""
    around = [day - dt.timedelta(days=1), day, day + dt.timedelta(days=1)]
    sig = tuple(listen._mtime(f) for f in [listen._file(user, d.isoformat()) for d in around]
                + [_file(user, d) for d in around[:2]])
    if sig[1] is None or sig[3:] == (None, None):
        return []
    key = (str(listen._folder(user)), day)
    with _lock:
        hit = _days.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    asked = {}
    for t, sid, songs in sorted((a for d in around[:2] for a in _answers(user, d)), key=lambda a: a[0]):
        asked.setdefault(sid, []).append((t, songs))
    out = []
    for sid, start, before, skipped in listen.judged(user, day):
        last = next((songs for t, songs in reversed(asked.get(before, ())) if start - ASKED <= t <= start + 5), None)
        if last and sid in last:
            out.append((skipped, *last[sid]))
    with _lock:
        if len(_days) > 2000:
            _days.clear()
        _days[key] = (sig, out)
    return out


def _effect(pairs, span):
    """How much more often a song is skipped when x is `span` higher – as a share of all skips, −1 … 1; 0 when that can
    be chance. pairs: [(x, skipped?)]"""
    n = len(pairs)
    if n < MIN_SONGS:
        return 0.0
    mean = sum(x for x, _y in pairs) / n
    rate = sum(y for _x, y in pairs) / n
    spread = sum((x - mean) ** 2 for x, _y in pairs)
    if spread < 1e-6 or not 0 < rate < 1:
        return 0.0
    slope = sum((x - mean) * (y - rate) for x, y in pairs) / spread
    sure = abs(slope) / math.sqrt(rate * (1 - rate) / spread)   # in standard errors
    trust = max(0.0, 1 - (CLEAR / sure) ** 2) if sure else 0.0
    return max(-1.0, min(1.0, slope * span / rate * trust))


def learned(user, today=None):
    """What the account's skips say: {"songs": brought by the queue, "skipped", "flow", "like", "new"} – flow and like:
    how much the transition and the taste count (times 0.5 … 2), new: how much further apart songs never played come."""
    today = today or dt.date.today()
    rows = [r for d in range(DAYS) for r in received(user, today - dt.timedelta(days=d))]
    skips = sum(1 for r in rows if r[0])
    out = {"songs": len(rows), "skipped": skips, "flow": 1.0, "like": 1.0, "new": 1.0}
    if skips >= MIN_SKIPS:
        out["flow"] = 2 ** _effect([(r[1], r[0]) for r in rows], ROUGH)
        out["like"] = 2 ** -_effect([(r[2], r[0]) for r in rows if r[2] is not None], 1)
        out["new"] = 2 ** _effect([(r[3], r[0]) for r in rows], 1)
    return out

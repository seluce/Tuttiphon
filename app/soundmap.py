"""Sound map – the whole library on one surface: songs that sound alike lie close together (the page “Sound map”,
linked from Discover). From the sound vectors of the AI sound analysis (similar.py), standard library only.

How it is made (_build()):
1. Areas: spherical k-means in the centered space of similar.py – one area per SONGS_PER_AREA songs with a vector,
   AREAS_MIN … AREAS_MAX. A new map starts from songs picked by a fixed order of their ids; a later one from the areas
   of the last map (areas that came on top: the songs farthest from all others), so the map stays where it was.
2. Layout of the areas: t-SNE on the cosine distances of their centres – a few seconds for 100 points. A later map
   starts from the last layout (without the early exaggeration and with fewer steps) and is then turned, mirrored,
   moved and scaled onto it (Procrustes) – what was top left stays top left.
3. Songs: between the NEAR areas they sound most like (weights: softmax of the closeness, TEMP), only areas that lie
   near the closest one on the map (CUT typical distances between neighbouring areas) – otherwise a song between two
   far-off areas would land in the empty space between them. Around that spot a little apart: a fixed angle per song
   from its id and a distance that grows the less the song sounds like its area (SPREAD), so an area is a cloud.
Coordinates 0 … SCALE (whole numbers). Songs that got a vector after the map was built are placed with the stored
areas (_place()) – no new map for that; a new one when the songs with a vector grew by REBUILD_GROWTH.

state/sound_map.json: {"v", "built", "count", "frame": [x0, y0, scale], "near", "centres": [base64 int8],
"layout": [[x, y]] (t-SNE units), "songs": {song id: [x, y]}}

prepare(): start building in the background if a map is missing or due (the warm-up, web.py) – one at a time. A map that
cannot be saved (disk full) is shown from memory and saved later; what failed is tried again after RETRY seconds.
current(): {song id: (x, y)} of the songs with a vector, or None while there is none yet. state(): "none" (no sound
vectors), "few" (fewer than MIN_SONGS), "preparing" or "ready". parts(ids, count): a part of the map split into areas
(the examples of a mix from a part of the map).
"""
import datetime as dt
import hashlib
import json
import math
import random
import threading
import time
from operator import mul, ne

from . import events, similar
from .config import READ_AGAIN, STATE_DIR, read_text, write_atomic
from .i18n import _s, english, said

STATE_FILE = STATE_DIR / "sound_map.json"
VERSION = 1
SONGS_PER_AREA = 230
AREAS_MIN, AREAS_MAX = 8, 100
MIN_SONGS = 200          # fewer songs with a vector: no map yet
ITERATIONS, ITERATIONS_AGAIN = 8, 4   # k-means rounds at most for a new map / starting from the last one …
SETTLED = 0.02           # … fewer when less than this share of the songs changes its area (a map needs no exact end)
PERPLEXITY = 15
STEPS, STEPS_AGAIN = 600, 250   # t-SNE steps for a new map / starting from the last one
EXAGGERATE = 100         # steps with early exaggeration (new map only)
NEAR = 3                 # a song lies between this many areas …
CUT = 3.0                # … that lie at most this many typical neighbour distances from its closest one on the map
TEMP = 0.05              # softness of the weights between the areas (closeness / TEMP)
SPREAD = 0.9             # songs scatter up to this share of the typical neighbour distance around their spot
SCALE = 10000
MARGIN = 0.01            # share of the surface left free at each edge
REBUILD_GROWTH = 0.1     # a new map when the songs with a vector grew by this share since the last one
RETRY = 600              # seconds: a map that could not be drawn or saved (disk full) – not again before this
_lock = threading.Lock()
_saving = threading.Lock()   # one save at a time – a page never puts its older map over a new one
_mem = {"stamp": None, "map": None, "pause": 0.0}   # pause: could not be read – not again before (monotonic clock)
_job = {"thread": None, "again": 0.0}   # again: after a failure, when to try again (0: the last time worked)


# ---------------------------------------------------------------------------- File

def _file_stamp():
    try:
        st = STATE_FILE.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _load():
    """The stored map (in memory until the file changes), or None. One that could not be saved counts from memory."""
    stamp = _file_stamp()
    with _lock:
        if _mem["stamp"] == stamp or stamp and time.monotonic() < _mem["pause"]:
            return _mem["map"]
    if stamp is None:
        return None
    try:
        data = json.loads(read_text(STATE_FILE))
    except OSError:   # briefly not readable: what is known stays
        with _lock:
            _mem["pause"] = time.monotonic() + READ_AGAIN
            return _mem["map"]
    except ValueError:
        data = None
    ok = isinstance(data, dict) and data.get("v") == VERSION and isinstance(data.get("songs"), dict) \
        and isinstance(data.get("centres"), list) and isinstance(data.get("layout"), list) \
        and len(data["centres"]) == len(data["layout"]) and isinstance(data.get("frame"), list)
    with _lock:
        _mem.update(stamp=stamp, map=data if ok else None)
    return data if ok else None


def _save(data, instead_of=None):
    """Store a map. If it cannot be written, it stays in memory (_load()), is said once and saved again later
    (prepare()). instead_of: only if the current map is still this one – not over a new one saved meanwhile."""
    with _saving:
        if instead_of is not None and _load() is not instead_of:
            return
        try:
            write_atomic(STATE_FILE, json.dumps(data, separators=(",", ":")))
            failed = None
        except OSError as e:
            failed = e
        with _lock:
            _mem.update(stamp=_file_stamp(), map=data)
        _note(failed and _s("⚠ The sound map cannot be saved: {error}", error=failed))


def _note(problem):
    """How the last attempt went (None: well) – a problem is said once, until it is over; the next try after RETRY."""
    with _lock:
        known = _job["again"]
        _job["again"] = time.time() + RETRY if problem else 0.0
    if problem and not known:
        events.say(problem)


# ---------------------------------------------------------------------------- Areas (k-means)

def _order(sid):
    """Fixed order of the songs, independent of the order of the file."""
    return hashlib.blake2b(sid.encode(), digest_size=8).digest()


def _farthest(b, centres, count):
    """count songs farthest from all centres (one after the other) – where new areas are needed."""
    near = None
    for c in centres:
        near = b.closeness(c) if near is None else list(map(max, near, b.closeness(c)))
    out = []
    for _ in range(count):
        j = min(range(len(b)), key=near.__getitem__)
        out.append(b.centered(j))
        near = list(map(max, near, b.closeness(out[-1])))
    return out


def _areas(sids, b, k, start=None):
    """Spherical k-means with k areas. start: centres of the last map (unit vectors) – kept in their order, areas
    beyond them added where the songs are farthest from them. An area without songs takes the song that fits its area
    worst. -> (centres, closeness of every song to every centre: [list per centre])"""
    if start:
        centres = list(start[:k])
        if len(centres) < k:
            centres += _farthest(b, centres, k - len(centres))
    else:
        rows = sorted(range(len(sids)), key=lambda j: _order(sids[j]))[:k]
        centres = [similar.unit(b.centered(j)) for j in rows]
    n, groups = len(b), None
    for _ in range(ITERATIONS_AGAIN if start else ITERATIONS):
        close = [b.closeness(c) for c in centres]
        new = [max(range(k), key=row.__getitem__) for row in zip(*close)]
        if groups is not None and sum(map(ne, new, groups)) <= SETTLED * n:
            return centres, close
        groups = new
        sums = b.sums([1.0] * n, groups, k)
        used = set(groups)
        best = list(map(max, *close)) if k > 1 else close[0]
        for g in range(k):
            if g in used:
                centres[g] = similar.unit(sums[g]) or centres[g]
            else:   # empty: the song that is served worst starts it again
                j = min(range(n), key=best.__getitem__)
                centres[g] = similar.unit(b.centered(j))
                best[j] = 1.0
    return centres, [b.closeness(c) for c in centres]


# ---------------------------------------------------------------------------- Layout of the areas (t-SNE)

def _affinities(centres):
    """Symmetric t-SNE affinities from the cosine distances, perplexity PERPLEXITY (fewer for few areas)."""
    k = len(centres)
    dist = [[max(0.0, 1 - similar.cosine(a, c)) for c in centres] for a in centres]
    target = math.log(min(PERPLEXITY, max(2.0, k / 4)))
    p = []
    for i in range(k):
        lo, hi, beta = 0.0, math.inf, 1.0
        for _ in range(60):
            row = [math.exp(-dist[i][j] * beta) if j != i else 0.0 for j in range(k)]
            total = sum(row) or 1e-12
            h = math.log(total) + beta * sum(map(mul, dist[i], row)) / total
            if abs(h - target) < 1e-4:
                break
            if h > target:
                lo, beta = beta, beta * 2 if hi == math.inf else (beta + hi) / 2
            else:
                hi, beta = beta, (beta + lo) / 2
        p.append([x / total for x in row])
    return [[(p[i][j] + p[j][i]) / (2 * k) for j in range(k)] for i in range(k)]


def _tsne(centres, start=None):
    """2D positions of the areas. start: positions to begin with (a later map) – then no early exaggeration."""
    k = len(centres)
    if k < 3:
        return [[float(i), 0.0] for i in range(k)]
    p = _affinities(centres)
    rnd = random.Random(1)
    y = [list(s) for s in start] if start else [[rnd.gauss(0, 1e-2), rnd.gauss(0, 1e-2)] for _ in range(k)]
    gains = [[1.0, 1.0] for _ in range(k)]
    vel = [[0.0, 0.0] for _ in range(k)]
    steps = STEPS_AGAIN if start else STEPS
    for step in range(steps):
        exag = 4.0 if not start and step < EXAGGERATE else 1.0
        num = [[1 / (1 + (a[0] - c[0]) ** 2 + (a[1] - c[1]) ** 2) if a is not c else 0.0 for c in y] for a in y]
        z = sum(map(sum, num)) or 1e-12
        mom = 0.5 if step < 250 and not start else 0.8
        for i in range(k):
            gx = gy = 0.0
            yi, pi, ni = y[i], p[i], num[i]
            for j in range(k):
                if j != i:
                    m = (exag * pi[j] - ni[j] / z) * ni[j]
                    gx += m * (yi[0] - y[j][0])
                    gy += m * (yi[1] - y[j][1])
            for d, g in ((0, 4 * gx), (1, 4 * gy)):
                gains[i][d] = gains[i][d] + 0.2 if (g > 0) != (vel[i][d] > 0) else max(0.01, gains[i][d] * 0.8)
                vel[i][d] = mom * vel[i][d] - 100 * gains[i][d] * g
        for i in range(k):
            y[i][0] += vel[i][0]
            y[i][1] += vel[i][1]
    return y


def _align(new, old):
    """Turn, mirror, move and scale the positions `new` so they lie on `old` as well as possible (2D Procrustes over
    the first len(old) points)."""
    n = min(len(new), len(old))
    if n < 3:
        return new
    a, b = new[:n], old[:n]
    ax, ay = sum(p[0] for p in a) / n, sum(p[1] for p in a) / n
    bx, by = sum(p[0] for p in b) / n, sum(p[1] for p in b) / n
    best = None
    for flip in (1, -1):
        sxx = sxy = syx = syy = norm = 0.0
        for (x, y), (u, v) in zip(a, b):
            x, y, u, v = x - ax, (y - ay) * flip, u - bx, v - by
            sxx += x * u
            sxy += x * v
            syx += y * u
            syy += y * v
            norm += x * x + y * y
        angle = math.atan2(sxy - syx, sxx + syy)
        fit = math.hypot(sxx + syy, sxy - syx)
        if best is None or fit > best[0]:
            best = (fit, flip, angle, fit / norm if norm else 1.0)
    _fit, flip, angle, s = best
    cos, sin = math.cos(angle) * s, math.sin(angle) * s
    out = []
    for x, y in new:
        x, y = x - ax, (y - ay) * flip
        out.append([bx + x * cos - y * sin, by + x * sin + y * cos])
    return out


def _typical_gap(layout):
    """Typical distance between neighbouring areas on the map (the median of each one's nearest)."""
    k = len(layout)
    if k < 2:
        return 1.0
    gaps = sorted(min(math.dist(layout[i], layout[j]) for j in range(k) if j != i) for i in range(k))
    return gaps[k // 2] or 1.0


# ---------------------------------------------------------------------------- Songs

def _place(sids, close, layout, gap):
    """Positions of the songs (t-SNE units). close: closeness of every song to every area (list per area)."""
    k = len(layout)
    out = []
    for j, sid in enumerate(sids):
        top = sorted(((close[g][j], g) for g in range(k)), reverse=True)[:NEAR]
        best, g0 = top[0]
        top = [t for t in top if math.dist(layout[t[1]], layout[g0]) <= CUT * gap]
        w = [math.exp((c - best) / TEMP) for c, _g in top]
        total = sum(w)
        x = sum(wi * layout[g][0] for wi, (_c, g) in zip(w, top)) / total
        y = sum(wi * layout[g][1] for wi, (_c, g) in zip(w, top)) / total
        h = hashlib.blake2b(sid.encode(), digest_size=4).digest()
        angle = h[0] / 256 * 2 * math.pi
        r = math.sqrt(h[1] / 256) * gap * SPREAD * (1.2 - max(0.0, min(1.0, best)))
        out.append((x + r * math.cos(angle), y + r * math.sin(angle)))
    return out


def _frame(points):
    """Map of the t-SNE units onto 0 … SCALE: [x0, y0, factor] – the same factor for both axes."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
    f = SCALE * (1 - 2 * MARGIN) / span
    x0 = min(xs) - (SCALE / f - (max(xs) - min(xs))) / 2
    y0 = min(ys) - (SCALE / f - (max(ys) - min(ys))) / 2
    return [x0, y0, f]


def _to_map(points, frame):
    x0, y0, f = frame
    return [[max(0, min(SCALE, round((x - x0) * f))), max(0, min(SCALE, round((y - y0) * f)))] for x, y in points]


# ---------------------------------------------------------------------------- Building

def _build(old=None):
    """A new map from all songs with a vector – starting from `old` (the last map) if there is one. -> map or None."""
    got = similar.batch()
    if got is None or len(got[0]) < MIN_SONGS:
        return None
    sids, b = got
    k = max(AREAS_MIN, min(AREAS_MAX, round(len(sids) / SONGS_PER_AREA)))
    start = None
    if old:
        start = [v for v in (similar.decode(c) for c in old["centres"]) if v is not None]
        start = [similar.unit(list(v)) for v in start] if len(start) == len(old["centres"]) else None
    centres, close = _areas(sids, b, k, start)
    first = None
    if start:   # where the areas were: the old ones at their places, new ones next to the old area closest to them
        first = [list(p) for p in old["layout"][:k]]
        for g in range(len(first), k):
            near = max(range(len(first)), key=lambda x: similar.cosine(centres[g], centres[x]))
            first.append([first[near][0] + 0.01 * (g + 1), first[near][1]])
    layout = _tsne(centres, first)
    if start:
        layout = _align(layout, old["layout"])
    gap = _typical_gap(layout)
    places = _place(sids, close, layout, gap)
    frame = _frame(places)
    return {"v": VERSION, "built": dt.datetime.now().isoformat(timespec="seconds"), "count": len(sids),
            "frame": frame, "near": gap, "centres": [similar.encode(c) for c in centres],
            "layout": [[round(x, 4), round(y, 4)] for x, y in layout],
            "songs": dict(zip(sids, _to_map(places, frame)))}


def _due(data):
    """Is a new map due? No map, or the songs with a vector grew by REBUILD_GROWTH since it was built."""
    if data is None:
        return True
    return similar.count() >= (data.get("count") or 0) * (1 + REBUILD_GROWTH)


def _run():
    try:
        new = _build(_load())
        if new is not None:
            _save(new)
    except Exception as e:   # noqa: BLE001 – otherwise the open page would start it again every few seconds
        _note(_s("⚠ In the background: {error} – trying again later.", error=f"{type(e).__name__}: {english(said(e))}"))
    finally:
        with _lock:
            _job["thread"] = None


def prepare():
    """Build a map in the background if none is there or one is due – one at a time, after a failure not before RETRY.
    -> True if one is being built."""
    if similar.count() < MIN_SONGS:
        return False
    with _lock:
        if _job["thread"] is not None:
            return True
        failed = _job["again"]
        if failed and 0 < failed - time.time() <= RETRY:
            return False
    data = _load()
    if data is None and time.monotonic() < _mem["pause"]:   # there is one, it just cannot be read right now
        return False
    if not _due(data):
        if failed:   # the map is only in memory so far
            _save(data, instead_of=data)
        return False
    with _lock:
        if _job["thread"] is not None:
            return True
        _job["thread"] = threading.Thread(target=_run, daemon=True, name="soundmap")
        _job["thread"].start()
    return True


def building():
    with _lock:
        return _job["thread"] is not None


def state():
    """"none" (no sound vectors at all), "few" (fewer than MIN_SONGS), "preparing" (the first map is being built) or
    "ready"."""
    n = similar.count()
    if n == 0:
        return "none"
    if n < MIN_SONGS:
        return "few"
    return "ready" if _load() is not None else "preparing"


def current():
    """{song id: (x, y)} – every song with a vector; songs that got one after the map was built are placed now (and
    stored). None while there is no map yet (prepare() starts one)."""
    data = _load()
    if data is None:
        return None
    songs = data["songs"]
    have = similar.stored()
    missing = [sid for sid in have if sid not in songs]
    if missing:
        got = similar.batch(missing)
        centres = [similar.unit(list(v)) for v in (similar.decode(c) for c in data["centres"]) if v is not None]
        if got is not None and len(centres) == len(data["layout"]):
            sids, b = got
            close = [b.closeness(c) for c in centres]
            places = _place(sids, close, data["layout"], data.get("near") or _typical_gap(data["layout"]))
            _save({**data, "songs": {**songs, **dict(zip(sids, _to_map(places, data["frame"])))}}, instead_of=data)
            songs = (_load() or data)["songs"]   # a new map if one was saved meanwhile
    return {sid: songs[sid] for sid in have if sid in songs}


# ---------------------------------------------------------------------------- A part of the map as examples

def parts(ids, count):
    """A part of the map split into `count` areas (spherical k-means over the songs `ids` with a vector) – for the
    examples of a mix: from each area the songs in the order of their closeness to its centre.
    -> [[song id, …] per area], the biggest area first."""
    got = similar.batch(sorted(set(ids), key=_order))
    if got is None:
        return []
    sids, b = got
    k = max(1, min(count, len(sids)))
    _centres, close = _areas(sids, b, k)
    groups = [max(range(k), key=row.__getitem__) for row in zip(*close)] if k > 1 else [0] * len(sids)
    members = [[] for _ in range(k)]
    for j, g in enumerate(groups):
        members[g].append(j)
    out = [[sids[j] for j in sorted(rows, key=lambda j: (-close[g][j], _order(sids[j])))]
           for g, rows in enumerate(members) if rows]
    return sorted(out, key=len, reverse=True)

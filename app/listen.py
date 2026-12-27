"""Live plays from Navidrome – what the Tuttiphon plugin passes on as Navidrome's scrobbler (navidrome-plugin/):

  start   a song starts (Navidrome's "now playing"; the time is when it arrives). Navidrome also sends one with every
          player's report, further into the song – only those near the beginning (START_SECONDS) are kept
  play    a song was played (Navidrome's scrobble; the time is when it started or, depending on the player, when it
          ended – Navidrome's own web player; also later, from offline phones)
  report  a player's report (playing, paused, stopped … with the position and the player)

Only for accounts that have a person in Tuttiphon and are not blocked (allowed()). Kept per account and day in
state/plays/<account>/live-<YYYY-MM-DD>.jsonl (one event per line, permissions 0640), KEEP_DAYS days.

What comes of it:
* exact listening times – the listening clock (listenclock.moments) takes every play (moments()), also the second
  play of a song on the same day (Navidrome itself keeps only the last one per song);
* real skips (skips()) – a song that gave way to another one before SKIP_SECONDS (or, for a short track, before its
  last 5 seconds) without having been scrobbled counts as skipped – per player from its reports (the position
  reached or the time until the next song), otherwise from the starts of the account. Not a skip: a moment of
  another song in between (cross-fade, a report arriving late), going back to the song before (the "previous"
  button), the first song after a pause of IDLE_SECONDS (a car resuming yesterday's queue). The mixes learn from them
  (feedback.factors); for mix periods with live starts or reports the coarse guess from the mix history is left out
  (feedback.learn);
* plays without a stored password – as long as an account has no counter snapshots (rueckblick, baseline.json), its
  plays go into the recap from here (the day files rueckblick.snapshot writes); with the first snapshot that stops, so
  nothing counts twice. A play that arrives twice (Navidrome retrying it) is kept once;
* who is listening right now (listener(), heard()) – Navidrome does not always say who asks the plugin for similar songs
  (only from 0.65 on, not for the smart queue by sonic analysis); sonic.py then answers for the person playing the song
  asked about;
* what was skipped in the last minutes (moment()) – the smart queue turns away from it at once;
* a family playlist heard on a person's own account (_runs()) – Navidrome does not say from which playlist a song
  comes, so Tuttiphon recognizes it by the order: at least RUN songs in a row in the order of an edition of one of the
  family's mixes (as written – the mix history, feedback.record) belong to the family. Their plays and skips teach the
  family (family_summary(), family_moments(), family_events(), family_shift()) instead of the person (summary(),
  moments(), family_shift()); the recap and the statistics keep them (the person did listen). Smart playlists are not
  recognized: Navidrome chooses their order, and an album of the same music would look the same.
"""
import datetime as dt
import json
import os
import threading
import time
from collections import OrderedDict, defaultdict

from .config import read_bytes
from .i18n import _

KEEP_DAYS = 120
SKIP_SECONDS = 30
START_SECONDS = 15   # a "now playing" further into the song is the same play going on
SAME_PLAY = 60       # a start and the scrobble of the same song this close together are one play
PLAY_WITHIN = 600    # … and so is a scrobble with the time the song ended, this long after its start (a longer song: until
                     # SAME_PLAY after its length) – with a pause in between
SHORT_PIECE = 5      # a moment of another song between two parts of the same song: not a change of song
IDLE_SECONDS = 1800  # the first song after this long a pause on a player never counts as skipped
LISTENER_SONG = 900       # the song asked about played on exactly one account this recently: that account listens
LISTENER_ACTIVE = 600     # otherwise: the one account playing anything right now (its last event this recent)
HEARD_SECONDS = 3 * 3600  # what the listener heard this recently does not come again at once (sonic.py)
STEER_SECONDS = 900       # skips this recent steer the smart queue (moment(), sonic._steer())
DAYS_CACHED = 32          # day files kept parsed – the ones used last (the newest days of the accounts playing)
RUN = 3                   # songs in a row in the order of a family mix: that stretch was the family's playlist
RUN_GAP = 3               # … where the next one may be a few places on (songs skipped before they started)
KINDS = ("start", "play", "report")
STATES = ("starting", "playing", "paused", "stopped", "expired")
_lock = threading.Lock()
_seen = {"at": None, "events": 0, "accounts": set(), "pruned": {}}
_versions = defaultdict(int)   # per account: changes with every event kept (for caches)
_active = {}                   # account (lower case) -> (time, state) of its last event – also of accounts whose plays
                               # are not kept (memory only): they count as playing in listener()
_days = OrderedDict()          # path -> ((size, mtime), rows), the DAYS_CACHED used last – parsed again only when
                               # the file changed (summary() keeps its results per day, the older days need no rows)
_days_lock = threading.Lock()
_summary_days = {}             # (account folder, day) -> (signature of the day files and editions, parts) – _day()
_fam = {"key": None, "account": None, "editions": ()}   # _family()


def _folder(user):
    from .rueckblick import _dir
    return _dir(user)


def _file(user, day):
    return _folder(user) / f"live-{day}.jsonl"


def _local(t):
    return dt.datetime.fromtimestamp(t)


def allowed(cfg, user):
    """Plays are kept only for accounts with a person in Tuttiphon that are not blocked."""
    low = user.lower()
    if not any((p.get("user") or "").lower() == low for p in cfg.get("personen", [])):
        return False
    return ((cfg.get("accounts") or {}).get(low) or {}).get("role") != "none"


def _number(x, top=86400):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= top


def record(user, kind, song_id, t=None, position=None, state=None, player=None, duration=None, cfg=None, now=None):
    """One event of the plugin. t: Unix seconds (play: when the song started or ended; otherwise now), position and
    duration: seconds. cfg: the configuration (only accounts that are allowed()). -> True if kept (ValueError for an event that
    makes no sense)."""
    now_t = now or time.time()
    if not isinstance(user, str) or not user.strip() or len(user) > 100 or not user.isprintable():
        raise ValueError(_("invalid request"))
    try:
        user.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_("invalid request")) from None
    if kind not in KINDS or not isinstance(song_id, str) or not song_id or len(song_id) > 100:
        raise ValueError(_("invalid request"))
    when = min(t, now_t) if kind == "play" and _number(t, float("inf")) else now_t
    with _lock:   # someone is playing – noted even if nothing of it is kept
        # a play tells it only if it is recent and nothing else was heard of the account by then (_latest())
        if kind != "play" or when >= max(now_t - LISTENER_ACTIVE, _active.get(user.lower(), (0,))[0] + SAME_PLAY):
            _active[user.lower()] = (when, state if state in STATES else None)
        if len(_active) > 1000:
            _active.pop(next(iter(_active)))
    if cfg is not None and not allowed(cfg, user):
        return False
    if kind == "start" and _number(position) and position > START_SECONDS:
        return False   # the same play going on
    if kind == "play" and _number(t, float("inf")):
        if t > now_t + 3600 or t < now_t - KEEP_DAYS * 86400:
            return False   # from the future or older than what is kept
    else:
        t = now_t
    row = {"t": int(t), "k": kind, "id": song_id}
    if _number(position):
        row["pos"] = round(float(position), 1)
    if _number(duration) and duration > 0:
        row["dur"] = round(float(duration), 1)
    if state in STATES:
        row["st"] = state
    if isinstance(player, str) and player:
        row["pl"] = player[:100]
    day = _local(t).date().isoformat()
    with _lock:
        path = _file(user, day)
        if kind == "play" and any(r["k"] == "play" and r["id"] == song_id and r["t"] == row["t"] for r in _rows(path)):
            return True   # the same play once more (Navidrome retrying it)
        append(path, row)
        _versions[user.lower()] += 1
        _seen["at"] = dt.datetime.fromtimestamp(now_t).astimezone().isoformat(timespec="seconds")
        _seen["events"] += 1
        _seen["accounts"].add(user)
    if kind == "play":
        _count(user, song_id, t)
    try:
        _prune(user, now_t)
    except OSError:
        pass   # next time
    return True


def append(path, row):
    """One more line (JSON) in a day file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
    try:
        os.fchmod(fd, 0o640)   # also on a share where new files would otherwise get other permissions
        text = json.dumps(row) + "\n"
        if os.fstat(fd).st_size and not _ends_with_newline(path):
            text = "\n" + text   # a line cut off before: do not glue this one to it
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)


def _ends_with_newline(path):
    try:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1) == b"\n"
    except OSError:
        return True


def _count(user, song_id, t):
    """A play into the recap – only while the account has no counter snapshots (those count it then)."""
    from . import rueckblick
    from .config import write_atomic
    folder = _folder(user)
    try:
        if (folder / "baseline.json").exists():
            return
        day = (_local(t) - dt.timedelta(hours=6)).date().isoformat()   # the listening day
        with rueckblick._lock:
            folder.mkdir(parents=True, exist_ok=True)
            cur = rueckblick._load_to_write(folder / f"{day}.json", {})
            cur[song_id] = cur.get(song_id, 0) + 1
            write_atomic(folder / f"{day}.json", json.dumps(cur))
            first = rueckblick._load_to_write(folder / "first.json", {})
            if song_id not in first:
                first[song_id] = day
                write_atomic(folder / "first.json", json.dumps(first))
    except OSError:
        pass   # not readable just now: this one play is missing in the recap rather than counted twice


def _prune(user, now_t):
    """Remove days older than KEEP_DAYS – at most once a day per account (all accounts: prune_all())."""
    today = dt.date.fromtimestamp(now_t)
    if _seen["pruned"].get(user.lower()) == today:
        return
    _seen["pruned"][user.lower()] = today
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    paths = list(_folder(user).glob("*-????-??-??.jsonl"))   # live-… and queue-… (nextsong.py)
    if max((p.stem[-10:] for p in paths if p.stem[-10:] < today.isoformat()), default=cutoff) < cutoff:
        return   # everything before today at once: the clock may be wrong – after a real break tomorrow will do
    for path in paths:
        if path.stem[-10:] < cutoff:
            path.unlink(missing_ok=True)
            _forget(path)


def _forget(path):
    with _days_lock:
        _days.pop(str(path), None)


def played_lately(days, now=None):
    """Live plays of any account in the last `days` days (day files on disk)?"""
    from .rueckblick import PLAYS_DIR
    cutoff = (dt.date.fromtimestamp(now or time.time()) - dt.timedelta(days=days)).isoformat()
    return any(p.stem[5:] >= cutoff for p in PLAYS_DIR.glob("*/live-*.jsonl"))


def last_day(user):
    """The day (ISO) of the last live play or start of this account, None: none on disk."""
    return max((p.stem[5:] for p in _folder(user).glob("live-????-??-??.jsonl")), default=None)


def prune_all(now=None):
    """Old days of every account – also of accounts that stopped playing (the long-term maintenance)."""
    from .rueckblick import PLAYS_DIR
    now_t = now or time.time()
    cutoff = (dt.date.fromtimestamp(now_t) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for path in PLAYS_DIR.glob("*/*-????-??-??.jsonl"):
        if path.stem[-10:] < cutoff:
            path.unlink(missing_ok=True)
            _forget(path)


def _rows(path):
    """The events of one day file – parsed again only when the file changed (kept for the DAYS_CACHED files used
    last). A broken line – cut off while writing, a damaged byte – is left out, the rest of the day stays."""
    try:
        st = path.stat()
    except OSError:
        return []
    key, sig = str(path), (st.st_size, st.st_mtime_ns)
    with _days_lock:
        hit = _days.get(key)
        if hit:
            _days.move_to_end(key)
    if hit and hit[0] == sig:
        return hit[1]
    try:
        data = read_bytes(path)
    except OSError:
        return hit[1] if hit else []
    rows = []
    for line in data.splitlines():
        try:
            row = json.loads(line.decode("utf-8"))
        except ValueError:   # cut off while writing, a damaged byte (UnicodeDecodeError)
            continue
        if isinstance(row, dict) and isinstance(row.get("t"), int) and row.get("k") in KINDS \
                and isinstance(row.get("id"), str) and row["id"]:
            rows.append(row)
    with _days_lock:
        _days[key] = (sig, rows)
        _days.move_to_end(key)
        while len(_days) > DAYS_CACHED:
            _days.popitem(last=False)
    return rows


def events(user, start, end):
    """The events of these days (dates, both included), oldest first."""
    out = []
    folder = _folder(user)
    day = start
    while day <= end:
        out.extend(_rows(folder / f"live-{day.isoformat()}.jsonl"))
        day += dt.timedelta(days=1)
    out.sort(key=lambda r: r["t"])
    return out


def stamp(user):
    """Changes with every event kept for the account (for caches; in this process)."""
    return _versions[user.lower()]


def stamp_all():
    """Changes with every event kept for any account (for caches of the family)."""
    return sum(_versions.values())


def family_key():
    """Changes when the family or the editions of its mixes change (for caches)."""
    account, editions = _family()
    return account, tuple((e[0], e[1]) for e in editions)


def play_until(start, duration=None):
    """Until when (Unix seconds) the scrobble of a song that started then belongs to that start."""
    return start + max(PLAY_WITHIN, (duration or 0) + SAME_PLAY)


def moments(user, since):
    """[(local time, song id)] of the plays since `since` (datetime) – for the listening clock: a start near the
    beginning of the song or a scrobble, a start and its scrobble once (whether that has the time of the start or of the
    end: play_until()), a song played again later twice. A person's account without what was one of the family's mixes
    (family_moments())."""
    spans = [] if is_family(user) or not _family()[0] else _spans(_folder(user), since.date(), dt.date.today())
    out, last, waiting = [], {}, {}   # waiting: song id -> its last start, as long as its scrobble has not come
    # in the same second (a song on repeat) the scrobble comes first: it belongs to the start before
    for r in sorted(events(user, since.date(), dt.date.today()), key=lambda r: (r["t"], r["k"] == "start")):
        if r["k"] not in ("start", "play") or (r["k"] == "start" and (r.get("pos") or 0) > START_SECONDS):
            continue
        began = waiting.pop(r["id"], None) if r["k"] == "play" else None   # one scrobble per start
        if began is not None and r["t"] < play_until(began, r.get("dur")):
            continue
        if r["id"] in last and abs(r["t"] - last[r["id"]]) < SAME_PLAY:
            continue
        last[r["id"]] = r["t"]
        if r["k"] == "start":
            waiting[r["id"]] = r["t"]
        if _local(r["t"]) >= since and not _in(spans, r["id"], r["t"]):
            out.append((_local(r["t"]), r["id"]))
    return out


def _recent(folder, since, now_t):
    """The events of one account folder from `since` to `now_t` (Unix seconds), oldest first – every day in between."""
    rows = []
    day, last = _local(since).date(), _local(now_t).date()
    while day <= last:
        rows.extend(r for r in _rows(folder / f"live-{day.isoformat()}.jsonl") if since <= r["t"] <= now_t)
        day += dt.timedelta(days=1)
    rows.sort(key=lambda r: r["t"])
    return rows


def _on(state):
    return state not in ("stopped", "expired")


def _latest(rows):
    """The event that says what an account is doing now (rows: oldest first, not empty): its last start or report. A
    play only says that a song was heard – it often comes in the same second as "stopped" or the start of the next
    song. It counts when nothing else came at that time: from an app that only reports what was played."""
    other = next((r for r in reversed(rows) if r["k"] != "play"), None)
    return other if other and rows[-1]["t"] - other["t"] < SAME_PLAY else rows[-1]


def listener(ids, now=None):
    """Who is listening -> (account folder (config.slug of the account), sure, live) – (None, False, False) if that is
    unclear. `ids`: the song asked about (or the songs of the band or album asked about).
    sure: the latest event (_latest()) of exactly one account is one of these songs – it is playing it right now.
    Otherwise a guess: the one account that played one of them in the last LISTENER_SONG seconds, or – if none did –
    the one account playing anything right now (its last event at most LISTENER_ACTIVE seconds ago and not
    "stopped"). Accounts whose plays are not kept (no person, blocked) count as playing too (_active), so a question
    of theirs is never taken for someone else's.
    live: sure, or the account is the only one playing anything right now – then a guess is nearly always the smart
    queue asking about the next song before its player's "now playing" arrived."""
    from .config import slug
    from .rueckblick import PLAYS_DIR
    now_t = now or time.time()
    try:
        folders = [f for f in PLAYS_DIR.iterdir() if f.is_dir()]
    except OSError:
        return None, False, False
    recent = {f.name: _recent(f, now_t - LISTENER_SONG, now_t) for f in folders}
    latest = {a: _latest(rows) for a, rows in recent.items() if rows}
    unclear = (None, False, False)
    now_playing = [a for a, r in latest.items() if r["id"] in ids and _on(r.get("st"))]
    if now_playing:
        return (now_playing[0], True, True) if len(now_playing) == 1 else unclear
    playing = {a for a, r in latest.items() if r["t"] >= now_t - LISTENER_ACTIVE and _on(r.get("st"))}
    with _lock:
        playing |= {slug(a) for a, (t, st) in _active.items() if t >= now_t - LISTENER_ACTIVE and _on(st)}
    hit = [a for a, rows in recent.items() if any(r["id"] in ids for r in rows)]
    if hit:
        return (hit[0], False, playing == {hit[0]}) if len(hit) == 1 else unclear
    one = next(iter(playing)) if len(playing) == 1 else None
    return (one, False, True) if one in recent else unclear


def sequence(user, seconds=3600, now=None):
    """The songs this account played in the last `seconds`, in order – the same song several times in a row once. A song
    counts from its start or first report: its play and "stopped" often come only after the start of the next song."""
    now_t = now or time.time()
    rows, out = _recent(_folder(user), now_t - seconds, now_t), []

    def on(r):
        return r["k"] != "play" and _on(r.get("st"))
    begun = {r["id"] for r in rows if on(r)}
    for r in rows:
        if (on(r) or r["id"] not in begun) and (not out or out[-1] != r["id"]):
            out.append(r["id"])
    return out


def heard(user, seconds=HEARD_SECONDS, now=None):
    """Song ids this account started, played or reported in the last `seconds`."""
    now_t = now or time.time()
    return {r["id"] for r in _recent(_folder(user), now_t - seconds, now_t)}


def last_heard(user, seconds, now=None):
    """{song id: when this account last started, played or reported it} (Unix seconds) of the last `seconds`."""
    now_t = now or time.time()
    return {r["id"]: r["t"] for r in _recent(_folder(user), now_t - seconds, now_t)}   # oldest first: the last one stays


def moment(user, seconds=STEER_SECONDS, now=None, next_id=None):
    """What this account did in the last `seconds`, song after song – for the smart queue (sonic._steer(),
    sonic._anchor()): {"skipped": song ids skipped, "kept": song ids it stayed with, "streak": skips in a row right
    before the song playing now}, oldest first. The song playing now (the last one) is not judged yet. Skips as in
    summary(): from the reports of the player that reported last, otherwise from the account's starts.
    next_id: the song asked about – if the account's last song is another one, that song ended now (the smart queue
    asks about the next song before its "now playing" arrives) and is judged too."""
    now_t = now or time.time()
    rows = _recent(_folder(user), now_t - 2 * seconds, now_t)
    played = defaultdict(list)
    for r in rows:
        if r["k"] == "play":
            played[r["id"]].append(r["t"])

    def heard(sid, a, b):
        return any(a - SAME_PLAY <= t <= b + 5 for t in played.get(sid, ()))

    starts = [r for r in rows if r["k"] == "start" and (r.get("pos") or 0) <= START_SECONDS]
    reports = [r for r in rows if r["k"] == "report" and r.get("pl")]
    seq = [r for r in reports if r["pl"] == reports[-1]["pl"]] if reports else starts
    if reports and starts and starts[-1]["t"] > seq[-1]["t"] and starts[-1]["id"] != seq[-1]["id"]:
        seq = seq + [starts[-1]]   # the new song started before its player's first report about it arrived
    segs = _segments(seq)
    if next_id and segs and segs[-1]["id"] != next_id:
        segs.append({"id": next_id, "t0": now_t, "t1": now_t, "pos": 0.0, "dur": None})
    skipped = set(_skipped(segs, heard))
    out = {"skipped": [], "kept": [], "streak": 0}
    judged = [seg for seg in segs[:-1] if seg["t0"] >= now_t - seconds]
    for seg in judged:
        out["skipped" if (seg["id"], seg["t0"]) in skipped else "kept"].append(seg["id"])
    for seg in reversed(judged):
        if (seg["id"], seg["t0"]) not in skipped:
            break
        out["streak"] += 1
    return out


def has_live(user, start, end):
    """Did starts or reports of this account arrive for these listening days (time minus 6 hours, as in _count())?
    Then the skips are known exactly – the mix history need not guess them."""
    for r in events(user, start, end + dt.timedelta(days=1)):
        if r["k"] in ("start", "report") and start <= (_local(r["t"]) - dt.timedelta(hours=6)).date() <= end:
            return True
    return False


def _segments(rows):
    """Song after song: [{"id", "t0", "t1", "pos", "dur"}] – parts of the same song with only a moment of another song
    in between become one (SHORT_PIECE)."""
    segs = []
    for r in rows:
        if segs and segs[-1]["id"] == r["id"]:
            seg = segs[-1]
            seg["t1"] = r["t"]
        else:
            seg = {"id": r["id"], "t0": r["t"], "t1": r["t"], "pos": 0.0, "dur": None}
            segs.append(seg)
        seg["pos"] = max(seg["pos"], r.get("pos") or 0.0)
        seg["dur"] = r.get("dur") or seg["dur"]
        if len(segs) >= 3 and segs[-1]["id"] == segs[-3]["id"]:
            mid = segs[-2]
            if max(mid["pos"], mid["t1"] - mid["t0"]) < SHORT_PIECE:   # A, a moment of B, A again: still A
                last = segs.pop()
                segs.pop()
                segs[-1]["t1"], segs[-1]["pos"] = last["t1"], max(segs[-1]["pos"], last["pos"])
    return segs


def _judged(segs, heard):
    """The segments that say something: [(segment, the one before, skipped?)]."""
    out = []
    for k in range(len(segs) - 1):
        seg, nxt = segs[k], segs[k + 1]
        prev = segs[k - 1] if k else None
        if prev is None or seg["t0"] - prev["t1"] >= IDLE_SECONDS:
            continue   # the first song after a pause (a resumed queue) – no judgement
        if nxt["id"] == prev["id"]:
            continue   # back to the song before ("previous")
        limit = SKIP_SECONDS
        if seg["dur"]:
            limit = min(limit, max(3.0, seg["dur"] - 5))   # a short track: only if left well before its end
        left = max(seg["pos"], nxt["t0"] - seg["t0"]) < limit and not heard(seg["id"], seg["t0"], nxt["t0"])
        out.append((seg, prev, left))
    return out


def _skipped(segs, heard):
    """The segments that count as skipped: [(song id, time)]."""
    return [(seg["id"], seg["t0"]) for seg, _prev, left in _judged(segs, heard) if left]


def _mtime(path):
    try:
        st = path.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _family():
    """(the family's account in lower case or None, the editions of its mixes ((playlist id, first day, last day,
    {song id: position}), …)) – from the configuration and the mix history (feedback.record), read again only when
    one of them changes."""
    from . import feedback
    from .config import CONFIG_FILE, load_config
    key = (_mtime(CONFIG_FILE), _mtime(feedback.HISTORY))
    with _lock:
        if _fam["key"] == key:
            return _fam["account"], _fam["editions"]
    cfg = load_config()
    account = next(((p.get("user") or "").lower() for p in cfg.get("personen", []) if p.get("family")), None) or None
    editions = []
    if account:
        for pid, entries in feedback.history().items():
            for e in entries if isinstance(entries, list) else []:
                try:
                    first = dt.date.fromisoformat(e["day"])
                except (KeyError, TypeError, ValueError):
                    continue
                user = e.get("user")
                if isinstance(user, str) and user.lower() == account and isinstance(e.get("ids"), list) and e["ids"]:
                    editions.append((pid, first, feedback.period_end(e.get("every", "day"), first),
                                     {sid: i for i, sid in enumerate(e["ids"])}))
    with _lock:
        _fam.update(key=key, account=account, editions=tuple(editions))
    return account, tuple(editions)


def is_family(user):
    """Is this the family's account?"""
    return bool(user) and user.lower() == _family()[0]


def _editions(first, last):
    """The family's mix editions that can have played on these days (the day after an edition ends too: a night)."""
    return tuple(e for e in _family()[1] if e[1] <= last and first <= e[2] + dt.timedelta(days=1))


def _runs(segs, editions):
    """The segments that were a family mix: at least RUN in a row in the order of one edition (the next one at most
    RUN_GAP places on). -> {(song id, start)}"""
    out = set()
    for _pid, _first, _last, pos in editions:
        run = []
        for seg in segs + [None]:
            p = pos.get(seg["id"]) if seg else None
            if p is not None and run and 0 < p - run[-1][0] <= RUN_GAP:
                run.append((p, seg))
                continue
            if len(run) >= RUN:
                out |= {(x["id"], x["t0"]) for _p, x in run}
            run = [(p, seg)] if p is not None else []
    return out


def _sequences(rows):
    """The songs in these events one after the other – per player from its reports; without reports from the account's
    starts near the beginning of a song (two devices playing at once on one account can look like a skip there – one
    skip weighs little). -> ([segments per player], heard(song id, start, end), {song id: [times scrobbled]})"""
    played = defaultdict(list)
    for r in rows:
        if r["k"] == "play":
            played[r["id"]].append(r["t"])

    def heard(sid, a, b):   # scrobbled: its start time lies around the start of this part
        return any(a - SAME_PLAY <= t <= b + 5 for t in played.get(sid, ()))

    reports = [r for r in rows if r["k"] == "report" and r.get("pl")]
    if reports:
        by_player = defaultdict(list)
        for r in reports:
            by_player[r["pl"]].append(r)
        return [_segments(seq) for seq in by_player.values()], heard, played
    starts = [r for r in rows if r["k"] == "start" and (r.get("pos") or 0) <= START_SECONDS]
    return [_segments(starts)], heard, played


def judged(user, day):
    """The songs that started on this day and say something (not the one playing now, not the first after a pause):
    [(song id, start, id of the song before, skipped?)]."""
    rows = events(user, day - dt.timedelta(days=1), day + dt.timedelta(days=1))
    sequences, heard, _played = _sequences(rows)
    return [(seg["id"], seg["t0"], prev["id"], left) for segs in sequences for seg, prev, left in _judged(segs, heard)
            if _local(seg["t0"]).date() == day]


def _summarize(rows, start, end, editions=()):
    """Skips and plays among these events that started on the days start…end – split into the account's own and what
    was one of the family's mixes (_runs()): {"own": (skips, plays), "family": (skips, plays), "spans": [(song id,
    start, end)] of the family's stretches}, skips as {song id: {days}}, plays as {song id: count}.
    In sequences as in _sequences()."""
    sequences, heard, played = _sequences(rows)
    found, theirs, spans = [], set(), []
    for segs in sequences:
        found.extend(_skipped(segs, heard))
        mine = _runs(segs, editions) if editions else set()
        theirs |= mine
        # until the song is over, also without a report from there: a scrobble may carry that time
        spans.extend((seg["id"], seg["t0"], max(seg["t1"], seg["t0"] + (seg["dur"] or 0)))
                     for seg in segs if (seg["id"], seg["t0"]) in mine)
    out = {"own": (defaultdict(set), defaultdict(int)), "family": (defaultdict(set), defaultdict(int)), "spans": spans}
    for sid, t in found:
        day = _local(t).date()
        if start <= day <= end:
            out["family" if (sid, t) in theirs else "own"][0][sid].add(day.isoformat())
    for sid, times in played.items():
        for t in times:
            if start <= _local(t).date() <= end:
                fam = any(x == sid and a - SAME_PLAY <= t <= b + 5 for x, a, b in spans)
                out["family" if fam else "own"][1][sid] += 1
    return {k: (dict(v[0]), dict(v[1])) if k != "spans" else v for k, v in out.items()}


def _day(folder, day, family=False):
    """The parts of one day (with its neighbours for the context) – _summarize(); family: the family's own account
    (all of it is the family's). Worked out again only when one of the three day files or the family's editions
    changed, so a new event costs one day, not 120."""
    sig = []
    for d in (day - dt.timedelta(days=1), day, day + dt.timedelta(days=1)):
        try:
            st = (folder / f"live-{d.isoformat()}.jsonl").stat()
            sig.append((st.st_size, st.st_mtime_ns))
        except OSError:
            sig.append(None)
    if sig[1] is None:
        return {"own": ({}, {}), "family": ({}, {}), "spans": []}   # nothing started on this day
    editions = () if family else _editions(day - dt.timedelta(days=1), day + dt.timedelta(days=1))
    key, sig = (str(folder), day), (tuple(sig), tuple((e[0], e[1]) for e in editions))
    with _lock:
        hit = _summary_days.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    rows = []
    for d in (day - dt.timedelta(days=1), day, day + dt.timedelta(days=1)):
        rows.extend(_rows(folder / f"live-{d.isoformat()}.jsonl"))
    rows.sort(key=lambda r: r["t"])
    out = _summarize(rows, day, day, editions)
    with _lock:
        if len(_summary_days) > 5000:
            _summary_days.clear()
        _summary_days[key] = (sig, out)
    return out


def _add(into, part):
    skipped, plays_ = into
    for sid, days in part[0].items():
        skipped[sid] |= set(days)
    for sid, n in part[1].items():
        plays_[sid] += n


def _result(acc):
    return {sid: sorted(days) for sid, days in acc[0].items()}, dict(acc[1])


def summary(user, start, end):
    """Skips and plays of these days: ({song id: [days skipped]}, {song id: plays}) – day by day (_day()). A person's
    account without what was one of the family's mixes (that teaches the family: family_summary())."""
    folder, fam = _folder(user), is_family(user)
    acc = (defaultdict(set), defaultdict(int))
    day = start
    while day <= end:
        _add(acc, _day(folder, day, fam)["own"])
        day += dt.timedelta(days=1)
    return _result(acc)


def _others():
    """The day folders of the accounts other than the family's."""
    from .config import slug
    from .rueckblick import PLAYS_DIR
    account = _family()[0]
    try:
        return [f for f in PLAYS_DIR.iterdir() if f.is_dir() and f.name != slug(account or "")]
    except OSError:
        return []


def family_summary(start, end):
    """The family's skips and plays: its own account's and the stretches of its mixes on the people's accounts."""
    account = _family()[0]
    if not account:
        return {}, {}
    acc = (defaultdict(set), defaultdict(int))
    folders = [(_folder(account), True)] + [(f, False) for f in _others()]
    for folder, own in folders:
        day = start
        while day <= end:
            parts = _day(folder, day, own)
            _add(acc, parts["own"] if own else parts["family"])
            day += dt.timedelta(days=1)
    return _result(acc)


def family_shift(user, start, end):
    """What changes the plays an account's taste counts on these days: {song id: -n} for a person (what was the
    family's mix), {song id: +n} for the family (its mixes on the people's accounts) – {} otherwise."""
    if is_family(user):
        folders, sign = _others(), 1
    elif _family()[0]:
        folders, sign = [_folder(user)], -1
    else:
        return {}
    out = defaultdict(int)
    for folder in folders:
        day = start
        while day <= end:
            for sid, n in _day(folder, day)["family"][1].items():
                out[sid] += sign * n
            day += dt.timedelta(days=1)
    return dict(out)


def skips(user, start, end):
    """Songs skipped live: {song id: [days]} – each song at most once a day (summary())."""
    return summary(user, start, end)[0]


def plays(user, start, end):
    """{song id: plays that arrived live} on these days."""
    return summary(user, start, end)[1]


def _spans(folder, first, last):
    out = []
    day = first
    while day <= last:
        out.extend(_day(folder, day)["spans"])
        day += dt.timedelta(days=1)
    return out


def _in(spans, sid, t):
    return any(x == sid and a - SAME_PLAY <= t <= b + 5 for x, a, b in spans)


def family_moments(since, user=None):
    """[(local time, song id)] of the family's mixes on the people's accounts since `since` (the listening clock) –
    user: only on this account."""
    out = []
    for folder in [_folder(user)] if user else _others():
        spans = _spans(folder, since.date(), dt.date.today())
        out.extend((_local(a), sid) for sid, a, _b in spans if _local(a) >= since)
    return sorted(out)


def family_events(start, end):
    """The family's mixes on the people's accounts as events ({"t", "k": "start"|"play", "id"}) – for "Next episode"."""
    out = []
    for folder in _others():
        spans = _spans(folder, start, end)
        out.extend({"t": a, "k": "start", "id": sid} for sid, a, _b in spans)
        day = start
        while day <= end:
            out.extend({"t": r["t"], "k": "play", "id": r["id"]} for r in _rows(folder / f"live-{day.isoformat()}.jsonl")
                       if r["k"] == "play" and _in(spans, r["id"], r["t"]))
            day += dt.timedelta(days=1)
    out.sort(key=lambda r: r["t"])
    return out


def status():
    """Since Tuttiphon started: the last event, how many, from which accounts."""
    with _lock:
        return {"lastEvent": _seen["at"], "events": _seen["events"], "accounts": sorted(_seen["accounts"], key=str.lower)}

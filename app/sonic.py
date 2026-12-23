"""Sound similarity for Navidrome – what the Tuttiphon plugin (navidrome-plugin/) asks for: songs that sound like a
song, an album or a band (Instant Mix, "similar songs", song and artist radio in Symfonium), similar bands, and a
path of songs from one song to another, each step sounding close to the last.

Answers come from the sound vectors of the AI sound analysis (similar.py); a song without one falls back to the radio
(similar bands of the band knowledge and genres, classify.radio_artists()) ordered by the features we measured. Songs are
Navidrome's own ids, so the plugin can hand them on as they are.

From version 0.65 on Navidrome says who asks for an Instant Mix or a radio (similar songs, a band, an album) – not with
its sonicSimilarity questions (Symfonium's smart queue by sonic analysis). Without a name Tuttiphon knows from the live
plays (listen.py) who is playing what: if the song asked about (or a song of the band or album) is playing on exactly
one account – or only one account is playing at all – it is that one. The answer is for the account's person
(_listener(), one person per account): their "All" (without the
separate worlds such as children's music and audio plays – unless the song asked for is in one of them) and dislikes,
without what they heard in the last hours or rated 1 star by hand, songs they skip or heard in the last days further
down. When that is unclear, the answer is the family's (its dislikes; without a family nobody's) – and always without
live recordings and the like (settings.excludeTitles, minDuration) and without explicit songs as soon as a person is
kid-safe, never loosened on a guess (the family's kid-safe mode too: the one asking may be its shared device). The
smart queue learns in the moment: what was skipped in the last minutes steers the next answer away from its sound (_steer()), and what was
listened to in the last half hour keeps a common thread (_anchor()), so the queue does not wander off. Songs that
follow well in tempo, key and energy and that the one listening likes come first (_polish()). And every few songs one
the account has never played comes in (_mix_new(), the person's "newEvery"). What belongs together stays together:
children's songs lead to children's songs, a Christmas song to Christmas songs (_kin()). What the one listening skips of
the songs the queue brought shapes the next ones (nextsong.py, _learned()). Instant Mix and the radios play an answer as
it comes: its songs are in an order that flows (_flow()). An answer short of the count
asked for is filled up from the songs that may come (_fill(), _top_up()) – otherwise Navidrome adds its own picks, which
know nothing of kid-safe mode and dislikes.

The plugin signs in with its own key (Settings → Navidrome, card "Navidrome plugin"): only its SHA-256 is stored
(state/plugin_key.json),
the key itself is shown once.
"""
import datetime as dt
import hashlib
import heapq
import hmac
import json
import math
import random
import re
import secrets
import threading
import time
from collections import Counter
from pathlib import Path

from . import classify, ml, nextsong, rules, similar, taste
from .config import STATE_DIR, read_text, write_atomic

KEY_FILE = STATE_DIR / "plugin_key.json"
_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_FILES = (_ROOT / "plugin" / "tuttiphon.ndp",                     # in the Docker image
                _ROOT / "navidrome-plugin" / "dist" / "tuttiphon.ndp")   # built here (tools/build-plugin.sh)
MAX_COUNT = 200        # never more songs of a path (every step looks at all songs) or similar bands …
MAX_SONGS = 500        # … and similar songs (the most Navidrome asks for: it fills up what is missing with its own picks)
RADIO_BONUS = 0.1      # a band counted as similar (band knowledge) moves up this much (artist radio)
RUN_MAX = 2            # the smart queue: after this many songs of one band in a row, other bands come first …
RUN_FACTOR = 0.2       # … (that band's scores times this)
HOUR_FACTOR = 0.85     # a band heard several times in the last hour: times this for every further song of it
# the smart queue after skips (listen.moment()) – per level: skips earlier in the last minutes / one right before the
# song playing now / two or more in a row:
STEER_AWAY = (0.2, 0.35, 0.7)      # away from the sound of the skipped songs by this much …
STEER_BACK = 0.5                   # … after two in a row also toward what was listened to on
SKIPPED_BAND = (0.7, 0.5, 0.25)    # songs of the skipped bands: scores times this
NEW_EVERY = 5          # default of a person's "newEvery": every 5th song one the account has never played (0: never)
NEW_CHOICES = (0, 3, 5)
NEW_RANGE = (4, 8)     # … as their skips say (nextsong.py): every 4th … every 8th
NEW_FLOOR = 0.2        # a never played song comes in only this similar at least (and as the weakest of the answer)
ANCHOR = 0.3           # the smart queue's common thread: the sound asked for moves this much toward …
ANCHOR_SONGS = 6       # … the mean sound of the last (up to) this many songs listened to on …
ANCHOR_SECONDS = 1800  # … in the last half hour – so one song after the other does not wander off
TODAY_FACTOR = 0.5     # a song heard earlier today (before the last HEARD_SECONDS) only comes when little else fits
RECENT_DAYS = 14       # a song heard in the last days comes further down – otherwise the same song follows a song every …
RECENT_FACTOR = 0.6    # … day: heard yesterday times this, rising to 1 after RECENT_DAYS days
POLISH = 200           # of the most similar songs, this many are put in order by how well they follow the song playing …
FLOW = 0.5             # … (tempo, key and energy as in the mixes: a hard break costs about a quarter of the score) …
LIKE = 0.15            # … and by the taste of the one listening (this much up or down)
STEP = 12              # an answer is played as it comes (Instant Mix, radio): the next song is the one of the next so many …
STEP_AHEAD = 0.02      # … that follows best – every place it comes earlier than it stood costs this much …
STEP_NEAR = 0.75       # … and only one at least this close to the score of the one whose turn it is (not a skipped band's)
_lock = threading.Lock()
_memo = {}
_seen = {"at": None, "calls": 0, "for": None, "forAt": None, "guess": False}   # the plugin's last call (settings page)
_stars = {}   # account (lower case) -> (time, song ids rated 1 star by hand) – loaded in the background (_rated_one())
STARS_AGE = 3600
FAILED_AGE = 300   # … and after this again, if it could not be worked out (Navidrome away for a moment)
_FAMILY = (None, frozenset(), {}, None)   # (view, indices to leave out, {index: factor}, me): unclear who listens
_tastes = {}  # account (lower case) -> (time, taste profile) – computed in the background (_taste_of())
_skips = {}   # account (lower case) -> (time, what its skips say, nextsong.learned()) – in the background (_learned())
_given = {}   # account (lower case) -> {song id: time} the answers brought as never played (_mix_new())
_last = threading.local()


# ---------------------------------------------------------------------------- the plugin's key

def _now():
    """Now with the time zone – the interface shows "2 min ago" in the browser's time zone."""
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _stored():
    try:
        data = json.loads(read_text(KEY_FILE))
        return data if isinstance(data, dict) and isinstance(data.get("sha256"), str) else None
    except (OSError, ValueError):
        return None


def new_key():
    """A new key for the plugin – the old one stops working. -> the key (shown once, only its hash is stored)."""
    key = "tp_" + secrets.token_urlsafe(32)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(KEY_FILE, json.dumps({"sha256": hashlib.sha256(key.encode()).hexdigest(),
                                       "at": _now()}))
    return key


def remove_key():
    KEY_FILE.unlink(missing_ok=True)


def has_key():
    """Is the plugin set up (a key created)?"""
    return _stored() is not None


def in_use():
    """Does Navidrome use the plugin? A key – and a question or a play since the start, or live plays of the last 30
    days on disk (looked up at most every 10 minutes)."""
    if not has_key():
        return False
    if _seen["at"]:
        return True
    from . import listen
    if listen.status()["lastEvent"]:
        return True
    with _lock:
        hit = _memo.get("in_use")
    if hit and 0 <= time.time() - hit[0] < 600:   # in the future: the clock was wrong then
        return hit[1]
    used = listen.played_lately(30)
    with _lock:
        _memo["in_use"] = (time.time(), used)
    return used


def check_key(key):
    """Is this the plugin's key? (constant time)"""
    stored = _stored()
    if not stored or not isinstance(key, str) or not key:
        return False
    return hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(), stored["sha256"])


def plugin_file():
    """The plugin to download (tuttiphon.ndp), or None if this installation has none."""
    return next((f for f in PLUGIN_FILES if f.is_file()), None)


def status():
    """For the settings page: is there a key, when did the plugin last ask, how many songs have a sound vector."""
    stored = _stored()
    return {"key": bool(stored), "keyAt": (stored or {}).get("at"), "lastCall": _seen["at"], "calls": _seen["calls"],
            "lastFor": _seen["for"], "lastForAt": _seen["forAt"], "lastGuess": _seen["guess"], "vectors": similar.count()}


# ---------------------------------------------------------------------------- the songs that may come

def _view(cfg, who=None, own=False):
    """The configuration as the plugin sees the library: the person listening – or, when that is unclear, the family
    (without one a stand-in without dislikes) – kid-safe as soon as any person is a child profile or has kid-safe mode
    on (the family's kid-safe mode – the default for its playlists – for the family's answers and on a guess, where
    the one asking may be the family's shared device; only a sure listener gets their own view without it).
    who: (person id, plain) from _who() – plain: a guess, without the children's music of a child profile.
    own: the person signed in to the interface (the sound journey of the song window) – kid-safe only as their own
    profile says, as everywhere in the interface. -> (configuration, person id)"""
    pid, plain = who or (None, False)
    view = pid or next((p["id"] for p in cfg.get("personen", []) if p.get("family")), None)   # the listener, else the family
    clean = any(p.get("child") or (p.get("clean") and (not p.get("family") or p["id"] == view or plain))
                for p in cfg.get("personen", []))
    personen = [dict(p) for p in cfg.get("personen", [])]
    me = next((p for p in personen if p["id"] == view), None)
    if me is None:
        me = {"id": "_sonic", "name": "", "user": ""}
        personen.append(me)
    if plain:
        me["child"] = False
    if clean and not own:
        me["clean"] = True
    return {**cfg, "personen": personen}, me["id"]


def _cfg_key(cfg):
    parts = [cfg.get("welten"), cfg.get("stile"), cfg.get("settings"),
             [(p.get("id"), p.get("family"), p.get("clean"), p.get("child"), p.get("dislikes"))
              for p in cfg.get("personen", [])]]
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _remember(kind, key, value, keep=16):
    """Into the memory of this kind – the entries of another song list go (the list is reloaded now and then)."""
    with _lock:
        box = _memo.setdefault(kind, {})
        for k in [k for k in box if k[0] != key[0]]:
            del box[k]
        if len(box) >= keep:
            box.pop(next(iter(box)))
        box[key] = value
    return value


def _recall(kind, key):
    with _lock:
        return _memo.get(kind, {}).get(key)


def _pool(cfg, lib, worlds=(), who=None, vibes=(), own=False):
    """Indices of the songs that may come: "All" for the person listening (who, own: see _view()) or the family
    (minimum rating 0) – plus the separate worlds `worlds` and the vibes hidden everywhere else `vibes` (Christmas,
    lullabies …) – those of the song asked for."""
    key = (ml.lib_key(lib), _cfg_key(cfg), tuple(sorted(worlds)), who, tuple(sorted(vibes)), own)
    hit = _recall("pool", key)
    if hit is not None:
        return hit
    view, person = _view(cfg, who, own)
    if vibes:
        view = {**view, "stile": [{**s, "excludeElsewhere": {}} if s["id"] in vibes else s for s in view["stile"]]}
    base = {"id": "_sonic", "person": person, "welt": rules.ALL, "stil": rules.ALL, "minRating": 0}
    ctx = rules.BuildContext(lib)
    ids = set(lib.match(rules.build_nsp(view, base, ctx)))
    if worlds:
        ids |= set(lib.match(rules.build_nsp(view, {**base, "welt": sorted(worlds)}, ctx)))
    return _remember("pool", key, frozenset(ids))


def _worlds_of(cfg, lib, indices):
    """The separate music worlds these songs are in."""
    out = set()
    for w in cfg["welten"]:
        if w.get("separate") and taste.excluded_ids(cfg, lib, (w["id"],)) & set(indices):
            out.add(w["id"])
    return out


def _vibe_songs(cfg, lib):
    """Vibe id -> indices of its songs hidden everywhere else (excludeElsewhere: Christmas, lullabies …)."""
    key = (ml.lib_key(lib), _cfg_key(cfg))
    hit = _recall("vibes", key)
    if hit is None:
        hit = {}
        learned = rules.vibe_titles(cfg, lib)   # titles that belong to the vibe without its keywords
        for s in cfg["stile"]:
            ex = s.get("excludeElsewhere") or {}
            block = [rule for field in ("album", "title", "genre") for rule in rules.containing(field, ex.get(field + "s"))]
            block += [{"is": {"title": t}} for t in (learned.get(s["id"], ()) if block else ())]
            if block:
                hit[s["id"]] = frozenset(lib.ids({"any": block}))
        _remember("vibes", key, hit, keep=2)
    return hit


def _vibes_of(cfg, lib, indices):
    """The vibes hidden everywhere else (Christmas, lullabies …) at least half of these songs belong to – who plays one
    wants more of them. -> (vibe ids, indices of their songs)"""
    own = set(indices)
    hits = {v: ids for v, ids in _vibe_songs(cfg, lib).items() if own and 2 * len(own & ids) >= len(own)}
    return frozenset(hits), frozenset().union(*hits.values())


def _home_of(cfg, lib, indices):
    """The songs of the separate music worlds (children's music, audio plays) at least half of these songs belong to –
    a children's song leads to children's songs, whatever else sounds like it."""
    own = set(indices)
    out = set()
    for w in cfg["welten"]:
        if w.get("separate"):
            ids = taste.excluded_ids(cfg, lib, (w["id"],))
            if own and 2 * len(own & ids) >= len(own):
                out |= ids
    return frozenset(out)


def _kin(home, theme):
    """Which songs come before all others, in this order: of the same world (_home_of()) and vibe (_vibes_of()), then of
    the same world – without a separate world those of the vibe. [index sets], empty for an ordinary song."""
    return [x for x in ((home & theme, home) if home else (theme,)) if x]


def _all_batch():
    """All sound vectors as one batch (similar.Batch) – kept until the vectors change. -> (song ids, Batch) or None"""
    stamp = similar.stamp()
    with _lock:
        hit = _memo.get("batch")
    if hit and hit[0] == stamp:
        return hit[1]
    out = similar.batch()
    with _lock:
        _memo["batch"] = (stamp, out)
    return out


def _listener(cfg, ids, user=None):
    """The person listening to one of these songs (listen.listener()) -> (person, sure, live) – the person of that
    account (one person per account; the family's on a shared device), (None, False, False) if that is unclear or the
    account's plays are not kept (listen.allowed()). live: sure, or the only account playing anything right now.
    user: the account asking, if Navidrome said it – then its person for sure, or nobody (never whoever is playing)."""
    from . import listen
    from .config import slug
    if user:
        people = [p for p in cfg.get("personen", []) if (p.get("user") or "").lower() == user.lower()]
        return (people[0], True, True) if len(people) == 1 and listen.allowed(cfg, user) else (None, False, False)
    folder, sure, live = listen.listener(ids)
    if not folder:
        return None, False, False
    people = [p for p in cfg.get("personen", []) if p.get("user") and slug(p["user"]) == folder]
    if len(people) != 1 or not listen.allowed(cfg, people[0]["user"]):
        return None, False, False   # also: two accounts whose names give the same folder name
    return people[0], sure, live


def _later(box, user, work, empty=None):
    """What work() gives for this account – worked out in the background (until then what was known before, at first
    `empty`) and again after STARS_AGE, so no answer waits for it. box: _stars, _tastes, _skips"""
    low = user.lower()
    with _lock:
        hit = box.get(low)
        load = not hit or not 0 <= time.time() - hit[0] <= STARS_AGE   # in the future: the clock was wrong then
        if load:
            box[low] = (time.time(), hit[1] if hit else empty)   # at work – not again meanwhile

    def run():
        try:
            got = work()
        except Exception:   # noqa: BLE001 – no password for the account, Navidrome gone: the answer goes without
            with _lock:
                box[low] = (time.time() - STARS_AGE + FAILED_AGE, box.get(low, (0, empty))[1])
            return
        with _lock:
            box[low] = (time.time(), got)
    if load:
        threading.Thread(target=run, daemon=True).start()
    return hit[1] if hit else empty


def _rated_one(lib, user):
    """Song ids this account rated 1 star by hand (feedback.manual_dislikes) – from the song list of the account
    (_later(): loading it takes a while)."""
    from . import feedback, stats
    if (getattr(lib, "user", None) or "").lower() == user.lower():
        return feedback.manual_dislikes(lib, user)
    return _later(_stars, user, lambda: frozenset(feedback.manual_dislikes(stats.songs_for(user, lib), user)), frozenset())


def _bands(lib):
    """Main artist -> song indices (per song list)."""
    key = (ml.lib_key(lib),)
    hit = _recall("bands", key)
    if hit is None:
        hit = {}
        for i, s in enumerate(lib.songs):
            hit.setdefault(lib._main_artist(s), []).append(i)
        _remember("bands", key, hit, keep=2)
    return hit


def _variety(lib, user, seed):
    """{index: factor} so that the smart queue does not stay with one band: Symfonium asks about every new song and
    takes the most similar – mostly of the same band. After RUN_MAX songs of the band in a row (the song asked about
    included) its songs come after the others (RUN_FACTOR); a band heard several times in the last hour comes a
    little later (HOUR_FACTOR for every further song of it)."""
    from . import listen
    index = lib.index_of()
    seq = [index[s] for s in listen.sequence(user) if s in index]
    if not seq or seq[-1] != seed:
        seq.append(seed)
    band = lib._main_artist(lib.songs[seed])
    run = 0
    for i in reversed(seq):
        if lib._main_artist(lib.songs[i]) != band:
            break
        run += 1
    members = _bands(lib)
    out = {}
    for b, n in Counter(lib._main_artist(lib.songs[i]) for i in seq).items():
        if n > 1:
            for j in members.get(b, ()):
                out[j] = HOUR_FACTOR ** (n - 1)
    if run >= RUN_MAX:
        for j in members.get(band, ()):
            out[j] = out.get(j, 1.0) * RUN_FACTOR
    return out


def _day_start():
    """Unix time of today's midnight (local time)."""
    return dt.datetime.combine(dt.date.today(), dt.time()).timestamp()


def _recent_factor(t, today):
    """Factor for a song last heard at t (Unix time; today: today's midnight): TODAY_FACTOR today, RECENT_FACTOR
    yesterday, then rising day by day to 1."""
    if t >= today:
        return TODAY_FACTOR
    days = min(RECENT_DAYS, math.ceil((today - t) / 86400))
    return RECENT_FACTOR + (1 - RECENT_FACTOR) * (days - 1) / (RECENT_DAYS - 1)


def _who(cfg, lib, ids, personal, seed=None, user=None):
    """For whom the answer is: (view, indices to leave out, {index: factor}, me) – view for _pool()/_view(): (person
    id, plain); me: {"person", "user", "sure", "live", "seed", "learned"} of the one listening, None when that is unclear (then
    the family's answer, _view()). For the person of the account asking (user) or listening to one of these song ids:
    * sure (Navidrome said who asks, or the song is playing on their account right now): their "All" and dislikes; what
      they heard in the last hours (listen.HEARD_SECONDS) or rated 1 star by hand stays out, what they skip or heard in
      the last days comes further down (feedback.factors() with "Mixes that learn" on, _recent_factor()), and for the
      songs like `seed` (the smart queue) variety between bands (_variety());
    * a guess: their dislikes, what they heard and skip – but no children's music of a child profile, no 1-stars (it
      may be someone else asking). Variety, steering, the common thread and never played songs only if their account
      is the only one playing anything (live): then it is nearly always the smart queue asking about the next song
      before its "now playing" arrived.
    _FAMILY if not asked or unclear."""
    _last.person, _last.guess = None, False
    person, sure, live = _listener(cfg, ids, user) if personal else (None, False, False)
    if not person:
        fam = next((p for p in cfg.get("personen", []) if p.get("family")), None)
        _last.person = (fam.get("name") or fam["id"]) if fam else None   # the family's answer
        return _FAMILY
    from . import feedback, listen
    _last.person, _last.guess = person.get("name") or person["id"], not sure
    user = person["user"]
    index = lib.index_of()
    last = listen.last_heard(user, RECENT_DAYS * 86400)
    heard = {s for s, t in last.items() if t >= time.time() - listen.HEARD_SECONDS}
    out = heard | (set(_rated_one(lib, user)) if sure else set())
    leave = frozenset(index[s] for s in out if s in index)
    factor = {}
    if cfg["settings"].get("mixLearn", True):
        factor = {index[s]: f for s, f in feedback.factors(user).items() if s in index}
    today = _day_start()
    for s, t in last.items():   # heard earlier today or in the last days
        if s in index and s not in out:
            factor[index[s]] = factor.get(index[s], 1.0) * _recent_factor(t, today)
    if seed is not None and live:
        for j, f in _variety(lib, user, seed).items():
            factor[j] = factor.get(j, 1.0) * f
    me = {"person": person, "user": user, "sure": sure, "live": live,
          "seed": lib.songs[seed]["id"] if seed is not None else None, "learned": _learned(cfg, user) if live else {}}
    return (person["id"], not sure), leave, factor, me


def _taste_of(cfg, lib, person):
    """What the one listening likes (taste.for_person()) – in the background (_later()), their song list may have to be
    loaded."""
    return _later(_tastes, person["user"], lambda: taste.for_person(cfg, lib, person))


def _learned(cfg, user):
    """What the account's skips say about the songs the smart queue brought (nextsong.learned(), in the background);
    {} while unknown and with "Mixes that learn" off."""
    if not cfg["settings"].get("mixLearn", True):
        return {}
    return _later(_skips, user, lambda: nextsong.learned(user), {})


def received(cfg):
    """For the settings page: how many of the songs the queue brought were not skipped – [{"name", "songs", "heard"}] of
    the people with enough of them (heard: share 0 … 1)."""
    out = []
    for p in cfg.get("personen", []):
        got = _learned(cfg, p["user"]) if p.get("user") else {}
        if got.get("songs", 0) >= nextsong.MIN_SONGS:
            out.append({"name": p.get("name") or p["id"], "songs": got["songs"],
                        "heard": round(1 - got["skipped"] / got["songs"], 3)})
    return out


def _polish(cfg, lib, i, scored, me):
    """The smart queue: the POLISH most similar songs put in order once more – by how well they follow song i (tempo, key
    and energy, mixer.transition_cost(); what is not known counts as the middle) and by the taste of the one listening
    compared with the others among them (_taste_of()), each as much as their skips say (_learned()).
    me["fit"]: {index: (transition, taste)} of these songs, for nextsong.note()."""
    from . import mixer
    top = scored[:POLISH]
    feats = classify.song_features(lib)
    own = (i, feats.get(i) or {})
    like = taste.matcher(_taste_of(cfg, lib, me["person"]), lib)
    liked = [like(j) for j, _sc in top] if like else []
    middle = sum(liked) / len(liked) if liked else 0.0
    skips = me["learned"]
    flow, weight = min(0.9, FLOW * skips.get("flow", 1)), LIKE * skips.get("like", 1)
    out, me["fit"] = [], {}
    for k, (j, sc) in enumerate(top):
        cost = mixer.transition_cost(own, (j, feats.get(j) or {}))
        fits = max(-1.0, min(1.0, 2 * (liked[k] - middle))) if liked else None
        me["fit"][j] = (cost, fits)
        out.append((j, sc * (1 - flow * cost) * (1 + weight * (fits or 0)) if sc > 0 else sc))
    out.sort(key=lambda x: -x[1])
    return out + scored[POLISH:]


def _favour(scored, factor):
    """Scores times the person's factors (skipped songs < 1), best first again."""
    if not factor:
        return scored
    return sorted(((i, sc * factor.get(i, 1.0)) for i, sc in scored), key=lambda x: -x[1])


def _steer(lib, idx, user, vec, seed_id=None):
    """The smart queue after skips (listen.moment()): away from the sound of what was skipped in the last minutes – after
    two skips in a row clearly, and toward the songs listened to on – and the skipped bands further down. seed_id: the
    song asked about (if it has not arrived as playing yet, the song before it counts as ended).
    -> (unit vector, {index: factor})"""
    from . import listen
    m = listen.moment(user, next_id=seed_id)
    if not m["skipped"]:
        return vec, {}
    level = min(m["streak"], 2)
    index = lib.index_of()

    def sound(ids):
        return [v for v in (_sound(lib, idx, index[s]) for s in ids[-3:] if s in index) if v is not None]
    away = similar.mean_unit(sound(m["skipped"]))
    if vec is not None and away is not None:
        mix = [x - STEER_AWAY[level] * a for x, a in zip(vec, away)]
        back = similar.mean_unit(sound(m["kept"])) if level == 2 else None
        if back is not None:
            mix = [x + STEER_BACK * b for x, b in zip(mix, back)]
        vec = similar.unit(mix) or vec
    members = _bands(lib)
    factor = {}
    for band in {lib._main_artist(lib.songs[index[s]]) for s in m["skipped"] if s in index}:
        for j in members.get(band, ()):
            factor[j] = SKIPPED_BAND[level]
    return vec, factor


def _anchor(lib, idx, user, vec, seed_id=None):
    """The smart queue's common thread: the sound asked for moves a little (ANCHOR) toward the mean sound of the songs
    the account listened to on in the last half hour (the last ANCHOR_SONGS) – one song after the other otherwise
    wanders off (from quiet acoustic songs to metal within an hour). -> unit vector"""
    from . import listen
    if vec is None:
        return vec
    index = lib.index_of()
    kept = [s for s in listen.moment(user, ANCHOR_SECONDS, next_id=seed_id)["kept"] if s != seed_id and s in index]
    centre = similar.mean_unit([v for v in (_sound(lib, idx, index[s]) for s in kept[-ANCHOR_SONGS:]) if v is not None])
    if centre is None:
        return vec
    return similar.unit([x + ANCHOR * c for x, c in zip(vec, centre)]) or vec


def _played(user):
    """Song ids this account has played – counted by Tuttiphon (rueckblick.played_ever()) or live in the last two days.
    Empty if nothing is known about the account (then nothing counts as never played)."""
    from . import listen, rueckblick
    ever = rueckblick.played_ever(user)
    return ever | listen.heard(user, 2 * 86400) if ever else frozenset()


def _since_new(user, seed_id=None):
    """Songs the account played since the last one an answer brought as never played (the song playing now included –
    seed_id: the song asked about, also when its "now playing" has not arrived yet)."""
    from . import listen
    seq = listen.sequence(user)
    if seed_id and (not seq or seq[-1] != seed_id):
        seq.append(seed_id)
    with _lock:
        given = dict(_given.get(user.lower(), {}))
    for k, sid in enumerate(reversed(seq)):
        if sid in given:
            return k
    return len(seq)


def _monotone(out):
    """Similarities that never rise along the answer – the order holds even where a player sorts by them."""
    res, top = [], None
    for i, sc in out:
        if top is not None and sc >= top:
            sc = max(0.0, round(top - 0.0001, 4))
        res.append((i, sc))
        top = sc
    return res


def _new_places(me, count):
    """The places of an answer of `count` songs where one the account has never played belongs – every n-th (the person's
    "newEvery", NEW_EVERY by default), counted on from the last one brought; none when that is unknown or not wanted."""
    if not me or not me["live"]:
        return range(0)
    every = me["person"].get("newEvery", NEW_EVERY)
    if not every or not _played(me["user"]):
        return range(0)
    if every == NEW_EVERY:   # "now and then": a little more or less often, as their skips say
        every = max(NEW_RANGE[0], min(NEW_RANGE[1], round(every * me.get("learned", {}).get("new", 1))))
    return range(max(0, every - 1 - _since_new(me["user"], me.get("seed"))), count, every)


def _mix_new(lib, out, ranked, me, seeds=()):
    """Every n-th song of the answer one the account has never played (_new_places(); only for the one listening for sure
    or the only account playing) – the most similar of them, counted on from the last one brought, so the smart queue
    (which takes the first song of each answer) gets one every n songs (one overdue comes first). It takes
    the place and the similarity of the song it pushes on, the songs after it keep theirs; only one as similar as the
    weakest song of the answer and at least NEW_FLOOR comes in – none rather than one that sounds like something else.
    out: the answer, ranked: all candidates best first. Without anything known about the account the answer stays as
    it is."""
    places = _new_places(me, len(out))
    if not places:
        return out
    played = _played(me["user"])
    songs = lib.songs
    taken = {i for i, _sc in out} | set(seeds)
    seen = _Seen()
    for i in taken:
        seen.add(songs[i])
    floor = max(NEW_FLOOR, min(sc for _i, sc in out))
    fresh = (x for x in ranked if x[1] >= floor and x[0] not in taken and songs[x[0]]["id"] not in played)
    out, given, changed = list(out), [], False
    for pos in places:
        if songs[out[pos][0]]["id"] not in played:
            given.append(songs[out[pos][0]]["id"])
            continue
        pick = next((x for x in fresh if seen.add(songs[x[0]])), None)
        if pick is None:
            break
        out.insert(pos, (pick[0], out[pos][1]))   # with the similarity of the song it pushes on
        out.pop()
        given.append(songs[pick[0]]["id"])
        changed = True
    given += [songs[i]["id"] for i, _sc in out if songs[i]["id"] not in played and songs[i]["id"] not in given]
    if given:   # every never played song of the answer: whichever the player takes, the count starts again after it
        now = time.time()
        with _lock:
            box = _given.setdefault(me["user"].lower(), {})
            box.update((sid, now) for sid in given)
            for sid in list(box)[:-500]:
                del box[sid]
    return _monotone(out) if changed else out


def _closest(lib, vec, allowed, exclude=frozenset()):
    """[(index, score)] of the allowed songs with a vector, by closeness to the unit vector vec, best first."""
    got = _all_batch()
    if not got or vec is None:
        return []
    sids, b = got
    index = lib.index_of()
    scored = []
    for sid, sc in zip(sids, b.closeness(vec)):
        i = index.get(sid)
        if i is not None and i in allowed and i not in exclude:
            scored.append((i, sc))
    scored.sort(key=lambda x: -x[1])
    return scored


def _albums(lib):
    """Album id -> song indices (per song list)."""
    key = (ml.lib_key(lib),)
    hit = _recall("albums", key)
    if hit is None:
        hit = {}
        for i, s in enumerate(lib.songs):
            hit.setdefault(s.get("albumId"), []).append(i)
        _remember("albums", key, hit, keep=2)
    return hit


def _sound(lib, idx, i):
    """The sound of song i as a unit vector: its own – or, while the AI has not analysed it yet, the mean sound of its
    album, otherwise of its band. None without anything."""
    if idx is None:
        return None
    own = idx.centered(i)
    if own is not None:
        return similar.unit(own)
    album = [v for v in (idx.centered(j) for j in _albums(lib).get(lib.songs[i].get("albumId"), ()) if j != i)
             if v is not None]
    if album:
        return similar.mean_unit(album)
    return idx.centroid(lib._main_artist(lib.songs[i]))


_PAREN = re.compile(r"\s*[\(\[](?![^\)\]]*\d)[^\)\]]*[\)\]]")   # “(Remastered)”, “[Live]” – not “(Part 2)”, “(2011)”


class _Seen:
    """Every recording once: the same title and band with about the same length (± 4 s) is the same recording –
    “Song (Remastered)” and “Song”; “Intro” of two albums or “Teil 1”/“Teil 2” are not."""

    def __init__(self):
        self.lengths = {}

    def add(self, s):
        """-> False if this recording was taken already."""
        key = (_PAREN.sub("", (s.get("title") or "").lower()).strip(), (s.get("artist") or "").lower())
        d = s.get("duration") or 0
        known = self.lengths.setdefault(key, [])
        if any(not d or not x or abs(d - x) <= 4 for x in known):
            return False
        known.append(d)
        return True


def _diverse(lib, scored, count, seeds=(), seed_share=0.25, own=None, exclude=frozenset()):
    """The best `count` of scored [(index, score)] – at most a few per band (the seed bands a bit more; `own`: this
    band up to a third), every recording once, none of the seeds or `exclude`."""
    songs = lib.songs
    seed_artists = {lib._main_artist(songs[i]) for i in seeds}
    seen = _Seen()
    for i in seeds:
        seen.add(songs[i])
    per = Counter()
    cap_other = max(2, count // 12)
    cap_seed = max(cap_other, round(count * seed_share))
    cap_own = max(2, count // 3)
    out, leave = [], {*seeds, *exclude}
    for i, sc in scored:
        if i in leave:
            continue
        s = songs[i]
        a = lib._main_artist(s)
        cap = cap_own if a == own else cap_seed if a in seed_artists else cap_other
        if per[a] >= cap or not seen.add(s):
            continue
        per[a] += 1
        out.append((i, max(0.0, min(1.0, round(sc, 4)))))
        if len(out) >= count:
            break
    return out


def _fill(lib, out, scored, count, seeds=()):
    """An answer short of `count` (few bands, little sound) filled up from scored [(index, score)] without the limit
    per band – they are the songs that may come for the one listening (kid-safe, dislikes), every recording once, none
    more similar than the one before. Otherwise Navidrome fills up with its own picks, which know none of that."""
    if len(out) >= count:
        return out
    songs = lib.songs
    have = {i for i, _sc in out} | set(seeds)
    seen = _Seen()
    for i in have:
        seen.add(songs[i])
    out = list(out)
    low = out[-1][1] if out else 1.0
    for i, sc in scored:
        if len(out) >= count:
            break
        if i in have or not seen.add(songs[i]):
            continue
        have.add(i)
        low = min(low, max(0.0, min(1.0, round(sc, 4))))
        out.append((i, low))
    return out


def _guarded(cfg, who):
    """Does the person the answer is for (_view()) have anything to be kept from – kid-safe mode, a child profile, dislikes?"""
    view, person = _view(cfg, who)
    p = next(p for p in view["personen"] if p["id"] == person)
    return bool(p.get("clean") or p.get("child") or any((p.get("dislikes") or {}).values()))


def _top_up(cfg, lib, out, who, i, allowed, exclude, factor, count, kin=()):
    """An answer to the plugin still short of `count` after _fill() – song i has no sound yet and its band is unknown –
    takes other songs that may come, those of kin (_kin()) first, ordered by what is measured (classify.rank_like()), a
    few per band where possible, with the lowest similarity. Only for someone to be kept from something (_guarded()): Navidrome's own picks would not
    know that. Otherwise it stays short – Navidrome's other agents may know the band."""
    if len(out) >= count or not _guarded(cfg, who):
        return out
    have = {j for j, _sc in out} | {i} | set(exclude)
    rest = classify.rank_like(lib, i, [j for j in allowed if j not in have], random.Random(lib.songs[i]["id"]))
    rest = [(j, 0.01) for j, _sc in _favour([(j, 1 - k / len(rest)) for k, j in enumerate(rest)], factor)]
    more = _pick(lib, rest, count - len(out), kin, seeds=[i, *(j for j, _sc in out)])
    return _fill(lib, out + more, rest, count, seeds=[i])


def _near(scored, kin):
    """Only the songs of kin (_kin()) – everything for an ordinary song."""
    return [x for x in scored if any(x[0] in part for part in kin)] if kin else scored


def _pick(lib, scored, count, kin=(), seeds=(), **limits):
    """_diverse() – with kin (_kin()) its songs first, as far as they reach: with few bands (children's music) more songs
    of each, the others only after them."""
    out = []
    for part in kin:
        near = [x for x in scored if x[0] in part]
        done = [*seeds, *(i for i, _sc in out)]
        got = _diverse(lib, near, count - len(out), seeds=done, **limits) if len(out) < count else []
        out += _fill(lib, got, near, count - len(out), seeds=done) if len(out) < count else []
    if len(out) < count:
        out += _diverse(lib, scored, count - len(out), seeds=[*seeds, *(i for i, _sc in out)], **limits)
    return out


def _flow(lib, out, kin=(), keep=()):
    """The answer in an order to listen to – Instant Mix and the radios play it as it comes: after the first song (the
    smart queue takes it) always the one of the next STEP songs that follows the last one best (mixer.transition_cost():
    sound, tempo, key, energy), not the same band twice in a row where possible. So the nearest songs still come early,
    the songs of kin (_kin()) before the others, and those at the places `keep` (never played ones) stay there.
    The similarities fall along the answer (_monotone())."""
    if len(out) < 3:
        return _monotone(out)
    from . import mixer
    feats, idx = classify.song_features(lib), similar.index(lib)
    songs = [i for i, _sc in out]
    rank, score = {i: k for k, i in enumerate(songs)}, dict(out)
    info = {i: (i, feats.get(i) or {}) for i in songs}
    band = {i: lib._main_artist(lib.songs[i]) for i in songs}
    part = {i: next((n for n, ids in enumerate(kin) if i in ids), len(kin)) for i in songs}
    stay = {k: songs[k] for k in (0, *keep) if k < len(songs)}
    left = [i for i in songs if i not in stay.values()]

    def cost(i, last, after):
        c = mixer.transition_cost(info[last], info[i], idx)
        if after is not None:   # between two songs: also how well that one follows
            c = (c + mixer.transition_cost(info[i], info[after], idx)) / 2
        return c + STEP_AHEAD * rank[i]
    order = []
    for k in range(len(songs)):
        if k in stay:
            order.append(stay[k])
            continue
        last, after = order[-1], stay.get(k + 1)
        near = [i for i in left[:STEP] if part[i] == part[left[0]] and score[i] >= STEP_NEAR * score[left[0]]]
        near = [i for i in near if band[i] not in (band[last], band.get(after))] \
            or [i for i in near if band[i] != band[last]] or near
        order.append(min(near, key=lambda i: cost(i, last, after)))
        left.remove(order[-1])
    return _monotone(list(zip(order, sorted((sc for _i, sc in out), reverse=True))))


def _radio(lib, i, allowed, exclude, count, below=0.5):
    """Without any sound: songs of the band and similar bands (radio) ordered by how much they sound like song i
    (our features). Scores fall from `below` – always under the real ones they follow – over `count` places."""
    artist = lib._main_artist(lib.songs[i])
    bands = set(classify.radio_artists([artist], lib, limit=25))
    cands = [j for j in allowed if j not in exclude and lib._main_artist(lib.songs[j]) in bands]
    ranked = classify.rank_like(lib, i, cands, random.Random(lib.songs[i]["id"]))
    top = max(0.05, min(0.5, below - 0.01))
    return [(j, max(0.01, top - (top - 0.01) * k / max(1, count))) for k, j in enumerate(ranked)]


def _clamp(count, default=50, top=MAX_COUNT):
    try:
        return max(1, min(top, int(count)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------- answers

def similar_songs(cfg, lib, song_id, count=50, personal=False, user=None):
    """Songs that sound like this one (Instant Mix, song radio, the smart queue): [(index, similarity 0–1)], most
    similar first. personal: a question of the plugin – for the person of the account asking (user, if Navidrome said it)
    or listening to it, if that is clear (_who()), and filled up for someone to be kept from something (_top_up())."""
    count = _clamp(count, top=MAX_SONGS)
    i = lib.index_of().get(song_id)
    if i is None:
        return []
    pid, leave, factor, me = _who(cfg, lib, {song_id}, personal, seed=i, user=user)
    vibes, theme = _vibes_of(cfg, lib, [i])
    home = _home_of(cfg, lib, [i])
    allowed = _pool(cfg, lib, _worlds_of(cfg, lib, [i]), pid, vibes)
    key = (ml.lib_key(lib), _cfg_key(cfg), similar.stamp(), song_id, count, personal)
    if pid is None:
        hit = _recall("similar", key)
        if hit is not None:
            return hit
    idx = similar.index(lib)
    vec = _sound(lib, idx, i)
    if me and me["live"]:   # the smart queue: a common thread, and somewhere else after a skip just now
        vec = _anchor(lib, idx, me["user"], vec, song_id)
        vec, away = _steer(lib, idx, me["user"], vec, song_id)
        factor = {**factor, **{j: factor.get(j, 1.0) * f for j, f in away.items()}}
        from . import listen
        if theme and listen.moment(me["user"], next_id=song_id)["streak"] >= 2:
            theme = frozenset()   # two Christmas songs skipped in a row: enough of them (children's music stays it)
    kin = _kin(home, theme)
    scored = _favour(_closest(lib, vec, allowed, exclude={i} | leave), factor)
    if me and me["live"]:
        scored = _polish(cfg, lib, i, scored, me)
    out = _pick(lib, scored, count, kin, seeds=[i])
    if len(out) < count:   # no sound at all, or too few near ones: the radio fills up – below the real ones
        have = {j for j, _sc in out} | {i} | leave
        low = out[-1][1] if out else 0.5
        radio = _favour(_radio(lib, i, allowed, have, count, below=low), factor)
        out = _pick(lib, out + radio, count, kin, seeds=[i])
        scored = scored + radio
    keep = _new_places(me, len(out))
    out = _fill(lib, _mix_new(lib, out, _near(scored, kin), me, seeds=[i]), scored, count, seeds=[i])
    if personal:
        out = _top_up(cfg, lib, out, pid, i, allowed, leave, factor, count, kin)
    out = _flow(lib, out, kin, keep)
    if me and me["live"]:
        played = _played(me["user"])
        nextsong.note(me["user"], song_id, [(lib.songs[j]["id"], *me["fit"].get(j, (0.5, None)),
                                             bool(played) and lib.songs[j]["id"] not in played) for j, _sc in out[:nextsong.TOP]])
    return out if pid else _remember("similar", key, out, keep=256)


def _artist_songs(lib, name=None, artist_id=None):
    """Songs of a band – by Navidrome's artist id or its name, as main artist, among the artists or as album artist
    (Navidrome asks for every artist, also one who only takes part) – and the band as Tuttiphon counts it: the artist
    itself where it is the main artist of some of them, otherwise the main artist of most. -> (indices, band name)"""
    songs = lib.songs
    low = (name or "").lower()
    ids = lib.artist_ids(all=True)

    def hit(s):
        people = (s.get("artists") or []) + (s.get("albumArtists") or [])
        if artist_id and (s.get("artistId") == artist_id or any(a.get("id") == artist_id for a in people)):
            return True
        return bool(low) and ((lib._main_artist(s) or "").lower() == low or any((a.get("name") or "").lower() == low
                                                                               for a in people))
    found = [i for i, s in enumerate(songs) if hit(s)]
    if not found:
        return [], name
    mains = Counter(lib._main_artist(songs[i]) for i in found)
    for a in mains:
        if (low and (a or "").lower() == low) or (artist_id and ids.get(a) == artist_id):
            return found, a
    return found, mains.most_common(1)[0][0]


def songs_like_artist(cfg, lib, name=None, artist_id=None, count=50, exclude=frozenset(), personal=False, who=None,
                      user=None):
    """Artist radio: songs that sound like the band – its own (up to a third), of bands that sound like it and of
    those counted as similar by the band knowledge (they move up by RADIO_BONUS); without
    vectors the radio's bands, shuffled by the day. personal, user: as in similar_songs(); who: what _who() gave already."""
    count = _clamp(count, top=MAX_SONGS)
    own, artist = _artist_songs(lib, name, artist_id)
    if not own:
        return []
    pid, leave, factor, me = who or _who(cfg, lib, {lib.songs[i]["id"] for i in own}, personal, user=user)
    exclude = set(exclude) | leave
    vibes, theme = _vibes_of(cfg, lib, own)
    kin = _kin(_home_of(cfg, lib, own), theme)
    allowed = _pool(cfg, lib, _worlds_of(cfg, lib, own), pid, vibes)
    bands = set(classify.radio_artists([artist], lib, limit=25))
    idx = similar.index(lib)
    centre = idx.centroid(artist) if idx is not None else None
    if centre is not None:
        scored = _favour(_closest(lib, centre, allowed, exclude), factor)
        ranked = sorted(scored, key=lambda x: -(x[1] + (RADIO_BONUS if lib._main_artist(lib.songs[x[0]]) in bands else 0)))
        out = _pick(lib, ranked, count, kin, own=artist)
        keep = _new_places(me, len(out))
        out = _fill(lib, _mix_new(lib, out, _near(ranked, kin), me), ranked, count)
        if personal:
            out = _top_up(cfg, lib, out, pid, own[0], allowed, exclude, factor, count, kin)
        return _flow(lib, out, kin, keep)
    rnd = random.Random(f"{artist}|{dt.date.today()}")
    cands = [i for i in allowed if i not in exclude and lib._main_artist(lib.songs[i]) in bands]
    rnd.shuffle(cands)
    scored = _favour([(i, max(0.01, 0.5 - 0.49 * k / count)) for k, i in enumerate(cands)], factor)
    out = _diverse(lib, scored, count, own=artist)
    keep = _new_places(me, len(out))
    out = _fill(lib, _mix_new(lib, out, scored, me), scored, count)
    if personal:
        out = _top_up(cfg, lib, out, pid, own[0], allowed, exclude, factor, count, kin)
    return _flow(lib, out, kin, keep)


def songs_like_album(cfg, lib, album_id=None, name=None, artist=None, count=50, personal=False, user=None):
    """Songs that sound like an album (its mean sound) – never from the album itself. personal, user: as in
    similar_songs()."""
    count = _clamp(count, top=MAX_SONGS)
    songs = lib.songs
    own = list(_albums(lib).get(album_id, ())) if album_id else []
    if not own and name:
        own = [i for i, s in enumerate(songs) if (s.get("album") or "").lower() == name.lower()
               and (not artist or artist.lower() in ((s.get("displayAlbumArtist") or s.get("artist") or "").lower()))]
    if not own:
        return []
    who = _who(cfg, lib, {songs[i]["id"] for i in own}, personal, user=user)
    pid, leave, factor, me = who
    vibes, theme = _vibes_of(cfg, lib, own)
    kin = _kin(_home_of(cfg, lib, own), theme)
    allowed = _pool(cfg, lib, _worlds_of(cfg, lib, own), pid, vibes)
    idx = similar.index(lib)
    vec = similar.mean_unit([v for v in (idx.centered(i) for i in own) if v is not None]) if idx is not None else None
    if vec is None and idx is not None:
        vec = idx.centroid(lib._main_artist(songs[own[0]]))
    if vec is not None:
        scored = _favour(_closest(lib, vec, allowed, exclude=set(own) | leave), factor)
        out = _pick(lib, scored, count, kin, seeds=own)
        keep = _new_places(me, len(out))
        out = _fill(lib, _mix_new(lib, out, _near(scored, kin), me, seeds=own), scored, count, seeds=own)
        if personal:
            out = _top_up(cfg, lib, out, pid, own[0], allowed, set(own) | leave, factor, count, kin)
        return _flow(lib, out, kin, keep)
    return songs_like_artist(cfg, lib, name=lib._main_artist(songs[own[0]]), count=count, exclude=set(own),
                             personal=personal, who=who)


def similar_artists(cfg, lib, name=None, artist_id=None, limit=20):
    """Bands that sound like this one or count as similar (radio): [(name, Navidrome's artist id or None)] – only
    bands with songs that may come for this band (separate worlds only for a band of them, kid-safe as the rest),
    never the band itself."""
    limit = _clamp(limit, 20)
    own, artist = _artist_songs(lib, name, artist_id)
    if not own:
        return []
    allowed = _pool(cfg, lib, _worlds_of(cfg, lib, own))
    present = {lib._main_artist(lib.songs[i]) for i in allowed}
    ids = lib.artist_ids(all=True)
    out = [a for a in classify.radio_artists([artist], lib, limit=limit * 3) if a != artist and a in present]
    return [(a, ids.get(a)) for a in out[:limit]]


def path(cfg, lib, start_id, end_id, count=25, who=None):
    """A path from one song to another: `count` songs (with both ends), each step sounding close to the last – at
    every step the song nearest to the point between the two sounds, at most a few per band. Songs without a vector
    of their own take the sound of their album or band; without any sound: the first half from the similar songs of
    the start, the second from those of the end. who: the person signed in to the interface (the sound journey of the
    song window: their dislikes and kid-safe mode, _view() own) – without one the plugin's view of the family.
    [(index, similarity to that point)]"""
    count = max(2, _clamp(count, 25))
    index = lib.index_of()
    a, b = index.get(start_id), index.get(end_id)
    if a is None or b is None:
        return []
    allowed = _pool(cfg, lib, _worlds_of(cfg, lib, [a, b]), (who, False) if who else None,
                    _vibes_of(cfg, lib, [a, b])[0], own=bool(who))

    def like(song_id, n):   # what sounds like a song – for a person only what they may hear
        return [x for x in similar_songs(cfg, lib, song_id, n) if not who or x[0] in allowed]
    if a == b:   # from a song to itself: the song and what sounds like it
        return [(a, 1.0)] + like(start_id, count - 1)
    idx = similar.index(lib)
    va, vb = _sound(lib, idx, a), _sound(lib, idx, b)
    got = _all_batch()
    if va is None or vb is None or not got:
        first = like(start_id, count)
        last = like(end_id, count)
        middle, used = [], {a, b}
        for k in range(count - 2):
            pool = first if k < (count - 2 + 1) // 2 else last
            pick = next(((j, sc) for j, sc in (pool if pool is first else reversed(pool)) if j not in used), None)
            if pick is None:
                continue
            used.add(pick[0])
            middle.append(pick)
        return [(a, 1.0)] + middle + [(b, 1.0)]
    sids, batch = got
    rows = [(index.get(sid), k) for k, sid in enumerate(sids)]
    rows = [(i, k) for i, k in rows if i is not None and i in allowed]
    used = {a, b}
    seen = _Seen()
    seen.add(lib.songs[a])
    seen.add(lib.songs[b])
    per = Counter()
    cap = max(2, round(count / 8))
    out = [(a, 1.0)]

    def first_free(cands):
        for i, k in cands:
            band = lib._main_artist(lib.songs[i])
            if i in used or per[band] >= cap or not seen.add(lib.songs[i]):
                continue
            return i, k, band
        return None
    for step in range(1, count - 1):
        t = step / (count - 1)
        target = similar.unit([(1 - t) * x + t * y for x, y in zip(va, vb)])
        if target is None:
            continue
        scores = batch.closeness(target)
        near = heapq.nlargest(64, rows, key=lambda r: scores[r[1]])   # nearly always the pick is among these …
        pick = first_free(near) or first_free(sorted(rows, key=lambda r: -scores[r[1]]))   # … the whole list only if not
        if pick:
            i, k, band = pick
            used.add(i)
            per[band] += 1
            out.append((i, max(0.0, min(1.0, round(scores[k], 4)))))
    out.append((b, 1.0))
    return out


# ---------------------------------------------------------------------------- a mix from examples

EXAMPLE_SONGS = 300     # a mix from examples: the songs of the mix closest to each example may come …
EXAMPLE_SHARE = 4       # … in a small music world at most a quarter of its songs per example …
EXAMPLE_MIN = 50        # … but at least this many
EXAMPLE_WEIGHT = (1.4, 0.6)   # the closest to an example come this much more often, the last of its songs less often
EXAMPLE_MARGIN = 0.1    # "but not like these": a song that sounds about as much (up to this much less) like one of them
#                         as like its nearest example stays out
EXAMPLE_BANDS = 10      # an example without any sound: its band and this many similar bands (radio)


def example_song(lib, ref):
    """Index of an example ({"id", "title", "artist"}) in the song list – by its id, otherwise (retagged, replaced) by band
    and title: the very same title first, then another version of the song (live, remix). None when it is gone."""
    i = lib.index_of().get(ref.get("id"))
    if i is not None:
        return i
    title, artist = rules._title_key(ref.get("title")), (ref.get("artist") or "").lower()
    if not title:
        return None
    hits = [j for j, s in enumerate(lib.songs) if artist in ((s.get("artist") or "").lower(),
                                                             (lib._main_artist(s) or "").lower())
            and rules._title_key(s.get("title")) == title]
    same = ref["title"].strip().lower()
    return min(hits, key=lambda j: lib.songs[j]["title"].strip().lower() != same, default=None)


def examples(lib, ids, ex):
    """A mix from examples (playlist "examples": {"like": [song], "unlike": [song]}): the songs among ids that sound like
    the examples -> {index: weight}. Every example brings its own closest songs – so a close-knit example (one band's
    sound) does not crowd out a broad one –, the closest more often (EXAMPLE_WEIGHT). A song that sounds about as much
    like one of the "unlike" songs as like its nearest example stays out (EXAMPLE_MARGIN). An example without any sound
    (neither the song nor its album or band analysed): the songs of its band and of similar bands."""
    ids = ids if isinstance(ids, frozenset) else frozenset(ids)
    key = (ml.songs_key(lib), similar.stamp(), json.dumps(ex, sort_keys=True, ensure_ascii=False), hash(ids))
    hit = _recall("examples", key)
    if hit is not None:
        return hit
    like = [i for i in (example_song(lib, r) for r in ex.get("like", [])) if i is not None]
    unlike = [i for i in (example_song(lib, r) for r in ex.get("unlike", [])) if i is not None]
    k = max(EXAMPLE_MIN, min(EXAMPLE_SONGS, len(ids) // EXAMPLE_SHARE))
    hi, lo = EXAMPLE_WEIGHT
    idx, got = similar.index(lib), _all_batch()
    rows = None
    if idx is not None and got:
        index = lib.index_of()
        sids, batch = got
        rows = [index.get(sid) for sid in sids]   # row of the batch -> song index (None: not in this list)
    out, pos, neg, near = {}, None, None, []
    for i in like:
        vec = _sound(lib, idx, i) if rows else None
        if vec is None:   # nothing to compare with: its band and similar bands
            bands = set(classify.radio_artists([lib._main_artist(lib.songs[i])], lib, limit=EXAMPLE_BANDS))
            for j in ids:
                if lib._main_artist(lib.songs[j]) in bands:
                    out[j] = max(out.get(j, 0.0), 1.0)
            continue
        close = batch.closeness(vec)
        pos = close if pos is None else list(map(max, pos, close))
        best = heapq.nlargest(k, ((sc, r) for r, (j, sc) in enumerate(zip(rows, close)) if j in ids))
        near.append(best)
    for i in unlike:
        vec = _sound(lib, idx, i) if rows else None
        if vec is not None:
            close = batch.closeness(vec)
            neg = close if neg is None else list(map(max, neg, close))
    for best in near:
        for rank, (_sc, r) in enumerate(best):
            if neg is not None and neg[r] > pos[r] - EXAMPLE_MARGIN:
                continue
            j = rows[r]
            out[j] = max(out.get(j, 0.0), hi - (hi - lo) * rank / max(1, k - 1))
    for i in unlike:
        out.pop(i, None)
    return _remember("examples", key, out)


def as_songs(lib, scored):
    """[(index, similarity)] -> what the plugin hands to Navidrome."""
    out = []
    for i, sc in scored:
        s = lib.songs[i]
        out.append({"id": s["id"], "title": s.get("title") or "", "artist": lib._main_artist(s) or s.get("artist") or "",
                    "album": s.get("album") or "", "durationMs": int((s.get("duration") or 0) * 1000),
                    "similarity": sc})
    return out


def answer(cfg, lib, what, query):
    """One request of the plugin: what = similar | artist | album | artists | path; query "user": the account asking, if
    Navidrome said it. -> JSON-able dict"""
    started = time.time()
    with _lock:   # for the settings page: the last question (plays do not count here)
        _seen["at"] = _now()
        _seen["calls"] += 1
    _last.person = None
    if what == "similar":
        out = {"songs": as_songs(lib, similar_songs(cfg, lib, query.get("id", ""), query.get("count", 50), personal=True,
                                                    user=query.get("user")))}
    elif what == "artist":
        out = {"songs": as_songs(lib, songs_like_artist(cfg, lib, query.get("name"), query.get("id"), query.get("count", 50),
                                                        personal=True, user=query.get("user")))}
    elif what == "album":
        out = {"songs": as_songs(lib, songs_like_album(cfg, lib, query.get("id"), query.get("name"), query.get("artist"),
                                                       query.get("count", 50), personal=True, user=query.get("user")))}
    elif what == "artists":
        out = {"artists": [{"name": n, "id": a or ""} for n, a in similar_artists(cfg, lib, query.get("name"), query.get("id"),
                                                                                  query.get("count", 20))]}
    elif what == "path":
        out = {"songs": as_songs(lib, path(cfg, lib, query.get("from", ""), query.get("to", ""), query.get("count", 25)))}
    else:
        raise KeyError(what)
    if what in ("similar", "artist", "album"):   # whom the last song answer was for (None: the family), and when
        with _lock:
            _seen.update({"for": getattr(_last, "person", None), "guess": getattr(_last, "guess", False), "forAt": _now()})
    out["ms"] = round((time.time() - started) * 1000)
    return out

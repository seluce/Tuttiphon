"""Mixes (daily, weekly, monthly): the tool picks the songs itself (smart playlists cannot do that).

* at most N songs per band (default 3) and 2 per album
* weighted random selection: stars, favorites, listening habits – depending on the flavor
* never the same band twice in a row
* the randomness depends on the mix day: a mix stays the same for a day and is new the next day
* smooth transitions (settings.smoothTransitions): one song leads into the next – similar sound (AI sound vectors),
  close tempo, compatible key (Camelot wheel) and energy

Stable over the day: every song gets its own random value (hash of day, playlist and song ID) – so a new album
does not shift the whole selection. Plays after the start of the mix day only count tomorrow, and the written
selection is remembered in state/mixes.json.

The result is written as .m3u into the playlist folder; Navidrome reads it during the scan and keeps ID, name and
owner (as with the .nsp files).
"""
import datetime as dt
import hashlib
import json
import math
import re
import threading
import time
import unicodedata
from collections import Counter, OrderedDict
from itertools import permutations

from .config import MARKER, STATE_DIR, load_to_write, rating_users, read_text, write_atomic
from .i18n import N_, _, _s

FLAVORS = {   # translated where shown: _(FLAVORS[x])
    "ausgewogen": N_("balanced – familiar and new"),
    "hits": N_("mostly the hits"),
    "entdecken": N_("mostly lesser-known songs"),
}
DEFAULTS = {"size": 50, "perArtist": 3, "perAlbum": 2, "flavor": "ausgewogen", "avoidRecent": 7, "every": "day"}
# How often a mix is rebuilt – it stays the same in between (good for offline playlists in Symfonium).
# -> (name, how often); the name is the same in every language, "how often" is translated where used
EVERY = {"day": ("Daily Mix", N_("daily")), "week": ("Weekly Mix", N_("weekly")), "month": ("Monthly Mix", N_("monthly"))}
MIX_STATE = STATE_DIR / "mixes.json"
_state_lock = threading.Lock()
# smooth transitions: share of each part in the cost of a transition (a missing part counts as 0.5) – measured on
# 177 songs of 59 bands: energy jumps 0.32 -> 0.14, sound cosine of neighbours 0.0 -> 0.33, Camelot steps 2.4 -> 1.8
TRANSITION = {"sound": 0.5, "energy": 0.2, "tempo": 0.15, "key": 0.15}
_TEMPO_SPAN = math.log2(1.15)   # tempo 15 % apart = full cost
_KEY_COST = (0.0, 0.2, 0.6)     # Camelot steps 0, 1, 2 – further away = 1


def _daily_at():
    from .config import load_config
    st = load_config()["settings"]
    try:
        hh, mm = (int(x) for x in (st.get("dailyAt") or "05:30").split(":"))
        at = dt.time(hh, mm)
    except ValueError:
        at = dt.time(5, 30)
    return st.get("dailyMode", "playlists"), at


def mix_day(now=None):
    """Which "mix day" it is: a mix only changes at the time of the daily refresh, not at midnight – otherwise all
    mixes would be "changed" at night. It never goes back: if the time is set to later in the day, an edition of today
    already written stays."""
    now = now or dt.datetime.now()
    mode, at = _daily_at()
    today = now.date()
    if mode == "aus" or now.time() >= at:   # i18n-ignore: stored value
        return today
    if any(e.get("day") == today.isoformat() for e in _load_state().values()):
        return today
    return today - dt.timedelta(days=1)


def period_start(every="day", day=None):
    """First mix day of the current period: today, Monday of this week or the 1st of the month."""
    d = day or mix_day()
    if every == "week":
        return d - dt.timedelta(days=d.weekday())
    if every == "month":
        return d.replace(day=1)
    return d


def label(playlist):
    return EVERY.get(options(playlist).get("every"), EVERY["day"])[0]


def _day_start_utc(day):
    """Start of the mix day as naive UTC time (Navidrome returns "played" in UTC)."""
    mode, at = _daily_at()
    local = dt.datetime.combine(day, dt.time(0, 0) if mode == "aus" else at)   # i18n-ignore: stored value
    return local.astimezone(dt.timezone.utc).replace(tzinfo=None)


def options(playlist):
    return {**DEFAULTS, **(playlist.get("mix") or {})}


def _played_utc(iso):
    if not iso:
        return None
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(dt.timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def weight(song, flavor, avoid_recent, ref):
    """ref = start of the mix day (UTC). What was played after that only counts tomorrow."""
    r = song.get("userRating") or song.get("averageRating") or 0
    loved = bool(song.get("starred"))
    plays = song.get("playCount") or 0
    played = _played_utc(song.get("played"))
    if played and played >= ref:   # already played today -> act as if it had not happened yet
        plays, played = max(0, plays - 1), None
    if flavor == "hits":
        w = 0.15 + 0.5 * r * r + (3 if loved else 0)
    elif flavor == "entdecken":
        w = 1.0 + (2.0 if plays == 0 else 0) + (0.8 if r <= 2 else 0) - (0.5 if r >= 4 else 0) + (0.5 if loved else 0)
    elif flavor == "geschmack":   # "Your sound": taste decides (pick), familiar songs a little less often
        w = 1.0 + (0.6 if plays == 0 else 0) + (0.4 if loved else 0)
    else:
        w = 1.0 + 0.6 * r + (2 if loved else 0)
    if avoid_recent and played is not None and (ref - played).days < avoid_recent:
        w *= 0.08   # played recently: only rarely again
    return max(w, 0.01)


def _u(seed, song_id):
    """Uniformly distributed random value in (0, 1) – fixed for (day, playlist, song)."""
    h = hashlib.sha1(f"{seed}|{song_id}".encode()).digest()
    return (int.from_bytes(h[:8], "big") + 1) / (2 ** 64 + 2)


def settings_key(cfg, playlist):
    """Fingerprint of everything that determines the selection (but not of name, cover, status …)."""
    from . import rules
    p = {k: playlist.get(k) for k in ("welt", "stil", "person", "hits", "minRating", "addArtists", "excludeArtists",
                                       "mix", "type", "rules", "rulesOp")}
    # World and vibe only with what determines the selection – renaming or a new icon does not reshuffle mixes
    cosmetic = ("name", "icon", "color", "description", "group")
    welten = [{k: v for k, v in w.items() if k not in cosmetic} for w in cfg["welten"] if w["id"] in rules.welt_ids(playlist)]
    stil = next(({k: v for k, v in s.items() if k not in cosmetic} for s in cfg["stile"] if s["id"] == playlist.get("stil")), None)
    person = rules.person_of(cfg, playlist) or {}
    st = cfg["settings"]
    parts = [p, welten, stil, person.get("user"), person.get("dislikes"),
             [st.get(k) for k in ("minDuration", "allMinRating", "excludeTitles", "hitsShare")]]
    # Radio bands, own sound filter and minimum length count too – only appended when set, so the fingerprint of
    # existing mixes without these fields does not change (otherwise all would be picked anew mid-period)
    extra = {k: playlist[k] for k in ("radio", "sound", "minDuration", "notPlayedDays", "together", "review", "daytime",
                                      "unheard", "heard", "album", "episodes", "mixtape", "examples")
             if playlist.get(k) is not None}
    if extra:
        parts.append(extra)
    if person.get("child"):   # a child profile: children's music belongs to "all" – pick anew right away
        parts.append({"child": True})
    # without stars the inherited minimum rating does not count (rules.no_stars()). Without a password it does: such an
    # account's mixes go by the average
    if rules.deezer_off(cfg) or person.get("user") and person["user"].lower() not in {u.lower() for u in rating_users({}, cfg)}:
        parts.append({"deezer": False})
    from .taste import excluded
    if excluded(person):   # music worlds kept out of the taste: pick anew right away, not only next week
        parts.append({"tasteExclude": list(excluded(person))})
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _load_state():
    """{playlist id: {"day", "key", …}} – a damaged entry counts as none (chosen anew)."""
    try:
        data = json.loads(read_text(MIX_STATE))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _state_to_write():
    """_load_state() to write it again: briefly not readable is an OSError – otherwise every other mix would be chosen
    anew in the middle of its day."""
    return {k: v for k, v in load_to_write(MIX_STATE, {}).items() if isinstance(v, dict)}


def remember(cfg, playlist, lib, order, day, albums=None, new=(), seed=None):
    """Remember the written selection of the day (song IDs) – so it stays the same over the day. Also records the
    selection in the mix history the mixes learn from (app/feedback.py). albums: how many albums ("Album of the week",
    "Next episode") or songs there were to choose from – the preview shows it again later; new: the songs of the
    selection that were new to the account; seed: the song a "Mixtape of the week" is built around."""
    from . import feedback, rules
    user = (rules.person_of(cfg, playlist) or {}).get("user")
    feedback.record(playlist["id"], user, options(playlist).get("every", "day"), day, [lib.songs[i]["id"] for i in order],
                    [lib.songs[i]["id"] for i in order if i in new])
    entry = {"day": day.isoformat(), "key": settings_key(cfg, playlist), "ids": [lib.songs[i]["id"] for i in order]}
    if albums is not None:
        entry["albums"] = albums
    if seed:
        entry["seed"] = seed
    ids = {p["id"] for p in cfg["playlists"]}
    with _state_lock:
        try:
            write_atomic(MIX_STATE, json.dumps({**{k: v for k, v in _state_to_write().items() if k in ids}, playlist["id"]: entry}))
        except OSError:
            pass   # chosen again next time


def choose_again():
    """The library has its first stars now: what was written while only a few songs had some does not stay for the rest of
    its day or week – every mix is chosen anew."""
    with _state_lock:
        MIX_STATE.unlink(missing_ok=True)


def _written(cfg, playlist, day):
    """What is remembered of this mix for the period that began on day, with the settings of now – otherwise {}."""
    saved = _load_state().get(playlist.get("id")) or {}
    ok = isinstance(saved.get("ids"), list) and saved.get("day") == day.isoformat() and saved.get("key") == settings_key(cfg, playlist)
    return saved if ok else {}


def chosen(cfg, playlist, lib, today=None):
    """Is the selection of this period written already (it stays then)?"""
    return bool(_still_there(lib, _written(cfg, playlist, period_start(options(playlist).get("every", "day"), today))))


def _still_there(lib, saved):
    """The remembered selection -> [song index] in its order. Songs that are gone (deleted, a new id) leave it; when more
    than half of them are, nothing is left of it: chosen anew instead of a handful of songs for the rest of the period."""
    index = lib.index_of()
    ids = saved.get("ids") if isinstance(saved.get("ids"), list) else []
    there = [index[s] for s in ids if isinstance(s, str) and s in index and not lib.songs[index[s]].get("missing")]
    return there if len(there) * 2 >= len(ids) else []


def kept(cfg, lib, playlist, today, stays):
    """The selection already written in this period -> (song indices in playing order, how many there were to choose
    from or None), or None. It stays the same for the whole period – what was played since (discovered), a star Deezer
    set anew or a sound measured since do not change it; stays(song) -> may it stay?"""
    day = period_start(options(playlist).get("every", "day"), today)
    saved = _written(cfg, playlist, day)
    order = [i for i in _still_there(lib, saved) if stays(lib.songs[i])]
    albums = saved.get("albums")
    return (order, albums if isinstance(albums, int) and not isinstance(albums, bool) else None) if order else None


NEW_PER_ARTIST = 2   # the songs new to the account: at most this many per band and one per album


def select(lib, ids, playlist, today=None, adjust=None, arrange=None, new=None, share=0.0):
    """List of song indices in playing order. adjust: song ID -> weight factor (learned skipping, taste …).
    arrange(lib, chosen) -> playing order or None: instead of spread() (smooth transitions).
    new: {song index: weight} of songs new to the account – `share` of the selection comes from them (fresh.py), and they
    fill up what the pool is too small for. Every recording once, also when it is on an album and a best-of."""
    from .sonic import _Seen
    adjust, new, seen = adjust or {}, new or {}, _Seen()
    opt = options(playlist)
    day = period_start(opt.get("every", "day"), today)
    seed = f"{day.isoformat()}|{playlist.get('id')}|{opt.get('salt', '')}"
    ref = _day_start_utc(day)
    songs = lib.songs
    per_artist, per_album = Counter(), Counter()
    cap_artist = int(opt["perArtist"]) or 10 ** 9   # 0 = no limit
    cap_album = int(opt["perAlbum"]) or 10 ** 9

    def draw(pool, weigh, size, seconds, cap_artist, cap_album, longest=None):
        """Efraimidis-Spirakis: weighted random order without replacement – songs until size or seconds are reached.
        longest: no song longer than this (seconds)."""
        out, total = [], 0
        if size <= 0 or seconds is not None and seconds <= 0:
            return out, total
        keyed = sorted(((math.log(_u(seed, songs[i]["id"])) / (weigh(i) * adjust.get(songs[i]["id"], 1.0)), i)
                        for i in pool), reverse=True)
        for _, i in keyed:
            s = songs[i]
            if longest is not None and int(s.get("duration") or 0) > longest:
                continue
            artist = lib._main_artist(s)
            album = s.get("albumId") or f"?{i}"   # without an album ID no album limit
            if per_artist[artist] >= cap_artist or per_album[album] >= cap_album or not seen.add(s):
                continue
            per_artist[artist] += 1
            per_album[album] += 1
            out.append(i)
            total += int(s.get("duration") or 0)
            if len(out) >= size or seconds is not None and total >= seconds:
                break
        return out, total
    size = max(5, int(opt["size"]))
    seconds = int(opt.get("minutes") or 0) * 60 or None   # fixed length ("Good night"): as many songs as fill the time
    if seconds:
        size = 500
    # fixed length: no new song longer than their share of the time or a quarter of it – a long live recording would
    # fill it alone
    found, spent = draw(new, new.get, 500 if seconds else round(size * share), seconds and seconds * share,
                        min(cap_artist, NEW_PER_ARTIST), 1, seconds and max(seconds * share, seconds / 4)) \
        if new and share else ([], 0)
    taken = frozenset(found)
    known, more = draw((i for i in ids if i not in taken) if found else ids,
                       lambda i: weight(songs[i], opt["flavor"], opt["avoidRecent"], ref), size - len(found),
                       seconds and seconds - spent, cap_artist, cap_album)
    spent += more
    if new and share and (spent < seconds if seconds else len(found) + len(known) < size):   # a small pool
        taken = taken | set(known)
        found += draw((i for i in new if i not in taken), new.get, size - len(taken), seconds and seconds - spent,
                      cap_artist, cap_album)[0]
    chosen = known + found
    if found:
        return (arrange and arrange(lib, chosen, frozenset(found))) or spread(lib, chosen, frozenset(found))
    return (arrange and arrange(lib, chosen)) or spread(lib, chosen)


def spread(lib, chosen, new=frozenset()):
    """Order so that the same band comes twice in a row as rarely as possible.
    Greedy: next the band with the most remaining songs (except the one just played);
    within a band the weighted order is kept. With songs new to the account: spread evenly between the others."""
    if new:
        return _ordered(lib, chosen, lambda i, j: 0, new)
    artist = lambda i: lib._main_artist(lib.songs[i])  # noqa: E731
    queues = {}
    for i in chosen:
        queues.setdefault(artist(i), []).append(i)
    first = {a: k for k, a in enumerate(queues)}   # tie: whoever came earlier in the selection
    out, last = [], None
    while queues:
        cands = [a for a in queues if a != last] or list(queues)
        a = max(cands, key=lambda x: (len(queues[x]), -first[x]))
        out.append(queues[a].pop(0))
        if not queues[a]:
            del queues[a]
        last = a
    return out


def _tempo_gap(a, b):
    """0 (same tempo) … 1 (15 % or more apart); half or double tempo counts as fairly close (from 0.4)."""
    x = abs(math.log2(a / b))
    return min(1.0, x / _TEMPO_SPAN, 0.4 + abs(x - 1) / _TEMPO_SPAN)


def transition_cost(a, b, idx=None):
    """How well song b follows song a: 0 (seamless) … 1. a, b = (song index, features) – sound from the sound vectors
    (idx: similar.Index; cosine 0.7 and more = 0, −0.1 and less = 1), tempo, key on the Camelot wheel, energy. A part
    without data on one of the two songs counts as 0.5."""
    from .ml import key_distance
    (i, fa), (j, fb) = a, b
    c = idx.cos(i, j) if idx is not None else None
    parts = {"sound": None if c is None else min(1.0, max(0.0, (0.7 - c) / 0.8))}
    if fa.get("bpm") and fb.get("bpm"):
        parts["tempo"] = _tempo_gap(fa["bpm"], fb["bpm"])
    if fa.get("camelot") and fb.get("camelot"):
        d = key_distance(fa["camelot"], fb["camelot"])
        parts["key"] = _KEY_COST[d] if d < len(_KEY_COST) else 1.0
    if fa.get("energy") is not None and fb.get("energy") is not None:
        parts["energy"] = min(1.0, abs(fa["energy"] - fb["energy"]) / 0.4)
    return sum(w * (0.5 if parts.get(k) is None else parts[k]) for k, w in TRANSITION.items())


def smooth(lib, chosen, new=frozenset()):
    """Playing order with smooth transitions: starting with the first song of the selection, always the remaining song
    that follows the last one best (transition_cost) – greedy and deterministic, so the mix stays the same for the
    same selection. -> None if fewer than half of the songs have a sound vector or a key (then spread() as before)."""
    from . import similar
    from .classify import song_features
    if len(chosen) < 3:
        return None
    feats = song_features(lib)
    idx = similar.index(lib)
    info = {i: feats.get(i) or {} for i in chosen}
    known = sum(1 for i in chosen if (idx is not None and idx.has(i)) or info[i].get("camelot"))
    if known * 2 < len(chosen):
        return None
    return _ordered(lib, chosen, lambda i, j: transition_cost((i, info[i]), (j, info[j]), idx), new)


def _ordered(lib, chosen, cost, new=frozenset()):
    """Starting with the first song, always the remaining one with the lowest cost(last, next). Never the same band twice
    in a row: a band only comes next if this is still possible for the rest (otherwise the band that would be left over
    goes first). new: songs that come evenly spread between the others – whoever only hears the first dozen songs gets
    to know some of them too."""
    band = {i: lib._main_artist(lib.songs[i]) for i in chosen}
    left = list(chosen)
    count = Counter(band.values())
    out = [left.pop(0)]
    count[band[out[0]]] -= 1
    placed = int(out[0] in new)
    while left:
        last = band[out[-1]]
        rest = len(left) - 1                  # songs after the next one
        top = count.most_common(2)

        def possible(b):
            """After a song of band b: can the rest still be arranged without a band twice in a row?"""
            other = next((n for a, n in top if a != b), 0)
            return count[b] - 1 <= rest // 2 and other <= (rest + 1) // 2
        ok = {b: b != last and possible(b) for b in count if count[b] > 0}
        cands = [j for j in left if ok[band[j]]] or [j for j in left if band[j] != last] or left
        if new:
            turn = (len(out) + 1) * len(new) // len(chosen) > placed
            cands = [j for j in cands if (j in new) == turn] or cands
        _cost, k, nxt = min((cost(out[-1], j), k, j) for k, j in enumerate(cands))
        left.remove(nxt)
        count[band[nxt]] -= 1
        placed += nxt in new
        out.append(nxt)
    return out


def radio_sound(lib, pool, seeds, adjust):
    """Radio: weight factor by how much a song sounds like the seed bands (closest seed band; 0.6 for unrelated …
    1.4 from a cosine of 0.6 to the band's centroid) – multiplied into adjust (song ID -> factor). Songs without a
    sound vector and seed bands without a sound stay unchanged."""
    from . import similar
    idx = similar.index(lib)
    if idx is None:
        return
    cents = [c for c in (idx.centroid(s) for s in seeds) if c is not None]
    if not cents:
        return
    for i in pool:
        near = [x for x in (idx.closeness(i, c) for c in cents) if x is not None]
        if near:
            sid = lib.songs[i]["id"]
            adjust[sid] = adjust.get(sid, 1.0) * (0.6 + 0.8 * min(1.0, max(0.0, (max(near) + 0.1) / 0.7)))


def example_sound(lib, pool, ex, adjust):
    """A mix from examples: weight factor by how close a song is to one of them (sonic.examples(): 1.4 for the closest
    … 0.6) – multiplied into adjust. Songs of the pool that are not among the closest of the whole pool (songs new to the
    account came in) count as the last."""
    from .sonic import EXAMPLE_WEIGHT, examples
    near = examples(lib, pool, ex)
    for i in pool:
        sid = lib.songs[i]["id"]
        adjust[sid] = adjust.get(sid, 1.0) * near.get(i, EXAMPLE_WEIGHT[1])


MORNING_POWER = 3   # like "Your sound": the sound of the mornings decides strongly


def morning_sound(cfg, base, plib, pool, playlist, today, adjust):
    """"Good morning" from the listening clock: weight factor by how much a song sounds like what the person's account
    plays in the morning (listenclock.morning_taste(): sound prototypes of the morning plays) – multiplied into adjust.
    Without the habit, sound vectors or enough morning songs with one: nothing changes."""
    from . import listenclock, rules, taste
    person = rules.person_of(cfg, playlist) or {}
    user = person.get("user")
    st = listenclock.morning_taste(cfg, base, plib, user, today, taste.excluded(person)) if user else None
    if st is None:
        return
    by = st.for_lib(plib)
    for i in pool:
        v = by[i]
        if v is not None:
            sid = plib.songs[i]["id"]
            adjust[sid] = adjust.get(sid, 1.0) * taste.factor(v) ** MORNING_POWER


def calm_down(lib, order, feats, quiet_end=0, rise=False):
    """By arousal, descending (rise: ascending, "Good morning") – still never the same band twice in a row.
    quiet_end: this many songs without vocals (AI sound analysis) at the end, so it fades out without a voice."""
    rest = sorted(order, key=lambda i: (feats.get(i) or {}).get("arousal", 0.5) * (1 if rise else -1))
    tail = []
    if quiet_end:   # the calmest songs without vocals go to the end only after spreading
        tail = [i for i in rest if (feats.get(i) or {}).get("inst", 0) >= 0.8][-quiet_end:]
        rest = [i for i in rest if i not in set(tail)]
    out, last = [], None
    while rest:
        # as close to the order as possible – but look further back if needed so no band comes twice in a row
        k = next((k for k, i in enumerate(rest) if lib._main_artist(lib.songs[i]) != last), 0)
        i = rest.pop(k)
        out.append(i)
        last = lib._main_artist(lib.songs[i])
    return out + tail


def _kid_safe(cfg, playlist):
    """-> function song -> does kid-safe mode take it out of this playlist? For the formats that take whole albums or keep
    their selection – the rules leave such songs out of the pool only."""
    from . import rules
    return rules.rude(cfg) if rules.kid_safe(cfg, playlist) else lambda s: False


ALBUM_MIN_TRACKS = 6   # album of the week: no singles or EPs
ALBUM_MAX_ARTISTS = 3  # … and no compilations


def album_candidates(cfg, base, plib, playlist, nsp, today=None):
    """Albums for "Album of the week": [(weight, album id)] – at least ALBUM_MIN_TRACKS songs, at most ALBUM_MAX_ARTISTS
    bands, at least half of them in the playlist's selection (music world, filters, dislikes), not a single song of it
    played on the account. Weight: how much the album sounds like the account's taste (taste.matcher with the sound
    weighted as for "Your sound", power 3), × 2 for a favorite band, × the Deezer stars of its songs."""
    from . import rules, taste
    pool = rules.apply_sound(cfg, plib, playlist, plib.match(nsp))
    albums = {}
    for i, s in enumerate(plib.songs):
        if s.get("albumId"):
            albums.setdefault(s["albumId"], []).append(i)
    in_pool = Counter(plib.songs[i].get("albumId") for i in pool)
    person = rules.person_of(cfg, playlist) or {}
    user = person.get("user")
    sim = taste.matcher(taste.for_person(cfg, base, person, today), plib, sound=taste.FLAVOR_SOUND) if user else None
    favorites = set(rules.favorite_artists(cfg, person, rules.BuildContext(plib, today))) if person else set()
    out = []
    for aid, idx in albums.items():
        if len(idx) < ALBUM_MIN_TRACKS or in_pool[aid] * 2 < len(idx):
            continue
        songs = [plib.songs[i] for i in idx]
        if any(s.get("playCount") for s in songs):
            continue   # already (partly) heard
        bands = {plib._main_artist(s) for s in songs}
        if len(bands) > ALBUM_MAX_ARTISTS:
            continue
        fit = sum(sim(i) for i in idx) / len(idx) if sim else 0.5
        stars = sum((s.get("userRating") or s.get("averageRating") or 0) for s in songs) / len(songs)
        out.append((taste.factor(fit) ** 3 * (2.0 if bands & favorites else 1.0) * (0.5 + 0.25 * stars), aid))
    return out


def album_order(cfg, base, plib, playlist, nsp, today=None):
    """"Album of the week" -> (song indices in plib in album order, number of candidate albums). One album per period,
    picked by weight with a random value fixed for (period, playlist) – it stays for the whole period, even after its
    songs were played (remembered like a mix). Songs kid-safe mode takes out are left out of it."""
    opt = options(playlist)
    bad = _kid_safe(cfg, playlist)
    day = period_start(opt.get("every", "week"), today)
    saved = _load_state().get(playlist.get("id"))
    if saved and saved.get("day") == day.isoformat() and saved.get("key") == settings_key(cfg, playlist):
        order = [i for i in _still_there(plib, saved) if not bad(plib.songs[i])]
        if order:   # remembered before the count was: the albums to choose from now (the one taken may be begun)
            return order, saved.get("albums") or max(1, len(album_candidates(cfg, base, plib, playlist, nsp, today)))
    cands = album_candidates(cfg, base, plib, playlist, nsp, today)
    if not cands:
        return [], 0
    seed = f"{day.isoformat()}|{playlist.get('id')}|{opt.get('salt', '')}"
    aid = max(cands, key=lambda c: math.log(_u(seed, c[1])) / c[0])[1]   # weighted random choice (Efraimidis-Spirakis)
    songs = plib.songs
    order = sorted((i for i, s in enumerate(songs) if s.get("albumId") == aid and not bad(s)),
                   key=lambda i: (songs[i].get("discNumber") or 1, songs[i].get("track") or 0, songs[i].get("title") or ""))
    return order, len(cands)


# "Mixtape of the week": songs of several bands that belong together like an album – around a song the account likes.
# Measured on 23,000 songs (centered cosine of the sound vectors, similar.py): the songs of a real album are at 0.47
# (median), a song and its 11 nearest songs at 0.69 – more alike than any album. A mixtape of twelve bands at 0.5
# agrees on its music style (0.38) and its instruments (0.80) nearly as much as a real album (0.43, 0.82); at 0.69 it
# would hardly change from song to song.
MIXTAPE_SONGS = 12         # songs – about the length of an album
MIXTAPE_COHESION = 0.5     # target: mean similarity of the songs to each other
MIXTAPE_FLOOR = 0.1        # every song at least this close to each other one – unless nothing else is left
MIXTAPE_POOL = 300         # the songs closest to the seed song that may come
MIXTAPE_YEARS = 15         # preferred: songs from this many years around the seed song
MIXTAPE_SECONDS = (100, 600)   # preferred: the length of an album track
MIXTAPE_OTHER_VOICE = 2    # at most this many songs without vocals among sung ones (and the other way round)
MIXTAPE_PER_BAND = 1       # songs per band – twelve bands; one per album
MIXTAPE_ENOUGH = 3 * MIXTAPE_SONGS   # a preference only narrows the songs while this many remain
MIXTAPE_FRESH_DAYS = 14    # a song played this recently is rarely the seed (× MIXTAPE_FRESH_FACTOR)
MIXTAPE_FRESH_FACTOR = 0.2
MIXTAPE_PREFER = 0.04      # among songs that fit about the same: taste and not in a mix lately decide …
MIXTAPE_CHANCE = 0.02      # … and a little chance, fixed for the week


def _sung(i, lib, mlf):
    """True (vocals), False (none) or None (not known) – the AI's voice value, from 0.5."""
    from .ml import KEYS
    m = mlf.get(lib.songs[i]["id"])
    return None if not m else m[KEYS.index("voice")] >= 0.5


def _recording(s):
    """Title without “(…)”/“[…]” and band – the same recording on two albums counts once."""
    from .sonic import _PAREN
    return _PAREN.sub("", (s.get("title") or "").lower()).strip(), (s.get("artist") or "").lower()


def mixtape_seeds(cfg, plib, playlist, pool, idx, today=None):
    """Songs the mixtape may be built around -> {song index: weight}: what the account likes (taste.song_scores() –
    plays, favorites, stars by hand), without an account the favorites and the songs from 4 stars. Only songs of the
    pool with a sound vector; not a song of the mixtape's earlier weeks (its mix history) and only rarely one played
    in the last two weeks."""
    from . import feedback, rules, taste
    person = rules.person_of(cfg, playlist) or {}
    user = person.get("user")
    today = today or mix_day()
    liked = {}
    if user:
        liked = {i: w for i, w in taste.song_scores(plib, user, today, cfg, taste.excluded(person)).items() if w > 0}
    if not liked:
        for i, s in enumerate(plib.songs):
            stars = s.get("userRating") or s.get("averageRating") or 0
            if s.get("starred") or stars >= 4:
                liked[i] = 1.0 + (1.5 if s.get("starred") else 0) + max(0, stars - 3)
    this_week = period_start("week", today).isoformat()
    before = set()
    for e in feedback.history().get(playlist.get("id")) or []:
        if isinstance(e, dict) and e.get("day") != this_week:
            before.update(x for x in e.get("ids") or () if isinstance(x, str))
    recent = dt.datetime.combine(today - dt.timedelta(days=MIXTAPE_FRESH_DAYS), dt.time())
    out = {}
    for i, w in liked.items():
        s = plib.songs[i]
        if i not in pool or not idx.has(i) or s["id"] in before:
            continue
        played = _played_utc(s.get("played"))
        out[i] = w * (MIXTAPE_FRESH_FACTOR if played and played >= recent else 1.0)
    return out


def mixtape_songs(lib, idx, seed, pool, prefer, chance):
    """The songs of a mixtape around song `seed` (indices of lib, the seed first): from the MIXTAPE_POOL songs of the
    pool closest to it, always the one that brings the mean similarity of all songs taken closest to MIXTAPE_COHESION
    – one further than MIXTAPE_FLOOR from a song taken only when nothing else is left; prefer(i) 0 … 1 and chance(i)
    decide between songs that fit about the same. At most MIXTAPE_PER_BAND per band (the seed's band included), one
    per album, every recording once. While enough songs remain: album-length tracks, from MIXTAPE_YEARS around the seed song, and no more than
    MIXTAPE_OTHER_VOICE songs of the other kind (with or without vocals) than the seed song."""
    from .ml import features
    songs = lib.songs
    mlf = features()
    first = songs[seed]
    near = [j for j, _sc in idx.neighbors(seed, MIXTAPE_POOL * 2, within=pool)]
    cands = [j for j in near if _recording(songs[j]) != _recording(first)][:MIXTAPE_POOL]

    def narrow(cands, ok):
        kept = [j for j in cands if ok(songs[j])]
        return kept if len(kept) >= MIXTAPE_ENOUGH else cands
    lo, hi = MIXTAPE_SECONDS
    cands = narrow(cands, lambda s: lo <= (s.get("duration") or 0) <= hi)
    year = first.get("year")
    if year:
        cands = narrow(cands, lambda s: not s.get("year") or abs(s["year"] - year) <= MIXTAPE_YEARS)
    voice = _sung(seed, lib, mlf)
    odd = {j: voice is not None and _sung(j, lib, mlf) not in (None, voice) for j in cands}
    bonus = {j: MIXTAPE_PREFER * prefer(j) + MIXTAPE_CHANCE * chance(j) for j in cands}
    chosen, taken = [seed], {seed}
    bands, albums, recs = Counter({lib._main_artist(first): 1}), {first.get("albumId")}, {_recording(first)}
    other = 0
    total = {j: idx.cos(j, seed) or 0.0 for j in cands}   # sum of the similarities to the songs taken
    low = dict(total)                                     # the lowest of them
    pairs, sum_all = 0, 0.0
    while len(chosen) < MIXTAPE_SONGS:
        best, n = None, len(chosen)
        for j in cands:
            s = songs[j]
            if j in taken or bands[lib._main_artist(s)] >= MIXTAPE_PER_BAND or s.get("albumId") in albums \
                    or _recording(s) in recs or odd[j] and other >= MIXTAPE_OTHER_VOICE:
                continue
            mean = (sum_all + total[j]) / (pairs + n)
            fit = (low[j] < MIXTAPE_FLOOR, abs(mean - MIXTAPE_COHESION) - bonus[j])
            if best is None or fit < best[0]:
                best = (fit, j)
        if best is None:
            break
        j = best[1]
        s = songs[j]
        sum_all += total[j]
        pairs += n
        chosen.append(j)
        taken.add(j)
        bands[lib._main_artist(s)] += 1
        albums.add(s.get("albumId"))
        recs.add(_recording(s))
        other += odd[j]
        for c in cands:
            if c not in taken:
                x = idx.cos(c, j) or 0.0
                total[c] += x
                low[c] = min(low[c], x)
    return chosen


def _lively(lib, chosen, feats):
    """Song index -> liveliness 0 … 1 within the mixtape (ranks): 60 % the mood – party, aggressive and danceable minus
    relaxed and sad, centred per song (the raw values share a part that follows the year of the recording) –, 30 % the
    energy, 10 % the tempo in one octave (70–140 BPM: it is often read at half or double). Unknown = the middle."""
    from .ml import KEYS, features
    mlf = features()

    def mood(i):
        m = mlf.get(lib.songs[i]["id"])
        if not m:
            return None
        v = dict(zip(KEYS, m))
        mid = (v["party"] + v["aggressive"] + v["dance"] + v["relaxed"] + v["sad"]) / 5
        return v["party"] + v["aggressive"] + v["dance"] - v["relaxed"] - v["sad"] - mid

    def tempo(i):
        b = (feats.get(i) or {}).get("bpm")
        if not b:
            return None
        while b > 140:
            b /= 2
        while b < 70:
            b *= 2
        return b
    by_mood = _ranks({i: mood(i) for i in chosen})
    by_energy = _ranks({i: (feats.get(i) or {}).get("energy") for i in chosen})
    by_tempo = _ranks({i: tempo(i) for i in chosen})
    return {i: 0.6 * by_mood[i] + 0.3 * by_energy[i] + 0.1 * by_tempo[i] for i in chosen}


def _ranks(values):
    """{key: value or None} -> {key: 0 … 1}, the rank among the known values; unknown = 0.5."""
    known = sorted(v for v in values.values() if v is not None)
    if len(known) < 2:
        return {k: 0.5 for k in values}
    return {k: 0.5 if v is None else sum(1 for x in known if x < v) / (len(known) - 1) for k, v in values.items()}


def mixtape_sequence(lib, chosen, idx):
    """The songs of a mixtape in the order of an album: the two strongest songs (lively and typical of the mixtape) on
    places 2 and 3, the next strongest as the opener, the calmest, longest and least typical one at the end, in between
    getting calmer. The same band never twice in a row and two calm songs not next to each other while it can be
    avoided; smooth transitions (transition_cost()) decide the rest."""
    from .classify import song_features
    if len(chosen) < 4:
        return list(chosen)
    feats = song_features(lib)
    lively = _lively(lib, chosen, feats)
    typical = _ranks({i: sum(idx.cos(i, j) or 0.0 for j in chosen if j != i) for i in chosen})
    length = _ranks({i: lib.songs[i].get("duration") for i in chosen})
    band = {i: lib._main_artist(lib.songs[i]) for i in chosen}
    calm = {i: lively[i] < 0.25 for i in chosen}
    info = {i: (i, feats.get(i) or {}) for i in chosen}
    step = {(i, j): transition_cost(info[i], info[j], idx) for i in chosen for j in chosen if i != j}

    def clash(i, j):
        return 10.0 * (band[i] == band[j]) + 3.0 * (calm[i] and calm[j])
    strong = sorted(chosen, key=lambda i: -(lively[i] + typical[i]))
    closer = max(strong[3:], key=lambda i: (1 - lively[i]) + 0.5 * length[i] + 0.5 * (1 - typical[i]))
    top = [i for i in strong if i != closer][:5]
    # places 2 and 3 for the two strongest, the opener the third – unless that brings a band twice in a row
    head = list(min(permutations(top, 3), key=lambda h: (clash(h[0], h[1]) + clash(h[1], h[2]),
                                                         top.index(h[1]) + top.index(h[2]) + 0.5 * top.index(h[0]))))
    rest = [i for i in strong if i != closer and i not in head]

    def cost(middle):   # in between: getting calmer, no clashes, smooth transitions – and the livelier songs earlier
        seq = [head[-1]] + middle + [closer]
        return sum(clash(a, b) + 2.0 * max(0.0, lively[b] - lively[a]) + 0.5 * step[a, b] for a, b in zip(seq, seq[1:])) \
            + 0.02 * sum(k * lively[i] for k, i in enumerate(middle))
    middle = sorted(rest, key=lambda i: -lively[i])
    best = cost(middle)
    while True:   # local search: the best move or swap of songs, as long as it gets better
        moves = []
        for a in range(len(middle)):
            for b in range(len(middle)):
                if a != b:
                    m = middle[:a] + middle[a + 1:]
                    m.insert(b, middle[a])
                    moves.append((cost(m), m))
                if a < b:
                    m = list(middle)
                    m[a], m[b] = m[b], m[a]
                    moves.append((cost(m), m))
        if not moves:
            break
        c, m = min(moves, key=lambda x: x[0])
        if c >= best - 1e-9:
            break
        best, middle = c, m
    return head + middle + [closer]


_mixtapes = OrderedDict()   # mixtapes not written yet – the page looks at them again, and they are written as seen


def mixtape_order(cfg, base, plib, playlist, nsp, today=None):
    """"Mixtape of the week" -> (song indices in plib in album order, number of songs it could be built around, id of
    the seed song or None). One mixtape per period around a seed song picked by weight with a random value fixed for
    (period, playlist) – it stays for the whole period (remembered like a mix), without songs kid-safe mode takes out."""
    opt = options(playlist)
    bad = _kid_safe(cfg, playlist)
    day = period_start(opt.get("every", "week"), today)
    saved = _load_state().get(playlist.get("id"))
    if saved and saved.get("day") == day.isoformat() and saved.get("key") == settings_key(cfg, playlist):
        order = [i for i in _still_there(plib, saved) if not bad(plib.songs[i])]
        if order:
            seed = saved.get("seed")
            return order, saved.get("albums") or 1, seed if plib.index_of().get(seed) in order else None
    from .ml import lib_key
    key = (playlist.get("id"), settings_key(cfg, playlist), day, lib_key(plib))
    with _state_lock:
        hit = _mixtapes.get(key)
    if hit is None or any(bad(plib.songs[i]) for i in hit[0]):   # kid-safe mode has been turned on or has learned since
        hit = _new_mixtape(cfg, base, plib, playlist, nsp, today, day, opt)
        with _state_lock:
            _mixtapes[key] = hit
            while len(_mixtapes) > 16:
                _mixtapes.popitem(last=False)
    return hit


def mixtape_seed(cfg, playlist, today=None):
    """Id of the song this period's mixtape is built around – once pick() has made or remembered it – or None."""
    day = period_start(options(playlist).get("every", "week"), today)
    key = settings_key(cfg, playlist)
    saved = _load_state().get(playlist.get("id"))
    if saved and saved.get("day") == day.isoformat() and saved.get("key") == key:
        return saved.get("seed")
    with _state_lock:
        hits = [v for k, v in _mixtapes.items() if k[:3] == (playlist.get("id"), key, day)]
    return hits[-1][2] if hits else None


def _new_mixtape(cfg, base, plib, playlist, nsp, today, day, opt):
    from . import fresh, rules, similar, taste
    idx = similar.index(plib)
    if idx is None:
        return [], 0, None
    person = rules.person_of(cfg, playlist) or {}
    user = person.get("user")
    pool = rules.apply_sound(cfg, plib, playlist, plib.match(nsp))
    if cfg["settings"].get("mixLearn", True) and user:
        never = _never(base, plib, [user])
        pool = frozenset(i for i in pool if plib.songs[i]["id"] not in never)
    seeds = mixtape_seeds(cfg, plib, playlist, pool, idx, today)
    if not seeds:
        return [], 0, None
    songs = plib.songs
    rnd = f"{day.isoformat()}|{playlist.get('id')}|{opt.get('salt', '')}"
    seed = max(seeds, key=lambda i: math.log(_u(rnd, songs[i]["id"])) / seeds[i])   # weighted random choice
    sim = taste.matcher(taste.for_person(cfg, base, person, today), plib, sound=taste.FLAVOR_SOUND) if user else None
    rested = fresh.rested(user, "week", day, opt.get("avoidRecent", DEFAULTS["avoidRecent"])) if user else {}
    chosen = mixtape_songs(plib, idx, seed, pool,
                           lambda i: (sim(i) if sim else 0.5) * rested.get(songs[i]["id"], 1.0),
                           lambda i: _u(rnd, songs[i]["id"]))
    return mixtape_sequence(plib, chosen, idx), len(seeds), songs[seed]["id"]


EPISODE_DAYS = 90      # "Next episode": the series an account listened to this recently …
EPISODE_SERIES = 12    # … at most this many, the most recently heard first
# i18n-ignore-start – words in album names, in the languages of the interface (matched without accents)
_EPISODE = (re.compile(r"\b(?:folge|episode|fall|teil|band|vol(?:umen?)?|part|nr|no|n[°º]|ep|episodios?|epizod|aflevering|odcinek"
                       r"|puntata|kapitel|chapter|chapitre|capitulo|capitolo|hoofdstuk|rozdzial|partie|parte|deel|czesc)"
                       r"\.?\s*(\d{1,4})\b", re.I),
            re.compile(r"#\s*(\d{1,4})\b"),
            re.compile(r"^\s*(\d{1,4})(?!\d)"),
            re.compile(r"(?:^|\s)[-–]\s*(\d{1,4})\s*(?:[-–:/.]|$)"),
            re.compile(r"\b(?:buch|book|tom[eo]?|livre|libro|livro|boek|ksiega)\.?\s*(\d{1,4})\b", re.I))
# i18n-ignore-end
_LAST_NUMBER = re.compile(r"\s(?!(?:19|20)\d\d\s*$)(\d{1,4})\s*$")   # “TKKG 5” – not the year in “Best of 2019”


def episode_number(album):
    """The number of an episode in its album name – “Folge 12: …”, “Épisode 12”, “012/Der Super-Papagei”, “Vol. 4”,
    “Die drei ??? - 125 - …” – or None."""
    text = "".join(c for c in unicodedata.normalize("NFD", (album or "").lower()) if not unicodedata.combining(c))
    for rx in _EPISODE:
        m = rx.search(text.replace("ł", "l"))   # no letter + accent for Unicode
        if m:
            return int(m.group(1))
    return None


def _episode_numbers(albums):
    """episode_number() for the albums of a series. If none of them has one: the number at the end of the name (“TKKG 5”),
    where most of them have one there."""
    numbers = [episode_number(a) for a in albums]
    if any(n is not None for n in numbers):
        return numbers
    last = [_LAST_NUMBER.search(a or "") for a in albums]
    return [int(m[1]) if m else None for m in last] if sum(map(bool, last)) * 2 > len(albums) else numbers


def _natural(text):
    """Sort key: “Part 2” before “Part 10”."""
    return [int(x) if k % 2 else x for k, x in enumerate(re.split(r"(\d+)", (text or "").lower()))]


def _listened(user, plib, today):
    """When this account last began each song in the last EPISODE_DAYS days (Unix seconds) and which songs it ever
    played to the end – from the live plays, the recap's counts and, where the song list is the account's own (a stored
    password), Navidrome's counters. -> ({song id: time}, {song ids played})"""
    from . import listen, rueckblick
    last, done = {}, set(rueckblick.played_ever(user))
    since = time.time() - EPISODE_DAYS * 86400
    first = today - dt.timedelta(days=EPISODE_DAYS)
    rows = listen.events(user, first, today)
    if listen.is_family(user):   # the family's mixes heard on the people's accounts – a child on a parent's phone
        rows = rows + listen.family_events(first, today)
    for r in rows:
        if r["k"] in ("start", "play"):
            last[r["id"]] = max(last.get(r["id"], 0), r["t"])
            if r["k"] == "play":
                done.add(r["id"])
    if (getattr(plib, "user", None) or "").lower() == user.lower():
        for s in plib.songs:
            if s.get("playCount"):
                done.add(s["id"])
                t = _played_utc(s.get("played"))
                sec = t.replace(tzinfo=dt.timezone.utc).timestamp() if t else 0
                if sec >= since:
                    last[s["id"]] = max(last.get(s["id"], 0), sec)
    return last, done


def episode_order(cfg, base, plib, playlist, nsp, today=None):
    """"Next episode" -> (song indices in plib, number of series): for every series (album artist) of the playlist's
    worlds the account listened to in the last EPISODE_DAYS days – the most recently heard first, at most
    EPISODE_SERIES – its next episode: the rest of the episode heard last while it is not finished, otherwise the first
    one after it (by episode number, without one by year and name – 2 before 10) that was never begun – after the last one the first
    never begun. The tracks in album order. It stays the same for the day (remembered like a mix)."""
    from . import rules
    today = today or mix_day()
    bad = _kid_safe(cfg, playlist)
    saved = _load_state().get(playlist.get("id"))
    if saved and saved.get("day") == period_start(options(playlist).get("every", "day"), today).isoformat() \
            and saved.get("key") == settings_key(cfg, playlist):
        order = [i for i in _still_there(plib, saved) if not bad(plib.songs[i])]
        if order:   # remembered before the count was: one episode per series
            return order, saved.get("albums") or len({plib.songs[i].get("albumId") for i in order})
    user = (rules.person_of(cfg, playlist) or {}).get("user")
    if not user:
        return [], 0
    songs = plib.songs
    albums = {}
    for i in plib.match(nsp):
        if songs[i].get("albumId"):
            albums.setdefault(songs[i]["albumId"], []).append(i)
    last, done = _listened(user, plib, today)
    series = {}
    for idx in albums.values():
        idx.sort(key=lambda i: (songs[i].get("discNumber") or 1, songs[i].get("track") or 0, songs[i].get("title") or ""))
        first = songs[idx[0]]
        name = first.get("displayAlbumArtist") or plib._main_artist(first) or ""
        heard = max(last.get(songs[i]["id"], 0) for i in idx)
        series.setdefault(name, []).append((first, idx, heard))
    picks = []
    for eps in series.values():
        numbers = _episode_numbers([first.get("album") for first, _idx, _heard in eps])
        eps = [((n is None, n or 0, first.get("year") or 0, _natural(first.get("album"))), idx, heard)
               for n, (first, idx, heard) in zip(numbers, eps)]
        latest = max(e[2] for e in eps)
        if not latest:
            continue   # not listened to lately
        eps.sort(key=lambda e: e[0])
        cur = next(k for k, e in enumerate(eps) if e[2] == latest)
        rest = [i for i in eps[cur][1] if songs[i]["id"] not in done]
        if rest:   # begun and not finished: on with it
            picks.append((latest, rest))
            continue
        untouched = [e for e in eps[cur + 1:] + eps[:cur] if not e[2] and not any(songs[i]["id"] in done for i in e[1])]
        if untouched:
            picks.append((latest, untouched[0][1]))
    picks.sort(key=lambda x: -x[0])
    return [i for _t, idx in picks[:EPISODE_SERIES] for i in idx], len(picks)


def unheard(lib, ids):
    """The songs among ids that the account of this song list has never played (playCount 0)."""
    songs = lib.songs
    return [i for i in ids if not songs[i].get("playCount")]


def person_lib(cfg, playlist, base):
    """Song list as seen by the person the mix is for (their stars, favorites, plays) – the one in memory while Navidrome
    does not give it away. Without a password for their account: the default library. So too if it cannot be read at all –
    a run asks unread() first."""
    from . import rules
    user = ((rules.person_of(cfg, playlist) or {}).get("user") or "").lower()
    if not user or (base.user or "").lower() == user:
        return base
    try:
        from .stats import songs_for
        return songs_for(user, base, old_ok=True)   # Navidrome briefly gone: as last known
    except Exception:   # no password / Navidrome gone and nothing in memory
        return base


def unread(cfg, base, today=None):
    """For a run -> {playlist id: error} of the active playlists that would be chosen now although an account they go by
    cannot be read (stats.unread()): from the shared list they would be wrong, for the whole period. Not those whose
    selection of this period is written already."""
    from . import fresh, rules, stats
    asked, out = {}, {}
    for p in cfg["playlists"]:
        try:
            if p.get("status", "aktiv") != "aktiv" or rules.resting(cfg, p, today):   # i18n-ignore: stored value
                continue
            if chosen(cfg, p, base, today) if rules.is_mix(p) else not fresh.chooses(cfg, p, today, base):
                continue
            people = [rules.person_of(cfg, p) or {}] + [x for x in cfg["personen"] if x["id"] in (p.get("together") or [])]
        except (KeyError, ValueError, TypeError, AttributeError):   # broken: plan() says so
            continue
        for user in [x["user"] for x in people if x.get("user")]:
            if user not in asked:
                asked[user] = stats.unread(user, base)
            if asked[user]:
                out[p["id"]] = asked[user]
                break
    return out


def owner_lib(cfg, playlist, base):
    """person_lib() – but None if that is not the list of the playlist's own account (no password, not readable now)."""
    from . import rules
    user = ((rules.person_of(cfg, playlist) or {}).get("user") or "").lower()
    lib = person_lib(cfg, playlist, base)
    return lib if not user or (lib.user or "").lower() == user else None


def review_order(cfg, base, playlist, today=None):
    """Recap playlist ("Your October 2026"): the most played songs of the period, most played first."""
    from . import rueckblick, rules
    user = (rules.person_of(cfg, playlist) or {}).get("user")
    if not user:
        return []
    start, end, _ = rules.review_period((playlist.get("review") or {}).get("period", "month"), today or mix_day())
    per_song, _ = rueckblick.plays_between(user, start, end)
    index = base.index_of()
    person = rules.person_of(cfg, playlist) or {}
    dis = person.get("dislikes") or {}
    nogo = set(dis.get("artists", [])) | set(playlist.get("excludeArtists", []))
    genres = [g.lower() for g in dis.get("genres", [])]
    skip = _never(base, person_lib(cfg, playlist, base), [user])   # rated 1 star by the person
    if person.get("clean"):
        from . import liedtext
        allow = set((cfg["settings"].get("kinderschutz") or {}).get("allow", []))
        skip |= set(liedtext.derb(allow)) | {s["id"] for s in base.songs if s.get("explicitStatus") in ("explicit", "e") and s["id"] not in allow}

    def ok(s):
        if s["id"] in skip or base._main_artist(s) in nogo or s.get("artist") in nogo \
                or any(a.get("name") in nogo for a in (s.get("artists") or []) + (s.get("albumArtists") or [])):
            return False
        g = " ".join(x.get("name", "") for x in s.get("genres") or []).lower() + " " + (s.get("genre") or "").lower()
        return not any(x in g for x in genres)
    ranked = sorted(((n, sid) for sid, n in per_song.items() if sid in index and ok(base.songs[index[sid]])),
                    key=lambda x: (-x[0], x[1]))
    return [index[sid] for _, sid in ranked[:max(5, int(options(playlist)["size"]))]]


def _never(base, plib, users):
    """Songs rated 1 star by hand on any of the accounts (family mix: what one dislikes, nobody gets)."""
    from . import feedback
    out = set()
    for u in users:
        lib = plib
        if (getattr(plib, "user", None) or "").lower() != u.lower():
            try:
                from .stats import songs_for
                lib = songs_for(u, base, old_ok=True)
            except Exception:   # noqa: BLE001 – no password for this account
                continue
        out |= set(feedback.manual_dislikes(lib, u) or ())
    return out


def pick(cfg, base, playlist, nsp, today=None, keep=False):
    """-> (song indices in base in playing order, size of the pool). keep=True remembers the selection."""
    if playlist.get("review"):   # recap: no random selection but the listening statistics
        order = review_order(cfg, base, playlist, today)
        return order, len(order)
    plib = person_lib(cfg, playlist, base)
    from . import rules
    if playlist.get("album") or playlist.get("episodes") or playlist.get("mixtape"):   # no weighted selection
        seed = None
        if playlist.get("album"):   # album of the week
            order, n = album_order(cfg, base, plib, playlist, nsp, today)
        elif playlist.get("mixtape"):   # mixtape of the week: songs that belong together like an album
            order, n, seed = mixtape_order(cfg, base, plib, playlist, nsp, today)
        else:   # the next episode of every series being listened to
            order, n = episode_order(cfg, base, plib, playlist, nsp, today)
        if keep and order:
            remember(cfg, playlist, plib, order, period_start(options(playlist).get("every", "week"), today), albums=n,
                     seed=seed)
        if plib is not base:
            index = base.index_of()
            order = [index[plib.songs[i]["id"]] for i in order if plib.songs[i]["id"] in index]
        return order, n
    person = rules.person_of(cfg, playlist) or {}   # none: a neutral view
    learns = cfg["settings"].get("mixLearn", True)   # learn from listening: skipped -> less often, 1 star by hand -> never
    never = set()
    if learns:
        members = [x for x in cfg["personen"] if x["id"] in (playlist.get("together") or [])]
        never = _never(base, plib, [x["user"] for x in [person] + members if x.get("user")])   # protection: everyone
    pool = rules.apply_sound(cfg, plib, playlist, plib.match(nsp))   # sound vibes: only matching songs
    if playlist.get("unheard"):   # "Discovered for you": only what this account has never played
        pool = frozenset(unheard(plib, pool))
    if never:
        pool = frozenset(i for i in pool if plib.songs[i]["id"] not in never)
    # the selection written in this period stays – only a song gone missing, rated 1 star by hand since or one kid-safe
    # mode takes out leaves it
    bad = rules.rude(cfg) if rules.kid_safe(cfg, playlist) else None
    stays = lambda s: s["id"] not in never and not (bad and bad(s))   # noqa: E731
    written = kept(cfg, plib, playlist, today, stays)
    if written:
        order, size = written[0], written[1] or len(pool)
    else:
        day = period_start(options(playlist).get("every", "day"), today)
        order, size, new = _looked_at(cfg, base, plib, playlist, pool, never, learns, today, day)
        # fewer songs than the selection it stands in for: maybe a disk is not connected – then that one comes back with it
        if keep and len(order) >= len(_written(cfg, playlist, day).get("ids", ())):
            remember(cfg, playlist, plib, order, day, albums=size if size != len(pool) else None, new=new)
        order = list(order)
    if plib is not base:
        index = base.index_of()
        order = [index[plib.songs[i]["id"]] for i in order if plib.songs[i]["id"] in index]
    return order, size


_looks = OrderedDict()   # selections not written yet – a page looks at them again and again, and they are written as seen


def _looked_at(cfg, base, plib, playlist, pool, never, learns, today, day):
    """_choose(), kept in memory as long as song list and settings stay the same."""
    from .ml import lib_key
    key = (playlist.get("id"), settings_key(cfg, playlist), day, lib_key(plib), hash(pool), learns,
           cfg["settings"].get("smoothTransitions", True))
    with _state_lock:
        hit = _looks.get(key)
    if hit is None:
        hit = _choose(cfg, base, plib, playlist, pool, never, learns, today)
        with _state_lock:
            _looks[key] = hit
            while len(_looks) > 64:
                _looks.popitem(last=False)
    return hit


def _choose(cfg, base, plib, playlist, pool, never, learns, today):
    """A new selection of a mix -> (song indices of plib in playing order, how many songs there were to choose from, the
    ones new to the account)."""
    from . import feedback, fresh, rules, taste
    person = rules.person_of(cfg, playlist) or {}
    user = person.get("user")
    opt = options(playlist)
    adjust, new = {}, {}
    share = fresh.share(cfg, playlist, today)
    if share:   # songs the account has never played: also lesser-known ones and by similar bands
        new = {i: w for i, w in fresh.candidates(cfg, plib, playlist, today).items() if plib.songs[i]["id"] not in never}
    elif playlist.get("unheard") and user:   # "Discovered": bands never heard come much more often
        found = fresh.unknown(plib, pool, fresh.heard(cfg, playlist, plib))
        pool = frozenset(found) or pool
        adjust = {plib.songs[i]["id"]: fresh.DISCOVER_BAND for i, new_band in found.items() if new_band}
    both = pool | new.keys()
    if learns:
        together = rules.together_of(cfg, playlist)   # taste: only with consent
        # one per account – the playlist's own person first (with its own exclusion); the members are never the family
        tasters = [x for x in [person] + together if x.get("user")]
        for sid, f in feedback.factors(user, today).items():
            adjust[sid] = adjust.get(sid, 1.0) * f
        # Taste: what sounds like what the person likes comes more often ("Your sound" and songs new to the account: much
        # more often). Family mix ("What everyone likes"): everyone's taste counts the same – what everyone likes comes
        # much more often
        if together:
            sims = [m for m in (taste.matcher(taste.for_person(cfg, base, x, today), plib) for x in tasters) if m]
            full = power = 3 / len(sims) if sims else 0
        else:   # "Your sound": the sound taste (soundtaste.py) counts more too
            own_sound = opt.get("flavor") == "geschmack" or bool(playlist.get("unheard"))
            sim = taste.matcher(taste.for_person(cfg, base, person, today), plib,
                                sound=taste.FLAVOR_SOUND if own_sound else 1.0)
            sims, full, power = ([sim] if sim else []), 3, (3 if own_sound else 1)
        if sims:
            for i in both:
                sid = plib.songs[i]["id"]
                f = 1.0
                for sim in sims:
                    f *= taste.factor(sim(i))
                adjust[sid] = adjust.get(sid, 1.0) * f ** power
                if i in new:
                    new[i] *= f ** (full - power)
    if user and opt.get("avoidRecent"):   # what was in one of the account's mixes lately takes a break, heard or not
        for sid, f in fresh.rested(user, opt.get("every", "day"), period_start(opt.get("every", "day"), today),
                                   opt["avoidRecent"]).items():
            adjust[sid] = adjust.get(sid, 1.0) * f
    if playlist.get("radio"):   # radio: songs that sound like the seed bands come more often
        radio_sound(plib, both, playlist["radio"].get("seed", []), adjust)
    if playlist.get("examples"):   # from examples: the songs closest to one of them come more often
        example_sound(plib, both, playlist["examples"], adjust)
    if playlist.get("daytime") == "morning":   # Good morning: what sounds like the person's mornings comes much more often
        morning_sound(cfg, base, plib, both, playlist, today, adjust)
    snd = rules.sound_of(cfg, playlist) or {}
    stil = next((s for s in cfg["stile"] if s["id"] == playlist.get("stil")), None) or {}
    rise = stil.get("arc") == "rise" or playlist.get("daytime") == "morning"
    calm = set(snd.get("moods", [])) & {"schlaf", "ruhig"}
    # smooth transitions – not where an arc sets the order (falling asleep, good morning)
    smoothly = cfg["settings"].get("smoothTransitions", True) and not rise and not calm
    order = select(plib, pool, playlist, today, adjust, arrange=smooth if smoothly else None, new=new, share=share)
    if rise:   # Good morning: start calm, then livelier
        from .classify import song_features
        order = calm_down(plib, order, song_features(plib), rise=True)
    elif calm:   # for falling asleep: from a bit livelier to very calm
        from .classify import song_features   # with a fixed length ("Good night"): without vocals at the end
        order = calm_down(plib, order, song_features(plib), quiet_end=3 if opt.get("minutes") else 0)
    return order, len(both), frozenset(i for i in order if i in new)


def m3u(lib, order, name, to_root="..", kind="Daily Mix"):
    """Extended M3U with paths relative to the playlist folder (to_root = way to the music root).
    The header line starts with "# Tuttiphon" (MARKER) – that is how playlists._has_marker() recognizes own files."""
    name = " ".join(str(name).splitlines())   # a line break in the name would start an entry of its own
    lines = ["#EXTM3U", f"#PLAYLIST:{name}",
             f"# {MARKER} " + _s("{kind} – created automatically, please make changes in Tuttiphon", kind=kind)]
    entries = 0
    for i in order:
        s = lib.songs[i]
        path = lib.real_path(i)
        if not path:   # song not found right now (e.g. renamed) -> leave it out instead of a dead entry
            continue
        line = f"{to_root}/{path}" if to_root not in ("", ".") else path
        if line.startswith("#"):   # lines starting with # would be comments
            line = "./" + line
        title = f"{s.get('artist', '')} - {s.get('title', '')}".replace("\n", " ").replace("\r", " ")
        lines.append(f"#EXTINF:{int(s.get('duration') or 0)},{title}")
        lines.append(line)
        entries += 1
    if order and not entries:
        raise RuntimeError(_("No file paths were found for the mix (Navidrome not reachable?) – nothing written."))
    return "\n".join(lines) + "\n"

"""New music in mixes and playlists – so that they do not go round in circles.

Mixes and playlists take the better known songs (minimum stars) of their music worlds. A world of a dozen bands has
played all of those after a few weeks, while most of its songs never get a turn. So:

* Mixes: about every third song is one the account has never played – from all songs of the mix's bands whatever their
  stars, and by similar bands of the library (share(), candidates()). The taste chooses (mixer.pick). Who skips the new
  ones more often than the others gets fewer of them, who skips them less often gets more (learned()).
* What was in one of the account's mixes lately takes a break, heard or not (rested()) – the longer, the more days
  “Avoid recently played” is set to.
* Smart playlists with a minimum rating: every week a few albums of the same bands join in with their songs the account
  has never played (albums()) – Navidrome leaves out each one once it has been played. Their switch "weeklyNew": false
  turns it off.

Nothing of it where something else decides: only the hits, favorites, rediscovering, falling asleep, or a minimum rating set
on the playlist itself. Without known plays of the account nothing counts as new.
"""
import datetime as dt
import json
import math
import threading
from collections import Counter

from . import feedback
from .config import write_atomic

SHARE = 0.3            # share of a mix that is new to the account …
DISCOVER = 0.6         # … of a mix "mostly lesser-known songs"
LEAST, MOST = 0.15, 0.5   # what the account's skips can make of it
KNOWN_MIN = 20         # fewer known plays: too little to say what is new to the account
SEEDS = 30             # similar bands: to this many bands of the mix, the most played first …
NEAR = 25              # … at most this many
NEW_BAND = 1.5         # a band never heard comes this much more often …
DISCOVER_BAND = 4.0    # … in "Discovered"
PAUSE = 0.08           # weight of a song that was in the last edition – back to normal over PAUSE_DAYS …
PAUSE_DAYS = {"day": 12, "week": 56, "month": 180}   # … by how often the mix is renewed …
PAUSE_FOR = 7          # … for "Avoid recently played: 7 days" – 14 days twice as long, 30 days about four times
LEARN_DAYS = 56
ALBUMS_MAX = 60        # smart playlists: at most this many albums a week …
PAST_WEEKS = 8         # … other ones than in the weeks before
_lock = threading.Lock()
_learned = {}
_memo = {}


def _vibe(cfg, playlist):
    return next((s for s in cfg["stile"] if s["id"] == playlist.get("stil")), None) or {}


def _fits(cfg, playlist):
    """May songs join in that are not chosen by their stars? Not where only the hits, favorites or songs not heard in a
    while are wanted, not in rules taken over unchanged – and only with an account whose plays say what is new."""
    from . import rules
    if not (rules.person_of(cfg, playlist) or {}).get("user"):
        return False
    filters = _vibe(cfg, playlist).get("filters") or {}
    return not (playlist.get("hits") or playlist.get("fav") or playlist.get("notPlayedDays") or playlist.get("heard")
                or playlist.get("rules") is not None
                or any(filters.get(k) for k in ("minRating", "loved", "notPlayedDays")))


def share(cfg, playlist, today=None):
    """Share of a mix that is new to the account (0: no fixed share)."""
    from . import rules
    from .mixer import options
    flavor = options(playlist).get("flavor")
    calm = set((rules.sound_of(cfg, playlist) or {}).get("moods", [])) & {"schlaf", "ruhig"}   # to fall asleep: familiar
    if not _fits(cfg, playlist) or playlist.get("unheard") or flavor in ("hits", "geschmack") or calm:
        return 0.0   # "Your sound" takes from the whole library and prefers songs never played anyway
    if flavor == "entdecken":
        return DISCOVER
    if not cfg["settings"].get("mixLearn", True):
        return SHARE
    return max(LEAST, min(MOST, SHARE * learned(rules.person_of(cfg, playlist)["user"], today)))


def heard(cfg, playlist, plib, today=None):
    """Song ids the playlist's account has played – by Tuttiphon's own count, live and, where the song list is the
    account's own, Navidrome's counters; for the family also its mixes heard on the people's accounts, for "What everyone
    likes" also what its members played."""
    from . import listen, rules, sonic
    user = (rules.person_of(cfg, playlist) or {}).get("user")
    if not user:
        return frozenset()
    out = set(sonic._played(user))
    for x in rules.together_of(cfg, playlist):
        out |= sonic._played(x["user"]) if x.get("user") else set()
    if (getattr(plib, "user", None) or "").lower() == user.lower():
        out |= {s["id"] for s in plib.songs if s.get("playCount")}
    if listen.is_family(user):
        today = today or dt.date.today()
        out |= set(listen.family_summary(today - dt.timedelta(days=listen.KEEP_DAYS), today)[1])
    return out


def knows(cfg, playlist, lib=None):
    """Is enough known of what the account played to say what is new to it? lib: the song list, if at hand."""
    return len(heard(cfg, playlist, lib)) >= KNOWN_MIN


# ---------------------------------------------------------------------------- Mixes

def candidates(cfg, plib, playlist, today=None):
    """Songs new to the account that may join a mix: {song index: weight} – the mix's own rules without its inherited
    minimum rating, plus similar bands outside its music worlds. Better known ones and bands never heard come more often."""
    from . import rules
    played = heard(cfg, playlist, plib, today)
    if len(played) < KNOWN_MIN:
        return {}
    ctx = rules.BuildContext(plib, today)
    open_ = {**playlist, "minRating": playlist.get("minRating") or 0}   # stars set on the mix itself stay
    ids = plib.match(rules.build_nsp(cfg, open_, ctx))
    near = _near(cfg, plib, open_, ctx, ids, played)
    ids = rules.apply_sound(cfg, plib, playlist, ids | near)
    songs = plib.songs
    return {i: (0.5 + 0.25 * _stars(songs[i])) * (NEW_BAND if new_band else 1.0)
            for i, new_band in unknown(plib, ids, played).items()}


def unknown(plib, ids, played):
    """The songs among ids that are new to an account that played `played`: {song index: a band never heard?} – every
    recording once, and not one it knows under another name (remastered, on a compilation)."""
    from .sonic import _Seen
    songs, seen, bands = plib.songs, _Seen(), set()
    for s in songs:
        if s["id"] in played:
            seen.add(s)
            bands.add(plib._main_artist(s))
    order = sorted((i for i in ids if songs[i]["id"] not in played), key=lambda i: (-_stars(songs[i]), i))
    return {i: plib._main_artist(songs[i]) not in bands for i in order if seen.add(songs[i])}


def _stars(song):
    return song.get("userRating") or song.get("averageRating") or 0


def _near(cfg, plib, playlist, ctx, ids, played):
    """Songs by bands similar to those of the mix that are not in its music worlds. Children's music and other separate
    worlds keep to themselves, a radio has its similar bands already, a mix from examples goes by their sound."""
    from . import classify, rules
    worlds = [w for w in cfg["welten"] if w["id"] in rules.welt_ids(playlist)]
    if not worlds or playlist.get("radio") or playlist.get("examples") or any(w.get("separate") for w in worlds):
        return frozenset()
    songs, count, plays = plib.songs, Counter(), Counter()
    for i in ids:
        a = plib._main_artist(songs[i])
        count[a] += 1
        plays[a] += songs[i]["id"] in played
    out = {a.lower() for a in count if a}
    out |= {a.lower() for w in worlds for a in w.get("excludedArtists", []) + w.get("artists", [])}
    seeds = sorted((a for a in count if a), key=lambda a: (-plays[a], -count[a], a))[:SEEDS]
    found = classify.radio_artists(seeds, plib, limit=len(out) + NEAR) if seeds else []
    near = set([a for a in found if a.lower() not in out][:NEAR])
    if not near:
        return frozenset()
    everything = plib.match(rules.build_nsp(cfg, {**playlist, "welt": rules.ALL, "addArtists": []}, ctx))
    return frozenset(i for i in everything if plib._main_artist(songs[i]) in near)


def rested(user, every, day, days=PAUSE_FOR):
    """Song id -> weight factor for what was in one of the account's mixes before this edition (first day `day`): PAUSE
    right after, back to 1 over PAUSE_DAYS – longer or shorter by the mix's `days` of "Avoid recently played". Editions of
    the same day do not count – the order of writing must not matter."""
    out = {}
    if not user or not days or days <= 0:
        return out
    span = PAUSE_DAYS.get(every, PAUSE_DAYS["day"]) * days / PAUSE_FOR
    for entries in feedback.history().values():
        for e in entries if isinstance(entries, list) else ():
            if _account(e) != user.lower():
                continue
            try:
                start = dt.date.fromisoformat(e["day"])
                if start >= day:
                    continue
                gap = (day - feedback.period_end(e.get("every", "day"), start)).days - 1
                factor = PAUSE + (1 - PAUSE) * max(0, gap) / span
                if factor < 1:
                    for sid in e.get("ids") or ():
                        out[sid] = min(factor, out.get(sid, 1.0))
            except (KeyError, TypeError, ValueError):
                continue
    return out


def _account(e):
    """The account of a history entry, lower case ("" for a damaged one)."""
    user = e.get("user") if isinstance(e, dict) else None
    return user.lower() if isinstance(user, str) else ""


def received(user, today):
    """How the songs of the account's mixes were received lately: [(new to the account?, skipped?)] (live plays only)."""
    from . import listen
    editions = []
    for entries in feedback.history().values():
        for e in entries if isinstance(entries, list) else ():
            if _account(e) != user.lower() or not e.get("new"):
                continue
            try:
                start = dt.date.fromisoformat(e["day"])
                editions.append((start, feedback.period_end(e.get("every", "day"), start), set(e["ids"]), set(e["new"])))
            except (KeyError, TypeError, ValueError):   # a damaged entry: one edition less to learn from
                continue
    out = []
    for k in range(1, LEARN_DAYS + 1):
        day = today - dt.timedelta(days=k)
        now = [(ids, new) for start, end, ids, new in editions if start <= day <= end]
        for sid, _start, _before, skipped in listen.judged(user, day) if now else ():
            hit = next((new for ids, new in now if sid in ids), None)
            if hit is not None:
                out.append((sid in hit, skipped))
    return out


def learned(user, today=None):
    """What the account's skips say about songs new to it: 0.5 (skipped much more often than the others) … 2 – from its
    mixes and the smart queue (nextsong.py), only what is clearly more than chance. Worked out once a day."""
    from . import nextsong
    today = today or dt.date.today()
    key = (user.lower(), today)
    with _lock:
        hit = _learned.get(key)
    if hit is None:
        rows = received(user, today)
        for k in range(1, LEARN_DAYS + 1):
            rows += [(new, skipped) for skipped, _cost, _like, new in nextsong.received(user, today - dt.timedelta(days=k))]
        skips = sum(1 for _new, skipped in rows if skipped)
        hit = 2 ** -nextsong._effect([(int(bool(new)), skipped) for new, skipped in rows], 1) \
            if skips >= nextsong.MIN_SKIPS else 1.0
        with _lock:
            if len(_learned) > 64:
                _learned.clear()
            _learned[key] = hit
    return hit


# ---------------------------------------------------------------------------- Smart playlists

def can_grow(cfg, playlist, lib=None):
    """Can new albums join this smart playlist every week (whatever its switch says)? Only with its inherited minimum
    rating, in random order."""
    from . import rules
    return bool(playlist.get("id") and playlist.get("type") != "mix" and playlist.get("minRating") is None
                and (playlist.get("sort") or "random") == "random" and not playlist.get("radio") and _fits(cfg, playlist)
                and rules.inherited_min_rating(cfg, playlist, lib) > 0)


def grows(cfg, playlist, lib=None):
    """Do new albums join this smart playlist every week? Unless its switch is off ("weeklyNew": false)."""
    return playlist.get("weeklyNew") is not False and can_grow(cfg, playlist, lib)


def chooses(cfg, playlist, today=None, lib=None):
    """Would writing this smart playlist now go by what its account plays: the albums of a new week (albums()) or the bands
    it likes ("New from the favorite bands")?"""
    from . import mixer
    if playlist.get("fav"):
        return True
    saved = mixer._load_state().get(playlist.get("id")) or {}
    return grows(cfg, playlist, lib) and not (
        saved.get("day") == mixer.period_start("week", today).isoformat() and isinstance(saved.get("fresh"), list)
        and saved.get("key") == mixer.settings_key(cfg, playlist))


def albums(cfg, playlist, ctx, rules_, min_rating):
    """Names of the albums whose songs never played join a smart playlist this week, whatever their stars – about half as
    many songs as it has already, so about every third one. rules_: the playlist's rules without the rating. The ones
    written stay for the whole week (state/mixes.json, remember()); other ones than in the PAST_WEEKS before."""
    from . import mixer
    if ctx.lib is None or not grows(cfg, playlist, ctx.lib):
        return []
    week = mixer.period_start("week", ctx.today).isoformat()
    key = mixer.settings_key(cfg, playlist)
    saved = mixer._load_state().get(playlist["id"]) or {}
    if saved.get("day") == week and saved.get("key") == key and isinstance(saved.get("fresh"), list):
        return _names(saved["fresh"])
    past = [_names(x) for x in saved.get("past") if isinstance(x, list)] if isinstance(saved.get("past"), list) else []
    if saved.get("day") != week and _names(saved.get("fresh")):
        past = (past + [_names(saved["fresh"])])[-PAST_WEEKS:]
    from .ml import lib_key
    plib = mixer.person_lib(cfg, playlist, ctx.lib)
    memo = (playlist["id"], week, key, lib_key(ctx.lib), lib_key(plib), json.dumps(rules_, sort_keys=True, default=str), min_rating)
    with _lock:
        names = _memo.get(memo)
    if names is None:
        names = _choose(cfg, playlist, ctx, plib, rules_, min_rating, week, {x for names in past for x in names})
        with _lock:
            if len(_memo) > 200:
                _memo.clear()
            _memo[memo] = names
    ctx.fresh[playlist["id"]] = {"day": week, "key": key, "fresh": names, "past": past}
    return names


def _names(x):
    """Album names as stored – a damaged entry gives none."""
    return [n for n in x if isinstance(n, str) and n] if isinstance(x, list) else []


def _choose(cfg, playlist, ctx, plib, rules_, min_rating, week, past):
    from . import mixer, rules, taste
    played = heard(cfg, playlist, plib, ctx.today)
    if len(played) < KNOWN_MIN:
        return []
    songs = plib.songs
    ids = plib.ids({"all": rules_}) if rules_ else frozenset(range(len(songs)))
    inside = plib.ids({"any": [{"gt": {"rating": min_rating - 1}}, {"is": {"loved": True}}]})
    person = rules.person_of(cfg, playlist)
    # 1 star by hand – Navidrome cannot tell them from the automatic stars; kid-safe mode and missing files: Navidrome
    # leaves those songs out anyway
    never = mixer._never(ctx.lib, plib, [person["user"]])
    bad = rules.rude(cfg) if rules.kid_safe(cfg, playlist) else None
    disliked = {songs[i].get("album") for i in ids if songs[i]["id"] in never} if never else ()
    by_name = {}
    for i in ids - inside:
        s = songs[i]
        if s["id"] in played or not s.get("album") or s["album"] in disliked or s.get("missing") or (bad and bad(s)):
            continue
        by_name.setdefault(s["album"], []).append(i)
    sim = taste.matcher(taste.for_person(cfg, ctx.lib, person, ctx.today), plib) \
        if cfg["settings"].get("mixLearn", True) else None
    seed = f"{week}|{playlist['id']}"

    def rank(name):
        fit = sum(sim(i) for i in by_name[name]) / len(by_name[name]) if sim else 0.5
        return math.log(mixer._u(seed, name)) / (taste.factor(fit) ** 3 * min(len(by_name[name]), 10))
    # the ones of the weeks before only when nothing else is left
    order = sorted(by_name, key=lambda n: (n in past, -rank(n), n))
    want, out = len(ids & inside) / 2, []
    for name in order[:ALBUMS_MAX]:
        if want <= 0:
            break
        out.append(name)
        want -= len(by_name[name])
    return sorted(out)


def rule(names, lib=None):
    """The rule for these albums: never played by the playlist's owner – Navidrome checks that itself."""
    from . import rules
    return {"all": [{"is": {"playcount": 0}}, {"any": [rules.is_album(lib, n) for n in names]}]}


def remember(cfg, playlist, ctx):
    """A smart playlist was written: its albums stay for this week."""
    from . import mixer
    entry = ctx.fresh.pop(playlist.get("id"), None)
    if not entry or not entry["fresh"]:
        return
    with mixer._state_lock:
        try:
            write_atomic(mixer.MIX_STATE, json.dumps({**mixer._state_to_write(), playlist["id"]: entry}, ensure_ascii=False))
        except OSError:
            pass   # chosen again next time

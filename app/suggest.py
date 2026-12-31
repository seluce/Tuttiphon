"""Ready-made playlist suggestions and the "to review" list for ongoing care."""
import datetime as dt
import json
import math
import re

from . import deezerapi, i18n, mixer, playlists, rules, scenes
from .i18n import N_, _, _n, _s
from .rules import ALL, BuildContext, join_and

MIN_SONGS = 25


MORNING_SHARE = 0.2   # "Good morning": a world counts with this share of the morning plays
MIN_UNHEARD = 60      # "Discovered for you": at least this many never played songs to choose from
MIN_ALBUMS = 5        # "Album of the week": at least this many never played albums to choose from
MIN_PLAYED = 100      # "Not heard in a while": from this many songs the account has played …
MIN_LOVED = 15        # … and "Favorite songs" from this many it has marked
MIN_SEEDS = 20        # "Mixtape of the week": at least this many liked songs with a sound vector to build it around


def key_of(p):
    """Identity of a suggestion – an existing playlist with the same key means it is taken. Formats there is one of per
    person (good morning, "What everyone likes", the car ride with its sound) do not depend on their worlds, which
    follow the listening; neither do the playlists across all favorite worlds (several worlds)."""
    w = p.get("welt", ALL)
    if p.get("daytime") or p.get("together") or (p.get("sound") and p.get("type") == "mix"):
        w = ALL
    elif isinstance(w, list):
        w = "+".join(sorted(w)) if len(w) < 2 else "favorites"   # i18n-ignore: part of a key
    mix = p.get("mix") if isinstance(p.get("mix"), dict) else {}
    radio = "|radio:" + "+".join(sorted((p.get("radio") or {}).get("seed", []))) if p.get("radio") else ""
    special = ("|fav" if p.get("fav") else "") + (f"|review:{p['review'].get('period', 'month')}" if p.get("review") else "") \
        + ("|together" if p.get("together") else "") + ("|sound" if p.get("sound") else "") \
        + (f"|daytime:{p['daytime']}" if p.get("daytime") else "") + ("|unheard" if p.get("unheard") else "") \
        + ("|album" if p.get("album") else "") + ("|episodes" if p.get("episodes") else "") \
        + ("|mixtape" if p.get("mixtape") else "") \
        + ("|examples:" + "+".join(sorted(x.get("id", "") for x in p["examples"].get("like", []))) if p.get("examples") else "") \
        + (f"|flavor:{mix['flavor']}" if mix.get("flavor") else "")
    return f"{p.get('person')}|{w}|{p.get('stil', ALL)}|{'hits' if p.get('hits') else ''}" + ("|mix" if p.get("type") == "mix" else "") + radio + special


PERSONAL = ("unheard", "album", "episodes", "mixtape", "daytime", "fav", "review")   # made from the account's own listening


def _content_key(p):
    """Like key_of, but without the person: the same music, no matter for whom – except what is made from the
    account's own listening (discovered, album of the week, next episode, good morning, favorite bands, recap, own
    sound): that is never the same for two people."""
    mix = p.get("mix") if isinstance(p.get("mix"), dict) else {}
    personal = any(p.get(k) for k in PERSONAL) or mix.get("flavor") == "geschmack"
    return key_of(p if personal else {**p, "person": None})


def dislikes_of(person):
    return set((person.get("dislikes") or {}).get("artists", []))


def _existing_keys(cfg):
    return {key_of(p) for p in cfg["playlists"] if p.get("status") != "papierkorb" and p.get("rules") is None}   # i18n-ignore: stored value


def _taken_names(cfg):
    """(person, name in lower case) of every playlist that is not in the trash – a suggestion with the same name
    would be a second playlist of that name, e.g. when an older form of a format (“What everyone likes” from before
    the family's shared taste) has a different key."""
    out = set()
    for p in cfg["playlists"]:
        if p.get("status") == "papierkorb":   # i18n-ignore: stored value
            continue
        try:
            out.add((p.get("person"), rules.playlist_name(cfg, p).casefold()))
        except (KeyError, TypeError, ValueError):   # a world or vibe that no longer exists: no name to compare
            continue
    return out


def _mapping_of(cfg, nsp):
    """World × vibe of handmade rules (playlists.guess_mapping()) – one odd file must never stop the suggestions."""
    try:
        return playlists.guess_mapping(cfg, nsp)
    except Exception:   # noqa: BLE001
        return None


def _shared_content(cfg, handmade_list):
    """Content that already exists for everyone (the family's playlists) – including handmade ones."""
    public = {p["id"] for p in cfg.get("personen", []) if p.get("family")}   # the family's: for everyone
    keys = {_content_key(p) for p in cfg["playlists"]
            if p.get("status") != "papierkorb" and p.get("rules") is None and p.get("person") in public}   # i18n-ignore: stored value
    for h in handmade_list:
        m = _mapping_of(cfg, h.get("nsp", {}))
        if m:
            keys.add(_content_key(m))
    for p in cfg["playlists"]:   # taken-over playlists with their own rules
        if p.get("rules") is not None and p.get("takeover"):
            m = _mapping_of(cfg, {"all": p["rules"], "name": p.get("originalName")})
            if m:
                keys.add(_content_key(m))
    return keys


def _by_artist(lib, ids):
    from collections import Counter
    return Counter(lib.songs[i].get("displayAlbumArtist") or lib.songs[i].get("artist") for i in ids)


def coherence(cfg, lib, ctx, p):
    """Share of the songs whose artists mostly (≥ 50 %) belong to this vibe."""
    combo = _by_artist(lib, lib.match(rules.build_nsp(cfg, p, ctx)))
    base = _by_artist(lib, lib.match(rules.build_nsp(cfg, {**p, "stil": ALL}, ctx)))
    n = sum(combo.values())
    if not n:
        return 0
    return sum(c for a, c in combo.items() if base.get(a) and c / base[a] >= 0.5) / n


def _reason(top, n):
    names = [a for a, _ in top[:3] if a]
    more = " …" if len(top) > 3 else ""
    if names:
        return _n(n, "{n} song by {artists}", "{n} songs by {artists}", artists=", ".join(names) + more)
    return _n(n, "{n} song", "{n} songs")


def suggestions(cfg, lib, today=None, per_person=10, handmade_list=(), only_person=None):
    """only_person: only ideas for this person – including those that already exist visible to everyone
    (marked "shared"), e.g. for the "New person" assistant."""
    today = today or dt.date.today()
    ctx = BuildContext(lib, today)
    existing = _existing_keys(cfg) | set(cfg.get("dismissed", []))
    taken = _taken_names(cfg)
    shared = _shared_content(cfg, handmade_list)
    welten = {w["id"]: w for w in cfg["welten"]}
    stile = cfg["stile"]
    # the family (if there is one): "Our …" names and the family-wide ideas (car ride, What everyone likes)
    family = next((p["id"] for p in cfg.get("personen", []) if p.get("family")), None)
    persons = sorted(cfg.get("personen", []), key=lambda p: p["id"] != family)   # the family first
    mix_cache = {}
    out = []
    # taste per account from what is played in Navidrome/Symfonium (taste.py) – adds to the preferences set by hand
    from . import taste
    profiles = {}
    for person in persons:
        if not only_person or person["id"] == only_person:
            try:
                prof = taste.for_person(cfg, lib, person, today)
            except Exception:   # noqa: BLE001 – suggestions must never fail because of one profile
                prof = None
            if prof and prof.get("enough"):
                profiles[person["id"]] = prof

    def names(person, plain, ours=None, **values):
        """(name for Navidrome in the server language, title for the card in the page language) of a format: the
        family's own wording where it has one ("Our album of the week"), otherwise the person's prefix in front of the
        format – like every other playlist of theirs ("Anna · Album of the week")."""
        if ours and person["id"] == family:
            return _s(ours, **values), _(ours, **values)   # i18n-ignore – N_ constants
        prefix = person.get("prefix") or ""
        return prefix + _s(plain, **values), prefix + _(plain, **values)   # i18n-ignore – N_ constants

    def add(p, score, title=None, why=None, group=None, because=None, only=None, core=False, count=None, small=False,
            least=MIN_SONGS):
        if rules.sound_of(cfg, p) and p.get("type") != "mix":   # sound vibes only exist as mixes
            p = {**p, "type": "mix", "mix": p.get("mix") or {"size": 50, "perArtist": 3, "every": "week"}}
        k = key_of(p)
        if k in existing:
            return
        person = next((x for x in persons if x["id"] == p.get("person")), {})
        has_dislikes = any(person.get("dislikes", {}).values())
        is_shared = _content_key(p) in shared and not (has_dislikes and not person.get("family"))
        if is_shared and not only_person:
            return   # already exists visible to everyone (or as a handmade playlist)
        nsp = rules.build_nsp(cfg, p, ctx)
        if (p.get("person"), nsp["name"].casefold()) in taken:
            return   # the person already has a playlist of this name (an older form of the format, say)
        ids = rules.apply_sound(cfg, lib, p, rules.owner_matches(cfg, lib, p, nsp) or frozenset())
        if only is not None:   # e.g. only what the person's account has never played
            ids = frozenset(i for i in ids if lib.songs[i]["id"] in only)
        n = len(ids)
        if not n or not small and n < (MIN_UNHEARD if p.get("unheard") else least):
            return   # small: a few whole episodes are enough
        top = lib.top_artists(ids, 6)
        distinct = len(top)
        if not small and (distinct < 2 or (top and top[0][1] / n > 0.8 and distinct < 4)):
            return   # basically just one artist
        existing.add(k)
        if person.get("family"):
            shared.add(_content_key(p))
        # sound taste (soundtaste.py): what sounds more like what the person plays than the library on average moves up
        heard = (profiles.get(p.get("person")) or {}).get("soundTaste")
        if heard:
            bonus = heard.bonus(lib, ids)
            score += bonus
            if bonus >= 0.15 and not because:
                because = _("From listening")
        out.append({"key": k, "playlist": p, "name": nsp["name"], "title": title or nsp["name"],
                    "why": why or _reason(top, n), "count": n if count is None else count, "topArtists": lib.artist_rows(ids, 6),
                    "covers": lib.covers(ids), "score": round(score, 3) - (1 if is_shared else 0), "group": group,
                    "person": p.get("person"), "shared": is_shared, "because": because, "core": core and not is_shared})

    def mix_count(person, wid):
        k = (person, wid)
        if k not in mix_cache:
            mix_cache[k] = rules.count(cfg, lib, {"person": person, "welt": wid, "stil": ALL}, ctx)
        return mix_cache[k]

    def offer(p, score, title, why, group, because=None, min_songs=8, core=False):
        """Suggestion without the rules for normal playlists (minimum count, several bands) – for favorite bands and recap."""
        k = key_of(p)
        if k in existing:
            return
        from .mixer import pick
        nsp = rules.build_nsp(cfg, p, ctx)
        if (p.get("person"), nsp["name"].casefold()) in taken:
            return
        ids = frozenset(pick(cfg, lib, p, nsp)[0]) if p.get("type") == "mix" else lib.match(nsp)
        if len(ids) < min_songs:
            return
        existing.add(k)
        out.append({"key": k, "playlist": p, "name": nsp["name"], "title": title, "why": why, "count": len(ids),
                    "topArtists": lib.artist_rows(ids, 6), "covers": lib.covers(ids), "score": score, "group": group,
                    "person": p.get("person"), "shared": False, "because": because, "core": core})

    def special(person, prof):
        pid = person["id"]
        favs = rules.favorite_artists(cfg, person, ctx)
        if favs:
            # name: goes to Navidrome (server language); title: the card (language of the page)
            name, title = names(person, N_("New from favorite bands"), N_("New from our favorite bands"))
            offer({"person": pid, "welt": ALL, "stil": ALL, "fav": {"days": 60}, "sort": "neu", "minRating": 0, "name": name},   # i18n-ignore: stored value
                  2.3, title, _("what the favorite bands added in the last two months – newest first"), pid,
                  because=_("From listening") if prof else None, min_songs=5, core=True)
        from .mixer import mix_day
        for period, score, why in (("month", 2.0, _("the most played songs of last month – changes on the first of the "
                                                    "month, it stays one playlist")),
                                   ("year", 1.4, _("the most played songs of the year – in January the whole previous year"))):
            p = {"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "review": {"period": period},
                 "mix": {"size": 50, "perArtist": 0, "perAlbum": 0, "every": "month"}}
            with i18n.speaking(i18n.current()):   # the card's title in the language of the page
                title = rules.review_name(cfg, p, mix_day())
            offer(p, score, title, why, pid, because=_("From listening"), min_songs=20, core=period == "month")

    def played_worlds(x):
        """Worlds a family member's account plays – for the family's playlists everything, also what the person keeps
        out of their own taste (children's music a parent plays for the kids still belongs to the family's music)."""
        prof = profiles.get(x["id"]) or {}
        if taste.excluded(x):
            try:
                prof = taste.profile(cfg, lib, x["user"], today) or prof
            except Exception:   # noqa: BLE001 – suggestions must never fail because of one profile
                pass
        return [w for w, share in prof.get("welten", []) if share >= 0.08 and w in welten]

    def car_mix(owner, members):
        """Car ride: an hour from the family's worlds – with kids' songs, without songs for falling asleep, new every day."""
        wl = []
        for x in [owner] + members:
            wl += [w for w in (x.get("likes") or {}).get("welten", []) if w in welten]
            wl += played_worlds(x)
        wl = list(dict.fromkeys(wl))
        if not wl:
            return
        p = {"person": owner["id"], "welt": wl, "stil": ALL, "type": "mix", "name": _s("Car ride"),
             "sound": {"arousal": [0.35, 1]}, "mix": {"size": 60, "minutes": 60, "perArtist": 2, "every": "day", "avoidRecent": 7}}
        if len(members) >= 2:
            p["together"] = [x["id"] for x in members]
        add(p, 2.0, title=_("Car ride"), why=_("an hour for the road every day – music everyone likes, kids’ songs included, nothing "
                                      "to fall asleep to"),
            group=owner["id"], because=_("From listening") if members else None)

    def album_week(person):
        """"Album of the week": one whole album the account has never played, by its taste (mixer.album_order)."""
        from . import taste
        plib = taste._person_lib(cfg, lib, person["user"])
        if plib is None:
            return
        pid = person["id"]
        name, title = names(person, N_("Album of the week"), N_("Our album of the week"))
        p = {"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "album": True, "mix": {"every": "week"}, "name": name}
        if key_of(p) in existing:
            return
        cands = mixer.album_candidates(cfg, lib, plib, p, rules.build_nsp(cfg, p, ctx), today)
        if len(cands) < MIN_ALBUMS:
            return
        best = {aid for _w, aid in sorted(cands, reverse=True)[:12]}   # the card shows the best fitting albums
        add(p, 2.5, title=title,
            why=_("One whole album a week that this account has never played – by a favorite band or in its sound, in "
                  "album order."), group=pid, because=_("From listening"), core=True, count=len(cands),
            only={s["id"] for s in lib.songs if s.get("albumId") in best})

    def mixtape_week(person):
        """"Mixtape of the week": songs of several bands that belong together like an album, around a song the account
        likes (mixer.mixtape_order) – only with the AI sound analysis."""
        from . import similar, taste
        plib = taste._person_lib(cfg, lib, person["user"])
        idx = similar.index(plib) if plib is not None else None
        if idx is None:
            return
        pid = person["id"]
        name, title = names(person, N_("Mixtape of the week"), N_("Our mixtape of the week"))
        p = {"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "mixtape": True, "mix": {"every": "week"}, "name": name}
        if key_of(p) in existing:
            return
        pool = rules.apply_sound(cfg, plib, p, plib.match(rules.build_nsp(cfg, p, ctx)))
        seeds = mixer.mixtape_seeds(cfg, plib, p, pool, idx, today)
        if len(seeds) < MIN_SEEDS:
            return
        best = sorted(seeds, key=lambda i: -seeds[i])[:40]   # the card shows the songs it is most often built around
        add(p, 2.45, title=title,
            why=_("Every week 12 songs of different bands around a song this account likes – they belong together like an "
                  "album: a strong start, a calm ending."), group=pid, because=_("From listening"), core=True,
            count=len(seeds), only={plib.songs[i]["id"] for i in best}, small=True)

    def next_episode(person):
        """"Next episode": the next episode of every audio play series the account listened to lately
        (mixer.episode_order) – also without a stored password, from the live plays."""
        spoken = [w["id"] for w in cfg["welten"] if w.get("scene") == rules.SPOKEN_SCENE]
        if not spoken:
            return
        pid = person["id"]
        name, title = names(person, N_("Next episode"))
        p = {"person": pid, "welt": spoken, "stil": ALL, "type": "mix", "episodes": True, "mix": {"every": "day"},
             "name": name}
        if key_of(p) in existing:
            return
        plib = mixer.person_lib(cfg, p, lib)
        order, n = mixer.episode_order(cfg, lib, plib, p, rules.build_nsp(cfg, p, ctx), today)
        if not order:
            return
        add(p, 2.6, title=title,
            why=_("For every audio play series this account listens to, the episode that comes next – new every day, the "
                  "series heard last first."), group=pid, because=_("From listening"), core=True, count=n,
            only={plib.songs[i]["id"] for i in order}, small=True)

    def morning_mix(person):
        """"Good morning" from the listening clock (listenclock.py): only if the account really listens in the
        morning – with its usual length, the worlds of its mornings and their sound (mixer.morning_sound)."""
        from . import listenclock
        from . import taste
        info = listenclock.morning_of(cfg, lib, person["user"], today, taste.excluded(person))
        if not info:
            return
        pid = person["id"]
        index = lib.index_of()
        plays = {index[sid]: n for sid, n in info["songs"].items() if sid in index}
        total = sum(plays.values()) or 1
        shares = []
        for w in cfg["welten"]:   # worlds that make up at least a fifth of the morning plays – otherwise everything
            block = rules.welt_block(w, ctx)
            if block:
                ids = lib.ids({"any": block})
                share = sum(n for i, n in plays.items() if i in ids) / total
                if share >= MORNING_SHARE:
                    shares.append((share, w["id"]))
        wl = [wid for _share, wid in sorted(shares, reverse=True)[:3]]
        name, title = names(person, N_("Good morning"))
        why = _("{minutes} minutes every morning, for the usual listening on weekdays around {time} – starts calm, gets "
                "livelier and sounds like the mornings.", minutes=info["minutes"], time=info["at"]) if info["weekdays"] else \
            _("{minutes} minutes every morning, for the usual listening around {time} – starts calm, gets livelier and "
              "sounds like the mornings.", minutes=info["minutes"], time=info["at"])
        add({"person": pid, "welt": wl or ALL, "stil": ALL, "type": "mix", "daytime": "morning", "name": name,
             "mix": {"size": 40, "minutes": info["minutes"], "perArtist": 2, "every": "day", "avoidRecent": 3}},
            2.3, title=title, why=why, group=pid, because=_("From listening"), core=True)

    def discover_mix(person):
        """"Discovered for you" (like Spotify's Discover Weekly, inside the own library): 30 songs the account has
        never played, picked by its taste (mixer: taste counts like "Your sound"), new every Monday."""
        from . import taste
        plib = taste._person_lib(cfg, lib, person["user"])
        if plib is None:
            return
        never = {plib.songs[i]["id"] for i in mixer.unheard(plib, range(len(plib.songs)))}
        pid = person["id"]
        name, title = names(person, N_("Discovered"), N_("Discovered for us"))
        add({"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "unheard": True, "name": name,
             "mix": {"size": 30, "perArtist": 2, "perAlbum": 1, "every": "week"}},
            2.6, title=title, why=_("30 songs from the library that this account has never played, picked to fit the "
                                    "taste – new every Monday."), group=pid, because=_("From listening"), only=never,
            core=True)

    def family_mix(owner):
        """The family's car ride and What everyone likes: the taste of every person with enough listening counts the
        same (the family itself is not a member)."""
        if not owner:
            return
        members = [x for x in persons if not x.get("family") and x["id"] in profiles]
        car_mix(owner, members)
        if len(members) < 2:
            return
        wl = []
        for x in [owner] + members:
            wl += [w for w in (x.get("likes") or {}).get("welten", []) if w in welten]
            wl += played_worlds(x)
        names = [x["name"] for x in members]
        add({"person": owner["id"], "welt": list(dict.fromkeys(wl)) or ALL, "stil": ALL, "type": "mix",
             "name": _s("What everyone likes"), "together": [x["id"] for x in members],
             "mix": {"size": 50, "perArtist": 2, "every": "week", "flavor": "ausgewogen"}},
            2.5, title=_("What everyone likes"),
            why=_("Songs that {names} all like – new every week, good for the car ride", names=join_and(names)),
            group=owner["id"], because=_("From listening"), core=True)


    for person in persons:
        pid = person["id"]
        if only_person and pid != only_person:
            continue
        next_episode(person)   # also for a profile without favorites yet (a child listening to audio plays)
        likes = person.get("likes", {})
        prof = profiles.get(pid)
        # favorite worlds – not those the person keeps out of their taste (children's music played for the kids): they
        # stay the family's (car ride, What everyone likes), but are no suggestion for the person
        left_out = set(taste.excluded(person) or ())
        fav_w = [w for w in likes.get("welten", []) if w in welten and w not in left_out]
        # favorite worlds recognized from listening (at least 8 % of what was played), at most three
        heard_w = [w for w, share in (prof or {}).get("welten", []) if share >= 0.08 and w in welten and w not in fav_w][:3]
        liked_w = fav_w + heard_w
        liked_s = set(likes.get("stile", []))
        if not liked_w and not liked_s and pid != family:
            k = f"likes|{pid}"
            if k not in existing:
                out.append({"key": k, "kind": "likes", "person": pid, "group": pid, "score": 3.0, "core": True,
                            "title": _("What does {name} like to listen to?", name=person["name"]),
                            "why": _("Choose favorite worlds and vibes – then matching suggestions show up here."),
                            "count": None, "topArtists": []})
            continue
        ranked = [w for w, _share in (prof or {}).get("welten", []) if w in liked_w]   # most played first
        core_worlds = (ranked + [w for w in liked_w if w not in ranked])[:2]
        for wid in liked_w:
            w = welten[wid]
            base = 1.0 + (0.4 if wid in fav_w or wid in heard_w else 0)
            because = _("Played often") if wid in heard_w else None
            # mix and hits of the world
            add({"person": pid, "welt": wid, "stil": ALL}, base + 0.5, group=pid, because=because)
            total = mix_count(pid, wid) or 1
            hits = {"person": pid, "welt": wid, "stil": ALL, "hits": True}
            if rules.count(cfg, lib, hits, ctx) <= 0.75 * total:   # otherwise the mix already is "the hits"
                add(hits, base + 0.45, title=_("{world} – The Hits", world=w["name"]),
                    why=_("the most popular songs of the typical bands"), group=pid)
            max_share = 0.85 if w.get("separate") else 0.6   # kids × rock yes, indie × pop rather not
            for s in stile:
                if s.get("group") in ("Zeitreise", "Spezial") or s["id"] in ("klang-schlaf", "klang-morgen"):   # daily-routine mixes further down
                    continue
                seasonal = bool(s.get("season")) or s.get("kind") == "season"
                if seasonal and s.get("kind") != "season" and not rules.season_soon(s.get("season"), today):
                    continue
                p = {"person": pid, "welt": wid, "stil": s["id"]}
                n = rules.count(cfg, lib, p, ctx)
                if n is None or n < MIN_SONGS or (n / total > max_share and not seasonal):
                    continue   # almost the same as the mix
                if not w.get("separate") and not seasonal and coherence(cfg, lib, ctx, p) < 0.5:
                    continue   # only randomly tagged single albums (e.g. "Indie × Jazz")
                score = base + 0.25 * min(1, math.log10(n) / 2.5) + (0.5 if s["id"] in liked_s else 0)
                if s.get("group") == "Thema":
                    score += 0.3 if w.get("separate") else 0.05
                if seasonal:
                    score += 0.6
                add(p, score, group="saison" if seasonal else pid)

        # "all" playlists only for the family or with matching preferences
        if pid == family or liked_s:
            own = taste._person_lib(cfg, lib, person.get("user"))   # None: no password
            played = sum(1 for s in own.songs if s.get("played")) if own else 0
            for s in stile:
                if s.get("kind") == "season" or s.get("excludeElsewhere", {}).get("albums") and not s.get("season"):
                    continue
                if s.get("season") and not rules.season_soon(s.get("season"), today):
                    continue
                mine = s["id"] in ("wiederentdecken", "lieblinge")
                if mine and own is None or s["id"] == "wiederentdecken" and played < MIN_PLAYED:
                    continue
                if liked_s and s["id"] not in liked_s and pid != family:
                    continue
                score = 0.8 + (0.5 if s["id"] in liked_s else 0) + (0.6 if s.get("season") else 0) \
                    + (0.15 if s.get("group") in ("Zeitreise", "Spezial") else 0)
                add({"person": pid, "welt": ALL, "stil": s["id"]}, score, group="saison" if s.get("season") else pid,
                    least=MIN_LOVED if s["id"] == "lieblinge" else MIN_SONGS)

        # Daily Mixes: one per favorite world, new every day, at most 3 per band
        for wid in liked_w:
            if pid != family and wid not in fav_w and wid not in heard_w:
                continue
            w = welten[wid]
            add({"person": pid, "welt": wid, "stil": ALL, "type": "mix", "mix": {"size": 50, "perArtist": 3}},
                1.75 + (0.3 if w.get("separate") else 0), title=f"Daily Mix · {w['name']}",
                why=_("50 new songs every day – at most 3 per band, never twice in a row"), group=pid,
                core=wid in core_worlds)
        if len(liked_w) >= 2 and pid != family:
            name, title = names(person, N_("Daily Mix"))
            add({"person": pid, "welt": liked_w, "stil": ALL, "type": "mix", "name": name,
                 "mix": {"size": 60, "perArtist": 2, "flavor": "ausgewogen"}},
                2.1, title=title, why=_("new every day from all favorite worlds, at most 2 per band"), group=pid)
            name, title = names(person, N_("Discoveries"))
            add({"person": pid, "welt": liked_w, "stil": ALL, "type": "mix", "name": name,
                 "mix": {"size": 40, "perArtist": 2, "flavor": "entdecken", "avoidRecent": 30}},
                1.6, title=title, why=_("Songs that rarely or never played – different ones every day"), group=pid)

        # Radio: favorite bands (or the biggest bands of the favorite worlds) + similar bands – new every week
        seeds = [a for a in likes.get("artists", []) if a not in dislikes_of(person)][:3]
        heard_seeds = set()
        if not seeds and prof:   # the most played bands
            seeds = [a for a, _ in prof["artists"] if a not in dislikes_of(person)][:3]
            heard_seeds = set(seeds)
        if not seeds and liked_w:
            seeds = [a for a, _ in lib.top_artists(lib.match(rules.build_nsp(cfg, {"person": pid, "welt": liked_w[0], "stil": ALL}, ctx)), 2)]
        for seed in seeds:
            add({"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "radio": {"seed": [seed]},
                 "mix": {"size": 50, "perArtist": 3, "every": "week"}}, 1.65 + (0.3 if seed in heard_seeds else 0),
                title=f"Radio · {seed}", why=_("{band} and similar bands from your library – new every week", band=seed), group=pid,
                because=_("Played often") if seed in heard_seeds else None)

        if prof:
            # "Your sound": what sounds like the person's taste, from the whole library (sound, AI style, bands)
            sound_name, sound_title = names(person, N_("Sound"), N_("Our sound"))
            add({"person": pid, "welt": ALL, "stil": ALL, "type": "mix", "minRating": 0, "name": sound_name,
                 "mix": {"size": 50, "perArtist": 2, "every": "day", "flavor": "geschmack", "avoidRecent": 14}},
                2.4, title=sound_title,
                why=_("Songs from the whole library that sound like what gets listened to and liked – new every day"),
                group=pid, because=_("From listening"), core=True)
            if any(x["id"] == "wiederentdecken" for x in stile):
                add({"person": pid, "welt": ALL, "stil": "wiederentdecken"}, 1.7,
                    why=_("Favorite songs that haven’t played for a long time"), group=pid, because=_("From listening"),
                    core=True)

        # sound mixes (from the sound analysis): for falling asleep, for running wild, good mood – per favorite world
        for wid in liked_w[:2]:
            for sid, why in (("klang-schlaf", _("half an hour every evening that gets calmer and calmer and fades out "
                                                "without vocals if possible")),
                             ("klang-morgen", _("half an hour every morning that starts friendly and calm and gets livelier")),
                             ("klang-toben", _("fast, loud and danceable – recognized by the sound")),
                             ("klang-gute-laune", _("happy songs, recognized by the sound and the mood of the tags"))):
                st_ = next((x for x in cfg["stile"] if x["id"] == sid), None)
                if not st_ or (sid == "klang-morgen" and prof):   # with listening data only from the clock (morning_mix)
                    continue
                if sid in ("klang-schlaf", "klang-morgen"):   # daily routine: fixed length instead of a song count, new every day
                    stored, title = names(person, N_("Good night · {world}") if sid == "klang-schlaf" else
                                          N_("Good morning · {world}"), world=welten[wid]["name"])
                    add({"person": pid, "welt": wid, "stil": sid, "type": "mix", "name": stored,
                         "mix": {"size": 40, "minutes": 30, "perArtist": 2, "every": "day", "avoidRecent": 3}},
                        (1.7 if sid == "klang-schlaf" else 1.65) + (0.3 if welten[wid].get("separate") else 0), title=title, why=why, group=pid)
                    continue
                add({"person": pid, "welt": wid, "stil": sid, "type": "mix", "mix": {"size": 40, "perArtist": 3, "every": "week"}},
                    1.55, title=f"{st_['name']} · {welten[wid]['name']}", why=why, group=pid)

        # new from the favorite bands, recap "Your October" – from what is played and liked
        special(person, prof)
        if prof:
            discover_mix(person)
            album_week(person)
            mixtape_week(person)
            morning_mix(person)

        # personal smart playlist across all favorite worlds (“All Sorts” – not a mix: “Mix” is for real mixes)
        if len(liked_w) >= 2 and pid != family:
            name, title = names(person, N_("All Sorts"))
            add({"person": pid, "welt": liked_w, "stil": ALL, "minRating": 3, "name": name},
                2.2, title=title, why=_("across all favorite worlds, from ★★★"), group=pid)
            if any(x["id"] == "neu" for x in stile) and "neu" not in liked_s:   # i18n-ignore: vibe id (may be deleted; liked: above)
                name, title = names(person, N_("Newly added"))
                add({"person": pid, "welt": liked_w, "stil": "neu", "name": name},   # i18n-ignore: stored value
                    1.9, title=title, why=_("what is new in the favorite worlds"), group=pid)

    # the family's car ride and "What everyone likes" (at least two people who have listened enough) – only with a family
    if not only_person and family:
        family_mix(next((x for x in persons if x["id"] == family), None))

    # new music worlds from the scene catalog
    linked = {w.get("scene") for w in cfg["welten"]}
    index = lib.artist_index()
    auto_welten = (cfg["settings"].get("welten") or {}).get("auto", True)
    for sc in ([] if only_person or auto_welten else scenes.catalog()):
        k = f"scene|{sc['id']}"
        if sc["id"] in linked or k in existing:
            continue
        present = scenes.members(sc["id"], index)
        if len(present) < 4:
            continue
        welt = {"id": sc["id"], "name": sc["name"], "icon": sc["icon"], "artists": [], "albums": [], "genres": [],
                "excludeTitles": [], "excludeAlbums": [], "minRating": 3, "minDuration": None, "separate": False,
                "scene": sc["id"], "autoScene": True, "excludedArtists": []}
        tmp = {**cfg, "welten": cfg["welten"] + [welt]}
        ids = lib.match(rules.build_nsp(tmp, {"person": None, "welt": sc["id"],
                                              "stil": ALL}, BuildContext(lib, today)))
        if len(ids) < MIN_SONGS:
            continue
        aid = lib.artist_ids()
        # does the scene fit what someone plays often? Then further up and with a reason
        present_set, heard_here, boost = set(present), [], 0.0
        for prof in profiles.values():
            hits = [(a, sh) for a, sh in prof["artists"] if a in present_set]
            boost = max(boost, sum(sh for _, sh in hits))
            heard_here += [a for a, _ in hits if a not in heard_here]
        out.append({"key": k, "kind": "scene", "scene": sc["id"], "welt": welt, "name": sc["name"],
                    "title": _("New music world: {name}", name=sc["name"]), "why": sc.get("description", ""),
                    "count": len(ids), "topArtists": [[a, 0, aid.get(a)] for a in present[:8]], "bands": present,
                    "bandIds": [aid.get(a) for a in present], "covers": lib.covers(ids),
                    "score": 1.5 + 0.1 * min(len(present), 10) + (1.0 + 3 * boost if boost >= 0.03 else 0),
                    "group": "welten", "person": None,
                    "because": _("Played often: {bands}", bands=", ".join(heard_here[:3])) if boost >= 0.03 else None})

    # the core set first (the formats that work: few, with a fixed rhythm), then the other ideas by score; the core set
    # does not count against the limit per person, which keeps the other ideas clear
    out.sort(key=lambda x: (not x.get("core"), -x["score"]))
    seen, result = {}, []
    for s in out:
        g = s["group"]
        if s.get("core"):
            result.append(s)
            continue
        seen[g] = seen.get(g, 0) + 1
        if seen[g] <= (per_person if g not in ("saison", "welten") else 12):
            result.append(s)
    return result


UNUSED_DAYS = 90
COUNTED_DAYS = 14   # an account last counted before that (another password, the plugin is gone): its plays are not known
UNHEARD_MIX_DAYS = 12   # a mix whose finished editions cover this many days without a single play: hint to pause it


def unused_playlists(cfg, lib, only_persons=None, today=None):
    """Active playlists from which not a single song has played for 90 days – on any account. Only where Tuttiphon can
    know that: the playlist is at least that old, and the account of its person (the family's playlists: every account)
    has been counted that long (recap). Not where the songs change by themselves: seasons, rules.moving(). -> [playlist]"""
    from . import rueckblick
    today = today or dt.date.today()
    start = today - dt.timedelta(days=UNUSED_DAYS)
    lately = (today - dt.timedelta(days=COUNTED_DAYS)).isoformat()
    played, unknown = set(), set()
    for x in cfg["personen"]:
        days = rueckblick.counted(x["user"])
        if not days or days[0] > start.isoformat() or days[1] < lately:
            unknown.add(x["id"])
        played |= set(rueckblick.plays_between(x["user"], start, today)[0])
    known = {x["id"] for x in cfg["personen"]} - unknown
    if not known:
        return []
    ctx = BuildContext(lib, today)
    # seasonal playlists rest part of the year, “Right for the season” gets other songs with every season – unplayed is normal
    seasonal = {s["id"] for s in cfg["stile"] if s.get("season") or s.get("kind") == "season"}

    def silent(songs, nsp):   # it has songs, and none of them was played
        pool = songs.match(nsp)
        return bool(pool) and not any(songs.songs[i]["id"] in played for i in pool)
    out = []
    for p in cfg["playlists"]:
        if p.get("status", "aktiv") != "aktiv" or (p.get("created") or "") > start.isoformat():   # i18n-ignore: stored value
            continue
        if p.get("stil") in seasonal or rules.moving(cfg, p):
            continue
        if only_persons is not None and p.get("person") not in only_persons:
            continue
        if p.get("person") not in known or unknown and rules.for_everyone(cfg, p):
            continue
        try:
            nsp = rules.build_nsp(cfg, p, ctx)
            account = rules.needs_account(nsp)
            if not account and not silent(lib, nsp):
                continue
            own = mixer.owner_lib(cfg, p, lib)   # the songs its owner gets: by their own stars and favorites
            if silent(own, nsp) if own is not None else not account:
                out.append(p)
        except playlists.BROKEN:
            continue
    return out


def _maybe_heard(cfg, playlist):
    """A mix of the family without a play of its own: can it have been heard on a person's account? Where the plays arrive
    live, the mix would have been recognized (listen.family_summary()). Otherwise every play of one of its songs in the
    time of its edition may come from it – and with an account that is not counted nobody knows."""
    from . import feedback, listen, rueckblick
    today = dt.date.today()
    for e in feedback.history().get(playlist["id"], [])[-feedback.KEEP_PERIODS:]:
        try:
            start = dt.date.fromisoformat(e["day"])
        except (KeyError, TypeError, ValueError):   # as in feedback.usage()
            continue
        end = feedback.period_end(e.get("every", "day"), start)
        for x in cfg["personen"] if end < today else ():
            if x.get("family") or listen.has_live(x["user"], start, end):
                continue
            days = rueckblick.counted(x["user"])
            if (not days or days[0] > start.isoformat() or days[1] < end.isoformat()
                    or set(e.get("ids") or []) & set(rueckblick.plays_between(x["user"], start, end)[0])):
                return True
    return False


# What a playlist selects and orders – everything else (name, file, cover, visibility …) does not count when comparing
CONTENT_FIELDS = ("welt", "stil", "type", "hits", "radio", "fav", "review", "together", "daytime", "unheard", "heard",
                  "album", "episodes", "mixtape", "examples", "minRating", "minDuration", "notPlayedDays", "addArtists", "excludeArtists", "sound", "mix",
                  "sort", "sortRaw", "limit", "rulesExtra", "rulesOp", "yearRound", "weeklyNew")


def duplicate_playlists(cfg):
    """Active playlists of the same person with exactly the same selection. -> [[playlist, playlist, …]]"""
    groups = {}

    def norm(v):   # the order in lists does not matter
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            return sorted(v)
        return v
    for p in cfg["playlists"]:
        if p.get("status", "aktiv") == "aktiv" and p.get("rules") is None:   # i18n-ignore: stored value
            k = json.dumps({"person": p.get("person"),
                            **{f: norm(p.get(f)) for f in CONTENT_FIELDS}}, sort_keys=True, default=str)
            groups.setdefault(k, []).append(p)
    return [g for g in groups.values() if len(g) > 1]


TASTE_HINT_SHARE = 0.2   # a separate world (children, audio plays …) with this share of what an account plays: hint
CHILD_HINT_SHARE = 0.5   # children's music with this share: probably a child's own account – ask the administrator


def taste_hints(cfg, lib, only_persons=None):
    """"To review": a person's own account plays a lot from a separate music world (e.g. children's music for the kids)
    that still counts for their taste – offer to keep it out (person.tasteExclude); the administrator can also make it
    a child profile. If children's music (rules.child_candidates(), each song once) makes up most of it
    (CHILD_HINT_SHARE), it is probably a child's own account: then only the administrator (only_persons None) is
    asked whether it is a child profile, and nobody gets a hint to keep music out. Not for the family, not for
    child profiles. -> [(key, level, title, text, actions)]"""
    from . import taste
    family = next((p["id"] for p in cfg.get("personen", []) if p.get("family")), None)
    separate = {w["id"]: w for w in cfg["welten"] if w.get("separate")}
    candidates = rules.child_candidates(cfg)
    admin = only_persons is None
    out = []
    for p in cfg["personen"]:
        if not separate or p["id"] == family or p.get("child") \
                or (only_persons is not None and p["id"] not in only_persons):
            continue
        try:
            prof = taste.profile(cfg, lib, p["user"])   # everything the account plays – also what is left out
        except Exception:   # noqa: BLE001 – no password, Navidrome briefly gone
            continue
        if not prof or not prof.get("enough"):
            continue
        left_out = set(taste.excluded(p))
        child = {"label": _("Child profile"), "do": "childProfile", "person": p["id"]}
        if not candidates & left_out and (prof.get("childShare") or 0) >= CHILD_HINT_SHARE:
            if admin:   # mostly children's music: a child or a parent? Only the administrator decides
                top = max(((wid, share) for wid, share in prof.get("welten", []) if wid in candidates),
                          key=lambda x: x[1], default=(None, 0))[0]
                out.append((f"child|{p['id']}", "info", _("Is {name} a child?", name=p["name"]),
                            _("{pct} % of what this account plays is from separate music worlds such as “{world}”. For "
                              "a child, make it a child profile: then discoveries, album of the week and own sound "
                              "include children’s music, and kid-safe mode is on. If the account belongs to a parent, "
                              "keep it out of the taste instead.", pct=round(prof["childShare"] * 100),
                              world=separate[top]["name"] if top else ""),
                            [child, {"label": _("Keep it out"), "do": "goto", "href": f"#/person/{p['id']}"}]))
            continue
        for wid, share in prof.get("welten", []):
            if wid in separate and wid not in left_out and share >= TASTE_HINT_SHARE:
                out.append((f"taste-world|{p['id']}|{wid}", "info",
                            _("“{world}” counts for {name}’s taste", world=separate[wid]["name"], name=p["name"]),
                            _("{pct} % of what this account plays is from “{world}”. If that plays for someone else, keep it "
                              "out of the taste – then discoveries, album of the week and own sound follow the person’s own "
                              "music. The family playlists keep it.", pct=round(share * 100), world=separate[wid]["name"]),
                            [{"label": _("Set it"), "do": "goto", "href": f"#/person/{p['id']}"}]
                            + ([child] if admin and wid in candidates else [])))
    return out


def playlist_tidy_items(cfg, lib, only_persons=None, user=False):
    """"To review" entries for tidying up: (key, level, title, text, actions). user=True: for users (links instead of
    buttons)."""
    from .rules import playlist_name
    out = []
    unused = unused_playlists(cfg, lib, only_persons)
    if len(unused) > 3:
        names = [playlist_name(cfg, p) for p in unused]
        out.append(("unused|" + "+".join(sorted(p["id"] for p in unused)), "info",
                    _("Nobody listens to {n} playlists", n=len(unused)),
                    _("Not a single song from them has played for three months: {names}. Pausing takes them out of "
                      "the music apps, they stay saved here.", names=", ".join(names[:5]) + (" …" if len(names) > 5 else ""))
                    .replace("….", "…"),   # a cut list ends in “…”, not in “….”
                    [{"label": _("View"), "do": "goto", "href": "#/playlists"}] if user else
                    [{"label": _("Pause all"), "do": "pauseAll", "ids": [p["id"] for p in unused]},
                     {"label": _("View"), "do": "goto", "href": "#/playlists"}]))
    else:
        for p in unused:
            out.append((f"unused|{p['id']}", "info", _("Nobody listens to “{name}”", name=playlist_name(cfg, p)),
                        _("Not a single song from it has played for three months. Pausing takes it out of the music "
                          "apps, here it stays kept."),
                        [{"label": _("View"), "do": "goto", "href": f"#/playlist/{p['id']}"}] if user else
                        [{"label": _("Pause"), "do": "pause", "id": p["id"]},
                         {"label": _("View"), "do": "goto", "href": f"#/playlist/{p['id']}"}]))
    # mixes whose last editions nobody touched – sooner than the 90 days above, from the mix history
    from . import feedback
    listed = {p["id"] for p in unused}
    use = feedback.usage({p["id"] for p in cfg["playlists"] if p.get("type") == "mix"})
    seasonal = {x["id"] for x in cfg["stile"] if x.get("season")}   # seasonal playlists rest part of the year
    for p in cfg["playlists"]:
        u = use.get(p["id"])
        if (not u or p["id"] in listed or p.get("status", "aktiv") != "aktiv" or u["played"] or u["days"] < UNHEARD_MIX_DAYS
                or p.get("stil") in seasonal):   # i18n-ignore: stored value
            continue
        if only_persons is not None and p.get("person") not in only_persons:
            continue
        if rules.for_everyone(cfg, p) and _maybe_heard(cfg, p):
            continue
        out.append((f"unheard-mix|{p['id']}", "info", _("Nobody listens to “{name}”", name=playlist_name(cfg, p)),
                    _n(u["periods"], "Not a single song of its last edition was played. Pausing takes it out of "
                       "the music apps, here it stays kept.", "Not a single song of its last {n} editions was played. Pausing "
                       "takes it out of the music apps, here it stays kept."),
                    [{"label": _("View"), "do": "goto", "href": f"#/playlist/{p['id']}"}] if user else
                    [{"label": _("Pause"), "do": "pause", "id": p["id"]},
                     {"label": _("View"), "do": "goto", "href": f"#/playlist/{p['id']}"}]))
    for group in duplicate_playlists(cfg):
        if only_persons is not None and group[0].get("person") not in only_persons:
            continue
        names = [playlist_name(cfg, p) for p in group]
        out.append(("dup|" + "+".join(sorted(p["id"] for p in group)), "info", _("Duplicate playlist"),
                    _("“{first}” and “{second}” have exactly the same selection. One of them is enough.",
                      first=names[0], second=names[1]),
                    [{"label": _("View"), "do": "goto", "href": f"#/playlist/{group[1]['id']}"}]))
    return out


def stray_item(cfg):
    """"To review": playlists of Tuttiphon in the playlist folder that belong to none here (playlists.strays())
    -> (key, level, title, text, actions) or None. The text names all of them: removing cannot be undone."""
    found = playlists.strays(cfg)
    if not found:
        return None
    n, names = len(found), [x["name"] for x in found]
    return (f"stray|{n}", "info", _n(n, "“{name}” is no longer in Tuttiphon", "{n} playlists are no longer in Tuttiphon", name=names[0]),
            _n(n, "It is still in the music apps but is not updated any more – for example because an older backup was "
                  "restored. Removing takes it out of the music apps.",
               "{names}: still in the music apps, but not updated any more – for example because an older backup was "
               "restored. Removing takes them out of the music apps.", names=", ".join(names)),
            [{"label": _("Remove"), "do": "removeStrays", "files": [x["file"] for x in found]}])


def is_hidden(key, ignored):
    """Hidden? A note with a count in its key stays hidden while there is not more of it than then (bands without genre
    tags …), one that lists several playlists or music worlds as long as no other one joins them, one about a playlist with
    few songs however many there are."""
    if key in ignored:
        return True
    m = re.fullmatch(r"(untagged|scenes|deezer)-(\d+)|(stray)\|(\d+)", key)
    if m:
        kind, n = key[:-len(m[2] or m[4])], int(m[2] or m[4])
        return any(n <= int(x[len(kind):]) for x in ignored if x.startswith(kind) and x[len(kind):].isdecimal())
    kind, _sep, rest = key.partition("|")
    if kind == "low":
        return any(x.rpartition("|")[0] == key.rpartition("|")[0] for x in ignored)
    if kind not in ("unused", "dup", "autowelt", "autowelten"):   # i18n-ignore: keys
        return False
    same = ("autowelt", "autowelten") if kind.startswith("autowelt") else (kind,)
    ids, hidden = set(rest.split("+")), [set(x.partition("|")[2].split("+")) for x in ignored if x.partition("|")[0] in same]
    return any(ids <= x for x in hidden) if kind == "dup" else ids <= set().union(*hidden)   # i18n-ignore: keys


def inbox(cfg, lib, env, deezer_stats, handmade_list, users_ok):
    """What needs attention for ongoing care."""
    ctx = BuildContext(lib)
    ignored = set(cfg.get("ignored", []))
    items = []

    def item(key, level, title, text, actions=()):
        if not is_hidden(key, ignored):
            items.append({"key": key, "level": level, "title": title, "text": text, "actions": list(actions)})

    missing = [u for u, ok in users_ok.items() if not ok]
    if missing:
        item("cred", "warn", _("Passwords missing"),
             _(deezerapi.named(N_("Without a password for {users}, Deezer cannot set stars and the preview is only approximate.")),   # i18n-ignore
               users=", ".join(missing)),
             [{"label": _("Enter"), "do": "settings"}])
    new = (deezer_stats or {}).get("new")
    from .deezer import rates_new
    if new and not rates_new(cfg):   # otherwise they get their stars by themselves, at night at the latest
        item(f"deezer-{new}", "info", _n(new, "{n} new song without a rating", "{n} new songs without a rating"),
             _(deezerapi.named(N_("Deezer can rate them in a few seconds."))),   # i18n-ignore
             [{"label": _("Rate now"), "do": "task", "steps": ["deezer"]}])
    for h in handmade_list:
        item(f"hand|{h['file']}", "info", _("Handmade playlist “{name}”", name=h["name"]),
             _("Take it over into the tool to edit it here. It stays the same playlist in Navidrome."),
             [{"label": _("Take over …"), "do": "takeover", "file": h["file"]}])

    count, genres, _untagged, first = rules.artist_stats(lib.songs)
    in_welt = {a for w in cfg["welten"] for a in rules.welt_artists(w, ctx)}
    in_welt |= {a for w in cfg["welten"] for a in w.get("excludedArtists", [])}
    recent = (dt.date.today() - dt.timedelta(days=45)).isoformat()
    # classification: tags, similar bands, genres, scenes (classify.py) – with a confidence
    from . import classify
    use_classify = (cfg["settings"].get("analysis") or {}).get("classify", "suggest") != "off"
    guesses = {x["artist"]: x for x in classify.suggestions(cfg, lib, ctx)} if use_classify else {}
    auto_welten = (cfg["settings"].get("welten") or {}).get("auto", True)
    welt_name = {w["id"]: w["name"] for w in cfg["welten"]}
    shown = set()
    for artist, since in sorted(first.items(), key=lambda x: x[1], reverse=True):
        if since < recent or artist in in_welt or count[artist] < 3:
            continue
        actions = []
        guess = guesses.get(artist)
        unlinked = [] if auto_welten else [scenes.scene(s) for s in scenes.scenes_for_artist(artist)
                                           if s not in {w.get("scene") for w in cfg["welten"]}]
        if unlinked:
            sc = unlinked[0]
            actions.append({"label": _("fits {name} (new world)", name=sc["name"]), "do": "goto", "tab": "vorschlaege"})
        elif guess:
            actions.append({"label": f"→ {welt_name[guess['welt']]} ({int(guess['score'] * 100)} %)", "do": "addToWelt",
                            "welt": guess["welt"], "artist": artist})
        actions.append({"label": _("Assign music world …"), "do": "artist", "artist": artist})   # opens the band window
        shown.add(artist)
        # the date is formatted by the text itself: {date:%d.%m.} in German, {date:%b %-d} in English
        day = dt.date.fromisoformat(since)
        if genres[artist]:
            text = _("{n} songs since {date:%b %-d} · {genres} – not in any music world yet.", n=count[artist], date=day,
                     genres=", ".join(g for g, _c in genres[artist].most_common(2)))
        else:
            text = _("{n} songs since {date:%b %-d} – not in any music world yet.", n=count[artist], date=day)
        if guess:
            text += " " + _("Reason for the suggestion: {why}.", why=guess["why"])
        item(f"new|{artist}", "info", _("New: {artist}", artist=artist), text, actions)
    # automatically classified new bands of the last 14 days – to look through, with "Undo"
    cutoff = (dt.datetime.now() - dt.timedelta(days=14)).isoformat(timespec="seconds")
    for e in classify.auto_log().values():
        w = next((x for x in cfg["welten"] if x["id"] == e.get("welt")), None)
        if w and (e.get("at") or "") >= cutoff and e.get("name") in w.get("artists", []):
            item(f"auto|{e['name']}", "info", _("“{artist}” is now in {world}", artist=e["name"], world=w["name"]),
                 _("Classified automatically by sound, tags and similar bands – confidence {pct} %.",
                   pct=int((e.get("score") or 0) * 100)),
                 [{"label": _("Undo"), "do": "undoAssign", "welt": w["id"], "artist": e["name"]}])

    # older bands without a world whose classification is fairly certain
    for g in [x for x in guesses.values() if x["artist"] not in shown and x["score"] >= 0.6][:5]:
        item(f"class|{g['artist']}", "info", _("“{artist}” fits {world} ({pct} %)", artist=g["artist"],
                                               world=welt_name[g["welt"]], pct=int(g["score"] * 100)),
             _n(g["songs"], "{n} song, not in any music world yet – {why}.", "{n} songs, not in any music world yet – {why}.",
                why=g["why"]),
             [{"label": _("Add to {world}", world=welt_name[g["welt"]]), "do": "addToWelt", "welt": g["welt"],
               "artist": g["artist"]}])

    linked = {w.get("scene") for w in cfg["welten"]}
    index = lib.artist_index()
    fresh = [] if auto_welten else [
        sc for sc in scenes.catalog() if sc["id"] not in linked and len(scenes.members(sc["id"], index)) >= 4
        and f"scene|{sc['id']}" not in set(cfg.get("dismissed", []))]
    # music worlds created automatically in the last 14 days – to look through
    from . import autowelten
    made = autowelten.recent(cfg)
    if len(made) == 1:
        w = made[0]
        bands = rules.welt_artists(w, ctx)
        if bands:
            text = _n(len(bands), "Recognized in your library: {n} band, for example {bands}. New bands of this kind are "
                      "added automatically.", "Recognized in your library: {n} bands, for example {bands}. New bands of "
                      "this kind are added automatically.", bands=", ".join(bands[:3]))
        else:
            text = _("Recognized in your library: {n} bands. New bands of this kind are added automatically.", n=len(bands))
        item(f"autowelt|{w['id']}", "info", _("New music world “{name}”", name=w["name"]), text,
             [{"label": _("View"), "do": "goto", "href": f"#/welt/{w['id']}"}])
    elif made:
        item("autowelten|" + "+".join(sorted(w["id"] for w in made)), "info",
             _("{n} new music worlds from your library", n=len(made)),
             _("{names}. New bands of this kind are added automatically; just delete what doesn’t fit.",
               names=", ".join(w["name"] for w in made[:8]) + (" …" if len(made) > 8 else "")).replace("….", "…"),
             [{"label": _("View"), "do": "goto", "href": "#/welten"}])
    if fresh:
        item(f"scenes-{len(fresh)}", "info", _n(len(fresh), "{n} music world discovered in your library",
                                                "{n} music worlds discovered in your library"),
             ", ".join(s["name"] for s in fresh[:6]) + (" …" if len(fresh) > 6 else ""),
             [{"label": _("View"), "do": "goto", "tab": "vorschlaege"}])

    # tidy up: what nobody listens to, what exists twice – so Symfonium stays clear
    for x in playlist_tidy_items(cfg, lib):
        item(*x)
    try:   # children's music on a parent's account that still shapes their taste
        for x in taste_hints(cfg, lib):
            item(*x)
    except Exception:   # noqa: BLE001 – “To review” must never fail because of this
        pass

    from . import selfcheck   # self-check after the last scan: Navidrome returns something other than expected
    for x in selfcheck.load().get("problems", []):
        item(f"check|{x['id']}|{x['actual']}", "warn",
             _("“{name}”: Navidrome shows {actual} instead of {expected} songs", name=x["name"], actual=x["actual"],
               expected=x["expected"]),
             _("The mix file contains songs Navidrome cannot find – usually the file paths are wrong (e.g. after renaming).")
             if x["kind"] == "mix" else
             _("Tuttiphon evaluates the rules differently from Navidrome. View it and save the playlist again if needed; if it "
               "stays that way, it is a case for the administrator."),
             [{"label": _("View"), "do": "edit", "id": x["id"]}])

    for p in cfg["playlists"]:
        if p.get("status", "aktiv") != "aktiv":   # i18n-ignore: stored value
            continue
        try:
            n = rules.owner_count(cfg, lib, p, rules.build_nsp(cfg, p, ctx))
            few = rules.too_few(cfg, p, n)
        except playlists.BROKEN:   # e.g. rules taken over that only Navidrome can evaluate
            continue
        if few:
            item(f"low|{p['id']}|{n}", "warn",
                 _n(n, "“{name}” has only {n} song", "“{name}” has only {n} songs", name=rules.playlist_name(cfg, p)),
                 _("Maybe lower the minimum rating or add more bands."),
                 [{"label": _("Edit"), "do": "edit", "id": p["id"]}])

    untagged = [x for x in rules.untagged_artists(cfg, lib.songs) if not x["stile"]]
    if untagged:
        item(f"untagged-{len(untagged)}", "info",
             _n(len(untagged), "{n} band without genre tags", "{n} bands without genre tags"),
             _("{names} – they don’t show up in vibes like Rock or Pop.", names=", ".join(x["artist"] for x in untagged[:6])),
             [{"label": _("Assign"), "do": "goto", "tab": "richtungen"}])

    # something that is off but would help now – one offer at a time; "hide" keeps it away for good
    offer = next((o for o in offers(cfg, lib) if o[0] not in ignored), None)
    if offer:
        item(*offer)
    return items


SWITCH_ON = ("backup.enabled", "watch.enabled")   # settings an offer may turn on directly (the page checks the same list)
OFFER_LOSSLESS = 20   # "Convert lossless files" from this many such songs


def offers(cfg, lib, today=None):
    """Features that are off and would help right now, most important first -> [(key, level, title, text, actions)].
    Only harmless ones are turned on right here (SWITCH_ON, with undo on the page); what writes into the music files or
    needs the phone opens its settings page."""
    st = cfg["settings"]
    today = today or dt.date.today()
    out = []
    if (st.get("backup") or {}).get("enabled") is False:
        out.append(("offer|backup", "info", _("Nightly backup is off"),
                    _("A backup every night keeps settings, playlists and everything Tuttiphon has learned – if something "
                      "goes wrong, a restore brings it all back."),
                    [{"label": _("Turn on"), "do": "switchOn", "setting": "backup.enabled"}]))
    if not (st.get("watch") or {}).get("enabled"):
        cutoff = (today - dt.timedelta(days=14)).isoformat()
        first = {}
        for x in lib.songs:
            a, c = x.get("albumId"), (x.get("created") or "")[:10]
            if a and c and (a not in first or c < first[a]):
                first[a] = c
        new = sum(1 for c in first.values() if c >= cutoff)
        if new >= 2:
            out.append(("offer|watch", "info", _("Notice new music by itself"),
                        _n(new, "{n} new album came in over the last two weeks. With the folder watch, Tuttiphon notices "
                                "new music by itself and takes care of it right away.",
                           "{n} new albums came in over the last two weeks. With the folder watch, Tuttiphon notices new "
                           "music by itself and takes care of it right away."),
                        [{"label": _("Turn on"), "do": "switchOn", "setting": "watch.enabled"}]))
    from . import webpush
    if not (st.get("notify") or {}).get("enabled") and not webpush.any_device():
        out.append(("offer|notify", "info", _("News on your phone"),
                    _("Tuttiphon can let you know when new music has arrived, a run went wrong or the weekly mix is "
                      "ready – via the app on your phone or ntfy."),
                    [{"label": _("Set up"), "do": "goto", "href": "#/einstellungen/benachrichtigungen"}]))
    if not (st.get("loudness") or {}).get("enabled"):
        out.append(("offer|loudness", "info", _("Even out loudness"),
                    _("In mixes, a quiet song sometimes follows a loud one. Tuttiphon can measure every song and store the "
                      "values in the files – with ReplayGain on in your music app, everything plays equally loud."),
                    [{"label": _("View"), "do": "goto", "href": "#/einstellungen/opus"}]))
    opus = st.get("opus") or {}
    if not opus.get("enabled"):
        lossless = {f.lower() for f in opus.get("formats") or ["flac"]}
        n = sum(1 for x in lib.songs if (x.get("suffix") or "").lower() in lossless)
        if n >= OFFER_LOSSLESS:
            out.append(("offer|opus", "info", _("Convert lossless files"),
                        _n(n, "{n} song is stored lossless. Converted it sounds the same but needs only about a fifth of "
                              "the space – ideal for the phone.",
                           "{n} songs are stored lossless. Converted they sound the same but need only about a fifth of "
                           "the space – ideal for the phone."),
                        [{"label": _("View"), "do": "goto", "href": "#/einstellungen/opus"}]))
    return out

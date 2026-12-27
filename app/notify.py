"""Notifications to the phone – through the app itself (web push, webpush.py) and/or ntfy (ntfy.sh or an own ntfy
server, the ntfy app on the phone).

* The administrator turns them on (settings.notify) and chooses server, topic and events: run failed, something stopped
  working without a run (alerts.check()), new music processed, new bands classified, on Sundays something new to review
  (alerts.review()).
* Every person can enter their own topic in the profile (person.push) and gets their messages there: news from their
  favorite bands, "Your October is here", on Mondays "New for you this week" (discovered for you, album of the
  week) and in early December "Your year in music".
* For protected topics on an own server: access token in .env (NTFY_TOKEN).
* Every event goes out at most once (state/notified.json).
* Nothing goes out from a test server (config.sandbox()) – its copy of the data has the real topics and devices.
* In the reader's language: a message is built by a function (make -> title, text) for every language it goes out in
  – each device in the language of its interface (webpush), a person's ntfy topic in the language of their account's
  devices, otherwise (and the administrator's topic) in the server language. Playlist names stay as in Navidrome.
"""
import datetime as dt
import http.client
import json
import threading
import urllib.error
import urllib.request

from . import events
from .config import STATE_DIR, load_config, load_env, load_to_write, sandbox, write_atomic
from .i18n import _, _s, _sn, english, said, speaking
from .navidrome import STRAIGHT, redirect_target

SENT_FILE = STATE_DIR / "notified.json"
EVENTS = ("failed", "trouble", "todo", "newMusic", "autoAssigned", "favorites", "review", "weekly", "year")
_lock = threading.RLock()   # reentrant: once() may call once() again inside a delivery
# Name of the runs the folder watch starts for new music (watch.py), in its English form
NEW_MUSIC_RUN = "Process new music"   # i18n-ignore


def settings(cfg=None):
    cfg = cfg or load_config()
    return cfg["settings"].get("notify") or {}


def _server(st):
    return (st.get("server") or "https://ntfy.sh").rstrip("/")


def _token_goes_to(server):
    return server.startswith("https://")   # never send the token unencrypted


def wants(cfg, event):
    st = settings(cfg)
    return bool(st.get("enabled")) and (st.get("events") or {}).get(event, True)


def send(topic, title, message, tags=(), path="", cfg=None):
    """Send a message to a topic. path: target in Tuttiphon when tapped, e.g. "#/playlists". -> True/False"""
    return bool(topic) and _post(topic, title, message, tags, path, cfg) is None


def _post(topic, title, message, tags=(), path="", cfg=None):
    """send() -> None (arrived) or the error."""
    if sandbox():   # a test server has a copy of the real topics
        return RuntimeError(_("Test server: notifications are not sent here."))
    st = settings(cfg)
    server = _server(st)
    body = {"topic": topic, "title": title[:200], "message": message[:3000]}
    if tags:
        body["tags"] = list(tags)
    if st.get("url"):
        body["click"] = st["url"].rstrip("/") + "/" + path.lstrip("/") if path else st["url"]
    headers = {"Content-Type": "application/json", "User-Agent": "Tuttiphon"}
    token = load_env().get("NTFY_TOKEN")
    if token and _token_goes_to(server):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with STRAIGHT.open(req, timeout=10):   # any other status than 2xx is an HTTPError
            return None
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        if isinstance(e, urllib.error.HTTPError):
            e.close()
        return e


def deliver(make, tags=(), path="", cfg=None, topic=None, accounts=(), admins=False, tag=None, topic_lang=None):
    """Deliver through every channel: ntfy topic (if given, in topic_lang or the server language) and the devices of
    these accounts or of the administrators (each in its language). make: function -> (title, message).
    -> True if it arrived anywhere."""
    from . import webpush
    ok = bool(topic) and send(topic, *_in(topic_lang, make), tags, path, cfg)
    return webpush.send_to(None, None, path, accounts=accounts, admins=admins, tag=tag, make=make) or ok


def _in(lang, make):
    """(title, message) in lang (None: the server language) – in English if the translation fails (a broken entry
    must not stop the message)."""
    try:
        with speaking(lang):
            return make()
    except Exception:   # noqa: BLE001 – e.g. a translated format the values do not fit
        with speaking("en"):
            return make()


def _lang_of(person):
    """The language for a person's ntfy topic: that of their account's devices, otherwise the server language."""
    from . import webpush
    return webpush.lang_of(person.get("user"))


def test(topic=None, cfg=None, fallback=True):
    """Test message – to the given topic or (fallback, only for administrators) the administrator's; only they are told
    what is wrong with the server. -> {"ok", "error"?}"""
    st = settings(cfg)
    topic = topic or (st.get("topic") if fallback else None)
    if not topic:
        return {"ok": False, "error": _("No topic entered.")}
    e = _post(topic, "Tuttiphon", _("This is what notifications from Tuttiphon look like."), ("musical_note",), cfg=cfg)
    if e is None:
        return {"ok": True}
    if sandbox():
        return {"ok": False, "error": str(e)}
    if fallback and redirect_target(e):
        return {"ok": False, "error": _("The ntfy server redirects to {url} – please enter that address.",
                                        url=redirect_target(e).rstrip("/"))}
    if fallback and getattr(e, "code", None) in (401, 403) and load_env().get("NTFY_TOKEN") and not _token_goes_to(_server(st)):
        return {"ok": False, "error": _("The ntfy server did not accept the message. The access token is only sent to an "
                                        "address with https://.")}
    return {"ok": False, "error": _("The ntfy server did not accept the message.")}


# ---------------------------------------------------------------------------- once per event

_unsaved = {}   # reported, but state/notified.json could not be written (disk full) – until the next restart


def once(key, deliver=None):
    """Event not reported yet? Without deliver: True and remember it. With deliver (function -> True/False): call it and
    only remember the event if the message arrived – otherwise try again next time. -> reported?
    What was reported cannot be read just now: OSError – better later than everything once more."""
    with _lock:
        if key in _unsaved or key in load_to_write(SENT_FILE, {}):
            return False
        ok = deliver() if deliver else True
        if not ok:
            return False
        data = load_to_write(SENT_FILE, {})
        cutoff = (dt.date.today() - dt.timedelta(days=400)).isoformat()
        data = {k: v for k, v in data.items() if isinstance(v, str) and v >= cutoff}
        data.update(_unsaved)
        data[key] = dt.date.today().isoformat()
        try:
            write_atomic(SENT_FILE, json.dumps(data))
            _unsaved.clear()
        except OSError:
            _unsaved[key] = data[key]
        return True


# ---------------------------------------------------------------------------- Events

def after_run(entry, cfg=None):
    """After every run: errors, new music and newly classified bands to the administrator. entry: as in the history, plus
    "final": the steps that failed and that no further try does again."""
    cfg = cfg or load_config()
    st = settings(cfg)
    if not st.get("enabled") or entry.get("dryRun"):
        return
    again = entry.get("again")   # another try follows by itself – only its outcome is worth a message (but see "final")
    from .tasks import STEP_TITLES, step_title
    topic = st.get("topic")

    def to_admin(make, tags, path):   # the administrator's ntfy topic and all administrator devices
        return deliver(make, tags, path, cfg, topic=topic, admins=True)
    results = entry.get("results") or {}
    steps = [s for s, r in results.items()
             if r == "fehler" and (not again or s in entry.get("final", ()))]   # i18n-ignore – a state, not a text
    titled = lambda: [_s(step_title(s)) if s in STEP_TITLES else s for s in steps]   # noqa: E731  i18n-ignore – N_ titles, in the reader's language
    failed = titled()   # in the server language – part of the "failed|…" key
    name = entry.get("name") or _s("Run")
    if failed and wants(cfg, "failed"):   # the same error at most once a day (the night runs repeat themselves)
        once(f"failed|{dt.date.today()}|{'+'.join(sorted(failed))}",
             lambda: to_admin(lambda: (_s("Tuttiphon: {name} failed", name=name), _s("Errors in: {steps}", steps=", ".join(titled()))),
                              ("warning",), "#/verlauf"))
    # Navidrome knows the music and the playlists are up to date: that counts, whatever became of the other steps – some are
    # tried again later (that is not reported anew). Canceled is not done
    done = (bool(results) and "abgebrochen" not in results.values()   # i18n-ignore – a state, not a text
            and all(results.get(s, "ok") in ("ok", "warnung") for s in ("scan", "playlists")))   # i18n-ignore
    if (english(name).startswith(NEW_MUSIC_RUN) and done and (not again or results.get("scan") == "ok")
            and wants(cfg, "newMusic")):
        once(f"music|{entry.get('music') or entry.get('start')}",
             lambda: to_admin(lambda: (_s("Tuttiphon: New music has arrived"),
                                       _s("{name} – done, playlists are up to date.", name=name)), ("headphones",), "#/"))
    welten = (entry.get("summary") or {}).get("welten") or []
    if welten and wants(cfg, "autoAssigned"):
        to_admin(lambda: (_sn(len(welten), "Tuttiphon: {n} new music world", "Tuttiphon: {n} new music worlds"),
                          ", ".join(welten)), ("sparkles",), "#/welten")
    bands = ((entry.get("summary") or {}).get("analyse") or {}).get("assignedBands") or []
    if bands and wants(cfg, "autoAssigned"):
        names = {w["id"]: w["name"] for w in cfg["welten"]}
        lines = [f"{a} → {names.get(w, w)}" for a, w in bands[:10]]
        to_admin(lambda: (_sn(len(bands), "Tuttiphon: {n} new band classified", "Tuttiphon: {n} new bands classified"),
                          "\n".join(lines)), ("sparkles",), "#/")


def for_persons(cfg, lib, today=None):
    """After the scan: news from the favorite bands, the new monthly recap, the week and the year – per person to their
    own topic and devices. A problem with one message (say, a damaged file of that account) does not hold up the others."""
    if not settings(cfg).get("enabled"):
        return 0
    from . import rules
    today = today or dt.date.today()
    sent = 0
    ctx = rules.BuildContext(lib)
    from . import webpush
    for person in cfg["personen"]:
        topic = person.get("push")
        if not topic and not webpush.devices(person.get("user")):
            continue
        for event, tell in (("favorites", lambda p=person, t=topic: _favorites(cfg, lib, ctx, p, t, today)),
                            ("review", lambda p=person, t=topic: _review(cfg, lib, p, t, today)),
                            ("weekly", lambda p=person, t=topic: _weekly(cfg, lib, p, t, today)),
                            ("year", lambda p=person, t=topic: _year(cfg, p, t, today))):
            if not wants(cfg, event):
                continue
            try:
                sent += tell()
            except Exception as e:   # noqa: BLE001
                events.say(_s("⚠ In the background: {error} – trying again later.", error=f"{type(e).__name__}: {english(said(e))}"))
    return sent


def _favorites(cfg, lib, ctx, person, topic, today):
    from . import rules
    favs = set(rules.favorite_artists(cfg, person, ctx))
    if not favs:
        return 0
    since = (today - dt.timedelta(days=3)).isoformat()
    sent = 0
    for album in lib.albums().values():
        if (album.get("created") or "")[:10] < since or album.get("artist") not in favs:
            continue
        def make(album=album):
            return (_s("New from {artist}", artist=album['artist']),
                    _s("“{album}” is now in your library.", album=album.get('name') or _s("New album")))

        def go(make=make, album=album):
            ok = bool(topic) and send(topic, *_in(_lang_of(person), make), ("cd",), "#/", cfg)
            account = person["user"].lower()   # the devices of the account: once per album
            from . import webpush
            ok = once(f"favpush|{account}|{album['id']}",
                      lambda: webpush.send_to(None, None, "#/", accounts=[account], tag=f"fav-{album['id']}",
                                              make=make)) or ok
            return ok
        sent += once(f"fav|{person['id']}|{album['id']}", go)
    return sent


def _review(cfg, lib, person, topic, today):
    from . import rules
    from .mixer import mix_day
    mine = [p for p in cfg["playlists"] if p.get("review") and p.get("person") == person["id"]
            and p.get("status", "aktiv") == "aktiv" and (p["review"].get("period") or "month") == "month"]
    if not mine:
        return 0
    day = mix_day()
    if day.day > 3:   # only in the first days of the month – otherwise the message would come mid-month when first set up
        return 0
    p = mine[0]
    name = rules.review_name(cfg, p, day)   # as in Navidrome

    def make():
        return _s("{name} is here", name=name), _s("Your most played songs of last month – now in your music app.")
    return _to_person(f"review|{person['id']}|{day:%Y-%m}", f"reviewpush|{{account}}|{day:%Y-%m}", make,
                      ("calendar",), f"#/playlist/{p['id']}", cfg, person, topic, tag=f"review-{p['id']}")


def _year(cfg, person, topic, today):
    """In the first week of December: the year recap is there (#/jahr) – once a year, if the account played something
    this year."""
    from . import rueckblick
    if today.month != 12 or today.day > 7:   # set up later in December: no message mid-month
        return 0
    if not any(rueckblick.plays_between(person["user"], dt.date(today.year, 1, 1), today)[1].values()):
        return 0
    year = today.year

    def make():
        return (_s("Your {year} in music", year=year),
                _s("Listening time, band of the year, discoveries – take a look back at your year."))
    return _to_person(f"year|{person['id']}|{year}", f"yearpush|{{account}}|{year}", make, ("tada",), "#/jahr", cfg,
                      person, topic, tag=f"year-{year}")


def _to_person(key, device_key, make, tags, path, cfg, person, topic, tag):
    """A message to one person: their ntfy topic once per `key`, the devices of their account once per `device_key`
    ("{account}" filled in). make: function -> (title, text), in each reader's language. -> 1/0"""
    from . import webpush

    def go():
        ok = bool(topic) and send(topic, *_in(_lang_of(person), make), tags, path, cfg)
        account = person["user"].lower()
        ok = once(device_key.format(account=account),
                  lambda: webpush.send_to(None, None, path, accounts=[account], tag=tag, make=make)) or ok
        return ok
    return int(once(key, go))


def _weekly_parts(cfg, lib, person, start, state, index):
    """What is new for a person this week: [(playlist, text)] – "Discovered for you" first, then the album and the
    mixtape of the week, each only if it renews weekly and was written for this week. The texts are functions (in the
    reader's language)."""
    from . import mixer, rules
    mine = [p for p in cfg["playlists"] if p.get("person") == person["id"] and p.get("status", "aktiv") == "aktiv"
            and (p.get("unheard") or p.get("album") or p.get("mixtape")) and mixer.options(p).get("every") == "week"]
    out = []
    for p in sorted(mine, key=lambda p: (not p.get("unheard"), bool(p.get("mixtape")))):
        saved = state.get(p["id"]) or {}
        ids = [sid for sid in saved.get("ids") or [] if sid in index]
        if saved.get("day") != start.isoformat() or not ids:
            continue   # not written for this week (yet)
        name = rules.playlist_name(cfg, p)
        if p.get("album"):
            s = lib.songs[index[ids[0]]]
            artist, album = s.get("displayAlbumArtist") or lib._main_artist(s) or "?", s.get("album") or "?"
            out.append((p, lambda name=name, artist=artist, album=album:
                        _s("{name}: {artist} – {album}", name=name, artist=artist, album=album)))
        elif p.get("mixtape"):
            seed = saved.get("seed") if saved.get("seed") in index else ids[0]
            s = lib.songs[index[seed]]
            artist, title = lib._main_artist(s) or "?", s.get("title") or "?"
            out.append((p, lambda name=name, artist=artist, title=title:
                        _s("{name}: around “{title}” by {artist}", name=name, artist=artist, title=title)))
        else:
            out.append((p, lambda name=name, n=len(ids):
                        _sn(n, "{name}: {n} song you have never heard", "{name}: {n} songs you have never heard", name=name)))
    return out


def _weekly(cfg, lib, person, topic, today):
    """Monday: what is new for the person this week – "Discovered for you", the album and the mixtape of the week, as
    written for this week (state/mixes.json). Once per person and week, the devices of its account too. Not later in the week
    (e.g. when first set up)."""
    from . import mixer, webpush
    day = mixer.mix_day()
    if day.weekday() > 1:   # Monday, Tuesday as a fallback if the Monday run did not happen
        return 0
    start = mixer.period_start("week", day)
    state = mixer._load_state()
    index = lib.index_of()
    parts = _weekly_parts(cfg, lib, person, start, state, index)
    if not parts:
        return 0
    year, week, _wd = start.isocalendar()
    account = person["user"].lower()

    def go():
        ok = bool(topic) and send(topic, *_in(_lang_of(person), lambda: (_s("New for you this week"),
                                                                          " · ".join(t() for _p, t in parts))),
                                  ("sparkles",), f"#/playlist/{parts[0][0]['id']}", cfg)
        ok = once(f"weeklypush|{account}|{year}-{week}", lambda: webpush.send_to(   # the devices of the account
            None, None, f"#/playlist/{parts[0][0]['id']}", accounts=[account], tag=f"weekly-{account}",
            make=lambda: (_s("New for you this week"), " · ".join(t() for _p, t in parts)))) or ok
        return ok
    return int(once(f"weekly|{person['id']}|{year}-{week}", go))

"""What stops working without anyone noticing – the administrators get one message when it happens and one when it works
again. Runs that fail report themselves (notify.after_run()); this is about what fails without a run:

* backup          the nightly backup was due and is not there (web._backup_missing(); it is tried again every hour)
* password|<acc>  Navidrome rejects the stored password of an account (auth.password_rejected())
* plugin          Navidrome counted plays on PLUGIN_DAYS days since the plugin was last in touch, although it used to pass
                  them on

A problem counts once it has lasted for GRACE; messages go out by day only (DAY). It then also stands under “To review”
(items()) – there with the details: a message names no account and no path, an ntfy topic can be read along.

On Sundays review() tells the administrators what is new under “To review” – only if something is.

State: state/alerts.json – {"open": {key: {"since": s, "told": true, "fixed": s, …}}, "asked": the day of the plugin's last
question, "review": {"week": the Sunday, "known": {note: the day it was last there}}}
"""
import copy
import datetime as dt
import json
import re
import threading

from . import notify
from .config import STATE_DIR, load_env, load_to_write, rating_users, read_text, user_password, write_atomic
from .i18n import _, _s, _sn

STATE_FILE = STATE_DIR / "alerts.json"
CHECK_EVERY = 600          # seconds between two checks
GRACE = 2 * 3600           # a problem this old counts – shorter ones often pass by themselves
DAY = (8, 21)              # messages go out between these hours
PLUGIN_DAYS = 2            # days with plays the plugin said nothing about …
PLUGIN_PLAYS = 10          # … and that many plays together: it is silent
KEEP_FIXED = 2 * 86400     # "works again" could not be delivered for this long: never mind
REVIEW_HOUR = 10           # on Sundays from this hour on
REVIEW_LATE = 2            # days after the Sunday it may still go out (Tuttiphon was off)
KNOWN_DAYS = 60            # a note that was gone for this long counts as new again
# notes that are no reason for a message: offers, what already has a message of its own, what gets done by itself
QUIET = ("offer", "auto", "autowelt", "autowelten", "deezer", "alert", "instance")   # i18n-ignore: keys
NAMED = ("new", "class", "scenes", "untagged")   # i18n-ignore: keys – about bands: the message says which; of the others
#                                                  (playlists, people) it only says how many
_lock = threading.RLock()
_unsaved = {"data": None}   # the state as long as it cannot be written – a full disk is the likeliest reason for a backup to fail


def _read():
    if _unsaved["data"] is not None:
        return copy.deepcopy(_unsaved["data"])
    try:
        data = json.loads(read_text(STATE_FILE))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _load():
    """The state to change and write again."""
    return copy.deepcopy(_unsaved["data"]) if _unsaved["data"] is not None else load_to_write(STATE_FILE, {})


def _save(data):
    """Not possible (disk full): it counts from memory until it is."""
    _unsaved["data"] = data
    write_atomic(STATE_FILE, json.dumps(data, ensure_ascii=False))
    _unsaved["data"] = None


def _part(data, name):
    """A part of the state that is a table (a damaged one starts over)."""
    if not isinstance(data.get(name), dict):
        data[name] = {}
    return data[name]


def _by_day(now):
    return DAY[0] <= now.hour < DAY[1]


# ---------------------------------------------------------------------------- what may be wrong

def _accounts(cfg, env):
    """Every account whose password Tuttiphon uses, spelled as set up."""
    names = {}
    for u in [p.get("user") for p in cfg["personen"]] + rating_users(env, cfg) + [env.get("NAV_ADMIN_USER")]:
        if u:
            names.setdefault(u.lower(), u)
    return names


def _passwords(cfg, env):
    from . import auth
    found, noted = {}, set(auth.noted_accounts())
    for low, user in _accounts(cfg, env).items():
        if user_password(env, user):
            auth.check_password_soon(user, env)   # in the background, at most every few hours
            found[f"password|{low}"] = {"bad": auth.password_rejected(user) if low in noted else None, "user": user}
    return found


def _plugin(cfg, data, now):
    """Silent although music plays? Only the plays Navidrome itself counted tell (rueckblick, the days after the plugin's
    last sign of life) – of accounts whose plays it passed on lately."""
    from . import listen, rueckblick, sonic
    if not sonic.has_key():
        return {}
    asked = sonic.status()["lastCall"]
    if asked and asked[:10] > (data.get("asked") or ""):
        data["asked"] = asked[:10]
    last, since = {}, (now.date() - dt.timedelta(days=30)).isoformat()
    for p in cfg["personen"]:
        day = listen.last_day(p["user"])
        if day and day >= since and listen.allowed(cfg, p["user"]):
            last[p["user"]] = day
    if not last:   # never in touch, or for so long that nobody can tell any more
        return {"plugin": {"bad": None}}
    contact = max([*last.values(), data.get("asked") or ""])
    days, plays = set(), 0
    for user, day in last.items():
        counted = rueckblick.plays_between(user, dt.date.fromisoformat(day) + dt.timedelta(days=1), now.date())[1]
        if sum(1 for d, n in counted.items() if n and d < contact) >= PLUGIN_DAYS:
            continue   # it listened without the plugin while that was in touch: with a player the plugin does not see
        for d, n in counted.items():
            if n and d > contact:
                days.add(d)
                plays += n
    if len(days) >= PLUGIN_DAYS and plays >= PLUGIN_PLAYS:
        return {"plugin": {"bad": True, "contact": contact}}
    before = _part(data, "open").get("plugin") or {}
    return {"plugin": {"bad": False if contact > before.get("contact", "") else None}}


def _found(cfg, data, backup, now):
    """{key: {"bad": True, False or None (cannot be told right now: as before), …}} – what does not apply is missing."""
    found = {"backup": {"bad": backup[0], "error": re.sub(r"^\[Errno \d+\] ", "", str(backup[1] or ""))[:300]}} if backup else {}
    return {**found, **_passwords(cfg, load_env()), **_plugin(cfg, data, now)}


# ---------------------------------------------------------------------------- messages

def _message(kind, entries):
    """-> function (title, text) for the problem, in the reader's language."""
    if kind == "backup":
        return lambda: (_s("Tuttiphon: The backup failed"),
                        _s("There is no new backup. Tuttiphon tries again every hour; “To review” shows the reason."))
    if kind == "password":
        return lambda: (_s("Tuttiphon: A password no longer works"),
                        _sn(len(entries), "Navidrome rejects the stored password of {n} account. “To review” shows which one.",
                            "Navidrome rejects the stored passwords of {n} accounts. “To review” shows which ones."))
    return lambda: (_s("Tuttiphon: The Navidrome plugin is silent"),
                    _s("Music is playing, but the plugin has not been in touch since {date:%b %-d}. Until it is, the smart "
                       "queue and Instant Mix come without Tuttiphon.", date=dt.date.fromisoformat(entries[0]["contact"])))


def _works_again(kinds):
    def make():
        texts = {"backup": _s("The backup works again."), "password": _s("Navidrome accepts the password again."),
                 "plugin": _s("The Navidrome plugin is in touch again.")}
        return _s("Tuttiphon: Works again"), " ".join(texts[k] for k in kinds)
    return make


def _tell(cfg, make, tag):
    return notify.deliver(make, (tag,), "#/", cfg, topic=notify.settings(cfg).get("topic"), admins=True)


def check(cfg, backup=None, now=None):
    """Look what does not work (any more), remember it and tell the administrators – once per problem, once when it works
    again. backup: (is one missing? True, False or None, the error) or None when it is turned off."""
    now = now or dt.datetime.now()
    at = now.timestamp()
    with _lock:
        data = _load()
        before = json.dumps(data, sort_keys=True)
        opened = _part(data, "open")
        found = _found(cfg, data, backup, now)
        for key in [k for k, x in opened.items() if k not in found or not isinstance(x, dict)]:
            del opened[key]   # turned off, or the account is gone
        for key, x in found.items():
            entry = opened.get(key)
            if x["bad"]:
                entry = opened.setdefault(key, {"since": at})
                entry.pop("fixed", None)
                entry.update({k: v for k, v in x.items() if k != "bad" and v})
                if not 0 <= at - entry.get("since", at):   # the clock was wrong then
                    entry["since"] = at
            elif x["bad"] is False and entry:
                if entry.get("told"):
                    entry.setdefault("fixed", at)
                else:
                    del opened[key]
        wanted = notify.wants(cfg, "trouble")
        for key in [k for k, x in opened.items() if "fixed" in x and (not wanted or not 0 <= at - x["fixed"] < KEEP_FIXED)]:
            del opened[key]
        try:
            if wanted and _by_day(now):
                due = {}
                for key, x in opened.items():
                    if not x.get("told") and at - x["since"] >= GRACE:
                        due.setdefault(key.split("|")[0], []).append(x)
                for kind, entries in due.items():
                    if _tell(cfg, _message(kind, entries), "warning"):
                        for x in entries:
                            x["told"] = True
                fixed = [k for k, x in opened.items() if "fixed" in x]
                if fixed and _tell(cfg, _works_again(sorted({k.split("|")[0] for k in fixed})), "white_check_mark"):
                    for key in fixed:
                        del opened[key]
        finally:   # what was told stays told, whatever happens to the next message
            if _unsaved["data"] is not None or json.dumps(data, sort_keys=True) != before:
                _save(data)


def items(now=None):
    """“To review” entries (administrator) for what does not work right now – each until it does, or hidden for this time."""
    from . import auth
    out, now = [], (now or dt.datetime.now()).timestamp()
    for key, x in sorted(_part(_read(), "open").items()):
        if not isinstance(x, dict) or "fixed" in x or not (x.get("told") or now - x.get("since", now) >= GRACE):
            continue
        kind = key.split("|")[0]
        if kind == "password" and not auth.password_rejected(x.get("user") or ""):
            continue   # a new one was entered since the last check
        if kind == "backup":
            title, text = _("The nightly backup fails"), _("There is no new backup. Tuttiphon tries again every hour.")
            if x.get("error"):
                text += " " + _("Reason: {error}", error=x["error"])
            action = {"label": _("View"), "do": "goto", "href": "#/einstellungen/sicherung"}
        elif kind == "password":
            user = x.get("user") or key.split("|", 1)[1]
            there = {u["name"].lower() for u in auth.navidrome_users()}
            if there and user.lower() not in there:
                title = _("The Navidrome account “{user}” no longer exists", user=user)
                text = _("It was deleted or renamed in Navidrome. Choose another account for the person, or delete the person.")
                action = {"label": _("View"), "do": "goto", "href": "#/personen"}
            else:
                title = _("Navidrome rejects the password of “{user}”", user=user)
                text = _("It was probably changed in Navidrome. Until you enter the new one, this account gets no new stars "
                         "and its statistics stand still.")
                action = {"label": _("Enter"), "do": "settings"}
        elif kind == "plugin" and x.get("contact"):
            title = _("The Navidrome plugin is silent")
            text = _("Music is playing, but the plugin has not been in touch since {date:%b %-d}. Until it is, the smart queue "
                     "and Instant Mix come without Tuttiphon. Check in Navidrome whether the plugin is turned on.",
                     date=dt.date.fromisoformat(x["contact"]))
            action = {"label": _("View"), "do": "goto", "href": "#/einstellungen/navidrome"}
        else:
            continue
        out.append({"key": f"alert|{key}|{int(x.get('since', 0))}", "level": "warn", "title": title, "text": text,
                    "actions": [action]})
    return out


# ---------------------------------------------------------------------------- once a week: what is new to review

def _kind(key):
    return key.replace("-", "|").split("|")[0]


def _notes(key):
    """What an entry under “To review” is about, without the counts in its key – several playlists nobody listens to are
    one entry, but a note each."""
    kind, _sep, rest = key.partition("|")
    if not _sep:
        return {key.rstrip("0123456789").rstrip("-")}
    if kind in ("low", "check"):   # i18n-ignore: keys
        return {f"{kind}|{rest.rsplit('|', 1)[0]}"}
    if kind == "unused":
        return {f"unused|{x}" for x in rest.split("+")}
    return {kind} if kind == "stray" else {key}


def _new(entries, known):
    """The entries with something that was not there before -> (entries, all notes there are now)"""
    fresh, there = [], set()
    for x in entries:
        if _kind(x["key"]) in QUIET:
            continue
        notes = _notes(x["key"])
        there |= notes
        if notes - known:
            fresh.append(x)
    return fresh, there


def review(cfg, entries, now=None):
    """Sundays: what is new under “To review” since the last time, to the administrators – nothing new, no message. The very
    first time it only remembers what is there. entries: function -> the list, in the reader's language."""
    now = now or dt.datetime.now()
    if not notify.wants(cfg, "todo") or not _by_day(now):
        return
    sunday = now.date() - dt.timedelta(days=(now.weekday() + 1) % 7)
    if now.date() == sunday and now.hour < REVIEW_HOUR:
        sunday -= dt.timedelta(days=7)
    with _lock:
        data = _load()
        state = _part(data, "review")
        week, first = sunday.isoformat(), "week" not in state
        if state.get("week") == week:
            return
        known = _part(state, "known")
        fresh, there = _new(entries(), set(known))
        if fresh and not first:
            def make():
                found = _new(entries(), set(known))[0]
                named = [x["title"] for x in found if _kind(x["key"]) in NAMED][:4]
                more = len(found) - len(named)
                if named and more:
                    named.append(_sn(more, "{n} more under “To review”", "{n} more under “To review”"))
                return (_sn(len(found), "Tuttiphon: {n} new thing to review", "Tuttiphon: {n} new things to review"),
                        " · ".join(named) or _s("Look under “To review” on the home page."))
            if (now.date() - sunday).days <= REVIEW_LATE and not _tell(cfg, make, "clipboard"):
                return   # not delivered: another try with the next check
            if (now.date() - sunday).days > REVIEW_LATE:   # too late for this week: they count as new next Sunday
                there -= set().union(*(_notes(x["key"]) for x in fresh))
        today, oldest = now.date().isoformat(), (now.date() - dt.timedelta(days=KNOWN_DAYS)).isoformat()
        state["known"] = {**{k: d for k, d in known.items() if isinstance(d, str) and d >= oldest}, **{k: today for k in there}}
        state["week"] = week
        _save(data)

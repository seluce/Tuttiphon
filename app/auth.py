"""Login, roles and permissions.

* Every person logs in with their Navidrome account (the same as in Symfonium) – Tuttiphon checks the password
  directly with Navidrome and does not have to manage any passwords itself.
* Roles: Navidrome administrators are administrators in Tuttiphon, everyone else is a user.
  Settings → Users & permissions changes this per account (also “no access”).
* Local administrator: Tuttiphon's own administrator – password set in the browser at the first start (with the
  setup code), see app/localadmin.py. No Navidrome account, so it also works when Navidrome is not reachable. Internally the user "@notfall".
* Without such a password (Tuttiphon only locally on the PC) there is no login; you are administrator.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from . import events, localadmin
from .config import apply_changes as config_changes
from .config import (STATE_DIR, load_config, load_env, load_to_write, pass_key, read_text, recently_deleted, save_env,
                     update_config, user_password, write_atomic)
from .i18n import _, _s, said
from .navidrome import Navidrome, NavidromeError

SESSION_DAYS = 90   # a session ends that many days after Tuttiphon was last used with it
RENEW_AFTER = 86400   # seconds – renewed at most once a day (every renewal writes the file)
USERS_WAIT = 3   # seconds a request waits for Navidrome's list of accounts – then the last state applies
NOTFALL = "@notfall"
ROLES = ("admin", "user", "none")
_local = threading.local()
_users = {"at": 0.0, "list": []}
_ulock = threading.Lock()


class LoginError(Exception):
    def __init__(self, message, counts=True):
        super().__init__(message)
        self.counts = counts   # counts toward the lockout after failed attempts (not: Navidrome gone, field empty)


def _secret():
    """The key the sessions are signed with – created once. Briefly not readable: OSError, never a new one (that would
    sign everyone out)."""
    path = STATE_DIR / "secret"
    try:
        value = read_text(path).strip()
    except FileNotFoundError:
        value = ""
    if not value:
        value = secrets.token_hex(32)
        STATE_DIR.mkdir(exist_ok=True)
        write_atomic(path, value, mode=0o600)
    return value


def _sign(payload):
    return hmac.new(_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()


# Every login gets a session id that the server keeps in state/sessions.json. So “log out” really ends exactly
# this session (deleting only the cookie would leave a copied token valid).
SESSIONS_FILE = STATE_DIR / "sessions.json"
_sessions_cache = {"key": None, "data": {}}
_slock = threading.Lock()


def _load_sessions():
    """The sessions – briefly not readable, the last state applies; right after a start there is none: OSError ("please
    try again") rather than sending everyone to the sign-in page."""
    try:
        st = SESSIONS_FILE.stat()
        key = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return {}
    except OSError:
        if not _sessions_cache["data"]:
            raise
        return _sessions_cache["data"]
    if _sessions_cache["key"] != key:
        try:
            data = json.loads(read_text(SESSIONS_FILE))
        except ValueError:
            return _sessions_cache["data"]
        except OSError:
            if not _sessions_cache["data"]:
                raise
            return _sessions_cache["data"]
        _sessions_cache.update(key=key, data=data if isinstance(data, dict) else {})
    return _sessions_cache["data"]


def _sessions_to_write():
    """The sessions to change and save – not readable just now: OSError (one sign-in that has to be repeated instead of
    everyone else signed out)."""
    return {k: v for k, v in load_to_write(SESSIONS_FILE, {}).items() if isinstance(v, dict)}


def _save_sessions(data):
    now = time.time()
    data = {k: v for k, v in data.items() if isinstance(v, dict) and v.get("e", 0) > now}   # drop expired ones
    write_atomic(SESSIONS_FILE, json.dumps(data), mode=0o600)
    _sessions_cache.update(key=None, data=data)


def _notfall_mark():
    """Mark of the current administrator password: when it changes, all sessions of the local administrator end."""
    return _sign("notfall:" + localadmin.identity())[:16]


def make_token(user, days=SESSION_DAYS):
    sid = secrets.token_urlsafe(12)
    exp = int(time.time()) + days * 86400
    with _slock:
        data = _sessions_to_write()
        data[sid] = {"u": user, "e": exp}
        if user == NOTFALL:
            data[sid]["p"] = _notfall_mark()
        _save_sessions(data)
    return _token(user, exp, sid)


def _token(user, exp, sid):
    payload = base64.urlsafe_b64encode(json.dumps({"u": user, "e": exp, "s": sid}).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def renew_token(token):
    """The token of a session in use, valid for another SESSION_DAYS – or None: it is not even a day old, no longer
    valid, or the file cannot be read or written just now (the next request tries again). It stays the same session:
    signing out ends the older token as well, and requests at the same time all get the same new one."""
    try:
        data = _decode(token)
        exp = int(time.time()) + SESSION_DAYS * 86400
        due = exp - RENEW_AFTER
        if not data or data["e"] > due or not read_token(token):
            return None
        known = _load_sessions()[data["s"]]["e"]
        if known <= due:   # no other request has renewed it yet
            with _slock:
                # read here directly: a damaged file stays where it is (load_to_write() would set it aside – everyone signed out)
                sessions = json.loads(read_text(SESSIONS_FILE))
                known = sessions[data["s"]]["e"]
                if known <= due:
                    known = sessions[data["s"]]["e"] = exp
                    _save_sessions(sessions)
        return _token(data["u"], known, data["s"])
    except (OSError, ValueError, KeyError, TypeError):   # also: signed out by another request meanwhile
        return None


def _decode(token):
    try:
        payload, sig = (token or "").rsplit(".", 1)
        if not hmac.compare_digest(_sign(payload).encode(), sig.encode("utf-8", "replace")):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("e", 0) < time.time() or not isinstance(data.get("u"), str):
        return None
    return data


def read_token(token):
    """-> user name or None (invalid, expired or logged out)."""
    data = _decode(token)
    if not data:
        return None
    sess = _load_sessions().get(str(data.get("s") or ""))
    if not sess or sess.get("u") != data["u"]:
        return None
    if data["u"] == NOTFALL and sess.get("p") != _notfall_mark():
        return None   # administrator password changed in the meantime
    return data["u"]


def end_sessions_of(user):
    """End all sessions of an account (e.g. when it should no longer have access)."""
    low = (user or "").lower()
    with _slock:
        sessions = _sessions_to_write()
        kept = {k: v for k, v in sessions.items() if str(v.get("u", "")).lower() != low}
        if len(kept) != len(sessions):
            _save_sessions(kept)


def end_session(token):
    """Log out: end the session of this token."""
    data = _decode(token)
    if not data or not data.get("s"):
        return
    with _slock:
        sessions = _sessions_to_write()
        if sessions.pop(data["s"], None) is not None:
            _save_sessions(sessions)


# ---------------------------------------------------------------------------- Navidrome accounts

USERS_FILE = STATE_DIR / "navidrome_users.json"


def navidrome_users(force=False, quick=False):
    """[{name, admin, fullName}] – cached for 10 minutes (via the admin access). If Navidrome is not reachable or does
    not answer within USERS_WAIT seconds, the last state applies – also across a restart (state/navidrome_users.json), so
    admins do not suddenly count as users then. force: ask now – quick: as briefly as a page may (playlists.quick_api())."""
    if force:
        return _ask_users(quick)
    with _ulock:
        if _users["list"] and 0 <= time.time() - _users["at"] < 600:   # in the future: the clock was wrong then
            return _users["list"]
        if 0 <= time.time() - _users.get("failed", 0) < 60:
            return _users["list"]   # just failed: do not ask again with every request
        _known_users()
        asking = _users.get("asking")
        if asking is None or not asking.is_alive():   # one question for all requests waiting
            asking = _users["asking"] = threading.Thread(target=_ask_users, daemon=True, name="accounts")
            asking.start()
        known = bool(_users["list"])
    asking.join(USERS_WAIT if known else 60)   # the very first time there is nothing to fall back on
    with _ulock:
        if asking.is_alive():
            _users["failed"] = time.time()
        return _users["list"]


def _known_users():
    """After a restart: the last state from the file (called under _ulock)."""
    if not _users["list"]:
        try:
            data = json.loads(read_text(USERS_FILE))
            _users["list"] = [u for u in data if isinstance(u, dict) and isinstance(u.get("name"), str)]
        except (OSError, ValueError, TypeError):
            pass


def _ask_users(quick=False):
    try:
        from .playlists import native_api, quick_users
        lst = [{"name": u["userName"], "admin": bool(u.get("isAdmin")), "fullName": u.get("name") or u["userName"]}
               for u in (quick_users(load_env()) if quick else native_api(load_env()).users())]
    except Exception:   # noqa: BLE001 – Navidrome gone, timeout, restart, broken answer: last state
        with _ulock:
            _users["failed"] = time.time()
            _known_users()
            return _users["list"]
    with _ulock:
        changed = lst != _users["list"]
        _users.update(at=time.time(), list=lst, failed=0)
    if changed:
        try:
            write_atomic(USERS_FILE, json.dumps(lst, ensure_ascii=False))
        except OSError:
            pass
    return lst


def _account(cfg, user):
    return (cfg.get("accounts") or {}).get((user or "").lower(), {})


def family_account(cfg):
    """The account of the family entry (lower case) or None – Tuttiphon's own: nobody signs in with it."""
    fam = next((p for p in cfg.get("personen", []) if p.get("family")), None)
    return (fam.get("user") or "").lower() if fam else None


def role_of(user, cfg=None):
    if user == NOTFALL:
        return "admin"
    cfg = cfg or load_config()
    if user and user.lower() == family_account(cfg):
        return "none"   # the family's account plays on shared devices – it is not a sign-in for Tuttiphon
    users = navidrome_users()
    nav = next((u for u in users if u["name"].lower() == user.lower()), None)
    if users and nav is None:
        return "none"   # the account does not exist in Navidrome (any more) – then no access to Tuttiphon either
    acc = _account(cfg, user)
    if acc.get("role") in ROLES:
        return acc["role"]
    return "admin" if nav and nav["admin"] else "user"


def own_person(user, cfg):
    """The account's person – one person per Navidrome account: its id or None (none yet; never the family)."""
    if not user:
        return None
    return next((p["id"] for p in cfg.get("personen", []) if not p.get("family")
                 and (p.get("user") or "").lower() == user.lower()), None)


SEEN_FILE = STATE_DIR / "seen.json"          # {"tour": [account, …], "welcome": [account, …]}
SEEN_KINDS = ("tour", "welcome")
_seen_cache = {"key": None, "seen": {}}
_seen_lock = threading.Lock()


def _stamp(path):
    try:
        st = path.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _seen():
    """What which accounts have already seen (tour, welcome assistant) – in memory until the file changes;
    me() runs with every request."""
    key = _stamp(SEEN_FILE)
    if _seen_cache["key"] != key or not _seen_cache["seen"]:
        out = {k: set() for k in SEEN_KINDS}
        try:
            data = json.loads(read_text(SEEN_FILE)) if key else {}
        except (OSError, ValueError):
            return _seen_cache["seen"] or out
        for k in SEEN_KINDS:
            out[k] |= _names(data, k)
        _seen_cache.update(key=key, seen=out)
    return _seen_cache["seen"]


def _names(data, kind):
    names = data.get(kind) if isinstance(data, dict) else None
    return {n for n in names if isinstance(n, str)} if isinstance(names, list) else set()


def mark_seen(user, kind):
    """Remember for this account that the tour or the welcome assistant is done – on the server, so they do not come
    back on any device or under any address (IP or domain via the reverse proxy)."""
    if kind not in SEEN_KINDS:
        raise ValueError(_("Unknown"))
    who = (user or "").lower()
    if who in _seen()[kind]:
        return
    with _seen_lock:
        stored = load_to_write(SEEN_FILE, {})
        data = {k: sorted(_names(stored, k) | ({who} if k == kind else set())) for k in SEEN_KINDS}
        write_atomic(SEEN_FILE, json.dumps(data, ensure_ascii=False))


def me(user, cfg=None):
    """Who is logged in? user=None: no login needed (local) -> administrator."""
    cfg = cfg or load_config()
    if user is None:
        return {"user": None, "name": "", "role": "admin", "local": True, "persons": [p["id"] for p in cfg["personen"]],
                "own": None, "tourSeen": "" in _seen()["tour"], "welcomeSeen": True}
    role = role_of(user, cfg)
    own = own_person(user, cfg)
    # the local administrator is meant precisely for “Navidrome gone” – do not look it up for that
    nav = None if user == NOTFALL else next((u for u in navidrome_users() if u["name"].lower() == user.lower()), None)
    name = "Administrator" if user == NOTFALL else (nav or {}).get("fullName") or user
    stored = bool(user_password(load_env(), user)) if user != NOTFALL else True
    if stored and user != NOTFALL:
        check_password_soon(user)
    return {"user": user, "name": name.split(" ")[0] if name else user, "fullName": name, "role": role, "local": False,
            "persons": [p["id"] for p in cfg["personen"]] if role == "admin" else [own] if own else [], "own": own,
            "notfall": user == NOTFALL, "passwordStored": stored,
            "passwordRejected": stored and user != NOTFALL and password_rejected(user),
            "tourSeen": user.lower() in _seen()["tour"], "welcomeSeen": user.lower() in _seen()["welcome"]}


# ---------------------------------------------------------------------------- does the stored password still work?
# The password an account stored for statistics & stars can change in Navidrome. Tuttiphon remembers whether
# Navidrome last accepted it (state/passwords.json: {account: {"ok": true/false, "at": time}} – no passwords) and
# checks it in the background at most every CHECK_EVERY seconds. Unknown (Navidrome not reachable) never counts as
# rejected.

PASSWORDS_FILE = STATE_DIR / "passwords.json"
CHECK_EVERY = 6 * 3600
_pw = {"key": None, "data": {}, "checking": {}}
_pw_lock = threading.Lock()


def wrong_password(e):
    """Is this Navidrome error “wrong user name or password” (Subsonic error 40/41 – by its code; the message is
    translated)?"""
    return getattr(e, "code", None) in (40, 41) or bool(re.search(r"(Fehler|error) 4[01]\b", str(e), re.IGNORECASE))   # i18n-ignore


def _pw_state():
    key = _stamp(PASSWORDS_FILE)
    if _pw["key"] != key:
        try:
            data = json.loads(read_text(PASSWORDS_FILE)) if key else {}
        except (OSError, ValueError):
            return _pw["data"]   # briefly not readable: the last state
        _pw.update(key=key, data=data if isinstance(data, dict) else {})
    return _pw["data"]


def password_rejected(user):
    """Did Navidrome reject the stored password of this account the last time it was used or checked?"""
    entry = _pw_state().get((user or "").lower())
    return isinstance(entry, dict) and entry.get("ok") is False


def noted_accounts():
    """The accounts (lower case) of which it is known whether their stored password works."""
    return list(_pw_state())


def note_password(user, ok):
    """Remember that the stored password of this account works (True) or that Navidrome rejected it (False);
    ok=None forgets it (a new password was entered and has not been tried yet)."""
    if not user or user == NOTFALL:
        return
    if ok is not False:
        from . import stats
        stats.accepted(user)
    low = user.lower()
    with _pw_lock:
        try:
            data = load_to_write(PASSWORDS_FILE, {})
        except OSError:
            return   # not readable just now: noted the next time
        old = data.get(low) if isinstance(data.get(low), dict) else {}
        if ok is None:
            if low not in data:
                return
            data.pop(low)
            _pw["checking"].pop(low, None)
        elif old.get("ok") is ok and 0 <= time.time() - old.get("at", 0) < CHECK_EVERY / 2:
            return   # nothing new – spare the file
        else:
            data[low] = {"ok": bool(ok), "at": int(time.time())}
        try:
            write_atomic(PASSWORDS_FILE, json.dumps(data, ensure_ascii=False))
        except OSError:
            pass


def check_password_soon(user, env=None):
    """In the background: does Navidrome still accept the stored password of this account? At most every
    CHECK_EVERY seconds per account (me() and the status ask often)."""
    env = env if env is not None else load_env()
    pw = user_password(env, user)
    if not pw or not user or user == NOTFALL or not env.get("NAV_URL"):
        return
    low = user.lower()
    now = time.time()
    with _pw_lock:
        entry = _pw_state().get(low) if isinstance(_pw_state().get(low), dict) else {}
        times = (entry.get("at", 0), _pw["checking"].get(low, 0))
        if any(0 <= now - t < CHECK_EVERY for t in times):   # one in the future: the clock was wrong then
            return
        _pw["checking"][low] = now

    def run():
        try:
            Navidrome(env["NAV_URL"], user, pw).ping()
        except NavidromeError as e:
            if wrong_password(e):
                note_password(user, False)
            return   # otherwise not reachable right now: unknown, again next time
        except Exception:   # noqa: BLE001 – a background check must never disturb anything
            return
        note_password(user, True)
    threading.Thread(target=run, daemon=True, name="password-check").start()


# ---------------------------------------------------------------------------- login

def login(username, password, remember=True):
    """-> user name (spelled as in Navidrome) or LoginError."""
    env = load_env()
    username = (username or "").strip()
    if not isinstance(password, str) or not password:
        raise LoginError(_("Please enter the password."), counts=False)
    if not username or username.lower() in ("notfall", NOTFALL):
        if localadmin.check(password):
            return NOTFALL
        raise LoginError(_("The administrator password is wrong."))
    try:
        Navidrome(env.get("NAV_URL", ""), username, password).ping(timeout=20)
    except NavidromeError as e:
        if wrong_password(e):
            raise LoginError(_("User name or password is wrong – it is the same as in Navidrome and your music app."))
        raise LoginError(_("Navidrome is not reachable right now. If needed, sign in as local administrator."), counts=False)
    users = navidrome_users(force=True)
    canonical = next((u["name"] for u in users if u["name"].lower() == username.lower()), username)
    cfg = load_config()
    if canonical.lower() == family_account(cfg):
        raise LoginError(_("This is the family's account – it plays the family playlists on shared devices. Please sign "
                           "in with your own account."), counts=False)
    if role_of(canonical, cfg) == "none":
        raise LoginError(_("Tuttiphon is not enabled for this account – please ask the administrator."))
    if remember and canonical.lower() != (env.get("NAV_ADMIN_USER") or "").lower():
        if env.get(pass_key(canonical)) != password:   # for personal stars, statistics and the person's own view
            try:
                save_env({pass_key(canonical): password})
            except (OSError, ValueError) as e:   # an extra: never a reason to refuse a correct sign-in
                events.say(_s("⚠ The password of {user} could not be stored for statistics and stars: {error}",
                              user=events.clean(canonical, keep_lines=False), error=said(e)))
    if user_password(load_env(), canonical) == password:   # the stored password has just worked
        note_password(canonical, True)

    def mark(c):
        c.setdefault("accounts", {}).setdefault(canonical.lower(), {})["lastLogin"] = time.strftime("%Y-%m-%d %H:%M")
    try:
        update_config(mark)
    except (OSError, ValueError):
        pass
    return canonical


# ---------------------------------------------------------------------------- permissions

def current():
    return getattr(_local, "me", None) or me(None)


def set_current(m):
    _local.me = m


def is_admin(m=None):
    return (m or current())["role"] == "admin"


def require_admin():
    if not is_admin():
        raise PermissionError(_("Only administrators may do this."))


def family_id(cfg):
    """Id of the family entry or None."""
    return next((p["id"] for p in cfg.get("personen", []) if p.get("family")), None)


def visible_playlist(p, cfg, m=None):
    """Can one see this playlist? Own ones and the family's (rules.for_everyone); administrators all."""
    from .rules import for_everyone
    m = m or current()
    return m["role"] == "admin" or (m["own"] is not None and p.get("person") == m["own"]) or for_everyone(cfg, p)


def editable_persons(cfg, m=None):
    """Whose playlists one may create, change and delete: administrators everyone's; a user their own person's – and
    the family's unless settings.familyEdit is "admins"."""
    m = m or current()
    if m["role"] == "admin":
        return {p["id"] for p in cfg.get("personen", [])}
    out = {m["own"]} if m["own"] else set()
    fam = family_id(cfg)
    if fam and cfg.get("settings", {}).get("familyEdit", "all") == "all":
        out.add(fam)
    return out


def own_playlist(p, m=None, cfg=None):
    """May one change this playlist? (editable_persons)"""
    m = m or current()
    return m["role"] == "admin" or p.get("person") in editable_persons(cfg or load_config(), m)


def view_config(cfg, m=None):
    """Configuration as seen by the logged-in person (other people's private playlists hidden,
    own hide lists)."""
    m = m or current()
    if m["role"] == "admin" and m.get("local"):
        return cfg
    out = dict(cfg)
    if m["role"] != "admin":
        out["playlists"] = [p for p in cfg["playlists"] if visible_playlist(p, cfg, m)]
        out.pop("accounts", None)
        # settings only as far as the pages for users need them (no paths, accounts, owners …)
        out["settings"] = {k: v for k, v in cfg["settings"].items() if k in USER_SETTINGS}
        nt = cfg["settings"].get("notify") or {}   # for the own topic in the profile: on or off, and which server
        out["settings"]["notify"] = {"enabled": bool(nt.get("enabled")), "server": nt.get("server") or "https://ntfy.sh"}
        # people: the own one in full; the others (the family, members of “What everyone likes”) only with name and
        # look – without likes, dislikes and account names
        out["personen"] = [p if p["id"] == m["own"] else {k: v for k, v in p.items() if k in PUBLIC_PERSON_FIELDS}
                           for p in cfg["personen"]]
    acc = _account(cfg, m["user"])
    out["dismissed"] = acc.get("dismissed", []) if m["role"] != "admin" else cfg.get("dismissed", [])
    out["ignored"] = acc.get("ignored", []) if m["role"] != "admin" else cfg.get("ignored", [])
    if m["role"] != "admin":
        out.pop("dismissedAt", None)   # the administrator's hidden suggestions with their dates
    return out


def apply_changes(cfg, changes, m):
    """config.apply_changes() for an account: its hidden suggestions and tips are its own (accounts), for a user."""
    if m["role"] == "admin":
        return config_changes(cfg, changes)
    acc = _account(cfg, m["user"])
    return config_changes({**cfg, "dismissed": acc.get("dismissed", []), "ignored": acc.get("ignored", [])}, changes)


PERSON_FIELDS = ("name", "icon", "color", "prefix", "likes", "dislikes", "clean", "push", "tasteExclude", "newEvery")
RULE_FIELDS = ("rules", "rulesOp", "rulesExtra", "sortRaw")   # the rules of a handmade playlist taken over unchanged
# playlist fields that only the server or an administrator sets (handmade playlists taken over)
SERVER_PLAYLIST_FIELDS = (*RULE_FIELDS, "takeover", "originalName")
PUBLIC_PERSON_FIELDS = ("id", "name", "icon", "color", "prefix", "family")
USER_SETTINGS = ("autoApply", "namePattern", "allName", "limit", "minDuration", "allMinRating", "seasonRest",
                 "familyEdit")
# what one account may create at most – every playlist is computed for everyone's pages and every run
MAX_USER_PLAYLISTS = 200
# … and what all of it (person, playlists, hidden suggestions) may take up in config.json, in characters – fields
# Tuttiphon does not know included: everyone's every request copies the configuration
MAX_USER_SIZE = 2_000_000


def keep_known_rules(playlist, cfg, m=None):
    """What a user sends for a new playlist or for the preview: the fields only the server sets go. The rules of a
    taken-over playlist come back if a stored one this account may see has exactly the same – then it is a copy of it
    (“Duplicate”, “Copy for me”) or that playlist itself. Changes `playlist`."""
    known = next((p for p in cfg["playlists"] if p.get("rules") is not None and visible_playlist(p, cfg, m)
                  and all(p.get(k) == playlist.get(k) for k in RULE_FIELDS)), {})
    for k in SERVER_PLAYLIST_FIELDS:
        playlist.pop(k, None)
    playlist.update({k: known[k] for k in (*RULE_FIELDS, "originalName") if k in known})


def merge_user_changes(current_cfg, incoming, m):
    """What a user saves may only change their own things: their person (profile, likes), the playlists they may edit
    (editable_persons: their own – and the family's unless only administrators may) and their hide lists. Everything
    else stays as it is on the server. A user without a person may create exactly one for their own account (the
    welcome assistant)."""
    import copy
    out = copy.deepcopy(current_cfg)
    user = (m["user"] or "").lower()
    own = m["own"]
    cur_persons = {p["id"]: p for p in out["personen"]}
    taken = {(p.get("user") or "").lower() for p in out["personen"]}
    for p in incoming.get("personen", []) if isinstance(incoming.get("personen"), list) else []:
        if not isinstance(p, dict):
            continue
        if own and p.get("id") == own and own in cur_persons:
            was_clean = bool(cur_persons[p["id"]].get("clean"))
            for k in PERSON_FIELDS:
                if k in p:
                    cur_persons[p["id"]][k] = p[k]
            if was_clean:   # anyone may turn kid-safe mode on, only the administrator may turn it off
                cur_persons[p["id"]]["clean"] = True
        elif (not own and user and user not in taken and user != NOTFALL.lower()   # the own one, once (welcome)
              and isinstance(p.get("id"), str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", p["id"])
              and p["id"] != "neu" and p["id"] not in cur_persons   # i18n-ignore
              and (p.get("user") or "").lower() == user and str(p.get("name") or "").strip()):
            fresh = {k: p[k] for k in PERSON_FIELDS if k in p}
            fresh.update(id=p["id"], user=m["user"])
            out["personen"].append(fresh)
            own = p["id"]
            taken.add(user)
    m = {**m, "own": own}
    mine = editable_persons(out, m)
    cur_pl = {p["id"]: p for p in out["playlists"]}
    inc_list = incoming.get("playlists")
    if not isinstance(inc_list, list):   # missing: unchanged
        inc_list = out["playlists"]
    inc_pl = {p["id"]: p for p in inc_list if isinstance(p, dict) and p.get("id")}
    result = []
    for p in out["playlists"]:   # existing ones in their order
        new = inc_pl.get(p["id"])
        if p.get("person") not in mine:
            result.append(p)   # someone else's: unchanged
        elif new is None:
            continue           # deleted
        elif new.get("person") in mine:
            for k in SERVER_PLAYLIST_FIELDS:   # stay as they are on the server
                if k in p:
                    new[k] = p[k]
                else:
                    new.pop(k, None)
            result.append(new)
        else:
            result.append(p)   # giving it away to someone else's person is not possible
    before_deletion = {}
    for pid, new in inc_pl.items():   # new ones – or brought back by “Undo”
        if pid not in cur_pl and new.get("person") in mine:
            keep_known_rules(new, current_cfg, m)   # only the server creates takeovers of handmade playlists (administrator)
            old = recently_deleted(pid)
            if old and old.get("person") in mine:   # (its person, not the one sent: the rules of others stay theirs)
                before_deletion[pid] = old
                new.update({k: old[k] for k in SERVER_PLAYLIST_FIELDS if k in old})
            result.append(new)
    family = family_id(out)
    persons = {p["id"] for p in out["personen"]}
    for p in result:   # “What everyone likes”: the family's only, its members are people (not the family itself)
        if p.get("person") in mine and isinstance(p.get("together"), list):
            # a user only adds or removes themselves – other people's taste and 1-star songs only with their consent
            # (in the stored order: another one would put the mix together anew, mixer.settings_key())
            known = (cur_pl.get(p["id"]) or before_deletion.get(p["id"]) or {}).get("together") or []
            joins = bool(own) and own in p["together"]
            p["together"] = [x for x in known if x != own or joins] + ([own] if joins and own not in known else [])
            p["together"] = [x for x in p["together"] if x in persons and x != family] if p.get("person") == family else []
            if len(p["together"]) < 2:
                p.pop("together")
                # without members “All × Everything” would be invalid – then it becomes a mix by the own taste
                if p.get("welt", "*") == "*" and p.get("stil", "*") == "*" \
                        and not (p.get("radio") or p.get("fav") or p.get("review") or p.get("examples")):
                    p["type"] = "mix"
                    p["mix"] = {**(p.get("mix") if isinstance(p.get("mix"), dict) else {}), "flavor": "geschmack"}
    before = sum(1 for p in current_cfg["playlists"] if p.get("person") in mine)
    after = sum(1 for p in result if p.get("person") in mine)
    if after > max(MAX_USER_PLAYLISTS, before):   # more than before is only possible up to the limit
        raise ValueError(_("You can have at most {n} playlists – please delete some you no longer listen to (also from "
                           "the trash).", n=MAX_USER_PLAYLISTS))
    out["playlists"] = result

    def size(cfg):   # what this account may change
        return len(json.dumps([[p for p in cfg["personen"] if p["id"] in mine],
                               [p for p in cfg["playlists"] if p.get("person") in mine],
                               (cfg.get("accounts") or {}).get(user)], ensure_ascii=False))
    acc = out.setdefault("accounts", {}).setdefault(user, {})
    for k in ("dismissed", "ignored"):
        if isinstance(incoming.get(k), list):
            acc[k] = [x for x in incoming[k] if isinstance(x, str)][-500:]
    from .config import stamp_dismissed
    stamp_dismissed(acc, acc.get("dismissedAt"))
    if size(out) > max(MAX_USER_SIZE, size(current_cfg)):   # as above: less than before always works
        raise ValueError(_("Request too large"))
    return out

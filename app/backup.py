"""Built-in backup: configuration, credentials and the important state as a ZIP.

* Once a day (from the time of the daily refresh on) and at the push of a button (Settings → Backup).
* Contents: config.json, .env, state/ (without image cache, sessions, locks) and backup/ (backed-up original
  playlists *.nsp/*.m3u). Not the logs (logs/) – they are only
  for reading up. Never earlier backups: nothing from the backup folder and no file named like a backup – otherwise
  a backup folder inside the data folder would make every ZIP contain all the earlier ones.
* Location: settings.backup.dir – empty = <data folder>/sicherungen. Better a folder on another device (another disk,
  an externally backed-up folder), then the backup also survives a disk failure. Relative paths are relative to the
  Navidrome folder (TUTTIPHON_BASE). Not inside state/ or backup/ of the data folder (the setting refuses it).
* The newest settings.backup.keep backups are kept (default 14).
* The file contains credentials – it is written with the permissions 600 and only delivered to administrators.
* What cannot be read is left out and named: in the result, in the server log and, from the comment of the ZIP, in the
  settings.

Restoring (deliberately by hand, Tuttiphon must be stopped for it): stop the container/program, rename state/ in the
data folder (what is newer than the backup must not mix with it: plays would count twice), unpack the ZIP into the data
folder (overwrites config.json, .env …), give the files to the user Tuttiphon runs as, start again. Tested by
tests/python/test_restore.py.
"""
import datetime as dt
import os
import re
import secrets
import stat
import time
import zipfile
from pathlib import Path

from .config import BACKUP_DIR, BASE, CONFIG_FILE, DATA_DIR, ENV_FILE, STATE_DIR, load_config
from .i18n import _, _sn

PREFIX = "tuttiphon-sicherung-"   # file name (data)
NAME = re.compile(rf"^{PREFIX}(\d{{4}}-\d{{2}}-\d{{2}}_\d{{6}})\.zip$")
# cache, logins and locks do not belong in a backup – nor the id of the installation (a restored copy elsewhere is
# another installation, see instances.install_id)
SKIP_STATE = ("cache", "sessions.json", "task.lock", "install_id")
# can be rebuilt at any time (lyrics index, file states for the folder watch, audio fingerprints – large, renewed at
# night by themselves) or was put aside as broken
SKIP_NAMES = re.compile(r"^(liedtexte\.db.*|watch_files\.json|fingerprints\.json)$|\.defekt-")
# what belongs in backup/: backed-up original playlists
KEEP_BACKUP = re.compile(r"\.(nsp|m3u)$", re.I)
NEEDED = ("config.json", ".env")   # without settings or credentials it is no backup
WAITS = (0, 0.3, 1)   # seconds before each attempt: a file being replaced right now (NFS) is readable a moment later
_items = {"key": None, "list": []}


def settings(cfg=None):
    return {"enabled": True, "keep": 14, "dir": "", **((cfg or load_config())["settings"].get("backup") or {})}


def folder(cfg=None):
    """Backup folder: the setting, otherwise BACKUP_DIR (docker-compose, e.g. /backup on another disk), otherwise in
    the data folder."""
    d = str(settings(cfg).get("dir") or os.environ.get("BACKUP_DIR") or "").strip()
    if not d:
        return DATA_DIR / "sicherungen"
    return Path(d) if os.path.isabs(d) else BASE / d


def _arc(top, rel):
    """Name in the ZIP. A ZIP only takes valid UTF-8: another byte in the name of a playlist original becomes "%E4"."""
    return re.sub("[\udc80-\udcff]", lambda m: f"%{ord(m[0]) - 0xdc00:02X}", (Path(top) / rel).as_posix())


def _files(target=None, unread=lambda arc, error: None):
    """(path, name in the ZIP) for everything that is backed up. target: the backup folder – if it lies in state/ or
    backup/, nothing from it (and never a ZIP: Tuttiphon keeps none there – it can only be an earlier backup).
    unread(name in the ZIP, error): a folder that cannot be listed."""
    target = os.path.realpath(target) if target else None
    for path, arc in ((CONFIG_FILE, "config.json"), (ENV_FILE, ".env")):
        if arc == "config.json" or path.is_file():   # config.json even when it is gone: that must fail (NEEDED); .env may be missing
            yield path, arc
    for root, top in ((STATE_DIR, "state"), (BACKUP_DIR, "backup")):
        inside = target and target != os.path.realpath(root)

        def failed(e, root=root, top=top):
            if not isinstance(e, FileNotFoundError):   # gone (or a broken link): nothing to back up
                unread(_arc(top, os.path.relpath(e.filename, root)), e)
        for folder, dirs, files in os.walk(root, onerror=failed):
            folder = Path(folder)
            if inside and (os.path.realpath(folder) + os.sep).startswith(target + os.sep):
                dirs.clear()   # the backup folder is a subfolder here: what lies in it does not go into the next backup
                continue
            if top == "state" and folder == root:
                dirs[:] = [d for d in dirs if d not in SKIP_STATE]
            dirs.sort()
            for name in sorted(files):
                path = folder / name
                if name.lower().endswith((".tmp", ".zip")) or name.startswith("."):
                    continue
                if top == "state" and (folder == root and name in SKIP_STATE or name.startswith("instance-") or SKIP_NAMES.search(name)):
                    continue
                if top == "backup" and not KEEP_BACKUP.search(name):
                    continue
                try:
                    regular = stat.S_ISREG(path.stat().st_mode)
                except OSError as e:   # e.g. a folder that can be listed but not entered
                    failed(e)
                    continue
                if regular:
                    yield path, _arc(top, path.relative_to(root))


def create(cfg=None, log=print):
    """Write a backup and remove old ones. -> {"name", "size", "files", "skipped"}: skipped are the names (in the ZIP) of
    files and folders that cannot be read – they must not prevent the backup of everything else."""
    cfg = cfg or load_config()
    target = folder(cfg)
    target.mkdir(parents=True, exist_ok=True)
    name = f"{PREFIX}{dt.datetime.now():%Y-%m-%d_%H%M%S}.zip"
    tmp = target / f".{name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    done, unread = set(), {}
    try:
        # contains credentials – 0600 from the start; O_EXCL/O_NOFOLLOW: always a new file of its own
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as raw, zipfile.ZipFile(raw, "w") as z:
            for wait in WAITS:
                if wait and not unread:
                    break
                time.sleep(wait)
                unread.clear()
                for path, arc in _files(target, unread.setdefault):
                    if arc in done:
                        continue
                    try:
                        # read it completely first: after an error in the middle the ZIP would hold a part that looks
                        # valid. strict_timestamps: a file dated before 1980 (a playlist original, a clock not set yet)
                        # gets 1980 in the ZIP
                        info, data = zipfile.ZipInfo.from_file(path, arc, strict_timestamps=False), path.read_bytes()
                    except OSError as e:
                        if arc in NEEDED or not isinstance(e, FileNotFoundError):   # not: removed since the folder was listed
                            unread[arc] = e
                        continue
                    z.writestr(info, data, zipfile.ZIP_DEFLATED, 6)
                    done.add(arc)
            for arc in NEEDED:
                if arc in unread:
                    raise unread[arc]
            z.comment = "\n".join(list(unread)[:100]).encode()   # for the settings (_left_out); a comment has at most 64 KB
        os.chmod(tmp, 0o600)   # contains credentials
        os.replace(tmp, target / name)
    finally:
        tmp.unlink(missing_ok=True)
    prune(cfg)
    for arc, e in unread.items():
        log(f"  ⚠ {arc}: {e}")
    size = (target / name).stat().st_size
    log(_sn(len(done), "Backup {name}: {n} file, {size} KB.", "Backup {name}: {n} files, {size} KB.", name=name, size=size // 1024))
    return {"name": name, "size": size, "files": len(done), "skipped": list(unread)}


def _left_out(path):
    """What could not be read when this backup was made (names in the ZIP)."""
    try:
        with zipfile.ZipFile(path) as z:
            return z.comment.decode("utf-8", "replace").splitlines()
    except (OSError, zipfile.BadZipFile):
        return []


def items(cfg=None):
    """Existing backups, newest first – the newest with "skipped", what could not be read for it. Cached until the folder
    changes (the schedule asks every minute)."""
    return list(_read_items(folder(cfg)) or [])


def _read_items(target):
    """-> the list, None: the folder cannot be read right now."""
    try:
        key = (str(target), target.stat().st_mtime_ns)
    except OSError:
        return None
    if _items["key"] == key:
        return _items["list"]
    out = []
    try:
        for p in target.iterdir():
            if NAME.match(p.name):
                st = p.stat()
                out.append({"name": p.name, "size": st.st_size, "time": dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="minutes")})
    except OSError:
        return None
    out.sort(key=lambda x: NAME.match(x["name"]).group(1), reverse=True)
    if out:
        out[0]["skipped"] = _left_out(target / out[0]["name"])
    _items.update(key=key, list=out)
    return out


def prune(cfg=None):
    keep = max(1, int(settings(cfg).get("keep") or 14))
    for old in items(cfg)[keep:]:
        try:
            (folder(cfg) / old["name"]).unlink()
        except OSError:
            pass
        _items["key"] = None   # the time of the folder may not have moved on since the list was read


def path_of(name, cfg=None):
    """File of a backup (only valid names – nothing outside the folder)."""
    if not NAME.match(name or ""):
        raise ValueError(_("Unknown backup"))
    p = folder(cfg) / name
    if not p.is_file():
        raise ValueError(_("Unknown backup"))
    return p


def done_today(cfg=None, since=None):
    """Is there a backup of today? since: … or of the time from this moment on (web._backup_daily()). One from the
    future (the clock was wrong) does not count. The folder cannot be read right now (a disk that is only there at times):
    as it was last seen."""
    now = dt.datetime.now()
    first, last = (f"{t:%Y-%m-%d_%H%M%S}" for t in (since or now.replace(hour=0, minute=0, second=0),
                                                    now.replace(hour=23, minute=59, second=59)))
    return any(first <= NAME.match(x["name"]).group(1) <= last for x in known(cfg))


def known(cfg=None):
    """The backups there are – while the folder cannot be read, the ones last seen in it."""
    target = folder(cfg)
    found = _read_items(target)
    if found is None:
        found = _items["list"] if _items["key"] and _items["key"][0] == str(target) else []
    return found


def status(cfg=None):
    cfg = cfg or load_config()
    target = folder(cfg)
    lst = items(cfg)
    return {**settings(cfg), "path": str(target), "exists": target.is_dir(),
            "writable": os.access(target if target.is_dir() else target.parent, os.W_OK),
            "items": lst, "last": lst[0] if lst else None, "checked": time.time()}

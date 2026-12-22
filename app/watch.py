"""Folder watch (optional): detect new music in the music folder and process it right away –
convert to Opus or AAC, search lyrics, let Navidrome scan, rate with Deezer.

Works by looking regularly (not via file system events) – this also works over NFS/SMB and in the container.
New = the file was created or moved after the last look (ctime), has been unchanged for a few minutes (Lidarr may
still be writing) and was not under this path at the last look (state/watch_files.json) – so changing permissions
or tags does not turn the whole library into “new music”. Opus files that Tuttiphon itself has just created
(opus.RECENT) do not count as new.

Only what has changed is read: for every folder Tuttiphon remembers the modification time, the audio files and the
subfolders (state/watch_files.json). A new, deleted or renamed file changes the time of its folder – all other
folders are only glanced at, their files not checked one by one.

New music counts only once as new – so what its run could not finish (Navidrome away, a restart in the middle) stays
noted in state/watch.json until it is done:
"todo": {"files", "steps", "left", "failed", "tries", "since", "at"} – left/failed: this many steps, counted from the end, are
still to do or have to be done again (a paused run continues with the last steps, so counting from the end stays right).
"""
import errno
import json
import os
import threading
import time
from pathlib import Path

from . import events
from .config import STATE_DIR, load_config, paths, read_text, write_atomic
from .i18n import _s, _sn
from .lyrics import AUDIO
from .opus import EXTENSIONS, RECENT, SKIP_DIRS

STATE_FILE = STATE_DIR / "watch.json"
FILES_FILE = STATE_DIR / "watch_files.json"   # folders with time, audio files and subfolders from the last look
SETTLE = 120   # seconds without change before a file counts as finished
PAUSES = (900, 3600, 10800)   # seconds before the steps that failed are tried again
MOUNTED = 50   # so many files known, but none there any more: the folder is not mounted right now
_lock = threading.RLock()


def state():
    try:
        data = json.loads(read_text(STATE_FILE))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    try:
        write_atomic(STATE_FILE, json.dumps(data))
    except OSError:
        pass


def _change(**fields):
    """Change single entries of the state (None: remove) – the run and the schedule both write it."""
    with _lock:
        data = {**state(), **fields}
        _save({k: v for k, v in data.items() if v is not None})


def _todo(data):
    """What a run for new music has left undone – None: nothing (or not readable)."""
    todo = data.get("todo")
    ok = (isinstance(todo, dict) and all(isinstance(todo.get(k), list) for k in ("files", "steps"))
          and all(isinstance(todo.get(k), (int, float)) for k in ("left", "failed", "tries", "at")))
    return todo if ok else None


def _give_up(todo):
    events.say(_sn(len(todo["files"]), "⚠ New music ({n} file): tried several times without success – the regular runs "
                                       "catch up.",
                   "⚠ New music ({n} files): tried several times without success – the regular runs catch up."))
    _change(todo=None)


def step_over(n, failed):
    """A step of the run for new music is over (the n-th from the end). -> time of the next try if it failed and there
    is one, otherwise None."""
    with _lock:
        todo = _todo(state())
        if not todo:
            return None
        todo["left"] = n - 1
        if failed:
            todo["failed"] = max(todo["failed"], n)
        todo["at"] = time.time()
        again = todo["at"] + PAUSES[todo["tries"]] if todo["tries"] < len(PAUSES) else None
        if todo["left"] or (todo["failed"] and again):
            _change(todo=todo)
        elif todo["failed"]:
            _give_up(todo)
        else:
            _change(todo=None)
        return again if failed else None


def close():
    """Someone canceled the run: do not start it again."""
    _change(todo=None)


def _again(runner, data):
    """Do again what a run for new music could not finish. -> True if a run was started"""
    todo, now = _todo(data), time.time()
    if not todo:
        return False
    if todo["left"]:   # interrupted (nothing is running any more): right away – but not endlessly
        due = todo["tries"] == 0 or now - todo["at"] >= PAUSES[min(todo["tries"], len(PAUSES)) - 1]
    else:
        due = now - todo["at"] >= PAUSES[min(todo["tries"], len(PAUSES) - 1)]
    if not due:
        return False
    # a file may have been converted in the meantime (FLAC -> Opus/AAC): the steps find the new one themselves
    files = [f for f in todo["files"] if any(p.exists() for p in (Path(f), *(Path(f).with_suffix(e) for e in (".opus", ".m4a"))))]
    steps = todo["steps"][-max(todo["left"], todo["failed"]):]
    if todo["tries"] >= len(PAUSES):
        _give_up(todo)
        return False
    if not files or not steps:   # deleted or moved in the meantime
        _change(todo=None)
        return False
    try:
        _start(runner, files, steps, todo["tries"] + 1, todo.get("since"))
    except RuntimeError:   # something is running right now -> next time
        return False
    return True


def _start(runner, files, steps, tries=0, since=None):
    """Start the run for new music and note what it has to do. since: when its first run started – names the arrival,
    so that further tries do not report it once more (notify.after_run)."""
    since = since or int(time.time())
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    before = _todo(state())
    _change(todo={"files": files, "steps": steps, "left": len(steps), "failed": 0, "tries": tries,
                  "since": since, "at": time.time()})
    try:   # hand over the new files directly: they have been unchanged for SETTLE seconds (otherwise Opus would wait minAgeMinutes)
        runner.start(steps, name=_sn(len(files), "Process new music ({n} file)", "Process new music ({n} files)"),
                     lyrics_files=files, flac_files=[f for f in files if f.lower().endswith(lossless)],
                     new_files=files, new_since=since, deezer_mode="new")
    except BaseException:
        _change(todo=before)
        raise


def _load_files():
    """-> (known paths or None, folder states or None)."""
    try:
        data = json.loads(read_text(FILES_FILE))
    except (OSError, ValueError):
        return None, None
    dirs = data.get("dirs") if isinstance(data, dict) else None
    if not isinstance(dirs, dict) or not all(isinstance(e, list) and len(e) == 3 and isinstance(e[1], list)
                                             and isinstance(e[2], list) for e in dirs.values()):
        return None, None   # damaged: like the first look – the next check writes it anew
    return _paths(dirs), dirs


def _paths(dirs):
    return {f"{d}/{n}" if d else n for d, entry in dirs.items() for n in entry[1]}


def _known():
    return _load_files()[0]


def find_new(root, since, until, known=None):
    """-> (new files, all finished files relative to root). known: paths from last time (None = do not check)."""
    new, seen, _ = scan(root, since, until, known)
    return new, seen


def _still_there(error):
    """The storage itself fails (not: a folder that is gone or must not be read): look again next time – otherwise what
    is in there would be new, or new music would never be noticed."""
    if error.errno in (errno.EIO, errno.ESTALE, errno.ENOTCONN, errno.ETIMEDOUT, errno.EHOSTDOWN):
        raise error


def scan(root, since, until, known=None, dirs=None):
    """-> (new files, all finished files relative to root, folder states).

    dirs: folder states from last time – {folder relative to root: [modification time in ns or None, [audio files],
    [subfolders]]}. If the time of a folder stayed the same, its entries from back then apply. A time is only
    remembered when everything in the folder was finished and it was not changed just now – otherwise it is read
    again next time."""
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    base = str(root)
    out, seen, now = [], set(), {}
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        full = os.path.join(base, rel_dir) if rel_dir else base
        try:
            mtime = os.stat(full).st_mtime_ns
        except OSError as e:
            _still_there(e)
            continue
        join = (lambda n: f"{rel_dir}/{n}") if rel_dir else (lambda n: n)
        old = (dirs or {}).get(rel_dir)
        if old and old[0] is not None and old[0] == mtime:   # unchanged: do not read again
            now[rel_dir] = old
            seen.update(join(n) for n in old[1])
            stack.extend(join(d) for d in old[2])
            continue
        try:
            with os.scandir(full) as it:
                entries = list(it)
        except OSError as e:
            _still_there(e)
            continue
        names, subdirs, complete = [], [], True
        for e in entries:
            name = e.name
            try:
                if e.is_dir():
                    if not e.is_symlink() and not name.startswith(SKIP_DIRS):
                        subdirs.append(name)
                    continue
            except OSError:
                complete = False
                continue
            low = name.lower()
            if name.startswith((".", "._")) or not (low.endswith(AUDIO) or low.endswith(lossless)):
                continue
            path = Path(full) / name
            if str(path) in RECENT:   # just converted by Tuttiphon itself – known, not new music
                names.append(name)
                seen.add(join(name))
                continue
            try:
                st = e.stat()
            except OSError:
                complete = False
                continue
            changed = max(st.st_ctime, st.st_mtime)
            if changed > until:
                complete = False
                continue   # may still be being written – next time
            names.append(name)
            seen.add(join(name))
            if since < changed and (known is None or join(name) not in known):
                out.append(path)
        names.sort()
        subdirs.sort()
        now[rel_dir] = [mtime if complete and mtime / 1e9 < until else None, names, subdirs]
        stack.extend(join(d) for d in subdirs)
    return sorted(out), seen, now


def check(runner, log=lambda *_: None):
    """Look once; starts a run when there is new music. -> number of new files (or None when it is not due)."""
    cfg = load_config()
    wt = cfg["settings"].get("watch") or {}
    data = state()
    if not wt.get("enabled"):
        if data:   # turned off: when turned on again, watch from then on, not retroactively
            _save({})
        return None
    now = time.time()
    if not data.get("last"):   # just turned on: watch from now on, not the whole library
        _save({**data, "last": now - SETTLE, "checked": now, "found": 0})
        return 0
    if runner.running() or _again(runner, data):
        return None
    if now - data.get("checked", 0) < (wt.get("interval") or 15) * 60:
        return None
    for k in [k for k, t in list(RECENT.items()) if now - t > 86400]:   # only remember the last 24 h
        RECENT.pop(k, None)
    root = paths(cfg)["music"]
    until = now - SETTLE
    if not root.is_dir():
        return None
    known, dirs = _load_files()
    new, seen, now_dirs = scan(root, data["last"] - 5, until, known, dirs)
    if known is None:
        new = []   # first look with a path list: only remember what is there
    elif not seen and len(known) >= MOUNTED:
        raise RuntimeError(_s("The music folder is empty – it is probably not mounted right now."))

    def remember():   # remember only when the files are processed – otherwise they would not count as new next time
        if now_dirs == dirs:   # nothing changed: do not rewrite the file (a few MB) every 15 minutes
            return
        try:
            write_atomic(FILES_FILE, json.dumps({"v": 2, "dirs": now_dirs}, ensure_ascii=False, separators=(",", ":")))
        except OSError:
            pass
    if not new:
        remember()
        _change(last=until, checked=now)
        return 0
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    old = [Path(f) for f in (_todo(data) or {}).get("files", ())]   # not finished yet: together with the new music
    found = len(new)
    new += [f for f in old if f not in new and f.exists()]
    steps = []
    if wt.get("convert", True) and (cfg["settings"].get("opus") or {}).get("enabled", True) and any(p.name.lower().endswith(lossless) for p in new):
        steps.append("flac")
    if wt.get("lyrics", True):
        steps.append("lyrics")
    steps.append("scan")
    an = cfg["settings"].get("analysis") or {}
    if an.get("enabled", True):
        # sound of the new songs (after the scan, when Navidrome knows them) – only theirs (new_files): the backlog of
        # the library waits for the regular runs, the playlists after it do not
        steps.append("analyse")
        if an.get("classify", "suggest") == "auto" or (an.get("classify", "suggest") == "suggest" and an.get("autoNew", True)):
            steps += ["playlists", "scan"]   # newly classified bands go into the playlists of the music world right away
    if wt.get("deezer", True):
        steps.append("deezer")
    try:
        _start(runner, [str(p) for p in new], steps)
    except RuntimeError:
        return None   # something is running right now -> next time (path list and time window stay as they are)
    remember()
    _change(last=until, checked=now, found=found, lastRun=time.strftime("%d.%m.%Y %H:%M"))
    log(_sn(found, "{n} new file found", "{n} new files found"))
    return found

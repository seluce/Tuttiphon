"""Folder watch (optional): detect new music in the music folder and process it right away –
convert to Opus or AAC, search lyrics, let Navidrome scan, rate with Deezer.

Works by looking regularly (not via file system events) – this also works over NFS/SMB and in the container.
New = the file was created or moved after the last look (ctime), has been unchanged for a few minutes (Lidarr may
still be writing) and was not under this path at the last look (state/watch_files.json) – so changing permissions
or tags does not turn the whole library into “new music”. A folder moved here on the same disk leaves the times of its
files alone: there the time of the folder itself counts (scan()). What Tuttiphon itself has converted
(opus.RECENT, or the original was there at the last look) does not count as new.

Only what has changed is read: for every folder Tuttiphon remembers the modification time, the audio files and the
subfolders (state/watch_files.json). A new, deleted or renamed file changes the time of its folder – all other
folders are only glanced at, their files not checked one by one.

New music counts only once as new – so what its run could not finish (Navidrome away, a restart in the middle) stays
noted in state/watch.json until it is done:
"todo": {"files", "steps", "left", "failed", "tries", "since", "at", "arrived"} – left/failed: this many steps, counted from
the end, are still to do or have to be done again (a paused run continues with the last steps, so counting from the end
stays right); arrived: when the files came that were left over from an earlier run.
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
from .opus import CODECS, EXTENSIONS, RECENT, SKIP_DIRS, changed_at

STATE_FILE = STATE_DIR / "watch.json"
FILES_FILE = STATE_DIR / "watch_files.json"   # folders with time, audio files and subfolders from the last look
SETTLE = 120   # seconds without change before a file counts as finished
SOON = (900, 3600, 10800)   # seconds before the steps that failed are tried again …
PAUSES = SOON + (86400,) * 7   # … and then once a day for a week (the daily refresh usually only writes playlists)
CONVERTED = tuple(c[0] for c in CODECS.values())   # what Tuttiphon converts to
MOUNTED = 50   # so many files known, but none there any more: the folder is not mounted right now
_lock = threading.RLock()
_unsaved = {}   # file -> content that could not be written (disk full): it counts as long as this process runs –
#                 otherwise the same music would be new again at every look


def _read(path):
    text = _unsaved.get(path)
    return json.loads(read_text(path) if text is None else text)


def _write(path, data):
    """-> is it in the file?  As ASCII: a file name need not be valid UTF-8 (Python keeps such bytes as lone surrogates)."""
    text = json.dumps(data, separators=(",", ":"))
    try:
        write_atomic(path, text)
    except OSError:
        _unsaved[path] = text
        return False
    _unsaved.pop(path, None)
    return True


def _within(at, seconds):
    """Is this moment less than so many seconds ago? One in the future says nothing: the clock was wrong back then."""
    return 0 <= time.time() - at < seconds


def state():
    try:
        data = _read(STATE_FILE)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    _write(STATE_FILE, data)


def _change(**fields):
    """Change single entries of the state (None: remove) – the run and the schedule both write it."""
    with _lock:
        data = {**state(), **fields}
        _save({k: v for k, v in data.items() if v is not None})


def _todo(data):
    """What a run for new music has left undone – None: nothing (or not readable)."""
    todo = data.get("todo")
    ok = (isinstance(todo, dict) and all(isinstance(todo.get(k), list) for k in ("files", "steps")) and todo["steps"]
          and all(isinstance(todo.get(k), (int, float)) for k in ("left", "failed", "tries", "at")))
    return todo if ok else None


def _say_given_up(files):
    events.say(_sn(len(files), "⚠ New music ({n} file): tried for a week without success – “Update everything” catches up.",
                   "⚠ New music ({n} files): tried for a week without success – “Update everything” catches up."))


def _give_up(todo):
    _say_given_up(todo["files"])
    _change(todo=None)


def step_over(n, failed):
    """A step of the run for new music is over (the n-th from the end). -> (time of the next try if it failed and there
    is one, otherwise None; is it time to report the failure? – once the quick tries are used up, and after the last one)"""
    with _lock:
        todo = _todo(state())
        if not todo:
            return None, False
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
        return (again if failed else None), failed and todo["tries"] in (len(SOON), len(PAUSES))


def close():
    """Someone canceled the run: do not start it again."""
    _change(todo=None)


def _present(file):
    """The file, or what it was converted to in the meantime (FLAC -> Opus/AAC) – None: neither is there."""
    path = Path(file)
    return next((p for p in (path, path.with_suffix(".opus"), path.with_suffix(".m4a")) if p.exists()), None)


def _again(runner, data):
    """Do again what a run for new music could not finish. -> True if a run was started"""
    todo = _todo(data)
    if not todo:
        return False
    if todo["left"]:   # interrupted (nothing is running any more): right away – but not endlessly
        due = todo["tries"] == 0 or not _within(todo["at"], PAUSES[min(todo["tries"], len(SOON)) - 1])
    else:
        due = not _within(todo["at"], PAUSES[min(todo["tries"], len(PAUSES) - 1)])
    if not due:
        return False
    files = [f for f in todo["files"] if _present(f)]   # converted in the meantime: the steps find the new one themselves
    steps = todo["steps"][-max(todo["left"], todo["failed"]):]
    if todo["tries"] >= len(PAUSES):
        _give_up(todo)
        return False
    if not files:   # deleted, moved – or the folder is not mounted right now: check() finds out
        return False
    try:
        _start(runner, files, steps, todo["tries"] + 1, todo.get("since"), _arrived(todo))
    except RuntimeError:   # something is running right now -> next time
        return False
    return True


def _arrived(todo):
    """When the files came that are not finished yet -> {file: time}"""
    older = todo.get("arrived") if isinstance(todo.get("arrived"), dict) else {}
    return {f: older.get(f) or todo.get("since") or todo["at"] for f in todo["files"]}


def _start(runner, files, steps, tries=0, since=None, arrived=None):
    """Start the run for new music and note what it has to do. since: when its first run started – names the arrival,
    so that further tries do not report it once more (notify.after_run). arrived: _arrived() of what is left over."""
    since = since or int(time.time())
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    before = _todo(state())
    older = {f: t for f, t in (arrived or {}).items() if t != since and f in files}
    _change(todo={"files": files, "steps": steps, "left": len(steps), "failed": 0, "tries": tries,
                  "since": since, "at": time.time(), "arrived": older})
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
        data = _read(FILES_FILE)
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


def _forget_own(now):
    """Forget what Tuttiphon itself created more than a day ago – called once the watch has noted these files (or is off)."""
    for k in [k for k, t in list(RECENT.items()) if now - t > 86400]:
        RECENT.pop(k, None)


def scan(root, since, until, known=None, dirs=None):
    """-> (new files, all finished files relative to root, folder states).

    dirs: folder states from last time – {folder relative to root: [modification time in ns or None, [audio files],
    [subfolders]]}. If the time of a folder stayed the same, its entries from back then apply. A time is only
    remembered when everything in the folder was finished and it was not changed just now – otherwise it is read
    again next time.

    A folder that is not in dirs and was itself changed after `since` has been moved here with everything in it: its
    files count as new whatever their times say – unless a folder with these files has vanished, then it was only
    renamed or moved within the music folder. (A folder that could not be read last time is not in dirs either, but its
    own time is old.)"""
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    originals = {os.path.splitext(n)[0] for n in known or () if n.lower().endswith(lossless)}
    base = str(root)
    out, seen, now = [], set(), {}
    moved = {}   # folder moved here -> files in it that are older than the last look
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        full = os.path.join(base, rel_dir) if rel_dir else base
        try:
            info = os.stat(full)
        except OSError as e:
            _still_there(e)
            continue
        mtime = info.st_mtime_ns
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
        if dirs and rel_dir and rel_dir not in dirs and (info.st_ctime > since or rel_dir.rpartition("/")[0] in moved):
            moved[rel_dir] = []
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
            # just converted by Tuttiphon itself, also before a restart: known, not new music
            if str(path) in RECENT or (low.endswith(CONVERTED) and os.path.splitext(join(name))[0] in originals):
                names.append(name)
                seen.add(join(name))
                continue
            try:
                st = e.stat()
            except OSError:
                complete = False
                continue
            changed = changed_at(st)
            if changed > until:   # may still be being written – next time
                complete = False
                if known and join(name) in known:   # an old one, e.g. with new tags: it stays known
                    names.append(name)
                    seen.add(join(name))
                continue
            names.append(name)
            seen.add(join(name))
            if known is None or join(name) not in known:
                if since < changed:
                    out.append(path)
                elif rel_dir in moved:
                    moved[rel_dir].append(path)
        names.sort()
        subdirs.sort()
        now[rel_dir] = [mtime if complete and mtime / 1e9 < until else None, names, subdirs]
        stack.extend(join(d) for d in subdirs)
    if any(moved.values()):
        gone = [set(entry[1]) for d, entry in dirs.items() if d not in now]
        for files in moved.values():
            older = {p.name for p in files}
            if not any(older <= names for names in gone):
                out += files
    return sorted(out), seen, now


def check(runner, log=lambda *_: None):
    """Look once; starts a run when there is new music. -> number of new files (or None when it is not due)."""
    cfg = load_config()
    wt = cfg["settings"].get("watch") or {}
    data, now = state(), time.time()
    if not wt.get("enabled"):
        _forget_own(now)
        if data:   # turned off: when turned on again, watch from then on, not retroactively
            _save({})
        return None
    if not data.get("last"):   # just turned on: watch from now on, not the whole library
        _save({**data, "last": now - SETTLE, "checked": now, "found": 0})
        return 0
    if runner.running() or _again(runner, data):
        return None
    if _within(data.get("checked", 0), (wt.get("interval") or 15) * 60):
        return None
    root = paths(cfg)["music"]
    until = now - SETTLE
    if not root.is_dir():
        return None
    known, dirs = _load_files()
    # the last look lies in the future: the clock was wrong then (or is now) – only the list of files says what is new
    since = data["last"] - 5 if data["last"] <= now else 0
    new, seen, now_dirs = scan(root, since, until, known, dirs)
    if known is None:
        new = []   # first look with a path list: only remember what is there
    elif not seen and len(known) >= MOUNTED:
        raise RuntimeError(_s("The music folder is empty – it is probably not mounted right now."))
    todo = _todo(data)   # not finished yet
    if todo and seen and not any(_present(f) for f in todo["files"]):   # the music is there, they are not: deleted or moved
        _change(todo=None)
        todo = None

    def remember():   # remember only when the files are processed – otherwise they would not count as new next time
        # nothing changed: do not rewrite the file (a few MB) every 15 minutes
        if (now_dirs == dirs and FILES_FILE not in _unsaved) or _write(FILES_FILE, {"v": 2, "dirs": now_dirs}):
            _forget_own(now)
    if not new:
        remember()
        _change(last=until, checked=now)
        return 0
    lossless = tuple(e for exts in EXTENSIONS.values() for e in exts)
    found = len(new)
    # what is not finished joins the new music – as long as it would be tried on its own: a file that can never be converted
    # must not come along with every album for good
    left = _arrived(todo) if todo else {}
    old = {str(p): t for f, t in left.items() if now - t < sum(PAUSES) and (p := _present(f))}
    if left and not old:
        _say_given_up(left)
    new += [p for p in map(Path, old) if p not in new]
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
        _start(runner, [str(p) for p in new], steps, arrived=old)
    except RuntimeError:
        return None   # something is running right now -> next time (path list and time window stay as they are)
    remember()
    _change(last=until, checked=now, found=found, lastRun=time.strftime("%d.%m.%Y %H:%M"))
    log(_sn(found, "{n} new file found", "{n} new files found"))
    return found

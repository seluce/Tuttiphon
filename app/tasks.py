"""Run maintenance steps one after another in the background, log them live, save the history."""
import datetime as dt
import json
import os
import re
import signal
import threading
import time
from pathlib import Path

from . import deezer, deezerapi, events, instances, listen, night, playlists, progress, rules, watch
from .config import LOG_DIR, STATE_DIR, load_config, load_env, read_bytes, sandbox, update_config, write_atomic
from .i18n import N_, _, _n, _s, _sn, english, join, said
from .library import CACHE
from .navidrome import Navidrome, in_a_run
from .rules import BuildContext

ANSI = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")
HISTORY_FILE = STATE_DIR / "history.jsonl"

# Steps that continue where they stopped after an interruption – they may pause for an apply
PAUSABLE = {"flac", "lyrics", "cover", "analyse", "deezer"}
# Step titles – translated where they are used: _s() in logs and run names, _() in answers (web.py)
STEP_TITLES = {
    "flac": N_("Convert music"),
    "lyrics": N_("Find & tidy up lyrics"),
    "cover": N_("Fetch missing covers"),
    "analyse": N_("Understand music (sound, AI & similar bands)"),
    "playlists": N_("Write playlists"),
    "scan": N_("Navidrome scan & sync"),
    "deezer": N_("Deezer rating"),
}
# How a step ended: stored as data ("ok", "warnung", "fehler", "abgebrochen"), shown as text in the log
RESULT_TEXTS = {"ok": N_("{step}: ok"), "warnung": N_("{step}: warning"), "fehler": N_("{step}: error"),
                "abgebrochen": N_("{step}: canceled")}
PIPELINE = ["flac", "lyrics", "cover", "analyse", "playlists", "scan", "deezer"]   # all steps in a fixed order
EXTRAS_EVERY = 6 * 3600   # lyrics index and new music worlds after pure playlist runs at most this often
KEPT = 100                # so many runs the history file could not take stay in memory
WATCH_BUDGET = 2          # minutes for loudness and fingerprints in a folder-watch run (once the library is done, only
                          # the new songs are pending there; fingerprints take new songs first anyway)
_extras_at = 0.0
_history_lock = threading.Lock()
_unsaved = []             # runs the history file could not take (disk full, no permission) – until it can, or the next restart


def new_song_ids(cfg, lib, files):
    """Ids of the songs behind new files of the folder watch (absolute paths in the music folder). The file may have
    been converted in the meantime (FLAC -> Opus/AAC: same name, other extension) – compared without the extension."""
    from .config import paths
    root = Path(paths(cfg)["music"])
    wanted = set()
    for f in files:
        try:
            wanted.add(Path(f).relative_to(root).with_suffix("").as_posix())
        except ValueError:   # outside the music folder
            continue
    out = set()
    if not wanted:
        return out
    for i, s in enumerate(lib.songs):
        rel = lib.real_path(i)
        if rel and Path(rel).with_suffix("").as_posix() in wanted:
            out.add(s["id"])
    return out


def pipeline(cfg=None):
    """What “Update everything” does – chosen under Settings → Automation."""
    chosen = (cfg or load_config())["settings"].get("pipeline")
    return [s for s in PIPELINE if s in chosen] if isinstance(chosen, list) else list(PIPELINE)


LEFTOVER = re.compile(r"\..+\.\d+\.\d+\.[0-9a-f]{8}\.tmp")   # as config.write_atomic() names them


def tidy(now=None):
    """Tidy up once a day: logs older than 90 days, the history down to the last 2,000 runs, cached images not renewed
    for 60 days (used ones are fetched fresh every 14 days), files left half-written. Backups (backup/) stay – they are small and cannot be
    restored otherwise. -> number of deleted files."""
    from .images import CACHE_DIR
    now = now or time.time()
    removed = 0
    for folder, max_age in ((LOG_DIR, 90 * 86400), (CACHE_DIR, 60 * 86400)):
        if not folder.is_dir():
            continue
        for path in folder.rglob("*"):
            try:
                if path.is_file() and now - path.stat().st_mtime > max_age:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
    removed += _leftovers(now)
    try:
        with _history_lock:
            lines = read_bytes(HISTORY_FILE).splitlines(keepends=True)
            if len(lines) > 2000:
                write_atomic(HISTORY_FILE, b"".join(lines[-2000:]))
    except OSError:
        pass
    return removed


def _leftovers(now):
    """Half-written files of write_atomic() – left when the power failed or the container was killed at that moment."""
    from .config import BACKUP_DIR, DATA_DIR
    from .images import CACHE_DIR
    from .playlists import playlist_dir
    folders = [DATA_DIR, BACKUP_DIR]
    try:
        folders.append(playlist_dir(load_config()))
        folders += [d for d in STATE_DIR.rglob("*") if d.is_dir() and CACHE_DIR not in (d, *d.parents)]
    except (OSError, ValueError):
        pass
    removed = 0
    for folder in {STATE_DIR, *folders}:
        try:
            found = [f for f in folder.iterdir() if LEFTOVER.fullmatch(f.name)]
        except OSError:
            continue
        for path in found:
            try:
                if path.is_file() and not path.is_symlink() and now - path.stat().st_mtime > 86400:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
    return removed


def incomplete(step, result):
    """Did the step leave something undone that another try can make up for? A warning after the scan is something else:
    playlists Navidrome does not show."""
    return result == "fehler" or (result == "warnung" and step != "scan")   # i18n-ignore – states, not texts


def step_title(step):
    """The title of a step as it is called now (deezerapi.named) – English, for _() and _s()."""
    return deezerapi.named(STEP_TITLES[step])


def deezer_pipeline_mode(cfg):
    """Deezer mode from the settings: "missing" there means “new + not found” (internally "both")."""
    return {"missing": "both"}.get((cfg["settings"].get("deezer") or {}).get("pipelineMode"), "new")


def admin_client(env):
    return Navidrome(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))


def _remember(entry):
    """Append a run to the history. What does not get into the file stays in memory and goes along with the next run."""
    with _history_lock:
        _unsaved.append(json.dumps(entry))   # as ASCII: names in it need not be valid UTF-8
        try:
            STATE_DIR.mkdir(exist_ok=True)
            while _unsaved:
                with HISTORY_FILE.open("a", encoding="utf-8") as f:
                    if not listen._ends_with_newline(HISTORY_FILE):   # cut off (disk full): do not glue this one to it
                        f.write("\n")
                    f.write(_unsaved[0] + "\n")
                del _unsaved[0]
        except OSError as e:
            events.say(_s("⚠ The history cannot be written: {error}", error=e))
        del _unsaved[:-KEPT]


def history(limit=30):
    out = []
    with _history_lock:
        lines = read_bytes(HISTORY_FILE).splitlines() if HISTORY_FILE.exists() else []
        lines += [line.encode("ascii") for line in _unsaved]
    for line in lines:
        try:   # line by line: one that was cut off (disk full, power failure) must not cost the others
            entry = json.loads(line.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("start"), str):
            out.append(entry)
    out.reverse()   # started in the same second: the later one first, too
    out.sort(key=started_at, reverse=True)
    return out[:limit]


def started_at(entry):
    """Unix time an entry of the history started. Not its local time: that comes twice when the clocks go back."""
    try:
        return entry["at"] if isinstance(entry.get("at"), int) else dt.datetime.fromisoformat(entry["start"]).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0


class _InstanceLock:
    """Lock across processes and machines (PC and Docker container): reports of the other instances
    (instances.busy_elsewhere) plus a POSIX lock on task.lock in the shared folder (<playlist folder>/.tuttiphon/,
    see app/instances.py). If the file system cannot lock, only the reports decide."""

    def __init__(self):
        self.fd = None

    def acquire(self):
        if instances.busy_elsewhere():
            return False
        try:
            import fcntl
        except ImportError:
            return True
        path = instances.shared_dir() / "task.lock"
        # the shared folder is writable for everyone: never follow a link someone put there (O_NOFOLLOW, fchmod)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink():
                path.unlink()
            try:
                fd = os.open(path, flags, 0o666)
            except PermissionError:   # e.g. permissions 000 from the NAS share -> repair and try again
                if path.is_symlink():
                    raise
                os.chmod(path, 0o666)
                fd = os.open(path, flags, 0o666)
            try:
                os.fchmod(fd, 0o666)   # PC and container may run as different users
            except OSError:
                pass
        except OSError:
            return True   # lock file not usable -> carry on without a lock instead of blocking everything
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.fd = fd
            return True
        except (BlockingIOError, PermissionError):   # EAGAIN/EACCES: another instance is working right now
            os.close(fd)
            return False
        except OSError:   # e.g. ENOLCK: no locks possible
            os.close(fd)
            return True

    def release(self):
        if self.fd is not None:
            try:
                os.close(self.fd)   # releases the lock
            except OSError:
                pass
            self.fd = None


class TaskRunner:
    def __init__(self, echo=False):
        self.echo = echo
        self.lines = []
        self.seq = 0
        self.log_id = time.time()   # tells the interface that the lines count from 1 again (Tuttiphon was restarted)
        self.lock = threading.Lock()
        self.start_lock = threading.RLock()   # reentrant: a run in the foreground (background=False) ends inside start()
        self.stop = threading.Event()
        self.thread = None
        self.applied = None   # called after a run that writes the playlists (steps, results) -> will it be tried again? (web.AUTO)
        self.children = set()   # running subprocesses (e.g. ffmpeg) – ended when stopping
        self.name = None
        self.steps = []
        self.step = None
        self.durations = []   # seconds per step of the run (None: not run yet)
        self.results = {}
        self.again = False   # the run that just ended failed, and another try follows by itself
        self.finished_at = None
        self.started_at = None   # identifies a run for the interface (a bar put away stays away for this run only)
        self.logfile = None
        self._opts = {}
        self._pos = 0      # index of the running step (steps can appear twice, e.g. "scan")
        self._chain = []   # start one after another after the end: [(steps, opts, name), …] (pause for an apply)
        self._ending = False   # the run is over and has taken its chain – a pause now would never be continued
        self._rest = None          # what is still to start of such a chain (_continue()) – None: no chain is at work
        self._by_hand = False      # someone canceled the run (cancel_by_hand)

    # ------------------------------------------------------------------ Log
    def log(self, text=""):
        stamp = time.strftime("%H:%M:%S")
        lines = ANSI.sub("", events.printable(text)).splitlines() or [""]
        en = ANSI.sub("", events.printable(english(text))).splitlines() or [""]   # the server log is always English
        if len(en) != len(lines):
            en = lines
        for line, line_en in zip(lines, en):
            with self.lock:
                self.seq += 1
                self.lines.append((self.seq, stamp, line))
                if len(self.lines) > 4000:
                    del self.lines[:1000]
            if self.logfile:
                try:
                    self.logfile.write(f"[{stamp}] {line}\n")
                    self.logfile.flush()
                except (OSError, ValueError):   # e.g. disk full: the log must not stop the run
                    pass
            if self.echo:
                print(line_en, flush=True)
            elif line.strip() and not line[0].isspace():   # server: headings and results into the server log
                events.say(line_en)

    def status(self, since=0):
        with self.lock:
            lines = [{"n": n, "t": t, "text": x} for n, t, x in self.lines if n > since]
        running = self.running()
        # pos: the step at work (a step can come twice); progress: its part and how many of how many (progress.py)
        return {"running": running, "name": self.name, "steps": self.steps, "step": self.step,
                "pos": self._pos if running and self.step else None, "durations": self.durations,
                "elapsed": round(time.time() - self.started_at) if running and self.started_at else None,
                "progress": progress.get() if running else None,
                "results": self.results, "again": self.again, "finishedAt": self.finished_at, "startedAt": self.started_at,
                "logId": self.log_id, "lines": lines}

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def busy(self):
        """A run is going on, or the rest of a paused one is about to start."""
        return self.running() or self._rest is not None

    # ------------------------------------------------------------------ Run
    def start(self, steps, background=True, name=None, **opts):
        unknown = [s for s in steps if s not in STEP_TITLES]
        if unknown:
            raise ValueError(_("Unknown steps: {steps}", steps=unknown))
        if not steps:   # only pipeline() can be empty
            raise ValueError(_("No step is chosen for “Update everything” – choose at least one under Settings → Automation."))
        with self.start_lock:   # check and start in one go – otherwise double clicks start two runs
            if self.running():
                raise RuntimeError(_("A task is already running."))
            # Take the lock against other instances here (not only in the run): every caller learns right away that
            # nothing was started – auto-apply plans again, the daily refresh tries again in a minute, the folder
            # watch keeps the new files for the next round.
            lock = _InstanceLock()
            if not lock.acquire():
                raise RuntimeError(_("Another Tuttiphon instance (PC or Docker) is working right now – please try again later."))
            instances.heartbeat(running=True)   # the other instance should see it at once, not only in a minute
            try:
                return self._start(steps, background, name, lock, **opts)
            except BaseException:
                lock.release()
                instances.heartbeat(running=False)
                raise

    def _start(self, steps, background, name, lock, **opts):
        self.stop.clear()
        self._ending = self._by_hand = False
        self.steps = list(steps)
        if not name:
            if steps == pipeline():
                name = _s("Update everything")
            elif steps == ["playlists", "scan"]:
                name = _s("Apply playlists in Navidrome")
            elif steps == ["deezer"]:
                mode = opts.get("deezer_mode") or deezer_pipeline_mode(load_config())
                name = {"new": N_("Deezer: new songs"), "missing": N_("Deezer: songs not found, once more"),
                        "full": N_("Deezer: full check"), "recalc": N_("Deezer: recalculate stars"),
                        "both": N_("Deezer: new + not found"), "refresh": N_("Deezer: refresh")}.get(mode, STEP_TITLES["deezer"])
                name = _s(deezerapi.named(name))   # i18n-ignore
            else:
                name = join(" + ", (_s(step_title(s)) for s in steps))   # i18n-ignore
        self.name = name
        self.results = {}
        self.again = False
        self.finished_at = None
        self.started_at = time.time()
        self._opts = dict(opts)
        self._pos = 0
        if background:
            self.thread = threading.Thread(target=self._run, args=(steps, opts, lock), daemon=True)
            self.thread.start()
        else:
            self._run(steps, opts, lock)
        return self.status()

    def can_pause(self):
        """Can the current run be paused for an apply? (see pause_for)"""
        remaining = self.steps[self._pos:]
        return (self.running() and not self._ending and not self.stop.is_set() and not self._chain and bool(remaining)
                and set(remaining) <= PAUSABLE)

    def pause_for(self, steps, name, **opts):
        """Pause a running task briefly, slip `steps` in between and continue the rest afterwards – e.g. so that playlist
        changes do not wait hours for an analysis. Only for steps that continue where they stopped on the next start
        (PAUSABLE), and only if the run does not write playlists itself later on.
        -> True if it was paused."""
        with self.start_lock:
            if not self.can_pause():
                return False
            remaining = self.steps[self._pos:]
            continued = (self.name if english(self.name).endswith("(continued)")   # i18n-ignore – the English form
                         else _s("{name} (continued)", name=self.name))
            self._chain = [(list(steps), dict(opts), name), (remaining, dict(self._opts), continued)]
            self.log("")
            self.log(_s("⏸ Short pause for “{name}” – this run continues afterwards.", name=name))
            self.cancel()
        return True

    def _continue(self, chain):
        """After this run ends, start the queued runs one after another (own thread). cancel_by_hand() empties the chain."""
        current = threading.current_thread()

        def go():
            current.join()
            try:
                while chain:
                    name = chain[0][2]
                    for _attempt in range(180):   # up to half an hour, e.g. if another run came in between
                        with self.start_lock:   # together with cancel_by_hand(): canceled or started, nothing in between
                            if not chain:
                                return
                            steps, opts, name = chain[0]
                            try:
                                self.start(steps, name=name, **opts)
                                chain.pop(0)
                                break
                            except RuntimeError:
                                pass
                        time.sleep(10)
                    else:
                        self.log(_s("⚠ “{name}” could not be continued – the next run catches up.", name=name))
                        return
                    self.thread.join()
            finally:
                if self._rest is chain:   # not the one of a further pause
                    self._rest = None
        self._rest = chain
        threading.Thread(target=go, daemon=True).start()

    def cancel_by_hand(self):
        """Someone canceled the run – then it stays canceled: no further try tonight, today or for the new music. During
        a short pause (pause_for()) that also counts for the rest of the paused run. -> options of what was canceled"""
        with self.start_lock:
            canceled = [opts for chain in (self._chain, self._rest or []) for _steps, opts, _name in chain]
            self._chain = []
            if self._rest:
                self._rest.clear()
            if self.running():
                self._by_hand = True
                canceled.append(self._opts)
            if any(opts.get("night_end") for opts in canceled):
                night.close()
            if any(opts.get("new_files") for opts in canceled):
                watch.close()
            self.cancel()
        return canceled

    def cancel(self):
        self.stop.set()
        for proc in list(self.children):
            if proc and proc.poll() is None:
                try:   # end the whole process group (bash + ffmpeg), otherwise ffmpeg keeps running
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    proc.terminate()

    def _track(self, proc, running):
        (self.children.add if running else self.children.discard)(proc)
        if running and self.stop.is_set():
            self.cancel()

    def _run(self, steps, opts, lock):
        done = threading.Event()

        def keep_reporting():   # long runs (e.g. full Deezer check): report every minute, otherwise they count as ended
            while not done.wait(60):
                instances.heartbeat()
        threading.Thread(target=keep_reporting, daemon=True).start()
        in_a_run()   # waits for a busy Navidrome longer than a page
        try:
            self._run_locked(steps, opts)
        finally:
            done.set()
            lock.release()
            instances.heartbeat(running=False)
            with self.start_lock:   # together with pause_for: a pause either gets into this chain or is refused
                self._ending = True
                chain, self._chain = self._chain, []
                if chain:
                    self._continue(chain)

    def _run_locked(self, steps, opts):
        started = dt.datetime.now()
        path = LOG_DIR / f"{started:%Y-%m-%d_%H%M%S}_{'-'.join(steps)}.log"
        try:
            LOG_DIR.mkdir(exist_ok=True)
            self.logfile = path.open("w", encoding="utf-8", errors="replace")   # a file name need not be valid UTF-8
        except OSError as e:   # e.g. disk full: then without a log
            self.logfile = None
            events.say(_s("⚠ The log of the run cannot be written: {error}", error=e))
        again = False   # does a further try follow by itself?
        tried = set()   # … and which steps does it do again? Only their failure is not worth a message yet
        ctx = {"summary": {}, "steps": list(steps)}
        self.durations = [None] * len(steps)
        progress.clear()
        try:
            self.log(_s("▶ {name} – {start:%Y-%m-%d %H:%M}", name=self.name, start=started))
            if opts.get("night_end"):
                night.begin(opts["night_end"], steps)
            self._new_ids(opts)
            self._langzeit(opts)
            for pos, step in enumerate(steps):
                if self.stop.is_set():
                    self.results[step] = "abgebrochen"
                    continue
                progress.clear()
                self._pos = pos
                self.step = step
                self.log("")
                self.log("━━ " + _s(step_title(step)) + " ━━")   # i18n-ignore
                t0 = time.time()
                try:
                    ok = getattr(self, f"_step_{step}")(ctx, **opts)
                    self.results[step] = "abgebrochen" if self.stop.is_set() else "ok" if ok is not False else "warnung"
                except Exception as e:   # one step must not prevent the others
                    self.results[step] = "fehler"
                    self.log("❌ " + said(e))
                    if not isinstance(e, RuntimeError):
                        self.log(type(e).__name__ + ": " + said(e))
                if not self.stop.is_set() and not opts.get("dry_run"):   # stopped in the middle may also look like an error
                    if self._note(steps, pos, opts, incomplete(step, self.results[step])):
                        again = True
                        tried.add(step)
                self.durations[pos] = int(time.time() - t0)
                self.log(f"   ({self.durations[pos]} s)")
            if "retry" in opts and "fehler" in self.results.values():   # the daily refresh   i18n-ignore
                # it plans its attempts itself (web._daily_refresh()), today – the last one is the one to report
                soon = dt.datetime.now() + dt.timedelta(minutes=2)   # the schedule looks once a minute
                again = opts["retry"] and soon.timestamp() < opts["retry_until"]
                tried.update(steps)
            elif self.applied and "playlists" in steps and not self.stop.is_set() and not opts.get("dry_run"):
                if self.applied(steps, self.results):   # auto-apply only does these two again
                    again = True
                    tried.update(("playlists", "scan"))
            elif again and opts.get("night_end"):
                again = night.again(opts.get("night_until"))
            again = again and not self._by_hand
            self.step = None
            progress.clear()
            self.log("")
            done = join(", ", (_s(RESULT_TEXTS[r], step=_s(step_title(s))) for s, r in self.results.items()))   # i18n-ignore
            self.log(_s("■ Done. {results}", results=done))
        finally:
            self.again = again
            ended = dt.datetime.now()
            self.finished_at = ended.strftime("%d.%m.%Y %H:%M")
            try:
                if self.logfile:
                    self.logfile.close()
            except OSError:
                pass
            self.logfile = None
            entry = {"at": int(started.timestamp()), "start": started.isoformat(timespec="seconds"), "end": ended.isoformat(timespec="seconds"),
                     "name": self.name, "steps": steps, "results": self.results, "summary": ctx["summary"],
                     "log": path.name, "dryRun": bool(opts.get("dry_run")), **({"byHand": True} if self._by_hand else {}),
                     **({"again": True} if again else {}),
                     **({"music": opts["new_since"]} if opts.get("new_since") else {})}
            _remember(entry)
            for file in (HISTORY_FILE, path):
                try:
                    os.chmod(file, 0o664)
                except OSError:   # not ours, or it could not be written
                    pass
            try:   # errors, new music, newly classified bands to the phone (if turned on)
                from . import notify
                entry["final"] = [s for s, r in self.results.items()
                                  if r == "fehler" and not (again and s in tried)]   # i18n-ignore
                notify.after_run(entry)
            except Exception:   # noqa: BLE001 – a notification must never disturb a run
                pass

    def _note(self, steps, pos, opts, failed):
        """A step is over: the night analysis and the folder watch remember what is still to do. -> does it get another
        try by itself, and is that enough for now (no message about the failure)?"""
        step, at, tell = steps[pos], None, False
        if opts.get("night_end"):
            at = night.failed(step, opts.get("night_until")) if failed else night.finished(step)
        elif opts.get("new_files"):
            at, tell = watch.step_over(len(steps) - pos, failed)
        if at and at - time.time() > 43200:
            self.log("↻ " + _s("Another try follows in a day."))
        elif at:
            when = time.strftime("%H:%M", time.localtime(at))
            self.log("↻ " + (_s("Another try follows from {time} on, if there is time left tonight.", time=when)
                             if opts.get("night_end") else _s("Another try follows from {time} on.", time=when)))
        return bool(at) and not tell

    # ------------------------------------------------------------------ Steps
    def _step_flac(self, ctx, dry_run=False, flac_files=None, **_):
        from . import opus
        # flac_files: folder watch – exactly these new files (they have been unchanged for a few minutes)
        res = opus.run(load_config(), log=self.log, stop=self.stop, track=self._track, dry_run=dry_run,
                       files=None if flac_files is None else [Path(f) for f in flac_files])
        ctx["summary"]["flac"] = res
        return res.get("errors", 0) == 0

    def _step_lyrics(self, ctx, dry_run=False, lyrics_all=False, lyrics_full=False, lyrics_files=None, **_):
        from . import lyrics
        cfg = load_config()
        if lyrics_files is not None:   # folder watch: only the new files (tags straight from the file)
            files = []
            for f in map(Path, lyrics_files):   # converted in the meantime (Opus or AAC)? Then take the new file
                files.append(next((g for g in (f, f.with_suffix(".opus"), f.with_suffix(".m4a")) if g.exists()), f))
            res = lyrics.fetch_files(cfg, [f for f in dict.fromkeys(files) if f.exists()], log=self.log, stop=self.stop, dry_run=dry_run)
            ctx["summary"]["lyrics"] = res
            return not res.get("errors")
        res = lyrics.run(cfg, CACHE.get(old_ok=False), log=self.log, stop=self.stop, dry_run=dry_run, everything=lyrics_all,
                         budget=0 if (lyrics_full or lyrics_all) else None)
        ctx["summary"]["lyrics"] = res
        return not res.get("errors") and not res.get("problem")

    def _step_cover(self, ctx, dry_run=False, **_):
        from . import albumcover
        res = albumcover.run(load_config(), CACHE.get(old_ok=False), log=self.log, stop=self.stop.is_set, dry_run=dry_run)
        ctx["summary"]["cover"] = res
        return not res.get("problem")

    def _step_analyse(self, ctx, dry_run=False, analyse_full=False, night_until=None, new_files=None, **_):
        """Fetch similar bands and tags (bandinfo: ListenBrainz and Deezer, then Last.fm with a key), analyze the sound
        (own measurement, then AI), classify new bands – all with a time limit.
        night_until: night analysis – no time limit, but until then at the latest (time.time() value).
        new_files: folder watch – only these new files (similar bands for their bands, sound and AI for their songs,
        loudness and fingerprints with a small time limit): the playlists after it must not wait for the whole backlog,
        that follows in the regular runs.
        Every part stands on its own: if one fails, the others still run – the step then ends with a warning. With
        new_files also when nothing is known about one of their bands yet (no source answered, the time was up): nothing
        else would ask again soon."""
        from . import audio, bandinfo, classify, lastfm, ml
        cfg = load_config()
        an = cfg["settings"].get("analysis") or {}
        lib = CACHE.get(old_ok=False)
        out, problems = {}, []

        def part(key, text, work):   # text: _s("⚠ Loudness: {error}", error=…) – what to say when it fails
            try:
                res = work()
                if key:
                    out[key] = res
                if isinstance(res, dict) and res.get("problem"):   # incomplete – the part itself said why
                    problems.append(key)
            except Exception as e:   # noqa: BLE001
                problems.append(key)
                self.log(text(said(e)))
        only = None if new_files is None or dry_run else new_song_ids(cfg, lib, new_files)
        small = WATCH_BUDGET if only is not None else None   # minutes for loudness and fingerprints in a watch run
        if dry_run:   # dry run: measure nothing, save nothing – only say what the classification would suggest
            n = len([x for x in classify.suggestions(cfg, lib) if x["score"] >= 0.6])
            self.log(_sn(n, "(dry run) Similar bands and sound analysis skipped. Classification: {n} confident "
                            "suggestion.",
                         "(dry run) Similar bands and sound analysis skipped. Classification: {n} confident "
                         "suggestions."))
            ctx["summary"]["analyse"] = out
            return True
        if only is not None:
            self.log(_sn(len(only), "Only the new music: {n} song.", "Only the new music: {n} songs."))
        use = bandinfo.sources(an)
        if (use or lastfm.api_key()) and only != set():
            count, _, _, _ = rules.artist_stats(lib.songs)
            known = {a for w in cfg["welten"] for a in rules.welt_artists(w, rules.BuildContext(lib))}
            names = sorted(count, key=lambda a: (a in known, -count[a]))   # bands without a world first, then the big ones
            if only is not None:   # folder watch: the bands of the new songs
                bands = {lib._main_artist(s) for s in lib.songs if s["id"] in only}
                names = [a for a in names if a in bands]
            budget = 0 if analyse_full else an.get("bandBudget", 3)   # per source
            if use:   # ListenBrainz and Deezer first: free and without a key
                try:
                    out["bands"] = bandinfo.refresh(names, use, log=self.log, stop=self.stop, budget=budget)
                except Exception as e:   # noqa: BLE001 – similar bands must never prevent sound analysis and AI
                    self.log("⚠ " + _s("Similar bands") + ": " + said(e))
            if lastfm.api_key() and not self.stop.is_set():
                try:
                    out["lastfm"] = lastfm.refresh(names, log=self.log, stop=self.stop, budget=budget)
                except Exception as e:   # noqa: BLE001
                    self.log("⚠ Last.fm: " + said(e))
            problems += [k for k in ("bands", "lastfm") if (out.get(k) or {}).get("problem")]   # not saved
            if only is not None and (use or "lastfm" in out) and any(bandinfo.artist(a) is None for a in names):
                problems.append("bands")   # still nothing known about a new band
        elif only != set():
            self.log(_s("Similar bands: ListenBrainz and Deezer are turned off and there is no Last.fm key – similar "
                        "bands and tags are missing (Settings → Intelligence)."))
        if self.stop.is_set():
            return False
        if an.get("enabled", True) and only != set():
            unlimited = analyse_full or bool(night_until)
            part("audio", lambda e: _s("⚠ Sound analysis: {error}", error=e),
                 lambda: audio.run(cfg, lib, log=self.log, stop=self.stop, budget=0 if unlimited else None,
                                   until=night_until, track=self._track, only=only))
            if an.get("ml", True) and not self.stop.is_set():
                part("ml", lambda e: _s("⚠ AI sound analysis: {error}", error=e),
                     lambda: ml.run(cfg, lib, log=self.log, stop=self.stop, budget=0 if unlimited else None,
                                    until=night_until, track=self._track, only=only))
        from . import lautstaerke
        if lautstaerke.settings(cfg)["enabled"] and not self.stop.is_set():   # even out loudness (ReplayGain)
            part("loudness", lambda e: _s("⚠ Loudness: {error}", error=e),
                 lambda: lautstaerke.run(cfg, lib, log=self.log, stop=self.stop.is_set,
                                         budget=0 if (analyse_full or night_until) else small,
                                         until=night_until, track=self._track))
        progress.part("classify")
        part(None, lambda e: _s("⚠ Classification: {error}", error=e), lambda: self._classify(an, lib, out))
        from . import fingerprint
        if fingerprint.enabled(cfg) and not self.stop.is_set():   # same recording twice (Check library) – last: only a hint
            part("fingerprints", lambda e: _s("⚠ Audio fingerprints: {error}", error=e),
                 lambda: fingerprint.run(cfg, lib, log=self.log, stop=self.stop.is_set,
                                         budget=0 if (analyse_full or night_until) else small,
                                         until=night_until, track=self._track))
        ctx["summary"]["analyse"] = out
        if not self.stop.is_set() and not dry_run:   # new tags and styles: maybe a new music world comes up
            self._autowelten(ctx, lib)
        return not self.stop.is_set() and not problems

    def _assign(self, lib, threshold, new_only=False):
        """Classify bands automatically -> what was assigned. Worked out before the configuration is touched: that takes a
        while, and what someone saves in the meantime – a run on the command line does not hold up the server – stays."""
        from . import classify
        found = classify.auto_assign(load_config(), lib, threshold, log=self.log, new_only=new_only)
        made = []
        if found:
            update_config(lambda fresh: made.extend(classify.assign(fresh, found)))
            classify.remember(made)
        return made

    def _classify(self, an, lib, out):
        """Classify the bands of the collection – or only the new ones, and suggest the rest (settings analysis)."""
        from . import classify
        mode = an.get("classify", "suggest")
        if mode == "auto":
            made = self._assign(lib, an.get("autoThreshold", 0.75))
            out["assigned"] = len(made)
            out["assignedBands"] = [[x["artist"], x["welt"]] for x in made][:20]
            self.log(_sn(len(made), "Classification: {n} band automatically assigned to a music world.",
                         "Classification: {n} bands automatically assigned to a music world."))
        elif mode == "suggest":
            made = []
            if an.get("autoNew", True):   # classify new bands (e.g. from Lidarr) right away if the match is confident
                # a stricter setting counts here too
                made = self._assign(lib, max(0.75, an.get("autoThreshold", 0.75)), new_only=True)
                out["assigned"] = len(made)
                out["assignedBands"] = [[x["artist"], x["welt"]] for x in made][:20]
            n = len([x for x in classify.suggestions(load_config(), lib) if x["score"] >= 0.6])
            if made:
                self.log(_s("Classification: {made} new band(s) classified automatically, {n} confident suggestions – "
                            "see “To review” on the home page.", made=len(made), n=n))
            else:
                self.log(_sn(n, "Classification: {n} confident suggestion – see “To review” on the home page.",
                             "Classification: {n} confident suggestions – see “To review” on the home page."))

    def _build_ctx(self):
        return BuildContext(CACHE.get(old_ok=False))

    def _step_playlists(self, ctx, dry_run=False, **_):
        self._all_written(self._write_playlists(ctx, dry_run))
        return True

    @staticmethod
    def _all_written(waiting):
        """An error if playlists wait for something that can work again soon – the run then gets another try."""
        if waiting:
            raise RuntimeError(waiting)

    def _write_playlists(self, ctx, dry_run=False):
        """-> what some playlists wait for: the folder does not take them, or an account cannot be read right now. None:
        nothing (also with one that cannot be built – no further try would change that)."""
        cfg = load_config()
        if not dry_run:   # first: evaluate finished mix periods (skipped/played) so the new mixes learn
            from . import feedback
            progress.part("learn")
            try:
                feedback.learn(log=self.log)
                feedback.forget_removed({p["id"] for p in cfg["playlists"]})
            except Exception as e:   # learning must never prevent writing
                self.log(_s("⚠ Learning from mixes: {error}", error=e))
        before = {p["id"]: p.get("file") for p in cfg["playlists"]}
        bctx = self._build_ctx()
        blocked = rules.blocked(cfg, bctx.lib)   # first: what is found while they are being written is new afterwards
        result = playlists.write(cfg, bctx, log=self.log, dry_run=dry_run)
        if not dry_run and not result["unread"]:   # for _lyrics_index()
            from . import liedtext
            try:
                liedtext.remember_blocked(blocked)
            except OSError:
                pass
        if not dry_run:   # carry new file names / backups over into the *current* configuration
            learned = {p["id"]: {k: p[k] for k in ("file", "takeover") if k in p} for p in cfg["playlists"]}

            def apply(fresh):
                for p in fresh["playlists"]:
                    for k, v in learned.get(p["id"], {}).items():
                        if k == "file":
                            if p.get("file") != before.get(p["id"]):
                                continue   # decided differently during the run
                            if not v.endswith(".m3u" if rules.is_mix(p) else ".nsp"):
                                continue   # kind changed in the meantime -> new on the next run
                            if any(x.get("file") == v and x["id"] != p["id"] for x in fresh["playlists"]):
                                continue   # a deleted playlist came back with its file -> a new name on the next run
                        p[k] = v
            update_config(apply)
        unread, unsaved = result.pop("unread"), result.pop("unsaved")
        ctx["summary"]["playlists"] = {k: len(v) for k, v in result.items()}
        waiting = []
        if unsaved:
            waiting.append(_n(unsaved, "{n} playlist could not be updated in the playlist folder.",
                              "{n} playlists could not be updated in the playlist folder."))
        if unread:
            waiting.append(_n(unread, "{n} playlist stays as it is because an account cannot be read right now – it is "
                              "written as soon as that works.", "{n} playlists stay as they are because an account "
                              "cannot be read right now – they are written as soon as that works."))
        return join(" ", waiting) or None

    def _scan(self, nav, full=False):
        """Have Navidrome scan and wait for it. A scan already running may have passed what was just written, and need not
        be a full one – so wait for it first, then start the own one. -> False: canceled, or it takes too long"""
        if nav.scan_status().get("scanning"):
            self.log(_s("Navidrome is already scanning – waiting for it."))
            if not nav.wait_for_scan(log=self.log, stop=self.stop):
                return False
        nav.start_scan(full=full)
        self.log(_s("Scan started (full).") if full else _s("Scan started (changes only)."))
        return nav.wait_for_scan(log=self.log, stop=self.stop)

    def _step_scan(self, ctx, full_scan=False, dry_run=False, **_):
        full_scan = full_scan or (load_config()["settings"].get("navidrome") or {}).get("scan") == "full"
        if dry_run:   # dry run: do not touch Navidrome
            self.log(_s("(dry run) Full Navidrome scan and sync skipped.") if full_scan
                     else _s("(dry run) Navidrome scan and sync skipped."))
            return True
        if sandbox():   # test server (tools/testserver.sh): Navidrome stays as it is
            self.log(_s("Test server: Navidrome scan and sync skipped – Navidrome is only read here."))
            return True
        global _extras_at
        if {"flac", "lyrics", "cover", "analyse"} & set(ctx.get("steps", ())):
            _extras_at = 0.0   # due – should this scan fail, with the next one: another try may start with the scan
        env = load_env()
        nav = admin_client(env)
        progress.part("scan")
        if not self._scan(nav, full_scan):
            return False
        after = nav.scan_status()
        self.log(_s("Scan finished: {files} files, {folders} folders.", files=after.get("count"), folders=after.get("folderCount")))
        CACHE.invalidate()
        progress.part("sync")
        bctx = self._build_ctx()
        result = playlists.sync_navidrome(load_config(), env, bctx, log=self.log)
        if result["missing"] and not self.stop.is_set():   # missing playlists: files were touched -> a second, short scan
            self.log(_s("Some playlists are missing in Navidrome – having them read in again."))
            if self._scan(nav):
                result = playlists.sync_navidrome(load_config(), env, bctx, log=self.log)
        ctx["summary"]["scan"] = {"files": after.get("count"), **result}
        self._refresh_covers(env, bctx)
        # Lyrics index and new music worlds: after runs that touched music or lyrics – otherwise (e.g. after saving a
        # playlist) at most every 6 hours
        waiting = None
        if not 0 <= time.time() - _extras_at <= EXTRAS_EVERY:
            _extras_at = time.time()
            if not self.stop.is_set():
                waiting = self._lyrics_index(ctx, env, bctx, nav)
            if not self.stop.is_set():
                self._autowelten(ctx, bctx.lib)
        if not self.stop.is_set():
            try:   # news from favorite bands, “your October is here” – to each person's phone
                from . import notify
                notify.for_persons(load_config(), bctx.lib)
            except Exception as e:   # noqa: BLE001
                self.log(_s("⚠ Notifications: {error}", error=e))
        if not self.stop.is_set():   # does Navidrome deliver what Tuttiphon expects? (differences -> “To review”)
            from . import selfcheck
            progress.part("selfcheck")
            try:
                ctx["summary"]["selfcheck"] = {"checked": (sc := selfcheck.run(load_config(), env, bctx, log=self.log))["checked"],
                                               "problems": len(sc["problems"])}
            except Exception as e:   # the check must never make the run fail
                self.log(_s("⚠ Self-check: {error}", error=e))
        self._all_written(waiting)
        return result["missing"] == 0

    def _new_ids(self, opts):
        """Navidrome has started over with an empty database: what is known about the songs goes along to their new IDs
        (moves.py) – before anything is measured, asked for or forgotten. Never in a dry run."""
        from . import moves
        from .navidrome import NavidromeError
        if opts.get("dry_run") or not moves.PATHS_FILE.exists():
            return
        try:
            moves.follow_songs(CACHE.get(), log=self.log)
        except NavidromeError:   # cannot be reached: the steps that need it say so
            pass
        except Exception as e:   # noqa: BLE001 – must never prevent the run; again next time
            self.log(_s("⚠ Long-term maintenance: {error}", error=e))

    def _langzeit(self, opts):
        """Once a week: trash, vanished songs, old marks, lyrics index (langzeit.py) – at the start of a run, while it holds
        the lock and no step writes the files. Never in a dry run."""
        from . import langzeit
        if opts.get("dry_run") or not langzeit.due():
            return
        progress.part("maintenance")
        try:
            langzeit.run(CACHE.get(old_ok=False), log=self.log)
        except Exception as e:   # noqa: BLE001 – must never prevent the run; again next time
            self.log(_s("⚠ Long-term maintenance: {error}", error=e))

    def _autowelten(self, ctx, lib):
        """Create the music worlds the collection now offers on its own (autowelten.py)."""
        from . import autowelten
        try:
            made = autowelten.sync(lib, log=self.log)
        except Exception as e:   # noqa: BLE001 – must never make the run fail
            self.log(_s("⚠ Music worlds: {error}", error=e))
            return
        if made:
            ctx["summary"].setdefault("welten", []).extend(m["name"] for m in made)

    def _lyrics_index(self, ctx, env, bctx, nav):
        """Bring lyrics search and kid-safe mode up to date. If someone has kid-safe mode on and there are explicit songs
        that were not known when the playlists were written last – by their lyrics or marked in the file, also from a run
        that was canceled –, write the playlists again right away and have them read in. -> _write_playlists()"""
        from . import liedtext
        before = None
        try:
            liedtext.follow_allowed(bctx.lib)
            before = liedtext.blocked_before()
        except (OSError, ValueError) as e:   # briefly not readable: next time
            self.log(_s("⚠ Lyrics index: {error}", error=e))
        cfg = load_config()
        if before is None:   # not known: at least what this step finds
            before = rules.blocked(cfg, bctx.lib)
        if liedtext.status()["running"]:   # indexing in the background right now – do not wait for it
            self.log(_s("Lyrics are already being indexed."))
        else:
            progress.part("lyricsindex")
            if not liedtext.ready():   # the very first indexing takes a while – in the background, without holding up the run
                self.log(_s("Lyrics are being indexed in the background (for search and kid-safe mode)."))
                liedtext.update_soon(bctx.lib, force=True)
            else:
                try:
                    liedtext.update(bctx.lib, cfg, log=self.log, stop=self.stop.is_set)
                except Exception as e:   # noqa: BLE001 – the search must never make the run fail
                    self.log(_s("⚠ Lyrics index: {error}", error=e))
        if self.stop.is_set() or not any(p.get("clean") for p in cfg["personen"]):
            return
        new = rules.blocked(cfg, bctx.lib) - before
        if not new:
            return
        self.log(_sn(len(new), "Kid-safe mode: {n} new song with explicit lyrics found – adjusting the playlists.",
                     "Kid-safe mode: {n} new songs with explicit lyrics found – adjusting the playlists."))
        # like the step “Write playlists” (file names end up in the configuration), then read in and sync
        waiting = self._write_playlists({"summary": {}})
        if self.stop.is_set():
            return
        if self._scan(nav):
            playlists.sync_navidrome(load_config(), env, bctx, log=self.log)
        return waiting

    def _refresh_covers(self, env, bctx):
        """Renew designed covers when their material has changed (e.g. a new Daily Mix); formats get theirs."""
        import copy
        from . import covers
        cfg = load_config()
        if not any((p.get("cover") or {}).get("style") or covers.default_style(p) for p in cfg["playlists"]):
            return
        before = {p["id"]: copy.deepcopy(p.get("cover")) for p in cfg["playlists"]}
        dropped = set()
        try:
            native = playlists.native_api(env)
            n = covers.refresh_auto(cfg, bctx.lib, native, playlists.navidrome_index(native, cfg), log=self.log,
                                    dropped=dropped)
        except Exception as e:
            self.log(_s("⚠ Covers: {error}", error=e))
            return
        if not n:
            return
        done = {p["id"]: p.get("cover") for p in cfg["playlists"] if p.get("cover") != before[p["id"]] or p["id"] in dropped}

        def apply(fresh):
            for p in fresh["playlists"]:
                if p["id"] not in done:
                    continue
                new = done[p["id"]]
                if p.get("cover") != before[p["id"]]:
                    continue   # another cover was chosen or it was removed in the meantime – that wins, in Navidrome too (covers.CHANGING)
                if p["id"] in dropped or not isinstance(new, dict):
                    p.pop("cover", None)
                else:
                    p["cover"] = dict(new)
        update_config(apply)

    def _step_deezer(self, ctx, deezer_mode=None, dry_run=False, overwrite_manual=None, deezer_max=0, **_):
        cfg = load_config()
        deezer_mode = deezer_mode or deezer_pipeline_mode(cfg)
        result = deezer.run(load_env(), mode=deezer_mode, dry_run=dry_run, max_songs=deezer_max, log=self.log, stop=self.stop,
                            overwrite_manual=overwrite_manual, cfg=cfg)
        ctx["summary"]["deezer"] = {"mode": deezer_mode, **result}
        if result.get("set"):
            CACHE.invalidate()
        # another try soon makes up for it – not for a Deezer that has closed its interface (deezerapi.py)
        left = result.get("away") and result.get("skipped") and not dry_run
        return not result.get("stopped") and not left

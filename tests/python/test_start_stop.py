"""tuttiphon.py: what a start says in the server log, and that "run" (cron, systemd) can be stopped like the server –
with a real process whose step waits for a tool. Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from app import config, library, rueckblick, tasks, web
from tests.python.factory import base_config

REPO = Path(__file__).resolve().parents[2]
RUN = """
import signal, subprocess, sys
import tuttiphon
from app import tasks

def work(self, ctx, **_):
    proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
    self._track(proc, True)
    print("tool", proc.pid, flush=True)
    code = proc.wait()
    self._track(proc, False)
    return code == 0

tasks.TaskRunner._step_flac = work
tasks.TaskRunner._step_cover = lambda self, ctx, **_: True
tasks.TaskRunner._langzeit = lambda self, opts: None
signal.signal(signal.SIGINT, signal.default_int_handler)   # also when the tests run in the background
sys.argv = ["tuttiphon.py", "run", *sys.argv[1:]]
sys.exit(tuttiphon.main())
"""


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        config.save_config(base_config())
        tasks.HISTORY_FILE.unlink(missing_ok=True)
        self.addCleanup(tasks.HISTORY_FILE.unlink, missing_ok=True)

    def start(self, *steps):
        proc = subprocess.Popen([sys.executable, "-B", "-c", RUN, *steps], cwd=REPO, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        watchdog = threading.Timer(60, proc.kill)
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        return proc

    def test_a_run_can_be_stopped(self):
        """The tool ends, the run notes what became of it, and the other instances see that it is over."""
        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(sig.name):
                proc = self.start("flac", "cover")
                tool = next(int(line.split()[1]) for line in proc.stdout if line.startswith("tool "))
                proc.send_signal(sig)
                rest = proc.stdout.read()
                self.assertEqual(proc.wait(), 1, rest)
                self.assertNotIn("Traceback", rest)
                self.assertIn("Canceling the running task", rest)
                self.assertEqual(tasks.history(1)[0]["results"], {"flac": "abgebrochen", "cover": "abgebrochen"})
                with self.assertRaises(ProcessLookupError):
                    os.kill(tool, 0)
                self.assertEqual(list(env.SHARED.glob("instance-*run-*")), [])

    def test_the_exit_code_says_how_it_went(self):
        config.update_config(lambda c: c["settings"].update(pipeline=["cover"]))
        for steps in (["cover"], ["all"], [], ["--dry-run"]):    # none: like “all”
            with self.subTest(steps):
                proc = self.start(*steps)
                rest = proc.stdout.read()
                self.assertEqual(proc.wait(), 0, rest)
                self.assertIn("■ Done. Fetch missing covers: ok", rest)

    def test_what_prevents_a_run_is_said_in_one_line(self):
        """A config.json that is damaged or too old, no step chosen for “Update everything”: a message, no traceback."""
        good = config.CONFIG_FILE.read_bytes()
        self.addCleanup(config.CONFIG_FILE.write_bytes, good)
        nothing = {**json.loads(good), "settings": {"pipeline": []}}
        for data, steps, said in ((b"{broken", ["cover"], "config.json is damaged"), (b"{broken", [], "config.json is damaged"),
                                  ("Café".encode("latin-1"), ["cover"], "config.json is damaged"),
                                  (b'{"version": 1}', ["cover"], "before Tuttiphon 2.0"),
                                  (json.dumps(nothing).encode(), [], "No step is chosen for “Update everything”")):
            with self.subTest(data=data[:20], steps=steps):
                config.CONFIG_FILE.write_bytes(data)
                proc = self.start(*steps)
                lines = proc.stdout.read().splitlines()
                self.assertEqual(proc.wait(), 1, lines)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("✕ ") and said in lines[0], lines)
                self.assertEqual(config.CONFIG_FILE.read_bytes(), data)   # nothing written over it
                self.assertEqual(tasks.history(1), [])
                self.assertEqual(list(env.SHARED.glob("instance-*run-*")), [])


class FirstStartTest(unittest.TestCase):
    """A new installation, Navidrome is not connected yet: nothing is wrong."""

    def started(self):
        """-> (server log, what was started) by start_schedule() and the first look of the schedule, every job being due."""
        out, threads, jobs = io.StringIO(), [], []

        def job(name, answer=None):
            return mock.Mock(side_effect=lambda *a, **k: jobs.append(name) or (answer() if answer else None))
        with mock.patch.dict(os.environ, {"TUTTIPHON_NO_SCHEDULER": "0"}), contextlib.redirect_stdout(out), \
                mock.patch.object(web.threading, "Thread", side_effect=lambda target, daemon: threads.append(target) or mock.Mock()), \
                mock.patch.object(rueckblick, "snapshot_all", job("plays", library.CACHE.get)), \
                mock.patch.object(web.watch, "check", job("watch")), mock.patch.object(web, "_night_analysis", job("night")), \
                mock.patch.object(web, "_backup_daily", job("backup")), mock.patch.object(web.RUNNER, "start", job("refresh")), \
                mock.patch.object(web, "_due", return_value=web.dt.datetime.now()):
            web.start_schedule()
            for target in threads:
                if target not in (web.daily_loop, web.warm_loop):
                    target()
            web._schedule()
        self.assertLessEqual({web.daily_loop, web.warm_loop}, set(threads))
        return out.getvalue(), jobs

    def fresh(self):
        env.reset_caches()
        env.clear_dir(env.SHARED)
        web.DAILY_FILE.unlink(missing_ok=True)
        self.addCleanup(web.DAILY_FILE.unlink, missing_ok=True)
        for kept, empty in ((web._said, {}), (web._plays_day, {"date": None, "at": 0.0}), (web._daily, {"state": {}})):
            kept.clear()
            kept.update(empty)
            self.addCleanup(kept.update, empty)
        self.addCleanup(web._said.clear)

    def test_what_needs_navidrome_waits_until_it_is_connected(self):
        """No warning at the start, and no daily refresh that fails a minute later."""
        config.save_config(base_config())
        self.fresh()
        for known in ({}, {"NAV_URL": "http://127.0.0.1:9"}):
            with self.subTest(known), mock.patch.object(web, "load_env", return_value=known):
                self.assertEqual(self.started(), ("", ["backup"]))
        complete = {"NAV_URL": "http://127.0.0.1:9", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x"}
        with mock.patch.object(web, "load_env", return_value=complete):
            log, jobs = self.started()                           # connected, but away: that is worth a line
        self.assertIn("⚠ In the background", log)
        self.assertEqual(jobs, ["plays", "plays", "backup", "watch", "refresh", "night"])

    def test_nothing_runs_while_the_setup_assistant_is_open(self):
        """The connection is saved in its first step – the music folder and Navidrome stay as they are until “Finish”. Closed
        without finishing, it is over with the first person."""
        self.addCleanup(config.save_config, base_config())
        full, out = base_config(), ["watch", "refresh", "night"]
        complete = {"NAV_URL": "http://127.0.0.1:9", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x"}
        for what, done, people, runs in (("open", False, [], []), ("finished", True, [], out),
                                         ("closed, the first person is here", False, full["personen"], out)):
            with self.subTest(what), mock.patch.object(web, "load_env", return_value=complete):
                self.fresh()
                config.save_config({**full, "personen": people, "playlists": [],
                                    "settings": {**full["settings"], "setup": {"done": done}}})
                self.assertEqual([j for j in self.started()[1] if j not in ("plays", "backup")], runs)


if __name__ == "__main__":
    unittest.main()

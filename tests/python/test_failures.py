"""What goes wrong in the background and must not cost anything: the music folder is gone for a while, a tool is ended from
outside, Navidrome hiccups, the disk is full, one part of a run fails, the container is restarted in the middle of a
run. Temp folders and fakes, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import datetime as dt
import http.client
import http.server
import io
import json
import os
import socket
import threading
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app import albumcover, audio, classify, config, deezer, fingerprint, lautstaerke, library, ml, navidrome, notify, playlists
from app import rueckblick, tasks, watch, web
from app import bandinfo, lastfm, similar
from app.rules import BuildContext, Library
from app.tasks import TaskRunner
from tests.python.factory import base_config, song

GOOD = {"v": audio.VERSION, "depth": "standard", "bpm": 120, "beat": .5, "loud": -9, "dyn": 5, "cent": 1500, "flat": .2, "flux": 50}


def songs_with_files(n, present=()):
    """-> (song list with file paths, folder). Only the files in `present` exist."""
    for k in range(n):
        path = env.MUSIC / "Outage" / f"{k}.opus"
        path.parent.mkdir(parents=True, exist_ok=True)
        if k in present:
            path.write_bytes(b"audio" * 100)
        else:
            path.unlink(missing_ok=True)
    lib = Library([song(f"o{k}", duration=200) for k in range(n)])
    lib.path_loader = lambda: ({f"o{k}": f"Outage/{k}.opus" for k in range(n)}, {})
    return lib


class AnalysisCase(unittest.TestCase):
    def setUp(self):
        for mod in (audio, ml, lautstaerke, fingerprint, similar):
            mod.STATE_FILE.unlink(missing_ok=True)
            self.addCleanup(mod.STATE_FILE.unlink, missing_ok=True)
        fingerprint.MATCH_FILE.unlink(missing_ok=True)
        self.cfg = base_config()
        self.cfg["settings"]["analysis"] = {"workers": 1}
        self.cfg["settings"]["loudness"] = {"enabled": True}
        self.lines = []
        for mod in (audio, ml):
            p = mock.patch.object(mod, "RETRY_PAUSE", 0)
            p.start()
            self.addCleanup(p.stop)

        self.addCleanup(env.clear_dir, env.MUSIC)

    def log(self, x=""):
        self.lines.append(str(x))

    def state(self, mod):
        return json.loads(mod.STATE_FILE.read_text()) if mod.STATE_FILE.exists() else {}


class MusicFolderGoneTest(AnalysisCase):
    """Files that cannot be opened right now are not broken: no mark that keeps them out for 30 days (or for good)."""

    def test_sound_analysis(self):
        lib = songs_with_files(3)
        audio.run(self.cfg, lib, log=self.log)
        self.assertEqual([e for e in self.state(audio).get("songs", {}).values() if e.get("error")], [])
        self.assertEqual(audio.pending(self.cfg, lib), 3)

    def test_a_broken_file_is_still_marked(self):
        lib = songs_with_files(1, present=(0,))
        with mock.patch.object(audio, "analyse_file", return_value=None):
            audio.run(self.cfg, lib, log=self.log)
        self.assertTrue(self.state(audio)["songs"]["o0"]["error"])

    def test_does_not_try_thousands_of_files(self):
        lib = songs_with_files(200)
        with mock.patch.object(audio, "analyse_file", side_effect=OSError("Stale file handle")) as tried:
            audio.run(self.cfg, lib, log=self.log)
        self.assertLess(tried.call_count, 100)

    def test_an_album_with_wrong_permissions_does_not_hold_up_the_rest(self):
        """More files in a row than the limit, but all others can be read: it is these files."""
        lib = songs_with_files(100, present=range(30, 100))
        with mock.patch.object(audio, "analyse_file", side_effect=lambda path, *a: dict(GOOD) if path.exists() else None):
            got = audio.run(self.cfg, lib, log=self.log)
        self.assertEqual((got["analysed"], got["errors"], got["later"], "problem" in got), (70, 30, 0, False))
        self.assertEqual(audio.pending(self.cfg, lib), 0)        # not again every night

    def test_a_few_files_gone_for_good(self):
        lib = songs_with_files(20, present=range(3, 20))
        measured = {"return_value": (-9.0, -1.0)}
        with mock.patch.object(lautstaerke, "available", return_value=(True, "")), \
                mock.patch.object(lautstaerke, "measure", side_effect=lambda p, **k: measured["return_value"] if p.exists() else None), \
                mock.patch.object(lautstaerke, "_write_all"):
            got = lautstaerke.run(self.cfg, lib, log=self.log)
            self.assertEqual((got["measured"], got["errors"]), (17, 3))
            due = lautstaerke.pending(self.cfg, lib)
            with mock.patch.object(lautstaerke.time, "time", return_value=time.time() + 31 * 86400):
                self.assertEqual(lautstaerke.pending(self.cfg, lib), due + 3)   # not every night, but not never again

    def test_the_folder_was_gone_for_a_moment(self):
        """Files that can be read again at the end of the run stay due."""
        lib = songs_with_files(10, present=range(10))
        gone = [True] * 4 * audio.ATTEMPTS

        def analyse(path, *a):
            if gone:
                gone.pop()
                raise OSError(116, "Stale file handle")
            return dict(GOOD)
        with mock.patch.object(audio, "analyse_file", side_effect=analyse):
            got = audio.run(self.cfg, lib, log=self.log)
        self.assertEqual((got["analysed"], got["errors"], got["later"]), (6, 0, 4))

    def test_loudness(self):
        lib = songs_with_files(3)
        with mock.patch.object(lautstaerke, "available", return_value=(True, "")):
            lautstaerke.run(self.cfg, lib, log=self.log)
            self.assertEqual(self.state(lautstaerke).get("songs", {}), {})
            self.assertEqual(lautstaerke.pending(self.cfg, lib), 3)

    def test_fingerprints(self):
        lib = songs_with_files(3)
        with mock.patch.object(fingerprint, "available", return_value=(True, "")):
            fingerprint.run(self.cfg, lib, log=self.log)
        self.assertEqual(self.state(fingerprint).get("failed", {}), {})

    def test_ai(self):
        lib = songs_with_files(3)
        audio.save({"songs": {f"o{k}": {**GOOD, "path": f"Outage/{k}.opus"} for k in range(3)}})

        class Worker:
            def __init__(self, *a): pass
            def start(self, *a): pass
            def close(self): pass
            def ask(self, job, *a): return {"id": job["id"], "error": "No such file or directory"}
        with mock.patch.object(ml, "available", return_value=(True, "")), mock.patch.object(ml, "_Worker", Worker):
            ml.run(self.cfg, lib, log=self.log)
        self.assertEqual([e for e in self.state(ml).get("songs", {}).values() if e.get("error")], [])


class ToolEndedTest(AnalysisCase):
    def fake_tool(self, name, script):
        folder = env.ROOT / "fake-tools"
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)
        self.addCleanup(path.unlink, missing_ok=True)
        p = mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"})
        p.start()
        self.addCleanup(p.stop)

    def test_ffmpeg_ended_from_outside_is_no_measurement(self):
        """E.g. by the kernel when memory runs out: half a measurement must not count as the song's."""
        one = "\\n".join(f"lavfi.x.{k}=0.5" for k in ("flux", "centroid", "flatness", "RMS_level"))
        self.fake_tool("ffmpeg", f"for i in $(seq 1 600); do printf '{one}\\n'; done\nkill -9 $$\n")
        lib = songs_with_files(1, present=(0,))
        audio.run(self.cfg, lib, log=self.log)
        self.assertNotIn("o0", self.state(audio).get("songs", {}))

    def test_ffmpeg_does_not_start(self):
        lib = songs_with_files(2, present=(0, 1))
        with mock.patch.object(audio.subprocess, "Popen", side_effect=OSError(12, "Cannot allocate memory")):
            audio.run(self.cfg, lib, log=self.log)
        self.assertEqual(audio.pending(self.cfg, lib), 2)

    def test_the_ai_process_crashes_once(self):
        """The song it was working on gets a second chance with a fresh process."""
        lib = songs_with_files(3, present=(0, 1, 2))
        audio.save({"songs": {f"o{k}": {**GOOD, "path": f"Outage/{k}.opus"} for k in range(3)}})
        asked = []

        class Worker:
            def __init__(self, *a): pass
            def start(self, *a): pass
            def close(self): pass
            def ask(self, job, *a):
                asked.append(job["id"])
                return None if len(asked) == 1 else {"id": job["id"], "ml": {"m": {"happy": .5}}}
        with mock.patch.object(ml, "available", return_value=(True, "")), mock.patch.object(ml, "_Worker", Worker):
            got = ml.run(self.cfg, lib, log=self.log)
        self.assertEqual((got["analysed"], got["errors"]), (3, 0))

    def test_the_ai_process_keeps_crashing(self):
        """Not enough memory: that is not the songs' fault."""
        lib = songs_with_files(9, present=range(9))
        audio.save({"songs": {f"o{k}": {**GOOD, "path": f"Outage/{k}.opus"} for k in range(9)}})

        class Worker:
            def __init__(self, *a): pass
            def start(self, *a): pass
            def close(self): pass
            def ask(self, job, *a): return None
        with mock.patch.object(ml, "available", return_value=(True, "")), mock.patch.object(ml, "_Worker", Worker):
            got = ml.run(self.cfg, lib, log=self.log)
            self.assertIn("problem", got)
            later = time.time() + 86400 + 60                                 # the two it died on wait a day, not 30
            with mock.patch.object(ml.time, "time", return_value=later):
                self.assertEqual(ml.pending(self.cfg, lib), 9)


class OnePartFailsTest(AnalysisCase):
    def test_the_other_parts_of_the_analysis_go_on(self):
        ran = []
        runner = TaskRunner()
        lib = songs_with_files(1, present=(0,))
        with mock.patch.object(library.CACHE, "get", return_value=lib), \
                mock.patch.object(bandinfo, "sources", return_value=[]), mock.patch.object(lastfm, "api_key", return_value=""), \
                mock.patch.object(audio, "run", side_effect=OSError("No space left on device")), \
                mock.patch.object(ml, "run", side_effect=lambda *a, **k: ran.append("ml") or {}), \
                mock.patch.object(lautstaerke, "run", side_effect=lambda *a, **k: ran.append("loudness") or {}), \
                mock.patch.object(fingerprint, "run", side_effect=lambda *a, **k: ran.append("fingerprints") or {}), \
                mock.patch.object(classify, "suggestions", return_value=[]), \
                mock.patch.object(classify, "auto_assign", return_value=[]), \
                mock.patch.object(runner, "_autowelten"), mock.patch.object(runner, "_langzeit"):
            config.save_config(self.cfg)
            with contextlib.redirect_stdout(io.StringIO()):
                runner.start(["analyse"], background=False)
        self.assertEqual(ran, ["ml", "loudness", "fingerprints"])
        self.assertNotEqual(runner.results["analyse"], "ok")          # but it does not pass as fine


class DiskFullTest(AnalysisCase):
    def test_a_log_that_cannot_be_written_does_not_stop_the_run(self):
        runner = TaskRunner()
        runner._langzeit = lambda opts: None
        ran = []
        setattr(runner, "_step_cover", lambda ctx, **_: ran.append("cover"))
        setattr(runner, "_step_deezer", lambda ctx, **_: ran.append("deezer"))

        class Full(io.StringIO):
            def write(self, text):
                raise OSError(28, "No space left on device")
        real = Path.open
        for at_once in (False, True):   # writing fails – or the log cannot even be created
            ran.clear()

            def full(path, mode="r", *a, **k):
                if mode not in ("w", "a"):
                    return real(path, mode, *a, **k)
                if at_once:
                    raise OSError(28, "No space left on device")
                return Full()
            with mock.patch.object(Path, "open", full), contextlib.redirect_stdout(io.StringIO()):
                runner.start(["cover", "deezer"], background=False)
            self.assertEqual(ran, ["cover", "deezer"])
            self.assertEqual(runner.results, {"cover": "ok", "deezer": "ok"})

    def test_results_that_cannot_be_saved_are_reported(self):
        lib = songs_with_files(1, present=(0,))
        with mock.patch.object(audio, "analyse_file", return_value=dict(GOOD)), \
                mock.patch.object(audio, "write_atomic", side_effect=OSError(28, "No space left on device")):
            with contextlib.suppress(OSError):
                audio.run(self.cfg, lib, log=self.log)
        self.assertTrue([x for x in self.lines if "No space left" in x], self.lines)


class NavidromeHiccupTest(unittest.TestCase):
    """A real little server: closes the connection or answers too slowly."""

    def setUp(self):
        test = self
        self.plan, self.calls = [], 0

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.calls += 1
                what = test.plan.pop(0) if test.plan else "ok"
                if what == "reset":
                    self.connection.close()
                    return
                if what == "half":
                    self.send_response(200)
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b'{"subsonic')
                    return
                if what == "slow":
                    self.send_response(200)
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"{")
                    self.wfile.flush()
                    time.sleep(1.5)
                    return
                body = json.dumps({"subsonic-response": {"status": "ok", "scanStatus": {"scanning": False, "count": 5}}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for name, real in (("connect", env._real_connect), ("connect_ex", env._real_connect_ex)):   # this server only
            def only_here(sock, address, real=real):
                if address[1] != self.server.server_port:
                    raise env.NetworkBlocked("blocked")
                return real(sock, address)
            p = mock.patch.object(socket.socket, name, only_here)
            p.start()
            self.addCleanup(p.stop)

        def connect(address, timeout=None, source_address=None, **kw):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if isinstance(timeout, (int, float)):
                sock.settimeout(timeout)
            sock.connect(address)
            return sock
        p = mock.patch.object(socket, "create_connection", connect)
        p.start()
        self.addCleanup(p.stop)
        self.nav = navidrome.Navidrome(f"http://127.0.0.1:{self.server.server_port}", "admin", "x")

    def test_a_dropped_connection_is_tried_again(self):
        for what in ("reset", "half"):
            with self.subTest(what), contextlib.redirect_stderr(io.StringIO()):
                self.plan = [what]
                self.assertEqual(self.nav.scan_status()["count"], 5)

    def test_every_failure_is_a_navidrome_error(self):
        """So that every place that expects Navidrome to be away also sees it."""
        with contextlib.redirect_stderr(io.StringIO()):
            self.plan = ["slow"]
            with self.assertRaises(navidrome.NavidromeError):
                self.nav.call("getScanStatus", timeout=0.4)
            self.plan = ["reset"] * 9
            with self.assertRaises(navidrome.NavidromeError):
                self.nav.scan_status()

    def test_a_hiccup_while_waiting_for_the_scan(self):
        self.plan = ["reset"] * 4
        with mock.patch.object(navidrome.time, "sleep"), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.nav.wait_for_scan(log=lambda *_: None))


class EmptyLibraryTest(unittest.TestCase):
    def test_no_empty_mixes(self):
        """Navidrome just started or its music folder is not mounted: it names no songs at all."""
        cfg = base_config()
        cfg["playlists"] = [{"id": "p1", "person": "familie", "welt": "kinder", "stil": "*", "status": "aktiv"}]
        config.save_config(cfg)
        self.addCleanup(env.clear_dir, env.MUSIC)
        self.addCleanup(playlists.MANAGED_FILE.unlink, missing_ok=True)
        playlists.write(cfg, BuildContext(Library([])), log=lambda *_: None)   # nothing written yet: a new installation
        playlists.write(cfg, BuildContext(Library([song("a", artist="Band A")])), log=lambda *_: None)
        folder = playlists.playlist_dir(cfg)
        before = {p.name: p.read_text() for p in folder.iterdir() if p.is_file()}
        self.assertTrue(before)
        with self.assertRaises(RuntimeError):
            playlists.write(cfg, BuildContext(Library([])), log=lambda *_: None)
        self.assertEqual({p.name: p.read_text() for p in folder.iterdir() if p.is_file()}, before)


def at(day, hour, minute=0):
    now = dt.datetime(2026, 12, day, hour, minute)
    clock = type("Clock", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: now)})
    return types.SimpleNamespace(datetime=clock, timedelta=dt.timedelta, date=dt.date)


class ScheduleTest(unittest.TestCase):
    def test_the_play_counts_are_recorded_later_if_navidrome_is_away(self):
        config.save_config(base_config())
        web._plays_day["date"] = None
        self.addCleanup(web._plays_day.update, date=None)
        with mock.patch.object(rueckblick, "snapshot_all", side_effect=[RuntimeError("away"), {"anna": 1}]) as snap:
            for minute in range(31, 60):
                with mock.patch.object(web, "dt", at(20, 5, minute)):
                    web._safe(web._plays_snapshot_daily)
            with mock.patch.object(web, "dt", at(20, 6, 45)):
                web._safe(web._plays_snapshot_daily)
        self.assertEqual(snap.call_count, 2)

    # ---- daily refresh: what became of the last attempt is read from the history

    def daily(self, *when, results=None, start=True, **entry):
        """One look of the schedule; the run it may start ends with these results (None: no entry – killed)."""
        started = []
        now = at(*when).datetime.now()

        class Runner:
            def busy(self):
                return False

            def start(self, steps, name, **opts):
                started.append(opts["retry"])
                if results is not None:
                    with tasks.HISTORY_FILE.open("a") as f:
                        f.write(json.dumps({"start": now.isoformat(timespec="seconds"), "name": str(name), "steps": steps,
                                            "results": results, **entry}) + "\n")
        with mock.patch.object(web, "dt", at(*when)), mock.patch.object(web, "RUNNER", Runner()):
            web._daily_refresh()
        return started

    def fresh_day(self, **settings):
        for f in (web.DAILY_FILE, tasks.HISTORY_FILE):
            f.unlink(missing_ok=True)
            self.addCleanup(f.unlink, missing_ok=True)
        web._daily["state"] = {}
        self.addCleanup(web._daily.update, state={})
        cfg = base_config()
        cfg["settings"].update(dailyMode="playlists", dailyAt="05:30", **settings)
        config.save_config(cfg)

    OK = {"playlists": "ok", "scan": "warnung"}

    def test_daily_refresh_once_a_day(self):
        self.fresh_day()
        self.assertEqual(self.daily(20, 5, 29, results=self.OK), [])
        self.assertEqual(self.daily(20, 5, 30, results=self.OK), [True])
        self.assertEqual(self.daily(20, 6, results=self.OK), [])
        self.assertEqual(self.daily(20, 18, results=self.OK), [])
        self.assertEqual(self.daily(21, 5, 30, results=self.OK), [True])

    def test_daily_refresh_again_after_an_error_or_a_restart(self):
        for what, results in (("error", {"playlists": "ok", "scan": "fehler"}), ("stopped", {"playlists": "abgebrochen"}),
                              ("killed", None)):
            with self.subTest(what):
                self.fresh_day()
                self.assertEqual(len(self.daily(20, 5, 30, results=results)), 1)
                self.assertEqual(self.daily(20, 5, 40, results=self.OK), [])
                self.assertEqual(len(self.daily(20, 5, 46, results=self.OK)), 1)
                self.assertEqual(self.daily(20, 9, results=self.OK), [])

    def test_daily_refresh_canceled_by_hand_stays_canceled(self):
        self.fresh_day()
        self.daily(20, 5, 30, results={"playlists": "abgebrochen"}, byHand=True)
        self.assertEqual(self.daily(20, 12, results=self.OK), [])

    def test_daily_refresh_when_navidrome_is_away_all_day(self):
        self.fresh_day()
        tries = [again for minute in range(5 * 60 + 30, 24 * 60, 5)
                 for again in self.daily(20, minute // 60, minute % 60, results={"playlists": "fehler"})]
        self.assertEqual(tries, [True] * (web.DAILY_TRIES - 1) + [False])   # the last one is worth a message

    def test_daily_refresh_with_an_unreadable_time_and_a_full_disk(self):
        self.fresh_day()
        cfg = config.load_config()
        cfg["settings"]["dailyAt"] = "half past five"
        with mock.patch.object(web, "load_config", return_value=cfg), \
                mock.patch.object(web, "write_atomic", side_effect=OSError(28, "No space left on device")):
            started = []
            for minute in range(28, 45):
                with contextlib.suppress(OSError):
                    started += [minute] if self.daily(20, 5, minute, results=self.OK) else []
        self.assertEqual(len([e for e in tasks.history(99)]), 1)   # not every minute again

    def test_one_job_does_not_hold_up_the_others(self):
        ran = []
        out = io.StringIO()
        with mock.patch.object(web, "_night_analysis", side_effect=ValueError("broken")), \
                mock.patch.object(web, "watch") as folder, mock.patch.object(web, "heartbeat", side_effect=OSError("share gone")), \
                mock.patch.object(web, "_tidy_daily"), mock.patch.object(web, "_plays_snapshot_daily"), \
                mock.patch.object(web, "_backup_daily"), mock.patch.object(web, "other_instances", return_value=[]), \
                mock.patch.object(web, "_daily_refresh", side_effect=lambda: ran.append("daily")), \
                contextlib.redirect_stdout(out):
            folder.check.side_effect = RuntimeError("no")
            web._schedule()
        self.assertEqual(ran, ["daily"])
        self.assertIn("share gone", out.getvalue())

    def test_problems_in_the_background_are_said_once_a_day(self):
        web._said.clear()

        def broken():
            raise ValueError("does not work")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for _ in range(5):
                web._safe(broken)
        self.assertEqual(out.getvalue().count("does not work"), 1)


class NewMusicTest(unittest.TestCase):
    """The folder watch: a file counts as new only once – what its run could not finish must not get lost."""

    def setUp(self):
        for f in (watch.STATE_FILE, watch.FILES_FILE):
            f.unlink(missing_ok=True)
            self.addCleanup(f.unlink, missing_ok=True)
        self.addCleanup(env.clear_dir, env.MUSIC)
        cfg = base_config()
        cfg["settings"].update(watch={"enabled": True, "interval": 15}, analysis={"enabled": False}, opus={"enabled": True})
        config.save_config(cfg)
        self.cfg = cfg
        self.now = time.time()
        self.broken, self.runs = {}, []
        self.runner = self.new_runner()
        p = mock.patch.object(watch.time, "time", side_effect=lambda: self.now)
        p.start()
        self.addCleanup(p.stop)
        watch._save({"last": self.now - 1000, "checked": 0})
        watch.FILES_FILE.write_text(json.dumps({"v": 2, "dirs": {}}))

    def new_runner(self):
        """A real TaskRunner whose steps only note that they ran – or do what self.broken says."""
        runner = TaskRunner()
        for step in ("flac", "lyrics", "scan", "deezer"):
            def go(ctx, step=step, new_files=None, **_):
                self.runs.append(step)
                self.files = [Path(f).name for f in new_files]
                return self.broken[step]() if step in self.broken else True
            setattr(runner, f"_step_{step}", go)
        runner._langzeit = lambda opts: None
        return runner

    def add(self, name):
        path = env.MUSIC / "New" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def look(self, minutes=0):
        """One round of the schedule so many minutes later. -> steps that ran"""
        self.runs = []
        self.now += minutes * 60
        with contextlib.redirect_stdout(io.StringIO()) as out:
            watch.check(self.runner)
            if self.runner.thread:
                self.runner.thread.join(10)
        self.said = out.getvalue()
        return self.runs

    @staticmethod
    def away():
        raise RuntimeError("Navidrome not reachable")

    def test_all_went_well(self):
        self.add("a.flac")
        self.assertEqual(self.look(5), ["flac", "lyrics", "scan", "deezer"])
        self.assertNotIn("todo", watch.state())
        self.assertEqual(self.look(60), [])

    def test_navidrome_was_away(self):
        self.add("a.flac")
        self.broken = {"scan": self.away, "deezer": self.away}
        self.look(5)
        self.assertTrue(tasks.history(1)[0]["again"])
        self.assertEqual(self.look(10), [])
        self.broken = {}
        self.assertEqual(self.look(6), ["scan", "deezer"])       # from the step that failed on
        self.assertEqual(self.files, ["a.flac"])
        self.assertEqual(self.look(200), [])
        self.assertEqual(watch.state()["found"], 1)

    def test_the_lyrics_services_did_not_answer(self):
        self.add("a.flac")
        self.broken = {"lyrics": lambda: False}
        self.look(5)
        self.broken = {}
        self.assertEqual(self.look(16), ["lyrics", "scan", "deezer"])

    def test_gives_up_after_a_while(self):
        self.add("a.flac")
        self.broken = {"scan": self.away}
        self.assertEqual([bool(self.look(200)) for _ in range(6)], [True] * 4 + [False] * 2)
        self.assertNotIn("todo", watch.state())
        self.assertNotIn("again", tasks.history(1)[0])

    def test_restart_in_the_middle(self):
        self.add("a.flac")
        self.broken = {"lyrics": lambda: self.runner.cancel()}     # docker stop
        self.assertEqual(self.look(5), ["flac", "lyrics"])
        self.broken, self.runner = {}, self.new_runner()
        self.assertEqual(self.look(1), ["lyrics", "scan", "deezer"])
        self.assertEqual(self.look(60), [])

    def test_canceled_by_hand(self):
        self.add("a.flac")
        self.broken = {"lyrics": lambda: self.runner.cancel_by_hand()}
        self.look(5)
        self.broken, self.runner = {}, self.new_runner()
        self.assertEqual(self.look(60), [])

    def test_together_with_the_next_new_music(self):
        self.add("a.flac")
        self.broken = {"flac": lambda: False}
        self.look(5)
        self.add("b.flac")
        watch._change(last=self.now - 9999)                      # the clock of the test runs ahead of the files
        self.broken = {}
        with mock.patch.object(watch, "PAUSES", (99999,) * 3):   # the new file is noticed first
            self.assertEqual(self.look(20), ["flac", "lyrics", "scan", "deezer"])
        self.assertEqual(sorted(self.files), ["a.flac", "b.flac"])
        self.assertNotIn("todo", watch.state())

    def test_converted_or_deleted_in_the_meantime(self):
        one, two = self.add("a.flac"), self.add("b.flac")
        self.broken = {"scan": self.away}
        self.look(5)
        one.rename(one.with_suffix(".opus"))
        two.unlink()
        self.broken = {}
        self.assertEqual(self.look(16), ["scan", "deezer"])
        self.assertEqual(self.files, ["a.flac"])                 # the steps find the .opus themselves
        self.assertEqual(self.look(200), [])

    def test_a_damaged_note_does_not_block_the_watch(self):
        watch._change(todo={"files": "x"})
        self.add("a.flac")
        self.assertEqual(self.look(5), ["flac", "lyrics", "scan", "deezer"])

    def test_the_music_folder_is_not_mounted(self):
        known = {"v": 2, "dirs": {"": [1, [], ["Old"]], "Old": [1, [f"{k}.opus" for k in range(80)], []]}}
        watch.FILES_FILE.write_text(json.dumps(known))
        with self.assertRaises(RuntimeError):
            watch.check(self.runner)
        self.assertEqual(json.loads(watch.FILES_FILE.read_text()), known)      # nothing forgotten

    def test_the_storage_fails(self):
        self.add("a.flac")
        with mock.patch.object(watch.os, "scandir", side_effect=OSError(116, "Stale file handle")), self.assertRaises(OSError):
            watch.check(self.runner)
        self.assertEqual(self.look(5), ["flac", "lyrics", "scan", "deezer"])    # found the next time


class InternetGoneTest(unittest.TestCase):
    """The router restarts at night: services that cannot be asked have not said that they have nothing."""

    def covers(self, answer, albums=9):
        albumcover.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(albumcover.STATE_FILE.unlink, missing_ok=True)
        todo = [{"id": f"al{k}", "name": f"Album {k}", "artist": "Band", "folder": env.MUSIC, "mbz": None, "rg": None}
                for k in range(albums)]
        native = types.SimpleNamespace(_request=lambda *a: [])
        with mock.patch.object(navidrome, "native_session", return_value=native), mock.patch.object(albumcover.time, "sleep"), \
                mock.patch.object(config, "load_env", return_value={"NAV_URL": "http://x"}), \
                mock.patch.object(albumcover, "candidates", return_value=todo), \
                mock.patch.object(albumcover.urllib.request, "urlopen", side_effect=answer) as asked:
            return albumcover.run(base_config(), Library([]), log=lambda *_: None), asked.call_count

    def test_covers_stay_due(self):
        got, asked = self.covers(urllib.error.URLError("Name or service not known"))
        self.assertIn("problem", got)
        self.assertEqual((asked, albumcover.load_state()), (albumcover.GIVE_UP, {}))
        self.assertTrue(albumcover.due())                        # tonight again, not in a week

    def test_no_cover_is_still_an_answer(self):
        got, _ = self.covers(lambda *a, **k: contextlib.closing(io.BytesIO(b'{"data": []}')))
        self.assertNotIn("problem", got)
        self.assertEqual((got["notFound"], len(albumcover.load_state())), (9, 9))
        self.assertFalse(albumcover.due())

    def test_half_an_answer_from_deezer(self):
        class Half(io.BytesIO):
            def read(self, *a):
                raise http.client.IncompleteRead(b"{")
        answers = [Half(), io.BytesIO(b'{"data": [{"rank": 5}]}')]
        with mock.patch.object(deezer.urllib.request, "urlopen", side_effect=answers), mock.patch.object(deezer.time, "sleep"):
            self.assertEqual(deezer.DeezerClient()._get("x"), [{"rank": 5}])


class NotificationTest(unittest.TestCase):
    def test_only_the_outcome_is_worth_a_message(self):
        cfg = base_config()
        cfg["settings"]["notify"] = {"enabled": True, "topic": "x"}
        entry = {"name": "Process new music (1 file)", "results": {"scan": "fehler"}}
        with mock.patch.object(notify, "wants", return_value=True), mock.patch.object(notify, "deliver") as sent, \
                mock.patch.object(notify, "once", side_effect=lambda key, send: send()):
            notify.after_run({**entry, "again": True}, cfg)
            notify.after_run({**entry, "results": {"lyrics": "warnung"}, "again": True}, cfg)
            sent.assert_not_called()
            notify.after_run(entry, cfg)
            self.assertEqual(sent.call_count, 1)

    def test_new_music_is_reported_once(self):
        cfg = base_config()
        cfg["settings"]["notify"] = {"enabled": True, "topic": "x"}
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        entry = {"name": "Process new music (1 file)", "music": 4711, "results": {"lyrics": "warnung", "scan": "ok"}}
        with mock.patch.object(notify, "wants", return_value=True), mock.patch.object(notify, "deliver", return_value=True) as sent:
            notify.after_run({**entry, "again": True}, cfg)      # the music is there, only the lyrics follow
            notify.after_run({**entry, "results": {"lyrics": "ok", "scan": "ok"}}, cfg)
            self.assertEqual(sent.call_count, 1)


if __name__ == "__main__":
    unittest.main()

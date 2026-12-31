"""What goes wrong in the background and must not cost anything: the music folder is gone for a while, a tool is ended from
outside, Navidrome hiccups, the disk is full, one part of a run fails, the container is restarted in the middle of a
run. Temp folders and fakes, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import datetime as dt
import http.client
import http.server
import io
import itertools
import json
import os
import shutil
import socket
import threading
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app import albumcover, audio, backup, classify, config, deezer, fingerprint, lautstaerke, library, ml, navidrome, notify
from app import opus, playlists
from app import rueckblick, tasks, watch, web
from app import bandinfo, lastfm, lyrics, similar
from app.rules import BuildContext, Library
from app.tasks import TaskRunner
from tests.python.factory import base_config, song
from tests.python.test_ml import values, write_json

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


class ResultsNotReadableTest(AnalysisCase):
    def test_the_ai_results_cannot_be_read_for_a_moment(self):
        """Not run is not done: the night analysis tries the step again."""
        with mock.patch.object(ml, "available", return_value=(True, "")), \
                mock.patch.object(ml, "_load_for_run", side_effect=OSError(5, "Input/output error")):
            got = ml.run(self.cfg, songs_with_files(1), log=self.log)
        self.assertIn("Input/output error", got.get("problem", ""))

    def test_what_is_known_stays_until_they_can_be_read_again(self):
        """Kept in memory until the file changes: an error while reading must not empty it until the next change."""
        def fill(n):
            write_json(audio.STATE_FILE, {"songs": {f"o{k}": GOOD for k in range(n)}})
            write_json(ml.STATE_FILE, {"songs": {f"o{k}": {"m": values()} for k in range(n)}})
            write_json(similar.STATE_FILE, {"v": similar.VERSION, "dim": similar.DIM, "songs": {
                f"o{k}": similar.encode([1] * k + [-1] * (similar.DIM - k)) for k in range(n)}})

        def known():
            return len(audio.features()), len(ml.features()), similar.count()
        for cache in (audio._cache, ml._cache, similar._store):
            self.addCleanup(cache.update, pause=0.0)
        fill(2)
        self.assertEqual(known(), (2, 2, 2))
        fill(3)
        failing = OSError(24, "Too many open files")
        with mock.patch.object(audio, "read_text", side_effect=failing) as one, \
                mock.patch.object(ml, "read_text", side_effect=failing) as two, \
                mock.patch.object(similar, "read_text", side_effect=failing) as three:
            self.assertEqual([known(), known()], [(2, 2, 2)] * 2)
            self.assertEqual((one.call_count, two.call_count, three.call_count), (1, 1, 1))   # each try takes a second
        later = time.monotonic() + config.READ_AGAIN + 1
        with mock.patch.object(audio.time, "monotonic", return_value=later):
            self.assertEqual(known(), (3, 3, 3))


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
        self.addCleanup(tasks._unsaved.clear)

    def test_results_that_cannot_be_saved_are_reported(self):
        lib = songs_with_files(1, present=(0,))
        with mock.patch.object(audio, "analyse_file", return_value=dict(GOOD)), \
                mock.patch.object(audio, "write_atomic", side_effect=OSError(28, "No space left on device")):
            with contextlib.suppress(OSError):
                audio.run(self.cfg, lib, log=self.log)
        self.assertTrue([x for x in self.lines if "No space left" in x], self.lines)

    FULL = OSError(28, "No space left on device")

    def reported(self, got):
        self.assertIn("No space left on device", got["problem"])
        self.assertTrue([x for x in self.lines if x.startswith("⚠") and "No space left" in x], self.lines)
        self.lines.clear()

    def test_similar_bands_that_cannot_be_saved(self):
        """Asking the services on would be for nothing – the next run asks the same again."""
        names = [f"Band {k}" for k in range(150)]
        for mod in (bandinfo, lastfm):
            mod.STATE_FILE.unlink(missing_ok=True)
            self.addCleanup(mod.STATE_FILE.unlink, missing_ok=True)
        with mock.patch.object(bandinfo, "write_atomic", side_effect=self.FULL), \
                mock.patch.object(bandinfo, "_dz_find", return_value=None) as asked:
            got = bandinfo.refresh(names, ["deezer"], log=self.log, ids={})
        self.assertEqual((asked.call_count, got["later"]), (100, 50))
        self.reported(got)
        with mock.patch.object(lastfm, "write_atomic", side_effect=self.FULL), mock.patch.object(lastfm, "api_key", return_value="k"), \
                mock.patch.object(lastfm, "fetch_artist", return_value={"t": 1}) as asked:
            got = lastfm.refresh(names, log=self.log)
        self.assertEqual((asked.call_count, got["later"]), (100, 50))
        self.reported(got)

    def test_searched_lyrics_that_cannot_be_saved(self):
        class OneByOne:   # a pool without threads: the next song only when the one before is done
            __init__ = __exit__ = lambda self, *a, **k: None
            __enter__ = lambda self: self
            map = staticmethod(map)
        lyrics.STATE_FILE.unlink(missing_ok=True)
        lib = songs_with_files(300, present=range(300))
        with mock.patch.object(lyrics, "write_atomic", side_effect=self.FULL), \
                mock.patch.object(lyrics, "ThreadPoolExecutor", OneByOne), \
                mock.patch.object(lyrics, "lookup", return_value=(None, None)) as asked:
            got = lyrics.fetch(self.cfg, lib, log=self.log, budget=0)
        self.assertEqual((asked.call_count, got["notFound"], got["later"]), (250, 250, 50))
        self.reported(got)

    def test_loudness_ends_when_its_results_cannot_be_saved(self):
        """Values already written into the files would have to be measured again."""
        n = 6
        lib = songs_with_files(n, present=range(n))
        for k, s in enumerate(lib.songs):
            s["albumId"] = f"al{k}"
        clock = itertools.count(time.time(), 61)
        for error, written in ((self.FULL, 1), (None, n)):
            with self.subTest(error), mock.patch.object(lautstaerke, "available", return_value=(True, "")), \
                    mock.patch.object(lautstaerke, "measure", return_value=(-9.0, -1.0)), \
                    mock.patch.object(lautstaerke, "read_tags", return_value={}), \
                    mock.patch.object(lautstaerke, "_replace") as put:
                lautstaerke.save({"songs": {f"o{k}": {"path": f"Outage/{k}.opus", "l": -9.0, "p": -1.0, "d": 200,
                                                      "s": lautstaerke._stamp(env.MUSIC / "Outage" / f"{k}.opus")} for k in range(n)}})
                saved = []
                with mock.patch.object(lautstaerke, "save", side_effect=lambda data: saved.append(
                        sum("w" in e for e in data["songs"].values())) or error), \
                        mock.patch.object(lautstaerke.time, "time", side_effect=lambda: next(clock)):
                    got = lautstaerke.run(self.cfg, lib, log=self.log, budget=0)
            self.assertEqual((put.call_count, got["written"]), (written, written))
            self.assertEqual(saved[:written], list(range(1, written + 1)))   # noted while writing, not only at the end
            if error:
                self.reported(got)
        self.assertNotIn("problem", got)

    def analyse(self, bands=None, lastfm_got=None):
        """The result of the step with these answers of the similar bands."""
        lib = songs_with_files(1, present=(0,))
        runner = TaskRunner()
        self.cfg["settings"]["analysis"] = {"enabled": False, "classify": "off"}
        self.cfg["settings"]["loudness"] = {"enabled": False}
        config.save_config(self.cfg)
        with mock.patch.object(library.CACHE, "get", return_value=lib), \
                mock.patch.object(bandinfo, "sources", return_value=["deezer"] if bands else []), \
                mock.patch.object(bandinfo, "refresh", return_value=bands), \
                mock.patch.object(lastfm, "api_key", return_value="k" if lastfm_got else ""), \
                mock.patch.object(lastfm, "refresh", return_value=lastfm_got), \
                mock.patch.object(fingerprint, "enabled", return_value=False), mock.patch.object(runner, "_autowelten"):
            return runner._step_analyse({"summary": {}})

    def test_the_step_says_so(self):
        full = {"artists": 3, "later": 0, "problem": "No space left on device"}
        self.assertFalse(self.analyse(full))
        self.assertFalse(self.analyse({"artists": 3, "later": 0}, full))
        self.assertTrue(self.analyse({"artists": 3, "later": 0}, {"artists": 3, "later": 0}))
        runner = TaskRunner()
        with mock.patch.object(library.CACHE, "get"), mock.patch.object(lyrics, "run", return_value={"errors": 0, "problem": "x"}):
            self.assertFalse(runner._step_lyrics({"summary": {}}))

    def test_a_new_band_nothing_is_known_about(self):
        """After new music nothing else asks again soon: the step is not done until some source has answered about the band.
        A band already known does not hold it up, whatever its next check finds."""
        lib = songs_with_files(1, present=(0,))
        band = lib._main_artist(lib.songs[0])
        self.cfg["settings"]["analysis"] = {"enabled": False, "classify": "off"}
        self.cfg["settings"]["loudness"] = {"enabled": False}
        config.save_config(self.cfg)
        self.addCleanup(bandinfo.STATE_FILE.unlink, missing_ok=True)
        away, answers, month = bandinfo.BandError("no answer"), lambda _name: 5, 40 * 86400
        known = {"t": int(time.time()), "src": ["deezer"], "dz": 5, "deezer": []}
        new = [str(env.MUSIC / "Outage" / "0.opus")]
        for text, stored, deezer, files, done in (
                ("no source answers", None, away, new, False), ("Deezer knows it", None, answers, new, True),
                ("only ListenBrainz still missing", known, away, new, True),
                ("due again after a month", {**known, "t": known["t"] - month}, away, new, True),
                ("a regular run goes on with the next one", None, away, None, True)):
            with self.subTest(text), mock.patch.object(library.CACHE, "get", return_value=lib), \
                    mock.patch.object(bandinfo, "navidrome_ids", return_value={}), \
                    mock.patch.object(bandinfo, "_mb_find", side_effect=away), \
                    mock.patch.object(bandinfo, "_dz_find", side_effect=deezer), \
                    mock.patch.object(bandinfo, "_dz_similar", side_effect=away if stored else lambda _id: []), \
                    mock.patch.object(lastfm, "api_key", return_value=""), \
                    mock.patch.object(fingerprint, "enabled", return_value=False):
                bandinfo.save({"artists": {band: stored} if stored else {}})
                runner = TaskRunner()
                with mock.patch.object(runner, "_autowelten"):
                    self.assertEqual(runner._step_analyse({"summary": {}}, new_files=files), done)
                    if text == "no source answers":   # nor when the whole part failed
                        with mock.patch.object(bandinfo, "refresh", side_effect=OSError(24, "Too many open files")):
                            self.assertFalse(runner._step_analyse({"summary": {}}, new_files=files))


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


class ForeignScanTest(unittest.TestCase):
    """Navidrome is in the middle of a scan of its own: it may have passed the playlist folder already."""

    def scan(self, foreign, canceled=False, missing=(0,), **opts):
        """-> (what happened in which order, result of the step). foreign: Navidrome is scanning at first."""
        runner, events, missing = TaskRunner(), [], list(missing)

        class Nav:
            scanning = foreign

            def scan_status(self):
                return {"scanning": self.scanning, "count": 5}

            def start_scan(self, full=False):
                events.append(("start", full, self.scanning))
                self.scanning = True

            def wait_for_scan(self, log, stop):
                events.append("wait")
                self.scanning = canceled
                return not canceled
        config.save_config(base_config())
        with mock.patch.object(tasks, "admin_client", return_value=Nav()), mock.patch.object(tasks, "_extras_at", time.time()), \
                mock.patch.object(runner, "_build_ctx"), mock.patch.object(runner, "_refresh_covers"), \
                mock.patch.object(playlists, "sync_navidrome", side_effect=lambda *a, **k: {"missing": missing.pop(0)}), \
                mock.patch.object(notify, "for_persons"), mock.patch("app.selfcheck.run", return_value={"checked": 0, "problems": []}), \
                contextlib.redirect_stdout(io.StringIO()):
            return events, runner._step_scan({"summary": {}}, **opts)

    def test_the_own_scan_follows(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.assertEqual(self.scan(True, full_scan=full), (["wait", ("start", full, False), "wait"], True))
                self.assertEqual(self.scan(False, full_scan=full), ([("start", full, False), "wait"], True))

    def test_canceled_while_waiting(self):
        self.assertEqual(self.scan(True, canceled=True), (["wait"], False))

    def test_new_lyrics_are_read_in_although_the_first_scan_failed(self):
        """The run that brought them read lyrics in not long ago; the next try starts with the scan."""
        runner, looked = TaskRunner(), []
        config.save_config(base_config())
        with mock.patch.object(tasks, "admin_client"), mock.patch.object(tasks, "_extras_at", time.time()), \
                mock.patch.object(runner, "_scan", side_effect=[RuntimeError("Navidrome not reachable"), True, True]), \
                mock.patch.object(runner, "_build_ctx"), mock.patch.object(runner, "_refresh_covers"), \
                mock.patch.object(runner, "_autowelten"), \
                mock.patch.object(runner, "_lyrics_index", side_effect=lambda *a: looked.append(1)), \
                mock.patch.object(playlists, "sync_navidrome", return_value={"missing": 0}), \
                mock.patch.object(notify, "for_persons"), mock.patch("app.selfcheck.run", return_value={"checked": 0, "problems": []}), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                runner._step_scan({"summary": {}, "steps": ["lyrics", "scan"]})
            for expected in (1, 1):                              # once is enough
                runner._step_scan({"summary": {}, "steps": ["scan"]})
                self.assertEqual(len(looked), expected)

    def test_playlists_missing(self):
        self.assertEqual(self.scan(False, missing=(1, 0)), ([("start", False, False), "wait"] * 2, True))


class EmptyLibraryTest(unittest.TestCase):
    def test_no_empty_mixes(self):
        """Navidrome just started or its music folder is not mounted: it names no songs at all."""
        cfg = base_config()
        cfg["playlists"] = [{"id": "p1", "person": "familie", "welt": "kinder", "stil": "*", "status": "aktiv"}]
        config.save_config(cfg)
        self.addCleanup(env.clear_dir, env.MUSIC)
        self.addCleanup(playlists.MANAGED_FILE.unlink, missing_ok=True)
        playlists.MANAGED_FILE.unlink(missing_ok=True)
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

    def test_daily_refresh_canceled_while_it_is_paused_for_an_apply(self):
        """Its own entry in the history then only says that it was interrupted."""
        self.fresh_day()
        self.daily(20, 5, 30, results={"playlists": "ok", "deezer": "abgebrochen"})
        with mock.patch.object(web, "RUNNER") as runner, mock.patch.object(web, "AUTO"):
            runner.cancel_by_hand.return_value = [{"retry": True}]
            web.Handler.POST_ROUTES["/api/task/cancel"]({})
        self.assertEqual(self.daily(20, 12, results=self.OK), [])

    def test_daily_refresh_with_an_error_before_it_was_paused_for_an_apply(self):
        self.fresh_day()
        self.daily(20, 5, 30, results={"cover": "fehler", "playlists": "ok", "deezer": "abgebrochen"})
        with tasks.HISTORY_FILE.open("a") as f:                  # the rest of it, after the apply
            f.write(json.dumps({"start": "2026-12-20T05:33:00", "name": "Daily refresh (everything) (continued)",
                                "results": {"deezer": "ok"}}) + "\n")
        self.assertEqual(len(self.daily(20, 5, 46, results=self.OK)), 1)

    def test_daily_refresh_of_everything_does_not_repeat_what_went_well(self):
        """E.g. Deezer without any password: it can never work, and the other steps can take an hour each time."""
        def ran(*when, results):
            return tasks.history(1)[0]["steps"] if self.daily(*when, results=results) else None
        whole = list(tasks.PIPELINE)
        fine = dict.fromkeys(whole, "ok")
        for failed, again in (({"deezer": "fehler"}, ["deezer"]), ({"scan": "fehler", "deezer": "fehler"}, ["scan", "deezer"]),
                              ({"lyrics": "warnung", "analyse": "fehler"}, whole[3:]),
                              ({s: "abgebrochen" for s in whole[1:]}, whole[1:])):    # the container was restarted
            with self.subTest(again):
                self.fresh_day()
                config.update_config(lambda c: c["settings"].update(dailyMode="alles"))
                self.assertEqual(ran(20, 5, 30, results={**fine, **failed}), whole)
                self.assertEqual(ran(20, 5, 46, results={again[0]: "fehler"}), again)
                self.assertEqual(ran(20, 6, 2, results=dict.fromkeys(again, "ok")), again)
                self.assertIsNone(ran(20, 9, results=fine))
                self.assertEqual(ran(21, 5, 30, results=fine), whole)
        self.fresh_day()
        self.daily(20, 5, 30, results={"playlists": "fehler"})
        config.update_config(lambda c: c["settings"].update(dailyMode="alles"))       # changed in the meantime
        self.assertEqual(ran(20, 5, 46, results=fine), whole)
        self.fresh_day()
        config.update_config(lambda c: c["settings"].update(dailyMode="alles"))
        self.daily(20, 5, 30)                                                         # killed: nothing in the history
        self.assertEqual(ran(20, 5, 46, results=fine), whole)

    def test_daily_refresh_when_navidrome_is_away_all_day(self):
        self.fresh_day()
        tries = [again for minute in range(5 * 60 + 30, 24 * 60, 5)
                 for again in self.daily(20, minute // 60, minute % 60, results={"playlists": "fehler"})]
        self.assertEqual(tries, [True] * (web.DAILY_TRIES - 1) + [False])   # the last one is worth a message

    def whole_day(self, daily_at, scan, start=0, until=24 * 60):
        """The schedule from minute to minute, with a real runner. scan(n): what the scan of the n-th attempt does.
        -> (history of the day, messages sent)"""
        self.fresh_day(notify={"enabled": True, "topic": "x"})
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        notify.SENT_FILE.unlink(missing_ok=True)
        config.update_config(lambda c: c["settings"].update(dailyAt=daily_at))
        self.minute = start
        attempts, timers = [], []
        clock = type("Clock", (dt.datetime,), {"now": classmethod(
            lambda cls, tz=None: dt.datetime(2026, 12, 20) + dt.timedelta(minutes=self.minute))})
        fake = types.SimpleNamespace(datetime=clock, timedelta=dt.timedelta, date=dt.date)
        runner = TaskRunner()
        runner._langzeit = lambda opts: None
        runner._step_playlists = lambda ctx, **_: True
        runner._step_scan = lambda ctx, **_: scan(attempts.append(1) or len(attempts))
        auto = web.AutoApply()
        runner.applied = auto.ended
        with mock.patch.object(web, "dt", fake), mock.patch.object(tasks, "dt", fake), mock.patch.object(web, "RUNNER", runner), \
                mock.patch.object(auto, "schedule", side_effect=lambda *a, **k: timers.append(a) or True), \
                mock.patch.object(notify, "deliver", return_value=True) as sent, contextlib.redirect_stdout(io.StringIO()):
            while self.minute < until:
                web._daily_refresh()
                if runner.thread:
                    runner.thread.join(10)
                self.minute += 1
        return list(reversed(tasks.history(99))), sent.call_count

    @staticmethod
    def unreachable(_n):
        raise RuntimeError("Navidrome not reachable")

    def test_daily_refresh_that_fails_all_day_is_reported_once(self):
        for daily_at, start, attempts, last in (("05:30", 5, web.DAILY_TRIES, "12:15"), ("20:00", 19, 7, "23:45")):
            with self.subTest(daily_at):
                runs, sent = self.whole_day(daily_at, self.unreachable, start=start * 60)
                self.assertEqual((len(runs), runs[-1]["start"][11:16], sent), (attempts, last, 1))
                self.assertEqual([bool(e.get("again")) for e in runs], [True] * (attempts - 1) + [False])

    def test_daily_refresh_that_works_in_the_end_is_not_reported(self):
        runs, sent = self.whole_day("05:30", lambda n: n > 2 or self.unreachable(n), start=5 * 60, until=8 * 60)
        self.assertEqual((len(runs), sent), (3, 0))

    def test_daily_refresh_when_the_history_cannot_be_written(self):
        """What became of it is known all the same: one that went well does not start again."""
        self.addCleanup(tasks._unsaved.clear)
        real = Path.open

        def refused(path, mode="r", *a, **k):
            if path == tasks.HISTORY_FILE and mode == "a":
                raise PermissionError(13, "Permission denied")
            return real(path, mode, *a, **k)
        for scan, attempts in ((lambda n: True, 1), (self.unreachable, web.DAILY_TRIES)):
            tasks._unsaved.clear()
            with self.subTest(attempts), mock.patch.object(Path, "open", refused):
                self.assertEqual(len(self.whole_day("05:30", scan, start=5 * 60)[0]), attempts)
            self.assertFalse(tasks.HISTORY_FILE.exists())

    def test_daily_refresh_that_runs_past_midnight_is_reported(self):
        """There is no further attempt then: the next day has its own."""
        def until_one(n):
            self.minute = 25 * 60
            self.unreachable(n)
        runs, sent = self.whole_day("22:00", until_one, start=21 * 60)
        self.assertEqual((len(runs), sent), (1, 1))

    def test_daily_refresh_just_before_midnight(self):
        """Its attempts have an hour then."""
        runs, sent = self.whole_day("23:59", self.unreachable, start=23 * 60, until=30 * 60)
        self.assertEqual([e["start"][11:16] for e in runs], ["23:59", "00:14", "00:29", "00:44"])
        self.assertEqual(([bool(e.get("again")) for e in runs], sent), ([True] * 3 + [False], 1))
        self.assertEqual(json.loads(web.DAILY_FILE.read_text())["date"], "2026-12-20")

    def test_midnight_does_not_swallow_the_daily_jobs(self):
        """23:59, and the play counts take until the next day."""
        self.fresh_day(backup={"enabled": True, "dir": str(env.ROOT / "evening")})
        self.addCleanup(shutil.rmtree, env.ROOT / "evening", ignore_errors=True)
        self.addCleanup(web._plays_day.update, date=None, at=0.0)
        config.update_config(lambda c: c["settings"].update(dailyAt="23:59"))
        done = []

        def move(seconds):
            self.now += dt.timedelta(seconds=seconds)
        clock = type("Clock", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: self.now)})
        fake = types.SimpleNamespace(datetime=clock, timedelta=dt.timedelta, date=dt.date)
        with mock.patch.object(web, "dt", fake), mock.patch.object(backup, "dt", fake), \
                mock.patch.object(web, "RUNNER") as runner, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(web, "_daily_outcome", return_value="ok"), \
                mock.patch.object(rueckblick, "snapshot_all", side_effect=lambda: move(20) or done.append("plays") or {"anna": 1}):
            runner.busy.return_value = False
            runner.start.side_effect = lambda *a, **k: done.append("refresh")
            for day in (20, 21, 22):
                done.clear()
                for hours in (12, 23.98, 23.998, 24.02, 24.5):   # 23.998: seven seconds before midnight
                    self.now = dt.datetime(2026, 12, day) + dt.timedelta(hours=hours)
                    for job in (web._plays_snapshot_daily, web._backup_daily, web._daily_refresh):
                        job()
                with self.subTest(day):
                    self.assertEqual(done, ["plays", "refresh"])
                    names = [x["name"] for x in backup.items(config.load_config())]
                    self.assertIn(f"2026-12-{day + 1}_0000", names[0])
                    self.assertEqual(len(names), day - 19)

    def test_a_missed_daily_refresh_is_made_up_for(self):
        """The NAS was off in the evening: in the morning at the next start, not only in the evening again."""
        self.fresh_day()
        config.update_config(lambda c: c["settings"].update(dailyAt="22:00"))
        self.assertEqual(self.daily(19, 9, results=self.OK), [])                # a new installation waits for its time
        self.assertEqual(self.daily(19, 22, results=self.OK), [True])
        self.assertEqual(self.daily(20, 21, results=self.OK), [])
        self.assertEqual(self.daily(21, 9, results=self.OK), [True])            # off in the evening of the 20th
        self.assertEqual(self.daily(21, 12, results=self.OK), [])
        self.assertEqual(self.daily(21, 22, 1, results=self.OK), [True])
        self.assertEqual(self.daily(25, 9, results=self.OK), [True])            # away for days: once
        self.assertEqual(self.daily(25, 10, results=self.OK), [])

    def test_the_time_of_the_daily_refresh_is_moved(self):
        self.fresh_day()
        self.assertEqual(self.daily(20, 5, 30, results=self.OK), [True])
        config.update_config(lambda c: c["settings"].update(dailyAt="22:00"))   # to later on the same day: it was there already
        self.assertEqual(self.daily(20, 12, results=self.OK) + self.daily(20, 23, results=self.OK), [])
        self.assertEqual(self.daily(21, 22, results=self.OK), [True])
        config.update_config(lambda c: c["settings"].update(dailyAt="05:30"))
        self.assertEqual(self.daily(21, 23, results=self.OK), [])
        self.assertEqual(self.daily(22, 5, 30, results=self.OK), [True])

    def test_everything_always_renews_the_mixes(self):
        """“Update everything” may leave out the playlists – the daily refresh still changes the mixes and seasons."""
        self.fresh_day(pipeline=["deezer", "flac"])
        config.update_config(lambda c: c["settings"].update(dailyMode="alles"))
        self.daily(20, 5, 30, results=self.OK)
        self.assertEqual(tasks.history(1)[0]["steps"], ["flac", "playlists", "scan", "deezer"])

    def test_the_night_the_clocks_go_back(self):
        """02:30 comes twice: the later run stays the later one."""
        self.fresh_day()
        with tasks.HISTORY_FILE.open("a") as f:
            for at_, start in ((1793000000, "2026-10-25T02:40:00"), (1793001800, "2026-10-25T02:10:00")):
                f.write(json.dumps({"at": at_, "start": start, "name": "x", "steps": [], "results": {}}) + "\n")
        self.assertEqual([e["start"][11:16] for e in tasks.history()], ["02:10", "02:40"])
        self.assertEqual(tasks.started_at({"start": "nonsense"}), 0)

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
                mock.patch.object(web, "_connected", return_value=True), contextlib.redirect_stdout(out):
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
        self.addCleanup(watch._unsaved.clear)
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
        ran = [bool(self.look(200)) for _ in range(4)]
        self.assertNotIn("again", tasks.history(1)[0])           # worth a message now
        ran += [bool(self.look(24 * 60 + 1)) for _ in range(9)]
        self.assertEqual(ran, [True] * 11 + [False] * 2)         # then once a day for a week
        self.assertEqual([bool(e.get("again")) for e in tasks.history(8)], [False] + [True] * 6 + [False])
        self.assertNotIn("todo", watch.state())

    def test_auto_apply_does_not_silence_what_it_does_not_do_again(self):
        """Deezer never works, and for hours the playlists cannot be written either: auto-apply tries those two steps again, so
        they are its message – Deezer is the one of the folder watch, after the quick tries."""
        self.cfg["settings"].update(analysis={"enabled": True}, notify={"enabled": True, "topic": "x"})
        config.save_config(self.cfg)
        notify.SENT_FILE.unlink(missing_ok=True)
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        self.runner._step_analyse = lambda ctx, **_: True
        self.runner._step_playlists = lambda ctx, **_: self.away()
        self.broken = {"deezer": self.away}
        auto = web.AutoApply()
        self.runner.applied = auto.ended
        self.add("a.flac")
        said = []
        with mock.patch.object(auto, "schedule", return_value=True), \
                mock.patch.object(notify, "deliver", side_effect=lambda make, *a, **k: said.append(make()[1]) or True):
            for tries in range(1, 5):
                self.look(200)
                self.assertEqual(tasks.history(1)[0]["results"]["playlists"], "fehler")
                self.assertTrue(tasks.history(1)[0]["again"])
                self.assertEqual(said, ["Errors in: Deezer rating"] if tries == 4 else [])

    def test_a_service_was_away_for_hours(self):
        """Longer than the quick tries last – the daily refresh does not search lyrics, so the watch has to."""
        self.add("a.flac")
        up = self.now + 7 * 3600
        self.broken = {"lyrics": lambda: self.now > up}
        tries = [self.now for _ in range(3 * 24 * 6) if "lyrics" in self.look(10)]
        self.assertEqual(len(tries), 5)
        self.assertEqual(round((tries[-1] - tries[-2]) / 3600), 24)
        self.assertNotIn("todo", watch.state())

    def test_what_can_never_be_done_does_not_come_along_for_good(self):
        """A file that cannot be converted, and new albums every other day."""
        self.add("broken.flac")
        self.broken = {"flac": lambda: "broken.flac" not in self.files}
        self.look(5)
        together = []
        for day in range(1, 8):
            for _ in range(2):
                self.look(24 * 60)
            self.add(f"{day}.flac")
            watch._change(last=self.now - 9e6, checked=0)        # the clock of the test runs ahead of the files
            self.look()
            together.append("broken.flac" in self.files)
        self.assertEqual(together, [True] * 3 + [False] * 4)
        self.assertNotIn("todo", watch.state())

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

    def test_canceled_by_hand_after_an_error(self):
        self.add("a.flac")
        self.broken = {"scan": self.away, "deezer": lambda: self.runner.cancel_by_hand()}
        self.look(5)
        self.assertNotIn("again", tasks.history(1)[0])           # no further try follows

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

    def test_converted_and_then_together_with_the_next_new_music(self):
        one = self.add("a.flac")
        self.broken = {"lyrics": lambda: False}
        self.look(5)
        one.rename(one.with_suffix(".opus"))
        opus.RECENT[str(one.with_suffix(".opus"))] = self.now
        self.addCleanup(opus.RECENT.clear)
        self.add("b.flac")
        watch._change(last=self.now - 9999)                      # the clock of the test runs ahead of the files
        self.broken = {}
        with mock.patch.object(watch, "PAUSES", (99999,) * 3):   # the new file is noticed first
            self.look(20)
        self.assertEqual(sorted(self.files), ["a.opus", "b.flac"])

    def test_not_mounted_at_the_next_try(self):
        """The container starts before the share is mounted: what was not finished waits for it."""
        away = env.BASE / "Music-away"
        for what, others in (("folder missing", 60), ("empty mount point", 60), ("empty mount point", 3)):
            with self.subTest(what, others=others):
                env.clear_dir(env.MUSIC)
                for k in range(others):
                    self.add(f"{k:02d}.opus")
                os.utime(env.MUSIC / "New", (1, 1))              # so that the next file surely changes it
                watch._change(last=1, todo=None)                 # the clock of the test runs ahead of the files
                self.broken = {}
                self.look(20)
                self.add("a.flac")
                watch._change(last=1)
                self.broken = {"flac": lambda: self.runner.cancel()}   # docker stop
                self.assertEqual(self.look(20), ["flac"])
                self.broken, self.runner = {}, self.new_runner()
                env.MUSIC.rename(away)
                try:
                    if what == "empty mount point":
                        env.PLAYLISTS.mkdir(parents=True)        # Tuttiphon's own folder may be there already
                    for minutes in (1, 16, 60):
                        with contextlib.suppress(RuntimeError):  # “The music folder is empty …”
                            self.assertEqual(self.look(minutes), [])
                        self.assertIn("todo", watch.state())
                finally:
                    if env.MUSIC.exists():
                        env.PLAYLISTS.rmdir()
                        env.MUSIC.rmdir()
                    away.rename(env.MUSIC)
                self.assertEqual(self.look(1), ["flac", "lyrics", "scan", "deezer"])
                self.assertEqual(self.files, ["a.flac"])
                self.assertNotIn("todo", watch.state())

    def test_deleted_before_the_next_try(self):
        self.add("a.opus")
        self.look(5)
        new = self.add("b.flac")
        watch._change(last=self.now - 9999)
        self.broken = {"scan": self.away}
        self.look(20)
        self.assertIn("todo", watch.state())
        new.unlink()
        self.assertEqual(self.look(20), [])
        self.assertNotIn("todo", watch.state())

    def test_a_file_name_that_is_not_utf8(self):
        """E.g. from an old archive: noted like any other – not new again every minute, and nothing else gets lost."""
        folder = env.MUSIC / "New"
        folder.mkdir()
        odd = os.path.join(os.fsencode(folder), b"Bj\xf6rk.flac")
        try:
            open(odd, "wb").close()
        except OSError:
            self.skipTest("this file system only takes UTF-8")
        self.assertEqual(self.look(5), ["flac", "lyrics", "scan", "deezer"])
        self.assertIn("New/" + os.fsdecode(b"Bj\xf6rk.flac"), watch._known())
        for minutes in (1, 16):
            self.assertEqual(self.look(minutes), [])
        watch.FILES_FILE.unlink()                                # it was there before the watch was turned on
        self.assertEqual(self.look(20), [])
        self.add("b.flac")
        watch._change(last=self.now - 9999)
        self.assertEqual(self.look(20), ["flac", "lyrics", "scan", "deezer"])
        self.assertEqual(self.files, ["b.flac"])

    def test_disk_full(self):
        """What the watch has seen cannot be written: the same music is not new again every minute."""
        config.update_config(lambda c: c["settings"].update(notify={"enabled": True, "topic": "x"}))
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        self.add("a.flac")
        with mock.patch.object(watch, "write_atomic", side_effect=OSError(28, "No space left on device")), \
                mock.patch.object(notify, "deliver", return_value=True) as sent:
            runs = [self.look(1) for _ in range(60)]
        self.assertEqual([r for r in runs if r], [["flac", "lyrics", "scan", "deezer"]])
        self.assertEqual(sent.call_count, 1)
        self.assertEqual(self.look(20), [])                      # there is space again: both files are up to date
        self.assertEqual(watch._unsaved, {})
        self.assertEqual(json.loads(watch.STATE_FILE.read_text())["checked"], self.now)
        self.assertIn("a.flac", watch.FILES_FILE.read_text())

    def test_new_tags_do_not_make_an_old_song_new(self):
        song_file = self.add("a.opus")
        self.look(5)
        os.utime(song_file.parent, (1, 1))                       # so that the change is seen
        with mock.patch.object(watch, "SETTLE", 10 ** 6):        # changed just now, at this look
            self.assertEqual(self.look(20), [])
        watch._change(last=self.now - 9999)                      # the clock of the test runs ahead of the files
        self.assertEqual(self.look(20), [])

    def test_the_clock_was_wrong_for_a_while(self):
        """Ahead by years while the server started: what the watch noted then must not keep it quiet until that date."""
        self.add("a.flac")
        self.broken = {"scan": self.away}
        real, self.now = self.now, self.now + 10 * 365 * 86400
        self.assertTrue(self.look())
        self.now, self.broken = real, {}
        self.assertEqual(self.look(20), ["scan", "deezer"])      # the next try does not wait ten years either
        watch._change(last=real + 3e8, checked=real + 3e8)
        self.add("b.flac")
        self.assertEqual(self.look(5), ["flac", "lyrics", "scan", "deezer"])
        self.assertEqual(self.files, ["b.flac"])
        self.assertEqual(watch.state()["checked"], self.now)
        self.assertEqual(self.look(20), [])

    def test_the_clock_is_behind_for_a_while(self):
        """No battery, no network yet: 1970. Nothing the watch knows gets lost."""
        self.add("a.flac")
        self.look(5)
        real, self.now = self.now, 86400
        self.add("b.flac")
        self.assertEqual(self.look(), [])                        # as good as still being written
        self.now = real
        self.assertEqual(self.look(20), ["flac", "lyrics", "scan", "deezer"])
        self.assertEqual(self.files, ["b.flac"])

    # ---- folders moved as a whole: the files in them keep their times

    def library(self):
        """Three bands the watch knows, and a finished album outside. Everything is older than the last look."""
        inbox = env.BASE / "Inbox"
        self.addCleanup(shutil.rmtree, inbox, ignore_errors=True)
        files = [env.MUSIC / band / "First" / f"{band} {n}.opus" for band in ("A", "B", "C") for n in (1, 2)]
        new = [inbox / "Album" / "CD1" / "1.flac", inbox / "Album" / "CD2" / "2.flac"]
        for f in files + new:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        self.look(5)
        self.seen = max(os.stat(f).st_ctime for f in (*new, *env.MUSIC.rglob("*"))) + 0.001
        watch._change(last=self.seen + 5)                        # it looks 5 seconds further back
        return inbox / "Album"

    def move(self, src, dst):
        src.rename(dst)
        while os.stat(dst).st_ctime <= self.seen:                # the clock of the file system is coarse
            dst.rename(src)
            src.rename(dst)

    def test_an_album_folder_moved_here(self):
        self.move(self.library(), env.MUSIC / "A" / "Album")
        self.assertEqual(self.look(20), ["flac", "lyrics", "scan", "deezer"])
        self.assertEqual(sorted(self.files), ["1.flac", "2.flac"])
        self.assertEqual(self.look(20), [])

    def test_a_folder_renamed_in_the_library(self):
        album = self.library()
        self.move(env.MUSIC / "B", env.MUSIC / "Band B")
        self.move(env.MUSIC / "C" / "First", env.MUSIC / "A" / "Second")
        self.assertEqual(self.look(20), [])
        self.assertIn("Band B/First/B 1.opus", watch._known())
        self.seen = max(os.stat(f).st_ctime for f in env.MUSIC.rglob("*")) + 0.001
        watch._change(last=self.seen + 5)
        self.move(env.MUSIC / "Band B", env.MUSIC / "B")         # both at the same time
        self.move(album, env.MUSIC / "B" / "Album")
        self.look(20)
        self.assertEqual(sorted(self.files), ["1.flac", "2.flac"])

    def test_a_folder_not_readable_for_a_moment(self):
        self.library()
        real = os.stat

        def stat(path, *a, **k):
            if str(path).startswith(str(env.MUSIC / "B")):
                raise PermissionError(13, "Permission denied")
            return real(path, *a, **k)
        with mock.patch.object(watch.os, "stat", stat):
            self.assertEqual(self.look(20), [])
        self.assertNotIn("B/First/B 1.opus", watch._known())
        watch._change(last=self.seen + 5)
        self.assertEqual(self.look(20), [])
        self.assertIn("B/First/B 1.opus", watch._known())

    # ---- files Tuttiphon itself has made

    def converted(self, n):
        """n files made by a conversion that took n hours."""
        self.addCleanup(opus.RECENT.clear)
        self.now += n * 3600
        for k in range(n):
            opus.RECENT[str(self.add(f"{k}.opus"))] = self.now - k * 3600 - 60

    def test_a_conversion_that_took_longer_than_a_day(self):
        self.converted(30)
        watch._change(last=self.now - 31 * 3600 - 9999)
        with mock.patch.object(watch, "write_atomic", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.look(3), [])
        self.assertEqual(len(opus.RECENT), 30)                   # not noted yet
        self.assertEqual(self.look(20), [])
        self.assertEqual((len(watch._known()), len(opus.RECENT)), (30, 24))
        self.assertEqual(self.look(20), [])

    def test_a_restart_after_a_conversion(self):
        """The originals were known: what came of them is no new music, although nobody remembers converting them."""
        config.update_config(lambda c: c["settings"]["watch"].update(convert=False))
        songs = [self.add(n) for n in ("a.flac", "b.FLAC", "c.wav")]
        self.look(5)
        for f in songs[:2]:
            f.rename(f.with_suffix(".opus"))
        self.add("c.m4a")                                        # its original is kept
        watch._change(last=self.now - 9999)                      # the clock of the test runs ahead of the files
        self.assertEqual(self.look(20), [])
        self.assertLessEqual({"New/a.opus", "New/b.opus", "New/c.m4a"}, watch._known())
        self.add("d.opus")
        watch._change(last=self.now - 9999)
        self.look(20)
        self.assertEqual(self.files, ["d.opus"])

    def test_a_conversion_of_a_large_library(self):
        self.addCleanup(opus.RECENT.clear)
        opus.RECENT.clear()
        opus.RECENT.update({f"/x/{k}.opus": self.now - 90000 for k in range(2001)})
        tmp = self.add("a.part")
        opus._place(tmp, tmp.with_suffix(".opus"), None)
        self.assertEqual(len(opus.RECENT), 2002)                 # the watch has not looked yet
        config.update_config(lambda c: c["settings"]["watch"].update(enabled=False))
        self.look()                                              # without the watch nobody needs them
        self.assertEqual(len(opus.RECENT), 1)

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
        self.assertFalse(albumcover.due(days=30))                # … with a date that fits into a backup (ZIP: from 1980 on)

    def test_covers_for_folders_that_are_read_only(self):
        """It ends after a few and says why – these albums come last from then on."""
        real = albumcover.write_atomic

        def write(path, *a):
            if path.name.startswith("cover."):
                raise PermissionError(13, "Permission denied", str(path))
            real(path, *a)
        with mock.patch.object(albumcover, "find", return_value=(b"image", ".jpg", "Deezer")) as asked, \
                mock.patch.object(albumcover, "write_atomic", side_effect=write):
            got, _asked = self.covers(None)
        self.assertEqual((got["saved"], asked.call_count), (0, albumcover.GIVE_UP))
        self.assertIn("Permission denied", str(got["problem"]))
        self.assertEqual({tuple(e) for e in albumcover.load_state().values()}, {("w",)})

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

    def test_new_music_is_reported_although_another_step_keeps_failing(self):
        """E.g. the archive folder is missing all day: the songs are in Navidrome since the first try."""
        cfg = base_config()
        cfg["settings"]["notify"] = {"enabled": True, "topic": "x"}
        notify.SENT_FILE.unlink(missing_ok=True)
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)

        def titles(*runs, music):
            said = []
            with mock.patch.object(notify, "wants", return_value=True), \
                    mock.patch.object(notify, "deliver", side_effect=lambda make, *a, **k: said.append(make()[0]) or True):
                for results, again in runs:
                    notify.after_run({"name": "Process new music (1 file)", "music": music, "results": results, "again": again}, cfg)
            return said
        arrived, failed = "Tuttiphon: New music has arrived", "Tuttiphon: Process new music (1 file) failed"
        flac = {"flac": "fehler", "scan": "ok", "playlists": "ok", "deezer": "ok"}
        self.assertEqual(titles((flac, True), (flac, True), (flac, False), music=1), [arrived, failed])
        self.assertEqual(titles(({"scan": "ok", "deezer": "abgebrochen"}, False), ({"deezer": "ok"}, False), music=2), [arrived])
        self.assertEqual(titles(({"scan": "ok", "playlists": "fehler"}, True), music=3), [])   # they are not up to date


if __name__ == "__main__":
    unittest.main()

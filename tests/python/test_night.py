"""The night analysis after a restart in the middle of the night (app/night.py, web._night_analysis()): what is over does
not start again, what was interrupted carries on, a run canceled by hand stays canceled. Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import threading
import time
import types
import unittest
from unittest import mock

from app import albumcover, audio, config, fingerprint, lautstaerke, ml, night, tasks, watch, web
from app.rules import Library
from app.tasks import TaskRunner
from tests.python.factory import base_config


def at(day, hour, minute=0):
    """The module dt of web.py with a fixed time (December 2026)."""
    now = dt.datetime(2026, 12, day, hour, minute)
    clock = type("Clock", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: now)})
    return types.SimpleNamespace(datetime=clock, timedelta=dt.timedelta, date=dt.date)


def restart():
    night._state.update(data=None, mine=None, asked=())


class NightTest(unittest.TestCase):
    def setUp(self):
        night.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(night.STATE_FILE.unlink, missing_ok=True)
        restart()
        self.addCleanup(restart)
        cfg = base_config()
        cfg["settings"].update(analysis={"night": {"enabled": True, "from": "22:00", "to": "05:00"}},
                               deezer={"users": ["anna"]}, dailyAt="05:30")
        config.save_config(cfg)
        self.open = {"analyse": 1, "cover": False}
        self.runs = []
        self.now = 0
        self.result = {}   # step -> what it does instead of finishing
        for p in (mock.patch.object(web.CACHE, "get", return_value=Library([])),
                  mock.patch.object(audio, "pending", side_effect=lambda *a: self.open["analyse"]),
                  mock.patch.object(ml, "pending", return_value=0),
                  mock.patch.object(lautstaerke, "pending", return_value=0),
                  mock.patch.object(fingerprint, "pending", return_value=0),
                  mock.patch.object(albumcover, "due", side_effect=lambda: self.open["cover"]),
                  mock.patch.object(web, "user_password", return_value="x"),
                  mock.patch.object(web, "RUNNER", self.runner())):
            p.start()
            self.addCleanup(p.stop)

    def runner(self):
        """A real TaskRunner whose steps only note that they ran."""
        runner = TaskRunner()
        for step in ("cover", "deezer", "analyse"):
            def go(ctx, step=step, **_):
                self.runs.append(step)
                if step in self.result:
                    self.result[step]()
            setattr(runner, f"_step_{step}", go)
        runner._langzeit = lambda opts: None
        return runner

    def look(self, *when):
        """One round of the schedule at this time. -> steps that ran"""
        self.runs = []
        with mock.patch.object(web, "dt", at(*when)):
            web._night_analysis()
        if web.RUNNER.thread:
            web.RUNNER.thread.join(10)
        return self.runs

    def new_process(self):
        restart()
        web.RUNNER = self.runner()   # patched in setUp – the clean-up puts the real one back

    def test_once_per_night_also_after_a_restart(self):
        self.assertEqual(self.look(20, 22), ["deezer", "analyse"])
        self.assertEqual(self.look(20, 22, 30), [])
        self.new_process()                                       # the container was restarted at 02:00
        self.assertEqual(self.look(21, 2, 1), [])
        self.assertEqual(self.look(21, 22), ["deezer", "analyse"])   # the next night

    def test_an_interrupted_analysis_carries_on(self):
        self.result["analyse"] = lambda: web.RUNNER.cancel()     # docker stop during the analysis
        self.assertEqual(self.look(20, 22), ["deezer", "analyse"])
        self.assertEqual(self.look(20, 22, 30), [])              # the same process: nothing starts by itself
        self.new_process()
        self.result.clear()
        self.assertEqual(self.look(21, 2, 1), ["analyse"])       # Deezer had been over
        self.new_process()
        self.assertEqual(self.look(21, 3), [])

    def test_the_stop_makes_the_step_fail(self):
        def killed():
            web.RUNNER.cancel()
            raise OSError("ffmpeg was ended")
        self.result["analyse"] = killed
        self.look(20, 22)
        self.new_process()
        self.result.clear()
        self.assertEqual(self.look(21, 2, 1), ["analyse"])

    def test_nothing_left_to_analyze_after_the_restart(self):
        self.result["analyse"] = lambda: web.RUNNER.cancel()
        self.look(20, 22)
        self.new_process()
        self.open["analyse"] = 0
        self.assertEqual(self.look(21, 2, 1), [])
        self.open["analyse"] = 5
        self.assertEqual(self.look(21, 2, 2), [])                # the night counts as done

    def test_canceled_by_hand_stays_canceled(self):
        self.result["deezer"] = lambda: web.RUNNER.cancel_by_hand()
        self.assertEqual(self.look(20, 22), ["deezer"])
        self.new_process()
        self.result.clear()
        self.assertEqual(self.look(21, 2, 1), [])

    def later(self, seconds):
        """The clock of night.py runs ahead by this many seconds."""
        p = mock.patch.object(night.time, "time", return_value=self.now + seconds)
        p.start()
        self.addCleanup(p.stop)

    def broken(self):
        raise RuntimeError("Navidrome not reachable")

    def test_a_failed_step_gets_another_try_the_same_night(self):
        self.now = dt.datetime(2026, 12, 20, 22).timestamp()
        self.later(0)
        self.result["deezer"] = self.broken
        self.assertEqual(self.look(20, 22), ["deezer", "analyse"])
        self.assertEqual(self.look(20, 22, 5), [])               # not right away
        self.later(660)
        self.assertEqual(self.look(20, 22, 11), ["deezer"])      # only what failed
        self.assertTrue(tasks.history(1)[0]["again"])
        self.new_process()                                       # the pause also counts after a restart
        self.assertEqual(self.look(20, 22, 12), [])
        self.result.clear()
        self.later(660 + 1260)
        self.assertEqual(self.look(20, 22, 32), ["deezer"])
        self.assertNotIn("again", tasks.history(1)[0])
        self.later(20000)
        self.assertEqual(self.look(21, 3), [])

    def test_not_endlessly_and_only_until_the_end_of_the_night(self):
        self.now = dt.datetime(2026, 12, 20, 22).timestamp()
        self.later(0)
        self.result.update(deezer=self.broken, analyse=self.broken)
        self.look(20, 22)
        tries = 1
        for minutes in range(10, 400, 10):
            self.later(minutes * 60)
            tries += self.look(20 + (22 * 60 + minutes) // 1440, (22 + minutes // 60) % 24, minutes % 60) == ["deezer", "analyse"]
        self.assertEqual(tries, 1 + len(night.PAUSES))
        self.new_process()
        self.assertEqual(self.look(21, 4, 40), [])
        self.now = dt.datetime(2026, 12, 21, 22).timestamp()     # the next night all of it
        self.later(0)
        self.assertEqual(self.look(21, 22), ["deezer", "analyse"])
        night.close()
        end = dt.datetime(2026, 12, 22, 5).timestamp()
        night.begin("x", ["deezer"])
        self.later(6.9 * 3600)                                   # 04:54: the window closes before the next try
        self.assertIsNone(night.failed("deezer", end))
        self.assertEqual(night._data()["left"], [])

    def test_a_failure_is_reported_when_the_analysis_takes_the_rest_of_the_night(self):
        self.now = dt.datetime(2026, 12, 20, 22).timestamp()
        self.later(0)
        self.result["deezer"] = self.broken
        self.look(20, 22)
        self.assertTrue(tasks.history(1)[0]["again"])            # the analysis was done soon: there is time for another try
        self.now = dt.datetime(2026, 12, 21, 22).timestamp()
        self.later(0)
        self.result["analyse"] = lambda: self.later(7 * 3600)    # a backlog: it works until the window closes at 05:00
        self.look(21, 22)
        self.assertEqual(tasks.history(1)[0]["results"], {"deezer": "fehler", "analyse": "ok"})
        self.assertNotIn("again", tasks.history(1)[0])           # so this is the outcome – and worth a message

    def test_a_last_failure_is_reported_although_another_step_gets_a_try(self):
        """Shortly before the window closes: Deezer's pause is over, the analysis would have to wait for its own."""
        self.now = dt.datetime(2026, 12, 20, 22).timestamp()
        self.later(0)

        def late():
            self.later((6 * 60 + 45) * 60)                       # 04:45
            self.broken()
        self.result.update(deezer=self.broken, analyse=late)
        with mock.patch("app.notify.after_run") as reported:
            self.look(20, 22)
        entry = reported.call_args[0][0]
        self.assertEqual((entry["again"], entry["final"]), (True, ["analyse"]))

    def test_no_try_is_announced_that_the_schedule_would_not_start(self):
        """With less than ten minutes left nothing starts any more."""
        self.now = dt.datetime(2026, 12, 22, 5).timestamp()
        for before, comes in ((22 * 60, True), (17 * 60, False)):   # the first pause takes ten minutes
            night.begin(str(before), ["deezer"])
            self.later(-before)
            self.assertEqual(night.failed("deezer", self.now) is not None, comes)

    def test_an_incomplete_analysis_counts_as_failed(self):
        self.now = dt.datetime(2026, 12, 20, 22).timestamp()
        self.later(0)
        web.RUNNER._step_analyse = lambda ctx, **_: self.runs.append("analyse") or False
        self.assertEqual(self.look(20, 22), ["deezer", "analyse"])
        self.later(660)
        self.assertEqual(self.look(20, 22, 11), ["analyse"])

    def test_nothing_to_do_and_damaged_file(self):
        self.open["analyse"] = 0
        with mock.patch.object(web, "user_password", return_value=None):
            self.assertEqual(self.look(20, 22), [])
        self.new_process()
        self.assertEqual(self.look(21, 2, 1), [])                # looked once this night, also across the restart
        night.STATE_FILE.write_text("{broken", encoding="utf-8")
        self.new_process()
        self.assertEqual(self.look(21, 2, 2), ["deezer"])        # not known: like the first time


class CancelDuringPauseTest(unittest.TestCase):
    """The night analysis pauses briefly for an apply. “Cancel” at that moment means all of it."""
    END = "2026-12-21T05:00:00"

    def setUp(self):
        config.save_config(base_config())
        for f in (night.STATE_FILE, watch.STATE_FILE, tasks.HISTORY_FILE):
            f.unlink(missing_ok=True)
            self.addCleanup(f.unlink, missing_ok=True)
        restart()
        self.addCleanup(restart)
        self.runner = runner = TaskRunner()
        runner._langzeit = lambda opts: None
        self.at_work = {s: threading.Semaphore(0) for s in ("analyse", "playlists", "scan")}
        self.go_on = threading.Event()   # the apply may get to its end
        for step in self.at_work:
            def go(ctx, step=step, **_):
                self.at_work[step].release()
                while not runner.stop.wait(0.005) and not (step != "analyse" and self.go_on.is_set()):
                    pass
            setattr(runner, f"_step_{step}", go)

    def start(self, **opts):
        self.runner.start(["analyse"], name="Sound analysis (at night)", **opts)
        self.reached("analyse")

    def reached(self, step):
        self.assertTrue(self.at_work[step].acquire(timeout=10))

    def pause(self):
        self.assertTrue(self.runner.pause_for(["playlists", "scan"], name="Applied automatically"))

    def names(self):
        """Wait until nothing is going on any more. -> the runs there were"""
        end = time.time() + 10
        while self.runner.busy() and time.time() < end:
            time.sleep(0.005)
        self.assertFalse(self.runner.busy())
        return [e["name"] for e in reversed(tasks.history())]

    def test_while_the_apply_works(self):
        self.start(night_end=self.END, night_until=time.time() + 9999)
        self.pause()
        self.reached("playlists")
        self.runner.cancel_by_hand()
        self.assertEqual(self.names(), ["Sound analysis (at night)", "Applied automatically"])
        self.assertEqual(night.left(self.END), [])
        restart()
        self.assertEqual(night.left(self.END), [])               # not after a restart either

    def test_before_the_apply_begins(self):
        self.start(night_end=self.END, night_until=time.time() + 9999)
        with self.runner.start_lock:   # as if pressed in the same moment
            self.pause()
            self.runner.cancel_by_hand()
        self.assertEqual(self.names(), ["Sound analysis (at night)"])
        self.assertTrue(tasks.history(1)[0]["byHand"])

    def test_during_a_second_pause(self):
        self.start()
        self.pause()
        self.go_on.set()
        self.reached("analyse")                                  # continued
        self.go_on.clear()
        self.pause()
        self.reached("playlists")
        self.reached("playlists")
        self.runner.cancel_by_hand()
        self.assertEqual(self.names(), ["Sound analysis (at night)", "Applied automatically",
                                        "Sound analysis (at night) (continued)", "Applied automatically"])

    def test_the_rest_of_a_run_for_new_music(self):
        watch._change(todo={"files": ["/x/a.flac"], "steps": ["analyse"], "left": 1, "failed": 0, "tries": 0, "at": 0})
        self.start(new_files=["/x/a.flac"])
        self.pause()
        self.reached("playlists")
        self.runner.cancel_by_hand()
        self.names()
        self.assertNotIn("todo", watch.state())

    def test_without_cancel_the_rest_follows(self):
        self.start()
        self.pause()
        self.go_on.set()
        self.reached("analyse")
        self.assertTrue(self.runner.busy())
        self.runner.cancel_by_hand()
        self.assertEqual(self.names()[-1], "Sound analysis (at night) (continued)")
        self.assertTrue(tasks.history(1)[0]["byHand"])


if __name__ == "__main__":
    unittest.main()

"""The night analysis after a restart in the middle of the night (app/night.py, web._night_analysis()): what is over does
not start again, what was interrupted carries on, a run canceled by hand stays canceled. Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import types
import unittest
from unittest import mock

from app import albumcover, audio, config, fingerprint, lautstaerke, ml, night, web
from app.rules import Library
from app.tasks import TaskRunner
from tests.python.factory import base_config


def at(day, hour, minute=0):
    """The module dt of web.py with a fixed time (December 2026)."""
    now = dt.datetime(2026, 12, day, hour, minute)
    clock = type("Clock", (dt.datetime,), {"now": classmethod(lambda cls, tz=None: now)})
    return types.SimpleNamespace(datetime=clock, timedelta=dt.timedelta, date=dt.date)


def restart():
    night._state.update(data=None, mine=None)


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

    def test_an_error_does_not_repeat_the_step(self):
        def broken():
            raise RuntimeError("Navidrome not reachable")
        self.result["deezer"] = broken
        self.assertEqual(self.look(20, 22), ["deezer", "analyse"])
        self.new_process()
        self.assertEqual(self.look(21, 2, 1), [])

    def test_nothing_to_do_and_damaged_file(self):
        self.open["analyse"] = 0
        with mock.patch.object(web, "user_password", return_value=None):
            self.assertEqual(self.look(20, 22), [])
        self.new_process()
        self.assertEqual(self.look(21, 2, 1), [])                # looked once this night, also across the restart
        night.STATE_FILE.write_text("{broken", encoding="utf-8")
        self.new_process()
        self.assertEqual(self.look(21, 2, 2), ["deezer"])        # not known: like the first time


if __name__ == "__main__":
    unittest.main()

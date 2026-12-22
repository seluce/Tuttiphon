"""Applying changes to Navidrome must not get lost: a failed run is tried again by itself, after growing pauses, until it
worked – not after someone canceled it. Temp folders and fakes, no network, no waiting (the timers are never started)."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from unittest import mock

from app import config, tasks, web
from tests.python.factory import base_config


class ApplyAgainTest(unittest.TestCase):
    def setUp(self):
        self.save(autoApply=True)
        self.timers = []

        def timer(delay, fn, args=()):
            self.timers.append((delay, lambda: fn(*args)))
            return mock.Mock()
        self.auto = web.AutoApply()
        self.runner = tasks.TaskRunner()
        self.runner.applied = self.auto.ended
        self.pending, self.fails = 1, False
        for p in (mock.patch("threading.Timer", timer), mock.patch.object(web, "RUNNER", self.runner),
                  mock.patch.object(web, "pending_count", lambda: self.count()),
                  mock.patch.object(tasks.TaskRunner, "_step_playlists", lambda _s, ctx, **o: self.write()),
                  mock.patch.object(tasks.TaskRunner, "_step_scan", lambda _s, ctx, **o: True),
                  mock.patch.object(tasks.TaskRunner, "_langzeit", lambda _s, opts: None),
                  mock.patch("app.notify.after_run", lambda entry: self.entries.append(entry))):
            p.start()
            self.addCleanup(p.stop)
        self.entries = []

    @staticmethod
    def save(**settings):
        cfg = base_config()
        cfg["settings"].update(settings)
        config.save_config(cfg)

    def count(self):
        if isinstance(self.pending, Exception):
            raise self.pending
        return self.pending

    def write(self):
        if self.fails:
            raise RuntimeError("Navidrome is gone")
        self.pending = 0
        return True

    def fire(self):
        """The time of the planned try has come."""
        self.timers[-1][1]()
        if self.runner.thread:
            self.runner.thread.join(10)

    def test_tried_again_until_it_works(self):
        self.fails = True
        self.auto.schedule()
        for n in range(3):
            self.fire()
        self.assertEqual([d for d, _f in self.timers], [8, 120, 300, 900])
        self.assertEqual([e.get("again") for e in self.entries], [True] * 3)   # no message yet: another try follows
        self.fails = False
        self.fire()
        self.assertEqual((self.pending, len(self.timers), self.auto.tries), (0, 4, 0))
        self.assertNotIn("again", self.entries[-1])

    def test_not_forever(self):
        self.fails = True
        self.auto.schedule()
        for _n in range(5):
            self.fire()
        self.assertEqual(len(self.timers), 5)   # the daily refresh takes over
        self.assertNotIn("again", self.entries[-1])   # now it is worth a message
        self.assertIsNone(self.auto.state()["due"])

    def test_apply_by_hand_without_auto_apply(self):
        self.save(autoApply=False)
        self.fails = True
        self.runner.start(["playlists", "scan"])
        self.runner.thread.join(10)
        self.assertEqual([d for d, _f in self.timers], [120])
        self.fails = False
        self.fire()
        self.assertEqual(self.pending, 0)

    def test_canceled_stays_canceled(self):
        def canceled():
            self.runner.stop.set()
            raise RuntimeError("stopped")
        with mock.patch.object(self, "write", canceled):
            self.runner.start(["playlists", "scan"])
            self.runner.thread.join(10)
        self.assertEqual(self.timers, [])

    def test_a_problem_before_the_start(self):
        """The playlist folder cannot be read, another program holds the lock …: the change is not forgotten."""
        self.auto.schedule()
        self.pending = OSError("share gone")
        self.fire()
        self.pending = 1
        with mock.patch.object(self.runner, "start", side_effect=OSError("share gone")):
            self.fire()
        self.assertEqual([d for d, _f in self.timers], [8, 60, 60])
        self.fire()
        self.assertEqual(self.pending, 0)


if __name__ == "__main__":
    unittest.main()

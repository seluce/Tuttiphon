"""Applying changes to Navidrome must not get lost: a failed run is tried again by itself, after growing pauses, until it
worked – not after someone canceled it. Temp folders and fakes, no network, no waiting (the timers are never started)."""
from tests.python import env  # noqa: F401  (before app.*)

import json
import unittest
from pathlib import Path
from unittest import mock

from app import auth, config, library, navidrome, playlists, tasks, web
from app.rules import Library
from tests.python.factory import base_config, song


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
        self.pending, self.fails, self.scan_fails = 1, False, False
        for p in (mock.patch("threading.Timer", timer), mock.patch.object(web, "RUNNER", self.runner),
                  mock.patch.object(web, "pending_count", lambda: self.count()),
                  mock.patch.object(tasks.TaskRunner, "_step_playlists", lambda _s, ctx, **o: self.write()),
                  mock.patch.object(tasks.TaskRunner, "_step_scan", lambda _s, ctx, **o: self.scan()),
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

    def scan(self):
        if self.scan_fails:
            raise RuntimeError("Navidrome is gone")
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

    def test_the_page_is_told_whether_another_try_follows(self):
        """The interface promises one only then: not for a scan on its own, not after the last try."""
        def run(*steps):
            self.runner.start(list(steps))
            self.runner.thread.join(10)
            return self.runner.status()["again"]
        self.assertIs(self.runner.status()["again"], False)
        self.fails = True
        with mock.patch.object(tasks.TaskRunner, "_step_scan", lambda _s, ctx, **o: self.write()):
            self.assertIs(run("scan"), False)
            self.assertEqual(self.timers, [])
            self.assertEqual([run("playlists", "scan") for _n in range(5)], [True] * 4 + [False])
        self.assertIs(run("playlists", "scan"), True)
        self.fails = False
        self.assertIs(run("playlists", "scan"), False)
        self.auto.cancel()
        self.save(autoApply=False)
        self.fails = True
        self.assertIs(run("playlists"), False)

    def test_only_its_own_steps_wait_for_their_outcome(self):
        """“Update everything” while Navidrome is away: nothing does Deezer again, so that is worth a message right away."""
        self.fails = True
        with mock.patch.object(tasks.TaskRunner, "_step_deezer", lambda _s, ctx, **o: self.write()):
            for n in range(5):
                self.runner.start(["playlists", "scan", "deezer"])
                self.runner.thread.join(10)
                self.assertEqual((bool(self.entries[-1].get("again")), self.entries[-1]["final"]),
                                 (True, ["deezer"]) if n < 4 else (False, ["playlists", "deezer"]))
        self.assertNotIn("final", tasks.history(1)[0])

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

    def test_written_but_not_read_by_navidrome(self):
        """The usual picture while Navidrome is away: the song list is in memory, so the playlists get written and count as
        up to date – but the scan fails."""
        self.scan_fails = True
        self.auto.schedule()
        self.fire()
        self.assertEqual((self.pending, len(self.entries)), (0, 1))
        self.fire()
        self.assertEqual((len(self.entries), [d for d, _f in self.timers]), (2, [8, 120, 300]))
        self.runner.start(["playlists"], background=False)       # writes only – Navidrome still has to read it
        self.scan_fails = False
        self.fire()
        self.assertEqual((len(self.entries), len(self.timers), self.auto.owed), (4, 3, False))
        self.auto.schedule()                                     # nothing pending any more: no run
        self.fire()
        self.assertEqual(len(self.entries), 4)

    def test_the_scan_keeps_failing(self):
        self.scan_fails = True
        self.auto.schedule()
        for _n in range(5):
            self.fire()
        self.assertEqual([d for d, _f in self.timers], [8, 120, 300, 900, 3600])
        self.assertEqual([bool(e.get("again")) for e in self.entries], [True] * 4 + [False])
        self.scan_fails = False
        self.auto.schedule()                                     # the next change also brings what is still owed
        self.fire()
        self.assertEqual(self.entries[-1]["results"], {"playlists": "ok", "scan": "ok"})

    def test_a_running_analysis_pauses_for_what_is_owed(self):
        self.scan_fails = True
        self.auto.schedule()
        self.fire()
        with mock.patch.object(self.runner, "running", return_value=True), \
                mock.patch.object(self.runner, "pause_for", return_value=True) as pause:
            self.timers[-1][1]()
        self.assertEqual(pause.call_count, 1)

    # ---- a run started by hand

    def by_hand(self, body):
        """Start a run in the interface while an apply is planned. -> is it still planned?"""
        auth.set_current({"user": "admin", "role": "admin", "own": None, "persons": [], "local": True})
        self.addCleanup(auth.set_current, None)
        self.auto.schedule(120)
        with mock.patch.object(web, "AUTO", self.auto), mock.patch.object(tasks.TaskRunner, "_step_deezer", lambda _s, ctx, **o: True):
            try:
                web.api_task_start(body)
            except (RuntimeError, ValueError) as e:
                self.refused = e
            if self.runner.thread:
                self.runner.thread.join(10)
        return self.auto.state()["due"] is not None

    def test_a_run_that_applies_itself_calls_the_planned_one_off(self):
        self.assertFalse(self.by_hand({"steps": ["playlists", "scan"]}))
        self.assertEqual(self.pending, 0)

    def test_any_other_run_leaves_the_plan_alone(self):
        for body in ({"steps": ["deezer"]}, {"steps": ["playlists"]}, {"steps": ["playlists", "scan"], "dry_run": True}):
            with self.subTest(body):
                self.assertTrue(self.by_hand(body))

    def test_a_refused_start_leaves_the_plan_alone(self):
        self.assertTrue(self.by_hand({"steps": ["deezer"], "deezer_mode": "unknown"}))
        self.assertIsInstance(self.refused, ValueError)
        with mock.patch.object(tasks._InstanceLock, "acquire", return_value=False):   # another instance is working
            self.assertTrue(self.by_hand({"steps": ["playlists", "scan"]}))
        self.assertIsInstance(self.refused, RuntimeError)


class FakeNavidrome:
    """Has the playlists it read at the last scan."""

    def __init__(self):
        self.away, self.read = False, {}

    def answer(self, value):
        if self.away:
            raise navidrome.NavidromeError("Navidrome not reachable", away=True)
        return value

    def playlists(self, timeout=None):
        return self.answer([{"id": f"np-{name}", "path": f"{env.PLAYLISTS.name}/{name}", "ownerName": "anna",
                             **{k: nsp[k] for k in ("name", "comment", "public")}} for name, nsp in self.read.items()])

    def users(self, timeout=None):
        return self.answer([{"userName": "anna", "id": "u1"}])

    def scan(self):
        self.answer(None)
        self.read = {p.name: json.loads(p.read_text()) for p in env.PLAYLISTS.glob("*.nsp")}
        return True


class RealPlaylistsTest(unittest.TestCase):
    """The same with real playlist files and the real count of what is pending."""

    def setUp(self):
        self.nav, self.timers, self.entries = FakeNavidrome(), [], []
        self.auto, self.runner = web.AutoApply(), tasks.TaskRunner()
        self.runner.applied = self.auto.ended
        self.cfg = base_config()
        self.one, self.two, self.mix = (
            {"id": f"p{k}", "person": self.cfg["personen"][0]["id"], "welt": "kinder", "stil": "*", "status": "aktiv", "limit": 100,
             **more} for k, more in enumerate(({}, {"stil": "tophits"}, {"type": "mix", "mix": {"every": "day", "size": 5}})))
        self.addCleanup(env.clear_dir, env.PLAYLISTS)
        self.addCleanup(playlists.MANAGED_FILE.unlink, missing_ok=True)
        self.addCleanup(navidrome.ask_again)
        lib = Library([song(f"s{k}", artist="Band A", rating=4) for k in range(5)])
        lib.path_loader = lambda: ({s["id"]: s["path"] for s in lib.songs}, set())
        for p in (mock.patch("threading.Timer", lambda delay, fn, args=(): self.timers.append((delay, fn, args)) or mock.Mock()),
                  mock.patch.object(web, "RUNNER", self.runner), mock.patch.object(playlists, "native_api", lambda *a: self.nav),
                  mock.patch.object(library.CACHE, "get", lambda *a, **k: lib),
                  mock.patch.object(tasks.TaskRunner, "_step_scan", lambda _s, ctx, **o: self.nav.scan()),
                  mock.patch.object(tasks.TaskRunner, "_langzeit", lambda _s, opts: None),
                  mock.patch("app.notify.after_run", self.entries.append)):
            p.start()
            self.addCleanup(p.stop)

    def save(self, *items):
        self.cfg["playlists"] = list(items)
        config.save_config(self.cfg)

    def fire(self):
        web._memo.clear()   # the state of the playlists is up to 20 seconds old otherwise
        _delay, fn, args = self.timers[-1]
        fn(*args)
        self.runner.thread.join(10)

    def limits(self):
        return sorted(nsp.get("limit") for nsp in self.nav.read.values())

    def refuse(self, *files):
        """The folder takes nothing (or not these files) – like a read-only share, a full volume, wrong permissions."""
        real, gone = playlists.write_atomic, Path.unlink

        def refused(path):
            return path.parent == env.PLAYLISTS and (not files or path.name in files)

        def write(path, *a, **k):
            if refused(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *a, **k)

        def unlink(path, *a, **k):
            if refused(path):
                raise PermissionError(13, "Permission denied", str(path))
            return gone(path, *a, **k)
        patches = mock.patch.object(playlists, "write_atomic", write), mock.patch.object(Path, "unlink", unlink)
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return lambda: [p.stop() for p in patches]

    def outcome(self):
        """-> (results of the last run, its figures for the playlists, does another try follow?)"""
        entry = self.entries[-1]
        return entry["results"]["playlists"], entry["summary"].get("playlists"), bool(entry.get("again"))

    def test_changes_made_while_navidrome_is_away(self):
        self.save(self.one)
        self.auto.schedule()
        self.fire()
        self.assertEqual(self.limits(), [100])
        config.update_config(lambda c: (c["playlists"][0].update(limit=77), c["playlists"].append(self.two)))   # one edited, one new
        self.auto.schedule()
        self.nav.away = True
        self.fire()
        self.fire()                                              # still away at the first try
        self.nav.away = False
        self.assertEqual(self.limits(), [100])
        self.fire()
        self.assertEqual(([d for d, *_ in self.timers], self.limits()), ([8, 8, 120, 300], [77, 100]))

    def test_a_folder_that_takes_nothing(self):
        """A new installation with a read-only music folder: not a word of success, and it works once the folder does."""
        self.save(self.one, self.two, self.mix)
        works = self.refuse()
        self.auto.schedule()
        self.fire()
        nothing = {"written": 0, "unchanged": 0, "removed": 0, "failed": 3}
        self.assertEqual(self.outcome(), ("fehler", nothing, True))
        self.assertEqual(self.nav.read, {})
        works()
        self.fire()
        self.assertEqual(self.outcome(), ("ok", {**nothing, "written": 3, "failed": 0}, False))
        self.assertEqual(self.limits(), [100, 100])

    def test_only_one_file_is_refused(self):
        self.save(self.one, self.two)
        self.auto.schedule()
        self.fire()
        config.update_config(lambda c: [p.update(limit=77) for p in c["playlists"]])
        works = self.refuse(config.load_config()["playlists"][0]["file"])
        self.auto.schedule()
        self.fire()
        self.assertEqual(self.outcome(), ("fehler", {"written": 1, "unchanged": 0, "removed": 0, "failed": 1}, True))
        self.assertEqual(self.limits(), [77, 100])               # the other one got through
        works()
        self.fire()
        self.assertEqual((self.outcome()[0], self.limits(), [d for d, *_ in self.timers]), ("ok", [77, 77], [8, 8, 120]))

    def test_a_paused_playlist_that_cannot_be_removed(self):
        self.save(self.one, self.two)
        self.auto.schedule()
        self.fire()
        config.update_config(lambda c: c["playlists"][0].update(status="pausiert"))
        works = self.refuse()
        self.auto.schedule()
        self.fire()
        self.assertEqual(self.outcome(), ("fehler", {"written": 0, "unchanged": 1, "removed": 0, "failed": 1}, True))
        works()
        self.fire()
        self.assertEqual((self.outcome()[:2], len(self.nav.read)), (("ok", {"written": 0, "unchanged": 1, "removed": 1, "failed": 0}), 1))

    def test_one_that_cannot_be_built_is_not_tried_again_and_again(self):
        self.save(self.one, self.two)
        real = playlists.rules.build_nsp
        with mock.patch.object(playlists.rules, "build_nsp", side_effect=lambda cfg, p, ctx: {}["x"] if p["id"] == "p1" else real(cfg, p, ctx)):
            self.auto.schedule()
            self.fire()
        self.assertEqual(self.outcome(), ("ok", {"written": 1, "unchanged": 0, "removed": 0, "failed": 1}, False))


if __name__ == "__main__":
    unittest.main()

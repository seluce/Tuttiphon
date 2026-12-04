"""How the songs the smart queue brought were received (app/nextsong.py): which ones it brought, which were skipped, and
what the next ones learn from it."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import random
import shutil
import time
import unittest
from unittest import mock

from app import listen, nextsong, rueckblick, sonic, web
from tests.python.test_plugin_audit import SonicCase

DAY = dt.date(2026, 11, 3)
NOON = dt.datetime.combine(DAY, dt.time(12)).timestamp()
CFG = {"personen": [{"id": "niklas", "name": "Niklas", "user": "niklas"}], "accounts": {}}


class ReceivedTest(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)

    def clean(self):
        shutil.rmtree(rueckblick.PLAYS_DIR, ignore_errors=True)
        listen._seen["pruned"].clear()
        nextsong._days.clear()

    def play(self, sid, t, pos=1):
        listen.record("niklas", "report", sid, position=pos, state="playing", player="phone", cfg=CFG, now=t)

    def ask(self, sid, t, *songs):
        nextsong.note("niklas", sid, [(s, 0.4, 0.1, False) for s in songs], now=t)

    def test_only_songs_the_queue_brought(self):
        t = NOON
        self.play("a", t)
        self.ask("a", t + 1, "b", "x")
        self.play("b", t + 200)                  # the first song of the answer …
        self.ask("b", t + 201, "c")
        self.play("c", t + 400)                  # … the next one – skipped after 10 s
        self.ask("c", t + 401, "d")
        self.play("own", t + 410)                # … and one chosen by hand
        self.ask("own", t + 411, "e")
        self.play("e", t + 700)                  # playing now: not judged yet
        self.assertEqual(nextsong.received("niklas", DAY), [(False, 0.4, 0.1, 0), (True, 0.4, 0.1, 0)])
        self.play("f", t + 900)                  # now e is over
        self.assertEqual(len(nextsong.received("niklas", DAY)), 3)
        self.assertEqual(nextsong.received("niklas", DAY - dt.timedelta(days=1)), [])
        self.assertEqual(nextsong.received("oma", DAY), [])

    def test_a_night_and_a_damaged_line(self):
        t = dt.datetime.combine(DAY, dt.time(23, 58)).timestamp()
        self.play("a", t)
        self.ask("a", t + 1, "b")                # asked before midnight, played after
        with open(nextsong._file("niklas", DAY), "ab") as f:
            f.write(b'{"t": 1, "id"\xff')
        self.play("b", t + 200)
        self.play("c", t + 400)
        self.assertEqual(len(nextsong.received("niklas", DAY + dt.timedelta(days=1))), 1)

    def test_old_days_are_removed(self):
        self.play("a", NOON)
        self.ask("a", NOON, "b")
        (rueckblick._dir("niklas") / "2026-11-03.json").write_text("{}")   # the recap keeps its days
        listen.prune_all(now=NOON + (listen.KEEP_DAYS + 2) * 86400)
        self.assertEqual([f.name for f in rueckblick._dir("niklas").glob("*-11-03*")], ["2026-11-03.json"])


class LearnedTest(unittest.TestCase):
    """What the skips say – from made-up songs: (skipped?, transition, taste, never played?)."""

    def learned(self, chance, n=40, seed=1):
        rnd = random.Random(seed)
        days = {}
        for d in range(nextsong.DAYS):
            rows = []
            for k in range(n):
                cost, like, new = rnd.uniform(0.25, 0.75), rnd.uniform(-1, 1), int(k % 5 == 0)
                rows.append((rnd.random() < chance(cost, like, new), cost, like, new))
            days[DAY - dt.timedelta(days=d)] = rows
        with mock.patch.object(nextsong, "received", lambda user, day: days.get(day, [])):
            return nextsong.learned("niklas", DAY)

    def test_what_is_skipped_counts_more(self):
        rough = self.learned(lambda cost, like, new: cost * 0.4)
        self.assertGreater(rough["flow"], 1.4)
        self.assertEqual(rough["songs"], 40 * nextsong.DAYS)
        taste = self.learned(lambda cost, like, new: 0.2 - 0.15 * like)
        self.assertGreater(taste["like"], 1.3)
        new = self.learned(lambda cost, like, new: 0.4 if new else 0.1)
        self.assertGreater(new["new"], 1.5)
        self.assertLess(self.learned(lambda cost, like, new: 0.02 if new else 0.2)["new"], 0.8)

    def test_chance_changes_little_and_few_songs_nothing(self):
        for seed in range(5):
            got = self.learned(lambda cost, like, new: 0.15, seed=seed)
            self.assertTrue(all(0.75 < got[k] < 1.35 for k in ("flow", "like", "new")), got)
        few = self.learned(lambda cost, like, new: cost, n=1)
        self.assertEqual((few["flow"], few["like"], few["new"]), (1, 1, 1))


class QueueTest(SonicCase):
    """The smart queue remembers what it brought and weighs it as the skips say."""

    def setUp(self):
        super().setUp()
        sonic._skips.clear()
        sonic._tastes.clear()
        self.addCleanup(sonic._skips.clear)

    def test_the_answer_is_remembered_for_the_one_listening(self):
        self.ask()                                                              # nobody listens: nothing to remember
        self.assertEqual(list(rueckblick.PLAYS_DIR.glob("*/queue-*")), [])
        self.play("niklas", "Eisen-0")
        ids = [x["id"] for x in self.ask()]
        (_t, asked, songs), = nextsong._answers("niklas", dt.date.today())
        self.assertEqual((asked, list(songs)), ("Eisen-0", ids[:nextsong.TOP]))

    def test_never_played_songs_more_or_less_often(self):
        me = {"person": {"id": "niklas"}, "user": "niklas", "live": True, "learned": {}}
        with mock.patch.object(sonic, "_played", return_value={"x"}), mock.patch.object(sonic, "_since_new", return_value=0):
            places = lambda **kw: list(sonic._new_places({**me, **kw}, 20))[:2]
            self.assertEqual(places(), [4, 9])
            self.assertEqual(places(learned={"new": 2.0}), [7, 15])
            self.assertEqual(places(learned={"new": 0.5}), [3, 7])
            self.assertEqual(places(learned={"new": 2.0}, person={"id": "niklas", "newEvery": 3}), [2, 5])   # "often"

    def test_settings_show_it_and_mixes_that_learn_off_ends_it(self):
        sonic._skips["niklas"] = (time.time(), {"songs": 200, "skipped": 20, "flow": 2.0, "like": 1.0, "new": 1.0})
        self.assertEqual(sonic.received(self.cfg), [{"name": "Niklas", "songs": 200, "heard": 0.9}])
        self.assertEqual(sonic._learned(self.cfg, "niklas")["flow"], 2.0)
        self.cfg["settings"]["mixLearn"] = False
        self.assertEqual((sonic.received(self.cfg), sonic._learned(self.cfg, "niklas")), ([], {}))
        self.assertIn("queue", web.api_plugin_status())


if __name__ == "__main__":
    unittest.main()

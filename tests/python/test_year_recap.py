"""The year in music (#/jahr): plays per weekday from the counted days, the time of day kept for the whole year
(listenclock.keep_hours – the moments themselves go after 120 days) and the message in the first week of December.
Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import json
import shutil
import unittest
from unittest import mock

from app import listenclock, notify, rueckblick, web
from app.rules import Library
from tests.python.factory import base_config, song

NOW = dt.datetime(2026, 10, 20, 12, 0)
USER = "year-test"
MOMENTS = [(dt.datetime(2026, 10, 18, 7, 5), "a"), (dt.datetime(2026, 10, 18, 7, 40), "b"),
           (dt.datetime(2026, 10, 19, 20, 0), "c"), (dt.datetime(2026, 10, 20, 9, 0), "d")]   # the last one today


class HoursTest(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(rueckblick._dir(USER), ignore_errors=True)
        self.addCleanup(shutil.rmtree, rueckblick._dir(USER), ignore_errors=True)

    def test_finished_days_are_counted_once(self):
        with mock.patch.object(listenclock, "moments", return_value=MOMENTS):
            listenclock.keep_hours(USER, [], NOW)
            listenclock.keep_hours(USER, [], NOW)                      # the next day's run: nothing twice
            hours = listenclock.year_hours(USER, 2026, [], NOW)
        days, kept = listenclock._hours_kept(USER, 2026)
        self.assertEqual(days, {"2026-10-18", "2026-10-19"})
        self.assertEqual((kept[7], kept[20], kept[9]), (2, 1, 0))      # today is not finished yet …
        self.assertEqual((hours[7], hours[20], hours[9]), (2, 1, 1))   # … but counts in the recap

    def test_the_hours_stay_when_the_moments_are_gone(self):
        with mock.patch.object(listenclock, "moments", return_value=MOMENTS):
            listenclock.keep_hours(USER, [], NOW)
        with mock.patch.object(listenclock, "moments", return_value=[]):
            hours = listenclock.year_hours(USER, 2026, [], NOW + dt.timedelta(days=200))
        self.assertEqual((hours[7], hours[20], sum(hours)), (2, 1, 3))
        self.assertEqual(sum(listenclock.year_hours(USER, 2025, [], NOW)), 0)

    def test_a_damaged_file_starts_over(self):
        path = listenclock._hours_file(USER, 2026)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"days": "x", "hours": [1, 2]}')
        self.assertEqual(listenclock._hours_kept(USER, 2026), (set(), [0] * 24))
        with mock.patch.object(listenclock, "moments", return_value=MOMENTS):
            listenclock.keep_hours(USER, [], NOW)
        self.assertEqual(sum(json.loads(path.read_text())["hours"]), 3)


class DailyRunTest(unittest.TestCase):
    """The daily snapshot of all accounts (rueckblick.snapshot_all) and the hours of the year."""
    DAY = dt.datetime.now().replace(minute=0, second=0, microsecond=0) - dt.timedelta(days=1)   # yesterday

    def setUp(self):
        shutil.rmtree(rueckblick._dir(USER), ignore_errors=True)
        self.addCleanup(shutil.rmtree, rueckblick._dir(USER), ignore_errors=True)
        self.cfg = base_config()
        self.cfg["personen"] = [{**self.cfg["personen"][1], "user": USER}]

    @staticmethod
    def played(sid, at, plays=1):
        return song(sid, plays=plays, played=at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def daily(self, songs_for, password):
        with mock.patch("app.stats.songs_for", songs_for), \
                mock.patch.object(rueckblick, "user_password", lambda env, user: password):
            rueckblick.snapshot_all(self.cfg, Library([]))

    @staticmethod
    def away(user, base):
        raise ValueError("Navidrome not reachable")

    def test_a_day_waits_for_the_song_list_while_navidrome_is_away(self):
        morning, evening = self.DAY.replace(hour=8), self.DAY.replace(hour=20)
        rueckblick.snapshot(USER, [], morning - dt.timedelta(days=1))
        songs = [self.played("m", morning)]
        rueckblick.snapshot(USER, songs, self.DAY.replace(hour=12))         # the recap was opened at noon
        songs += [self.played(f"e{k}", evening + dt.timedelta(minutes=4 * k)) for k in range(7)]
        self.daily(self.away, "secret")
        self.daily(lambda user, base: Library(songs), "secret")            # an hour later it is back
        days, hours = listenclock._hours_kept(USER, self.DAY.year)
        self.assertEqual((days, hours[8], hours[20]), ({self.DAY.date().isoformat()}, 1, 7))

    def test_a_list_that_never_comes_does_not_hold_up_the_hours_for_good(self):
        """The stored password is no longer right: the plays from the plugin still count before they are removed."""
        old, new = self.DAY.replace(hour=8) - dt.timedelta(days=40), self.DAY.replace(hour=9)
        listenclock.record(USER, [self.played("a", old), self.played("b", new)], {"a", "b"})
        self.daily(self.away, "outdated")
        self.assertEqual(listenclock._hours_kept(USER, old.year)[0], {old.date().isoformat()})
        self.daily(self.away, None)                                         # no password: nothing to wait for
        self.assertIn(new.date().isoformat(), listenclock._hours_kept(USER, new.year)[0])


class WeekdaysTest(unittest.TestCase):
    def setUp(self):
        folder = rueckblick._dir(USER)
        shutil.rmtree(folder, ignore_errors=True)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        folder.mkdir(parents=True)
        (folder / "2025-10-19.json").write_text(json.dumps({"s1": 3}))   # a Sunday
        (folder / "2025-10-20.json").write_text(json.dumps({"s1": 2}))   # a Monday
        self.lib = Library([song("s1", artist="Band A")])

    def test_plays_per_weekday_and_hours_of_the_year(self):
        cfg = base_config()
        out = rueckblick.summary(cfg, self.lib, USER, "jahr", 2025)
        self.assertEqual(out["weekdays"], [2, 0, 0, 0, 0, 0, 3])
        person = {"id": "x", "user": USER}
        with mock.patch.object(listenclock, "moments", return_value=[]):
            got = web._recap(cfg, self.lib, [], person, "jahr", 2025)
        self.assertEqual((len(got["hours"]), got["person"]), (24, "x"))
        self.assertNotIn("hours", web._recap(cfg, self.lib, [], person, "woche", None))

    def test_plays_of_songs_that_left_the_library(self):
        (rueckblick._dir(USER) / "2025-10-21.json").write_text(json.dumps({"gone": 40, "s1": 1}))
        out = rueckblick.summary(base_config(), self.lib, USER, "jahr", 2025)
        self.assertEqual(out["totals"]["plays"], 46)                       # as in the timeline
        self.assertEqual(sum(x["n"] for x in out["series"]), 46)
        self.assertEqual((out["busiest"]["plays"], out["totals"]["songs"], out["topSongs"][0]["plays"]), (41, 1, 6))
        out = rueckblick.summary(base_config(), Library([]), USER, "jahr", 2025)
        self.assertEqual((out["totals"]["plays"], out["topArtists"], out["topSongs"]), (46, [], []))


class YearMessageTest(unittest.TestCase):
    def setUp(self):
        notify.SENT_FILE.unlink(missing_ok=True)
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        self.cfg = base_config()
        self.cfg["settings"]["notify"] = {"enabled": True,
                                          "events": {"favorites": False, "review": False, "weekly": False}}
        next(p for p in self.cfg["personen"] if p["id"] == "jonas")["push"] = "jonas-topic"
        self.sent = []

    def run_on(self, day, plays=True):
        played = ({}, {"2026-11-02": 5} if plays else {})
        with mock.patch.object(notify, "send", side_effect=lambda topic, title, text, tags, path, cfg:
                               self.sent.append((topic, title, path)) or True), \
                mock.patch.object(rueckblick, "plays_between", return_value=played):
            return notify.for_persons(self.cfg, Library([]), today=day)

    def test_first_week_of_december_once(self):
        self.assertEqual(self.run_on(dt.date(2026, 12, 2)), 1)
        self.assertEqual(self.run_on(dt.date(2026, 12, 3)), 0)          # once a year
        self.assertEqual([(topic, path) for topic, _title, path in self.sent], [("jonas-topic", "#/jahr")])
        self.assertIn("2026", self.sent[0][1])

    def test_not_outside_the_first_week_or_without_plays(self):
        self.assertEqual(self.run_on(dt.date(2026, 11, 30)), 0)
        self.assertEqual(self.run_on(dt.date(2026, 12, 9)), 0)          # set up later in December
        self.assertEqual(self.run_on(dt.date(2026, 12, 2), plays=False), 0)
        self.cfg["settings"]["notify"]["events"]["year"] = False
        self.assertEqual(self.run_on(dt.date(2026, 12, 2)), 0)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()

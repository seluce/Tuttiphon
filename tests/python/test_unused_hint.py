"""“Nobody listens to …” (“To review”): only where Tuttiphon knows it – the accounts that see a playlist are counted – and
not for playlists whose songs leave by themselves once they are played or no longer new. What is in a playlist is what
its owner gets."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import json
import shutil
import unittest
from unittest import mock

from app import feedback, listen, rueckblick, rules, stats, suggest
from app.rules import Library
from tests.python.factory import base_config, iso_days_ago, song

TODAY = dt.date.today()
OLD = (TODAY - dt.timedelta(days=200)).isoformat()


def day(n):
    return TODAY - dt.timedelta(days=n)


class HintCase(unittest.TestCase):
    def setUp(self):
        self.cfg = base_config()
        self.cfg["settings"]["allMinRating"] = 0
        self.cfg["stile"] += [{"id": "again", "name": "Not heard in a while", "filters": {"notPlayedDays": 90}},
                              {"id": "never", "name": "Never played", "filters": {"neverPlayed": True}}]
        self.users = [p["user"] for p in self.cfg["personen"]]
        self.clean()
        self.addCleanup(self.clean)

    def clean(self):
        for user in self.users:
            shutil.rmtree(rueckblick._dir(user), ignore_errors=True)
        feedback.HISTORY.unlink(missing_ok=True)
        feedback._cache.clear()
        rueckblick._between.clear()
        listen._days.clear()

    def counted(self, user, since, until=0):
        """The account's counters are recorded since … and were read last … days ago."""
        folder = rueckblick._dir(user)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "baseline.json").write_text(json.dumps({"since": f"{day(since)}T05:30:00", "at": f"{day(until)}T05:30:00", "counts": {}}))

    def played(self, user, n, *ids):
        """These songs were played n days ago (as the snapshots and the plugin's plays are kept)."""
        folder = rueckblick._dir(user)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day(n)}.json").write_text(json.dumps({sid: 1 for sid in ids}))
        rueckblick._between.clear()   # kept by the time of the folder – too coarse for a test

    def add(self, pid, person="niklas", **p):
        self.cfg["playlists"].append({"id": pid, "person": person, "welt": "*", "stil": "*", "status": "aktiv", "created": OLD, **p})

    def unused(self):
        return [p["id"] for p in suggest.unused_playlists(self.cfg, self.lib)]


class MovingTest(HintCase):
    def test_playlists_that_lose_what_is_played(self):
        """30 songs, one played every day; what is in these playlists now has not been played by definition."""
        for user in self.users:
            self.counted(user, 150)
        songs = [song(f"s{k}", title=f"Lied {k}", artist="Spielleute", plays=1, played=iso_days_ago(k)) for k in range(30)]
        for k in range(30):
            self.played("niklas", k, f"s{k}")
        songs += [song(f"o{k}", title=f"Alt {k}", artist="Iron Test") for k in range(5)]          # never played
        songs += [song("n1", title="Neu", artist="Iron Test", created=iso_days_ago(1))]           # arrived yesterday
        self.lib = Library(songs)
        for pid, p in {"again": {"stil": "again"}, "never": {"stil": "never"}, "new": {"stil": "neu"}, "days": {"notPlayedDays": 60},
                       "fav": {"fav": {"days": 60}, "addArtists": ["Iron Test"]},
                       "own": {"rules": [{"any": [{"notInTheLast": {"lastPlayed": 90}}]}]}, "count": {"rules": [{"is": {"playcount": 0}}]},
                       "added": {"rules": [{"inTheLast": {"dateadded": 30}}]}}.items():
            self.add(pid, **p)
        self.add("plain", welt="metal", minRating=0)
        self.add("rules", rules=[{"is": {"artist": "Iron Test"}}, {"gt": {"duration": 60}}])
        self.assertEqual(self.unused(), ["plain", "rules"])

    def test_no_note_about_few_songs_there(self):
        for p, expected in (({"stil": "neu"}, False), ({"stil": "again"}, False), ({"fav": {"days": 60}}, False),
                            ({"rules": [{"inTheLast": {"dateadded": 30}}]}, False), ({"rules": [{"is": {"artist": "x"}}]}, True),
                            ({"stil": "80er"}, True)):
            with self.subTest(p):
                self.assertIs(rules.too_few(self.cfg, {"id": "x", "welt": "metal", "stil": "*", **p}, 3), expected)


    def test_a_vibe_that_cannot_be_built(self):
        """Values an older version let through: only this playlist is left out."""
        self.lib = Library([song("m1", artist="Iron Test")])
        self.counted("niklas", 150)
        self.add("plain", welt="metal", minRating=0)
        self.add("broken", stil="broken")
        self.cfg["stile"].append({"id": "broken", "name": "Broken"})
        for filters in ({"years": [1980]}, {"years": ["a", "b"]}, {"minRating": "x"}, {"addedDays": "many"}):
            with self.subTest(filters):
                self.cfg["stile"][-1]["filters"] = filters
                self.assertEqual(self.unused(), ["plain"])

    def test_the_first_days_of_a_season(self):
        """“Right for the season” has other songs from one day to the next – those of last summer."""
        self.cfg["stile"].append({"id": "spring", "name": "Spring", "season": ["03-01", "05-31"], "titles": ["Garden"]})
        self.lib = Library([song("g", title="Garden", artist="Spielleute"), song("s", title="Sommer", artist="Spielleute"), song("m", artist="Iron Test")])
        self.add("season", stil="jahreszeit", created="2025-01-01", minRating=0)
        self.add("plain", welt="metal", created="2025-01-01", minRating=0)
        with mock.patch.object(rueckblick, "counted", lambda user: ("2025-01-01", "2026-06-02")), \
                mock.patch.object(rueckblick, "plays_between", lambda user, start, end: ({"g": 9}, {})):
            self.assertEqual([p["id"] for p in suggest.unused_playlists(self.cfg, self.lib, today=dt.date(2026, 6, 2))], ["plain"])


class OwnersSongsTest(HintCase):
    """The shared list has the favorites of the administrator and the average stars – the owner's playlist other songs."""

    def setUp(self):
        super().setUp()
        songs = [song(f"s{k}", title=f"Lied {k}", artist="Spielleute", avg=5 if k < 5 else 2, starred=k < 5) for k in range(20)]
        self.lib = Library(songs, ratings_exact=False)
        self.own = Library([{**{k: v for k, v in s.items() if k != "starred"}, "userRating": 5 if i >= 10 else 1,
                             **({"starred": s.get("created")} if i >= 10 else {})} for i, s in enumerate(songs)], user="niklas")
        p = mock.patch.object(stats, "songs_for", self.songs_for)
        p.start()
        self.addCleanup(p.stop)
        self.counted("niklas", 150)
        self.add("fav", stil="lieblinge")
        self.add("best", minRating=4)

    def songs_for(self, user, base, old_ok=False):
        if self.own is None or user.lower() != "niklas":
            raise ValueError("no password")
        return self.own

    def test_played_from_the_owners_favorites_and_stars(self):
        self.assertEqual(self.unused(), ["fav", "best"])
        self.played("niklas", 3, "s12")
        self.assertEqual(self.unused(), [])

    def test_without_the_accounts_list(self):
        """Favorites are not known then; the stars are about the same."""
        self.own = None
        self.assertEqual(self.unused(), ["best"])


class CountedTest(HintCase):
    def setUp(self):
        super().setUp()
        self.lib = Library([song("m1", artist="Iron Test"), song("k1", artist="Spielleute")])
        self.add("a", "niklas", welt="metal", minRating=0)
        self.add("b", "oma", welt="mittelalter", minRating=0)

    def test_only_accounts_counted_long_enough(self):
        self.assertEqual(self.unused(), [])
        self.counted("niklas", 120)
        self.assertEqual(self.unused(), ["a"])   # the other account: never counted …
        self.counted("oma", 2)
        self.assertEqual(self.unused(), ["a"])   # … or only for two days
        self.counted("oma", 91)
        self.assertEqual(self.unused(), ["a", "b"])
        self.counted("oma", 120, until=40)       # its password is no longer right: the last 40 days are unknown
        self.assertEqual(self.unused(), ["a"])

    def test_plays_from_the_plugin_count_without_a_password(self):
        self.played("oma", 100, "x")
        self.assertEqual(self.unused(), [])      # nothing since: maybe the plugin is gone
        self.played("oma", 3, "y")
        self.assertEqual(self.unused(), ["b"])
        self.counted("oma", 2)                   # the password came later
        self.assertEqual(self.unused(), ["b"])
        self.played("oma", 50, "k1")
        self.assertEqual(self.unused(), [])

    def test_the_familys_playlists_need_every_account(self):
        self.add("f", "familie", welt="metal", minRating=0)
        for user in ("familie", "Jonas", "niklas"):
            self.counted(user, 120)
        self.assertEqual(self.unused(), ["a"])
        self.counted("oma", 120)
        self.assertEqual(self.unused(), ["a", "b", "f"])
        self.played("oma", 5, "m1")              # on another account
        self.assertEqual(self.unused(), ["b"])


class FamilyMixTest(HintCase):
    """A mix of the family may have been heard on a person's account – recognized only in the live plays of the plugin."""

    def setUp(self):
        super().setUp()
        self.lib = Library([song("m1", artist="Iron Test"), song("m2", artist="Iron Test")])
        for user in self.users:
            self.counted(user, 150)
        self.add("mix", "familie", welt="metal", type="mix", mix={"every": "day"}, created=day(20).isoformat())
        self.edition("mix", "familie")

    def edition(self, pid, user):
        data = dict(feedback.history())
        data[pid] = [{"day": day(n).isoformat(), "every": "day", "user": user, "ids": ["m1", "m2"]} for n in range(14, 0, -1)]
        feedback.HISTORY.write_text(json.dumps(data))
        feedback._cache.clear()

    def hints(self):
        return [x[0] for x in suggest.playlist_tidy_items(self.cfg, self.lib)]

    def test_a_song_of_it_played_by_a_person(self):
        self.assertEqual(self.hints(), ["unheard-mix|mix"])
        self.played("oma", 60, "m1")                      # before these editions
        self.assertEqual(self.hints(), ["unheard-mix|mix"])
        self.played("oma", 5, "m1")
        self.assertEqual(self.hints(), [])

    def test_an_account_that_is_not_counted(self):
        shutil.rmtree(rueckblick._dir("oma"))
        self.assertEqual(self.hints(), [])

    def test_live_plays_tell_where_a_song_came_from(self):
        self.played("oma", 5, "m1")                       # only this song, not the mix
        noon = dt.datetime.combine(day(5), dt.time(12))
        (rueckblick._dir("oma") / f"live-{day(5)}.jsonl").write_text(json.dumps({"t": int(noon.timestamp()), "k": "start", "id": "m1"}) + "\n")
        self.assertEqual(self.hints(), ["unheard-mix|mix"])

    def test_a_persons_own_mix_is_not_concerned(self):
        self.cfg["playlists"][0]["person"] = "niklas"
        self.edition("mix", "niklas")
        self.played("oma", 5, "m1")
        self.assertEqual(self.hints(), ["unheard-mix|mix"])


if __name__ == "__main__":
    unittest.main()

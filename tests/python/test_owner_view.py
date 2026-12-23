"""Playlists on favorites and plays are the owner's: preview, counts, the fixed copy, “To review” and the suggestions compute
them on the account's own song list – the shared one carries nobody's. And which playlists may be small."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import unittest
from unittest import mock

from app import auth, config, covers, library, playlists, rules, stats, suggest, taste, web
from app.rules import BuildContext, Library
from tests.python.factory import base_config, iso_days_ago, song

MARKED = "2026-01-01T00:00:00Z"


class OwnerCase(unittest.TestCase):
    """400 songs; the account has 60 favorites. The shared list names 20 others (as if it were someone else's): they must
    never decide."""
    MARKS = 60

    def setUp(self):
        env.reset_caches()
        self.cfg = base_config()
        self.cfg["stile"] += [
            {"id": "wiederentdecken", "name": "Lange nicht gehört", "filters": {"notPlayedDays": 90, "minRating": 3}}]
        plain = [song(f"s{i}", title=f"Titel {i}", artist=f"Band {i % 20}", album=f"Album {i % 40}", avg=3) for i in range(400)]
        shared = [{**s, "starred": MARKED} if i < 20 else s for i, s in enumerate(plain)]
        own = [{**{k: v for k, v in s.items() if k != "averageRating"}, "userRating": 3 + i % 3, "playCount": 2,
                "played": iso_days_ago(2 if i < 300 else 200), **({"starred": MARKED} if 100 <= i < 100 + self.MARKS else {})}
               for i, s in enumerate(plain)]
        self.lib, self.own = Library(shared, ratings_exact=False), Library(own, user="niklas")
        self.known = True   # does the account have a (working) password?
        self.saved = []
        for target, name, new in ((stats, "songs_for", self.songs_for),
                                  (playlists, "save_fixed", lambda e, p, n, ids, c, pub: self.saved.append(ids))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def songs_for(self, user, base, old_ok=False):
        if self.known and user.lower() == "niklas":
            return self.own
        raise ValueError("no password")

    def add(self, pid, **p):
        self.cfg["playlists"].append({"id": pid, "welt": "*", "stil": "*", "person": "niklas", "status": "aktiv", **p})
        return self.cfg["playlists"][-1]

    def copy(self, pid):
        playlists.snapshot(self.cfg, {}, BuildContext(self.lib), pid)
        return self.saved[-1]

    def low(self):
        return [x["key"].split("|")[1] for x in suggest.inbox(self.cfg, self.lib, {}, {}, [], {}) if x["key"].startswith("low|")]


class SharedListTest(unittest.TestCase):
    """The shared list is read with the access of the Navidrome administrator – often the account somebody listens with."""

    def load(self, songs):
        nav = mock.Mock(all_songs=lambda: [dict(s) for s in songs])
        with mock.patch.object(library, "Navidrome", lambda *a: nav), mock.patch.object(library, "scan_stamp", lambda env: None), \
                mock.patch.object(library, "load_env", lambda: {"NAV_URL": "http://navidrome"}), \
                mock.patch.object(library, "album_meta", lambda env: {}), mock.patch.object(library, "artist_meta", lambda env: {}), \
                mock.patch.object(library, "added_texts", lambda env: {}):
            return library._load()[0]

    def test_it_names_nobodys_stars_favorites_and_plays(self):
        mine = {"userRating": 5, "starred": MARKED, "playCount": 7, "played": MARKED}
        plain = [song(f"s{i}", artist=f"Band {i % 3}", avg=3) for i in range(9)]
        lib = self.load([{**s, **mine} if i < 4 else s for i, s in enumerate(plain)])
        self.assertEqual([{k for k in stats.USER_FIELDS if s.get(k)} for s in lib.songs], [set()] * 9)
        self.assertEqual(lib.field_values("rating"), [3] * 9)
        self.assertEqual(lib.match({"all": [{"is": {"loved": True}}]}), frozenset())

    def test_a_navidrome_that_does_not_name_the_average(self):
        """Its stars are the only ones there are: minimum stars still find something – favorites and plays go anyway."""
        plain = [{k: v for k, v in song(f"s{i}").items() if k != "averageRating"} for i in range(4)]
        lib = self.load([{**s, "userRating": 4, "starred": MARKED, "playCount": 2} if i < 2 else s for i, s in enumerate(plain)])
        self.assertEqual(len(lib.match({"all": [{"gt": {"rating": 3}}]})), 2)
        self.assertFalse(any(s.get("starred") or s.get("playCount") for s in lib.songs))


class PreviewTest(OwnerCase):
    """What a page shows of someone's favorites are theirs – whatever the account of the shared list has marked."""
    FAVORITES = {f"s{i}" for i in range(100, 160)}

    def setUp(self):
        super().setUp()
        self.add("fav", stil="lieblinge", minRating=0)
        self.add("old", stil="wiederentdecken")
        self.with_marks = self.lib
        self.neutral = Library([{k: v for k, v in s.items() if k != "starred"} for s in self.lib.songs], ratings_exact=False)

    def playlist(self, pid):
        return next(p for p in self.cfg["playlists"] if p["id"] == pid)

    def test_the_playlist_page(self):
        for lib in (self.with_marks, self.neutral):
            fav = rules.preview(self.cfg, lib, self.playlist("fav"), sample=100)
            self.assertEqual({s["id"] for s in fav["sample"]}, self.FAVORITES)
            self.assertEqual((fav["count"], fav["ownerCount"], sum(n for _a, n, _id in fav["topArtists"])), (60, 60, 36))
            self.assertEqual({s["rating"] for s in fav["sample"]}, {3})   # everyone's average, not the owner's own stars
            self.assertEqual(rules.preview(self.cfg, lib, self.playlist("old"))["count"], 100)

    def test_the_list_of_playlists(self):
        for lib in (self.with_marks, self.neutral):
            rows = playlists.status(self.cfg, BuildContext(lib))["playlists"]
            self.assertEqual({r["id"]: r["count"] for r in rows}, {"fav": 60, "old": 100})
        self.known = False   # favorites: not known. Plays: as if there were none
        rows = playlists.status(self.cfg, BuildContext(self.neutral))["playlists"]
        self.assertEqual({r["id"]: r["count"] for r in rows}, {"fav": None, "old": 400})

    def test_without_the_accounts_list(self):
        self.known = False
        fav = rules.preview(self.cfg, self.neutral, self.playlist("fav"))
        self.assertEqual((fav["count"], fav["sample"], fav["covers"], fav["few"]), (None, [], [], False))
        self.cfg["stile"][-1]["filters"]["minRating"] = 5   # no song has as many stars, whoever has played it
        self.assertEqual(rules.preview(self.cfg, self.neutral, self.playlist("old"))["count"], 0)
        paused = self.add("mix", stil="lieblinge", type="mix", status="pausiert", minRating=0)
        self.assertIsNone(next(r for r in playlists.status(self.cfg, BuildContext(self.neutral))["playlists"] if r["id"] == paused["id"])["count"])

    @unittest.skipUnless(covers.HAVE_PIL, "needs Pillow")
    def test_a_cover_waits_for_the_accounts_list(self):
        """The bands of a cover are those of the owner's favorites: while these cannot be read the old image stays."""
        self.playlist("fav").update(file="f.nsp", cover={"style": "farbe", "sig": "old", "nid": "n1"})
        config.save_config(self.cfg)
        self.addCleanup(lambda: config.save_config(base_config()))
        for error, uploads in ((stats.NotRead("away", "niklas"), 0), (None, 1)):
            self.known, native = error is None, mock.Mock()
            with mock.patch.object(stats, "unread", lambda user, lib: error), mock.patch.object(covers, "_img", lambda *a: None):
                covers.refresh_auto(config.load_config(), self.neutral, native, {"f.nsp": {"id": "n1", "name": "F"}}, log=lambda m: None)
            self.assertEqual(native.upload_playlist_image.call_count, uploads)

    def test_song_and_band_window(self):
        """“Appears in” – and the counts of the assistant."""
        auth.set_current({"user": "niklas", "role": "admin", "own": "niklas", "persons": ["niklas"], "local": False})
        self.addCleanup(auth.set_current, None)
        config.save_config(self.cfg)
        self.addCleanup(lambda: config.save_config(base_config()))
        with mock.patch.object(web.CACHE, "get", lambda **k: self.with_marks), mock.patch.object(web, "_structured_lyrics", lambda i: (None, None)), \
                mock.patch.object(web.images, "artist_info", lambda aid: {}):
            songs = {i: [p["id"] for p in web.api_song({"id": i})["playlists"]] for i in ("s1", "s101", "s301")}
            band = {p["id"]: p["songs"] for p in web.api_artist({"name": "Band 1"})["playlists"]}
            counts = web.api_counts({"person": "niklas", "welt": "*"})
        self.assertEqual(songs, {"s1": [], "s101": ["fav"], "s301": ["old"]})
        self.assertEqual(band, {"fav": 3, "old": 5})
        self.assertEqual((counts["lieblinge"], counts["wiederentdecken"]), (60, 100))


class FixedCopyTest(OwnerCase):
    def test_the_owners_favorites_and_plays(self):
        self.add("fav", stil="lieblinge")
        self.add("old", stil="wiederentdecken")
        self.assertEqual(set(self.copy("fav")), {f"s{i}" for i in range(100, 160)})
        self.assertEqual(set(self.copy("old")), {f"s{i}" for i in range(300, 400)})

    def test_without_the_accounts_list_no_copy_of_other_songs(self):
        self.known = False
        self.add("fav", stil="lieblinge")
        self.add("plain")
        with self.assertRaisesRegex(ValueError, "niklas.*password"):
            self.copy("fav")
        self.assertEqual(self.saved, [])
        self.assertTrue(self.copy("plain"))   # only the stars are approximate there

    def test_order_and_length(self):
        self.add("all", rules=[{"contains": {"title": "Titel"}}])   # taken over, without a limit
        self.assertEqual(len(self.copy("all")), 400)
        self.add("best", sort="beliebt", limit=150)
        stars = {s["id"]: s["userRating"] for s in self.own.songs}
        first = [stars[i] for i in self.copy("best")]
        self.assertEqual((len(first), first), (150, sorted(first, reverse=True)))
        self.assertEqual(first[0], 5)

    def test_other_peoples_stars_do_not_count(self):
        """The account's list names the average of everyone's stars too – Navidrome sorts by the owner's alone."""
        self.own = Library([{**s, "averageRating": 5, "userRating": 4 if i % 2 else None} for i, s in enumerate(self.own.songs)],
                           user="niklas")
        self.add("best", sort="beliebt", limit=150, minRating=0)
        self.assertEqual({int(i[1:]) % 2 for i in self.copy("best")}, {1})


class AccountRulesTest(unittest.TestCase):
    def test_which_rules_need_the_account(self):
        loved, stars, band = {"is": {"loved": True}}, {"gt": {"rating": 2}}, {"is": {"artist": "Band"}}
        for rule, expected in (({"all": [band, loved]}, True), ({"all": [{"any": [stars, loved]}, band]}, False),
                               ({"all": [{"any": [loved, {"gt": {"playCount": 3}}]}]}, True), ({"all": [stars]}, False),
                               ({"all": [{"notInTheLast": {"lastPlayed": 90}}]}, True), ({"any": []}, False)):
            with self.subTest(rule):
                self.assertIs(rules.needs_account(rule), expected)


class FewSongsTest(OwnerCase):
    def test_favorites_count_on_the_accounts_list(self):
        fav = self.add("fav", stil="lieblinge")
        self.assertEqual(self.low(), [])
        self.assertEqual(rules.preview(self.cfg, self.lib, fav)["ownerCount"], 60)
        self.assertFalse(rules.preview(self.cfg, self.lib, fav)["few"])
        self.own = Library(self.own.songs[:108], user="niklas")   # 8 favorites
        self.assertEqual(self.low(), ["fav"])
        self.assertTrue(rules.preview(self.cfg, self.lib, fav)["few"])
        self.known = False   # not known: no advice
        self.assertEqual(self.low(), [])
        pv = rules.preview(self.cfg, self.lib, fav)
        self.assertEqual((pv["ownerCount"], pv["few"]), (None, False))

    def test_few_by_the_average_stars(self):
        """At least 4 stars: nothing by the average on the shared list, many songs by the owner's own stars."""
        self.lib = Library([{**s, "starred": None} for s in self.lib.songs], ratings_exact=False)
        best = self.add("best", minRating=4)
        self.assertEqual((rules.count(self.cfg, self.lib, best, BuildContext(self.lib)), self.low()), (0, []))
        self.own = Library([{**s, "userRating": 5 if i < 3 else 1, "starred": None} for i, s in enumerate(self.own.songs)], user="niklas")
        self.assertEqual([x["key"] for x in suggest.inbox(self.cfg, self.lib, {}, {}, [], {}) if "best" in x["key"]], ["low|best|3"])
        self.known = False
        self.assertEqual(self.low(), ["best"])   # the average is the best guess then

    def test_a_season_that_cannot_be_read(self):
        """A value an older version let through: no note about this playlist, all others stay."""
        self.add("best", welt="metal")
        self.add("broken", stil="tanzen", minRating=0)
        next(s for s in self.cfg["stile"] if s["id"] == "tanzen")["season"] = ["06-01"]
        self.assertEqual(self.low(), ["best"])

    def test_formats_that_may_be_small_and_the_time_between_the_seasons(self):
        self.lib = Library([song(f"n{i}", title=f"Neu {i}", artist="Spielleute", avg=4, created=iso_days_ago(3)) for i in range(8)],
                           ratings_exact=False)
        self.own = Library(self.lib.songs, user="niklas")
        next(p for p in self.cfg["personen"] if p["id"] == "niklas")["likes"] = {"artists": ["Spielleute"]}
        for s in self.cfg["stile"]:
            if s["id"] == "weihnachten":
                s["season"] = ["11-25", "01-06"]
        self.add("season", stil="jahreszeit")
        self.add("xmas", stil="weihnachten", minRating=0)
        self.add("new", fav={"days": 60}, minRating=0)
        self.add("recap", type="mix", review={"period": "month"})
        self.add("plain", minRating=0)

        class Day(dt.date):
            @classmethod
            def today(cls):
                return cls(2026, 5, 10)
        with mock.patch.object(rules.dt, "date", Day):
            self.assertEqual(self.low(), ["plain"])
        may, december = dt.date(2026, 5, 10), dt.date(2026, 12, 10)
        for pid in ("season", "xmas"):   # in their season the note is right
            p = next(x for x in self.cfg["playlists"] if x["id"] == pid)
            self.assertEqual([rules.too_few(self.cfg, p, 3, d) for d in (may, december)], [False, True])


class SuggestionTest(OwnerCase):
    MARKS = 20

    def ideas(self):
        with mock.patch.object(taste, "profile", lambda *a, **k: None):
            return {x["playlist"]["stil"]: x["count"] for x in suggest.suggestions(self.cfg, self.lib, per_person=50)
                    if x["playlist"].get("person") == "niklas" and x["playlist"]["welt"] == "*" and x["playlist"].get("type") != "mix"}

    def test_favorites_and_plays_of_the_person(self):
        next(p for p in self.cfg["personen"] if p["id"] == "niklas")["likes"] = {"stile": ["lieblinge", "wiederentdecken"]}
        ideas = self.ideas()
        self.assertEqual((ideas.get("lieblinge"), ideas.get("wiederentdecken")), (20, 100))
        self.own = Library([{**s, "starred": None} if i >= 110 else s for i, s in enumerate(self.own.songs)], user="niklas")
        self.assertNotIn("lieblinge", self.ideas())   # 10 are not enough yet
        self.known = False
        self.assertEqual(self.ideas().keys() & {"lieblinge", "wiederentdecken"}, set())


if __name__ == "__main__":
    unittest.main()

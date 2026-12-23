"""The song lists in memory are only read again when something changed: the shared one after a scan of Navidrome
(library.scan_stamp()), an account's one after a play, a favorite or a star (stats._marks()). Navidrome is a fake (no
network) that counts how often a whole list is read."""
from tests.python import env  # noqa: F401  (before app.*)

import time
import unittest
from unittest import mock

from app import library, navidrome, stats
from app.navidrome import NavidromeError
from app.rules import Library
from tests.python.factory import song

ENV = {"NAV_URL": "http://nav.test", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x", "NAV_PASS_ANNA": "x"}


class FakeServer:
    """Songs and one account ("anna") as Navidrome keeps them."""

    def __init__(self, ids):
        self.ids = list(ids)
        self.tags = {}
        self.gone = []             # files that no longer exist: not in the lists, but Navidrome still counts their stars
        self.anna = {}             # song -> {"rating", "ratedAt", "starred", "starredAt", "playCount", "playDate"}
        self.clock = 0
        self.scan = 1
        self.scanning = False
        self.lists = self.asked = self.paths = 0
        self.knows_filters = True
        self.down = False

    def tick(self):
        self.clock += 1
        return f"2026-12-22T10:00:{self.clock:02d}.123456789+01:00"

    def play(self, sid):
        x = self.anna.setdefault(sid, {})
        x.update(playCount=x.get("playCount", 0) + 1, playDate=self.tick())

    def rate(self, sid, stars):
        self.anna.setdefault(sid, {}).update(rating=stars, ratedAt=self.tick())

    def star(self, sid, on=True):
        self.anna.setdefault(sid, {}).update(starred=on, starredAt=self.tick())

    # what the app asks for
    def subsonic(self, url, user, pw):
        server = self

        class Nav:
            def scan_status(self):
                if server.down:
                    raise NavidromeError("not reachable")
                return {"scanning": server.scanning, "lastScan": f"scan-{server.scan}", "count": len(server.ids)}

            def iter_songs(self):
                if server.down:
                    raise NavidromeError("not reachable")
                server.lists += 1
                for sid in server.ids:
                    s = song(sid, title=server.tags.get(sid, sid))
                    for k in ("userRating", "starred", "playCount", "played"):
                        s.pop(k, None)
                    x = server.anna.get(sid, {}) if user == "anna" else {}
                    s.update({k: v for k, v in (("userRating", x.get("rating")), ("playCount", x.get("playCount")),
                                                ("played", x.get("playDate")),
                                                ("starred", x.get("starred") and x["starredAt"])) if v})
                    yield s

            def all_songs(self):
                return list(self.iter_songs())
        return Nav()

    def session(self, url, user, pw, timeout=60):
        server = self

        class Api:
            def newest(self, sort, timeout=60, **filters):
                server.asked += 1
                rows = [{"id": sid, **server.anna.get(sid, {})} for sid in server.ids + server.gone]
                if server.knows_filters:
                    if "starred" in filters:
                        rows = [r for r in rows if r.get("starred")]
                    if "rating" in filters:
                        rows = [r for r in rows if r.get("rating") == filters["rating"]]
                order = {"play_date": lambda r: r.get("playDate") or "",
                         "starred_at": lambda r: (bool(r.get("starred")), r.get("starredAt") or ""),
                         "rated_at": lambda r: (r.get("rating") or 0, r.get("ratedAt") or "")}[sort]
                rows.sort(key=order, reverse=True)
                return (rows[0] if rows else None), len(rows)
        return Api()


class ListsTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer(["a", "b", "c", "d"])
        stats._cache.clear()
        stats._seen.clear()
        self.addCleanup(stats._cache.clear)
        self.addCleanup(stats._seen.clear)
        for target, name, value in ((library, "Navidrome", self.server.subsonic), (stats, "Navidrome", self.server.subsonic),
                                    (stats, "account_session", self.server.session), (library, "load_env", lambda: ENV),
                                    (stats, "load_env", lambda: ENV), (stats, "user_password", lambda env, user: "x"),
                                    (library, "album_meta", lambda env: {}), (library, "artist_meta", lambda env: {}),
                                    (library, "added_texts", lambda env: {}), (library, "real_paths", self.real_paths)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def real_paths(self, env):
        self.server.paths += 1
        return {sid: f"{sid}.opus" for sid in self.server.ids}, {}

    def reads(self, fn):
        """-> (result, how many whole song lists were read for it)"""
        before = self.server.lists
        return fn(), self.server.lists - before


class SharedListTest(ListsTest):
    def setUp(self):
        super().setUp()
        self.cache = library.LibraryCache()
        self.first = self.cache.get()

    def later(self, seconds=library.MAX_AGE + 1):
        self.cache._checked -= seconds
        self.cache._at -= seconds

    def settled(self):
        """get() after the look in the background is over."""
        self.cache.get()
        for _ in range(200):
            if not self.cache._refreshing:
                return self.cache.get()
            time.sleep(0.005)
        self.fail("the look in the background did not end")

    def test_stays_without_a_scan(self):
        self.later()
        at = self.cache.loaded_at
        lib, n = self.reads(self.settled)
        self.assertIs(lib, self.first)
        self.assertEqual((n, self.cache.loaded_at), (0, at))        # the prepared pages stay valid, too
        with mock.patch.object(library, "scan_stamp") as asked:     # known to be up to date: not asked again right away
            self.cache.get()
        asked.assert_not_called()

    def test_the_look_includes_the_accounts(self):
        with mock.patch.object(stats, "look") as look:
            self.later()
            self.settled()
        look.assert_called_once_with()

    def test_read_again_after_a_scan_or_after_hours(self):
        self.server.scan += 1
        self.server.ids.append("new")
        self.later()
        lib, n = self.reads(self.settled)
        self.assertEqual((len(lib.songs), n), (5, 1))
        self.later(library.FULL_AGE + 1)
        self.assertEqual(self.reads(self.settled)[1], 1)

    def test_while_navidrome_scans_or_says_nothing(self):
        self.server.scanning = True
        self.later()
        self.assertEqual(self.reads(self.settled)[1], 1)            # as before: the list is read
        self.assertIsNone(self.cache.get().scan_stamp)
        self.server.scanning = False
        self.later()
        self.assertEqual(self.reads(self.settled)[1], 1)            # what was read during the scan may be incomplete

    def test_navidrome_away(self):
        self.server.down = True
        self.later()
        at = self.cache.loaded_at
        self.assertIs(self.settled(), self.first)
        self.assertEqual(self.cache.loaded_at, at)                  # the pages are not prepared again every minute
        self.assertAlmostEqual(time.time() - self.cache._checked, library.MAX_AGE - 60, delta=5)

    def test_file_paths_stay_without_a_scan(self):
        self.assertEqual(self.first.real_path(0), "a.opus")
        self.cache.invalidate()                                     # new stars: the list is read again, the files are the same
        lib, n = self.reads(self.cache.get)
        self.assertEqual((lib.real_path(1), n, self.server.paths), ("b.opus", 1, 1))
        self.server.scan += 1
        self.cache.invalidate()
        self.assertEqual((self.cache.get().real_path(0), self.server.paths), ("a.opus", 2))

    def test_current_asks_first(self):
        self.assertEqual(self.reads(self.cache.current), (self.first, 0))
        self.server.scan += 1
        self.server.ids.append("new")
        lib, n = self.reads(self.cache.current)                     # waits for the fresh list
        self.assertEqual((len(lib.songs), n), (5, 1))
        self.cache.invalidate()
        self.assertEqual(self.reads(self.cache.current)[1], 1)


class AccountListTest(ListsTest):
    def setUp(self):
        super().setUp()
        self.base = Library(self.server.subsonic("", "admin", "").all_songs(), ratings_exact=False)
        self.server.gone = ["old"]
        for sid, stars in (("a", 5), ("b", 3), ("c", 3), ("old", 4)):
            self.server.rate(sid, stars)
        self.server.star("a")
        self.server.play("b")
        self.lib = self.get()

    def get(self, base=None, now=False):
        return stats.account_list(ENV, "anna", "x", base or self.base, now)

    def later(self, seconds=stats.MAX_AGE + 1):
        for k in ("checked", "loaded"):
            stats._cache["anna"][k] -= seconds

    def values(self, lib):
        return {s["id"]: (s.get("userRating"), bool(s.get("starred")), s.get("playCount")) for s in lib.songs}

    def test_stays_while_nothing_happens(self):
        self.later()
        self.assertEqual(self.reads(self.get), (self.lib, 0))
        asked = self.server.asked
        self.assertIs(self.get(), self.lib)
        self.assertEqual(self.server.asked, asked)                  # looked just now: not again
        self.assertIs(self.get(now=True), self.lib)
        self.assertGreater(self.server.asked, asked)
        self.later(stats.FULL_AGE + 1)
        self.assertEqual(self.reads(self.get)[1], 1)

    def test_every_change_is_noticed(self):
        changes = {"a play": lambda s: s.play("d"), "a first star": lambda s: s.rate("d", 2),
                   "another star below others": lambda s: s.rate("c", 1), "a star taken away": lambda s: s.rate("b", 0),
                   "a favorite": lambda s: s.star("c"), "a favorite taken away": lambda s: s.star("a", False)}
        for name, change in changes.items():
            with self.subTest(name):
                change(self.server)
                self.later()
                lib, n = self.reads(self.get)
                self.assertEqual(n, 1)
                self.assertEqual(self.values(lib)["d"][2], 1)
                want = {sid: (x.get("rating") or None, bool(x.get("starred")), x.get("playCount"))
                        for sid in self.server.ids for x in [self.server.anna.get(sid, {})]}
                self.assertEqual(self.values(lib), want)

    def test_when_the_prepared_pages_are_renewed(self):
        at = stats.revision()
        self.later()
        stats.look()                                                # nothing new
        self.assertEqual(stats.revision(), at)
        self.server.rate("d", 1)
        self.later()
        _, n = self.reads(stats.look)                               # noticed although nobody needs the list …
        self.assertEqual((stats.revision(), n), (at + 1, 0))
        self.assertEqual(self.reads(self.get)[1], 1)                # … which is read when somebody does
        self.assertEqual(stats.revision(), at + 1)                  # known already: the pages are not prepared twice
        self.server.play("d")
        self.later()
        self.get()
        self.assertEqual(stats.revision(), at + 1)                  # plays: not all evening long …
        marks, when = stats._seen["anna"]
        stats._seen["anna"] = (marks, when - stats.PLAYS_EVERY - 1)
        self.later()
        stats.look()
        self.assertEqual(stats.revision(), at + 2)                  # … but every hour

    def test_navidrome_does_not_answer_the_look(self):
        at = stats.revision()
        stats._seen["anna"] = (stats._seen["anna"][0], 0)
        with mock.patch.object(stats, "account_session", side_effect=NavidromeError("not reachable")):
            self.later()
            stats.look()
        self.assertEqual(stats.revision(), at)

    def test_a_newer_song_list_needs_no_reading(self):
        self.server.tags["b"] = "New title"
        base = Library(self.server.subsonic("", "admin", "").all_songs(), ratings_exact=False)
        lib, n = self.reads(lambda: self.get(base))
        self.assertEqual((n, lib.songs[1]["title"], self.values(lib)), (0, "New title", self.values(self.lib)))
        self.assertEqual(lib.songs_key(), base.songs_key())         # shares what is evaluated for all
        self.assertIs(self.get(self.base), lib)                     # a run still holding the old list: no going back
        self.server.ids.append("new")
        base = Library(self.server.subsonic("", "admin", "").all_songs(), ratings_exact=False)
        lib, n = self.reads(lambda: self.get(base))
        self.assertEqual((n, len(lib.songs)), (1, 5))

    def test_a_navidrome_that_answers_differently(self):
        self.server.knows_filters = False                           # returns the best song for every level
        self.later()
        self.assertEqual(self.reads(self.get)[1], 1)                # as before: read after ten minutes
        self.assertIsNone(stats._cache["anna"]["marks"])
        self.later()
        self.assertEqual(self.reads(self.get)[1], 1)
        self.server.knows_filters = True
        self.server.play("c")
        with mock.patch.object(stats, "_marks", return_value=("", ())):   # claims nothing was ever played
            self.later()
            self.get()
        self.assertIsNone(stats._cache["anna"]["marks"])

    def test_no_session(self):
        with mock.patch.object(stats, "account_session", side_effect=NavidromeError("HTTP 429")):
            self.later()
            lib, n = self.reads(self.get)
        self.assertEqual((n, self.values(lib)), (1, self.values(self.lib)))

    def test_stars_set_by_a_run_are_carried_over(self):
        stars = {s["id"]: s.get("userRating", 0) for s in self.lib.songs}
        for sid, n in (("a", 4), ("b", 0), ("d", 2)):
            self.server.rate(sid, n)
            stars[sid] = n
        stats.rated(ENV, "anna", "x", stars)
        lib, n = self.reads(lambda: self.get(now=True))
        self.assertEqual(n, 0)
        self.assertEqual({k: v[0] for k, v in self.values(lib).items()}, {"a": 4, "b": None, "c": 3, "d": 2})
        self.assertEqual(self.lib.songs[0]["userRating"], 5)        # the previous list stays untouched
        self.server.play("a")
        stats.rated(ENV, "anna", "x", {**stars, "c": 1})            # played meanwhile: read again when needed
        self.assertEqual(self.reads(self.get)[1], 1)

    def test_a_star_set_by_hand_during_the_run_is_not_lost(self):
        """The run knows the stars from its start; meanwhile anna rates a song herself."""
        stars = {s["id"]: s.get("userRating", 0) for s in self.lib.songs}
        self.server.rate("a", 4)
        stars["a"] = 4
        for name, change in (("rates", lambda: self.server.rate("d", 5)), ("favors", lambda: self.server.star("d"))):
            with self.subTest(name):
                self.get(now=True)
                change()
                stats.rated(ENV, "anna", "x", stars)
                lib, n = self.reads(self.get)
                self.assertEqual(n, 1)
                self.assertEqual(self.values(lib)["d"][0], 5)

    def test_only_so_many_accounts(self):
        for i in range(stats.KEEP_MAX + 2):
            stats._cache[f"x{i}"] = {**stats._cache["anna"], "used": time.time() - 100 - i}
        stats.purge()   # the scheduler, every minute: with this many people the pages would read them again and again
        self.assertEqual(len(stats._cache), stats.KEEP_MAX + 3)
        for i in range(stats.KEEP_MAX + 2):
            stats._cache[f"x{i}"]["used"] -= stats.IN_USE
        stats.purge()
        self.assertEqual(len(stats._cache), stats.KEEP_MAX)
        self.assertIn("anna", stats._cache)
        self.assertNotIn(f"x{stats.KEEP_MAX}", stats._cache)

    def test_released_after_hours(self):
        stats.purge()
        self.assertIn("anna", stats._cache)
        stats._cache["anna"]["used"] -= stats.KEEP + 1
        stats.purge()
        self.assertNotIn("anna", stats._cache)


class SessionTest(unittest.TestCase):
    def test_a_login_limit_does_not_hold_up(self):
        import urllib.error
        limit = urllib.error.HTTPError("http://nav.test/auth/login", 429, "Too Many Requests", {}, None)
        self.addCleanup(navidrome._sessions.clear)
        with mock.patch.object(navidrome.STRAIGHT, "open", side_effect=limit) as asked, \
                mock.patch.object(navidrome.time, "sleep") as sleep:
            with self.assertRaises(NavidromeError):
                navidrome.account_session("http://nav.test", "anna", "x")
        self.assertEqual((asked.call_count, sleep.call_count), (1, 0))


if __name__ == "__main__":
    unittest.main()

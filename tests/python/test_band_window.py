"""Whose plays and stars the band window, the song window and the search show: the signed-in account's own – never those of
the admin access the shared song list is read with."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from unittest import mock

from app import stats, web
from app.library import Library
from tests.python.factory import song
from tests.python.test_odd_input import JONAS, RequestCase


class BandWindowTest(RequestCase):
    """The shared song list is read with the admin access: its plays and stars are nobody else's business."""

    def setUp(self):
        super().setUp()
        songs = [song("s0", title="Oft", plays=312, rating=5, avg=3)]
        songs += [song(f"s{n}", title=f"Lied {n}", avg=5 if n > 6 else 2) for n in range(1, 9)]
        self.lib = Library(songs, ratings_exact=False)

    def band(self):
        status, answer = self.ask(JONAS, "GET", "/api/artist?name=Band%20A")
        self.assertEqual(status, 200)
        return answer

    def test_without_a_stored_password_the_average_stars(self):
        band = self.band()
        self.assertEqual(band["plays"], 0)
        self.assertEqual([(s["id"], s["rating"]) for s in band["top"][:3]], [("s7", 5), ("s8", 5), ("s0", 3)])
        self.assertEqual(band["rating"], round((3 + 6 * 2 + 2 * 5) / 9, 1))
        with mock.patch.object(web, "_structured_lyrics", lambda sid: (None, None)):
            self.assertEqual(self.ask(JONAS, "GET", "/api/song?id=s0")[1]["rating"], 3)

    def test_with_the_own_list_the_own_plays(self):
        own = Library([song("s4", title="Lied 4", plays=2), song("s3", title="Lied 3", plays=7), song("s0", title="Oft")], user="Jonas")
        with mock.patch.object(stats, "songs_for", lambda user, lib, old_ok=False: own if user == "Jonas" else None):
            band = self.band()
        self.assertEqual(band["plays"], 9)
        self.assertEqual([s["id"] for s in band["top"][:4]], ["s3", "s4", "s7", "s8"])

    def test_the_search_does_not_wait_for_the_own_list(self):
        def found():
            return [s["id"] for s in self.ask(JONAS, "GET", "/api/search?q=lied")[1]["songs"]][:3]
        with mock.patch.object(web.liedtext, "update_soon"), mock.patch.object(stats, "account_list", side_effect=AssertionError):
            self.assertEqual(found(), ["s7", "s8", "s1"])
            own = Library([song("s4", title="Lied 4", plays=2)], user="Jonas")
            with mock.patch.dict(stats._cache, {"jonas": {"lib": own}}):
                self.assertEqual(found(), ["s4", "s7", "s8"])


if __name__ == "__main__":
    unittest.main()

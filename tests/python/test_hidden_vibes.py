"""Vibes hidden everywhere else (excludeElsewhere): songs their keywords miss belong to them when their title is mostly
found on the vibe's albums – “Stille Nacht” on Christmas albums, so also the one on a Celtic album. Temp data, no
network."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import unittest

from app import rules, sonic
from app.rules import ALL, BuildContext, Library
from tests.python.factory import base_config, song

DECEMBER, JULY = dt.date(2026, 12, 10), dt.date(2026, 7, 10)


def library():
    rows = [   # (id, title, artist, album)
        ("w1", "Stille Nacht", "Chor Eins", "Weihnachtslieder"),
        ("w2", "Stille Nacht", "Chor Zwei", "Weihnacht mit Chor Zwei"),
        ("w3", "Stille Nacht", "Chor Drei", "Weihnachtszeit"),
        ("w4", "O Tannenbaum", "Chor Eins", "Weihnachtslieder"),
        ("w5", "O Tannenbaum", "Chor Zwei", "Weihnacht mit Chor Zwei"),
        ("w6", "Hallelujah", "Chor Eins", "Weihnachtslieder"),
        ("w7", "Hallelujah", "Chor Zwei", "Weihnacht mit Chor Zwei"),
        ("w8", "Laternenlied", "Chor Eins", "Weihnachtslieder"),
        ("w9", "Laternenlied", "Chor Drei", "Weihnachtszeit"),
        ("c1", "Stille Nacht (Live)", "Celtic One", "Celtic Dreams"),   # the Christmas song on another album
        ("c2", "Stille Nacht", "Celtic One", "Celtic Dreams"),
        ("h1", "Hallelujah", "Sänger Eins", "Songs"),                     # on other albums just as often
        ("h2", "Hallelujah", "Sänger Zwei", "Lieder"),
        ("l1", "Laternenlied", "Laternenkinder", "Laternenzeit"),        # belongs to the lantern vibe
        ("n1", "Sommerhit", "Sänger Eins", "Songs"),
    ]
    return Library([song(sid, title=t, artist=a, album=al, rating=5) for sid, t, a, al in rows])


def config():
    cfg = base_config()
    cfg["stile"].append({"id": "laterne", "name": "Laterne", "season": ["10-15", "11-15"], "albums": ["Laterne"],
                         "excludeElsewhere": {"albums": ["Laterne"]}})
    return cfg


class HiddenVibeTitlesTest(unittest.TestCase):
    def setUp(self):
        self.lib, self.cfg = library(), config()

    def ids(self, stil, today=DECEMBER):
        p = {"id": "x", "person": "familie", "welt": ALL, "stil": stil, "type": "mix"}
        return {self.lib.songs[i]["id"] for i in self.lib.match(rules.build_nsp(self.cfg, p, BuildContext(self.lib, today)))}

    def test_titles_mostly_on_the_vibes_albums_belong_to_it(self):
        # each spelling as in the files – "(Live)" counts as the same title
        self.assertEqual(rules.vibe_titles(self.cfg, self.lib), {"weihnachten": ["Stille Nacht", "Stille Nacht (Live)"]})
        self.assertEqual(rules._title_key("Stille Nacht (Live)"), rules._title_key("stille  nacht"))

    def test_hidden_elsewhere_and_part_of_the_vibe(self):
        self.assertNotIn("c2", self.ids(ALL))                 # no Christmas song in the normal playlists
        self.assertIn("h1", self.ids(ALL))                    # “Hallelujah” is on other albums just as often
        self.assertIn("c2", self.ids("weihnachten"))          # but in the Christmas playlist
        self.assertIn("c2", self.ids("jahreszeit"))           # and in “Right for the season” at Christmas
        self.assertNotIn("c2", self.ids("jahreszeit", JULY))

    def test_a_song_of_another_hidden_vibe_stays_there(self):
        self.assertIn("l1", self.ids("laterne"))
        self.assertNotIn("l1", self.ids("weihnachten"))

    def test_without_hidden_vibes_nothing_is_learned(self):
        for s in self.cfg["stile"]:
            s.pop("excludeElsewhere", None)
        self.assertEqual(rules.vibe_titles(self.cfg, self.lib), {})
        self.assertIn("c2", self.ids(ALL))

    def test_the_queue_keeps_them_together(self):
        songs = sonic._vibe_songs(self.cfg, self.lib)["weihnachten"]
        self.assertIn(next(i for i, s in enumerate(self.lib.songs) if s["id"] == "c2"), songs)


if __name__ == "__main__":
    unittest.main()

"""“You might still be missing” and the band window: similar bands that are already in the library – under a slightly
different spelling, on a compilation, as a guest or as part of a credit – are left out. And they are in the radio, in the
library's spelling. Temp data, band knowledge mocked, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from unittest import mock

from app import bandinfo, classify
from app.rules import Library
from tests.python.factory import base_config, song


def library():
    return Library([
        song("s1", artist="Rolf Zuckowski und seine Freunde"),
        song("s2", artist="Simone Sommerland, Karsten Glück & die Kita-Frösche"),
        song("s3", artist="Detlev Jöcker", album="Hits", album_artists=["Various Artists"]),   # only on a compilation
        song("s4", artist="Die Ärzte"),
        song("s5", title="Duett", artists=["Volker Rosin", "Gast Sängerin"], album_artists=["Volker Rosin"]),
    ])


class ArtistPartsTest(unittest.TestCase):
    def test_parts(self):
        self.assertEqual(classify.artist_parts("Simone Sommerland, Karsten Glück & die Kita-Frösche"),
                         ["simone sommerland", "karsten gluck", "kita frosche"])
        self.assertEqual(classify.artist_parts("The Beatles feat. Billy Preston"), ["beatles", "billy preston"])
        self.assertEqual(classify.artist_parts("Mumford and Sons"), classify.artist_parts("Mumford & Sons"))
        self.assertEqual(classify.artist_parts("Guns N’ Roses"), classify.artist_parts("guns n' roses"))
        self.assertEqual(classify.artist_parts("Defeater"), ["defeater"])   # "feat" only as its own word
        self.assertEqual(classify.artist_parts("Wisin y Yandel"), ["wisin", "yandel"])     # "and" in every language
        self.assertEqual(classify.artist_parts("Ricchi e Poveri"), classify.artist_parts("Ricchi & Poveri"))
        self.assertEqual(classify.artist_parts("E-Type"), ["e type"])                     # not "and"
        self.assertEqual(classify.artist_parts("Les Rita Mitsouko"), classify.artist_parts("Rita Mitsouko"))
        self.assertEqual(classify.artist_parts("Il Volo"), ["volo"])
        self.assertEqual(classify.artist_parts(""), [])
        self.assertEqual((classify.artist_parts("!!!"), classify.artist_parts(" +/- ")), (["!!!"], ["+/-"]))

    def test_in_library(self):
        known = classify.library_artist_parts(library())
        for name in ("Rolf Zuckowski", "Simone Sommerland, Karsten Glück, Die Kita-Frösche", "Die Kita-Frösche",
                     "Detlev Jöcker", "detlev jocker", "Ärzte", "Gast Sängerin", "Volker Rosin & Gast Sängerin"):
            self.assertTrue(classify.in_library(name, known), name)
        for name in ("Rolf Zuckowski & Nena", "Nena", "Kita", "", "Various Artists"):
            self.assertFalse(classify.in_library(name, known), name)


class MissingArtistsTest(unittest.TestCase):
    def test_present_bands_are_not_suggested(self):
        similar = {"Rolf Zuckowski und seine Freunde": {"similar": [
            ["Rolf Zuckowski", 0.9], ["Simone Sommerland, Karsten Glück, Die Kita-Frösche", 0.8], ["Detlev Jöcker", 0.7],
            ["Nena", 0.6], ["Fredrik Vahle", 0.5], ["Weit weg", 0.1]]}}
        with mock.patch.object(bandinfo, "artist", side_effect=lambda name: similar.get(name)), \
             mock.patch.object(bandinfo, "mbid", side_effect=lambda name: {"Nena": "nena-id"}.get(name, "")):
            got = classify.missing_artists(["Rolf Zuckowski und seine Freunde", "Unbekannt"], library())
        self.assertEqual([m["artist"] for m in got], ["Nena", "Fredrik Vahle"])
        self.assertEqual(got[0]["because"], ["Rolf Zuckowski und seine Freunde"])
        self.assertEqual([m["mbid"] for m in got], ["nena-id", ""])   # for the link to ListenBrainz


class SameAnswerTest(unittest.TestCase):
    """The band window, Discover and the radio have to agree on what is in the library."""

    def setUp(self):
        self.lib = Library([
            song("s1", artist="Seed"),
            song("s2", artist="Guns N’ Roses"), song("s3", artist="Guns N’ Roses"), song("s4", artist="GUNS N' ROSES"),
            song("s5", artist="The Offspring"),
            song("s6", artist="Only On A Sampler", album="Hits", album_artists=["Various Artists"]),
            song("s7", title="Duett", artists=["Seed", "Guest Singer"], album_artists=["Seed"]),
            song("s8", artist="!!!"),
            song("s9", artist="Rolf und seine Freunde"),
        ])
        self.similar = [["Guns N´ Roses", 0.9], ["guns n roses", 0.85], ["Offspring", 0.8], ["the seed", 0.75],
                        ["Only on a Sampler", 0.7], ["Guest Singer", 0.6], ["!!!", 0.5], ["Rolf", 0.45], ["+/-", 0.4],
                        ["Really Missing", 0.3]]
        for name, new in (("artist", lambda name: {"similar": self.similar} if name == "Seed" else None), ("mbid", lambda name: "")):
            p = mock.patch.object(bandinfo, name, new)
            p.start()
            self.addCleanup(p.stop)

    def test_band_window_and_discover(self):
        window = classify.artist_profile("Seed", self.lib)
        self.assertEqual([m[0] for m in window["missing"]], ["+/-", "Really Missing"])
        self.assertEqual({m["artist"] for m in classify.missing_artists(["Seed"], self.lib)}, {"+/-", "Really Missing"})
        # in the library's spelling, each once, not the band itself
        self.assertEqual(window["similar"], [["Guns N’ Roses", 0.9], ["The Offspring", 0.8], ["Only On A Sampler", 0.7],
                                             ["Guest Singer", 0.6], ["!!!", 0.5]])

    def test_radio(self):
        """A guest has no songs of their own: the songs of the bands they sing with would come."""
        self.assertEqual(classify.radio_artists(["Seed"], self.lib),
                         ["Seed", "Guns N’ Roses", "The Offspring", "Only On A Sampler", "!!!"])
        self.similar = [["Guns N' Roses", 0.1]]   # too far away, in any spelling
        self.assertNotIn("Guns N’ Roses", classify.radio_artists(["Seed"], self.lib))

    def test_the_world_of_a_new_band(self):
        """The suggestion for a band without a music world: that of its similar bands, however these are written."""
        cfg = base_config()
        cfg["welten"] = [{"id": "rock", "name": "Rock", "artists": ["Guns N’ Roses", "The Offspring"]}]
        self.lib = Library([*self.lib.songs, *(song(f"n{k}", artist="Seed") for k in range(3))])
        self.similar = [["guns n' roses", 0.8], ["Guns N´ Roses", 0.7], ["Offspring", 0.7]]
        got = next(x for x in classify.suggestions(cfg, self.lib) if x["artist"] == "Seed")
        self.assertEqual((got["welt"], got["why"].split(";")[0]), ("rock", "similar to Guns N’ Roses, The Offspring"))

    def test_a_seed_keeps_its_spelling(self):
        self.assertEqual(classify.radio_artists(["GUNS N' ROSES"], self.lib)[0], "GUNS N' ROSES")
        self.assertEqual(classify.radio_artists(["guns n' roses"], self.lib)[0], "GUNS N' ROSES")
        self.assertEqual(classify.radio_artists(["Guns N Roses"], self.lib)[0], "Guns N’ Roses")


if __name__ == "__main__":
    unittest.main()

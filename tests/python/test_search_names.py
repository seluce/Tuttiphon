"""The search finds titles, bands and lyric lines however their accents, apostrophes and special letters are typed –
compared by scenes.searchable(), as in the interface (searchable() in frontend/src/lib/format.js, tests/js/format.test.js)."""
from tests.python import env

import unicodedata
import unittest
from unittest import mock

from app import config, i18n, liedtext, ml, scenes, web
from app.rules import Library
from tests.python.factory import base_config, song

TITLES = ["Don’t Stop the Band", "Élodie", "Déjà vu", unicodedata.normalize("NFD", "Für Elise"), "Große Straße", "Zażółć gęślą",
          "Song-Song – Live", "Plain Title"]
TYPED = {"don't stop": 0, "don’t stop": 0, "DON´T": 0, "elodie": 1, "élodie": 1, "deja vu": 2, "déjà": 2, "für elise": 3, "fur elise": 3,
         "grosse strasse": 4, "straße": 4, "zazolc gesla": 5, "zażółć": 5, "song - live": 6, "plain": 7}


class TitleTest(unittest.TestCase):
    def setUp(self):
        config.save_config(base_config())
        self.addCleanup(env.reset_caches)
        self.addCleanup(config.CONFIG_FILE.unlink, missing_ok=True)
        self.lib = Library([song(str(k), title=title) for k, title in enumerate(TITLES)])
        self.addCleanup(i18n.use, None)
        for obj, name, value in ((web.CACHE, "get", self.lib), (liedtext, "ready", False), (liedtext, "update_soon", None)):
            p = mock.patch.object(obj, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def titles(self, q):
        return [s["title"] for s in web.api_search({"q": q})["songs"]]

    def test_a_title_is_found_as_typed_on_any_keyboard(self):
        for q, k in TYPED.items():
            with self.subTest(q):
                self.assertEqual(self.titles(q), [TITLES[k]])
        self.assertEqual(self.titles("´´"), [])
        self.assertEqual(self.titles("\u0301\u0301"), [])   # only accents: nothing to look for – not everything

    def test_titles_that_start_with_it_come_first(self):
        self.lib = Library([song("a", title="My Élan"), song("b", title="Élan vital")])
        web.CACHE.get.return_value = self.lib
        self.assertEqual(self.titles("elan"), ["Élan vital", "My Élan"])

    def test_labels_of_moods_instruments_and_worlds(self):
        i18n.use("fr")
        self.assertIn("schlaf", [m["id"] for m in web.api_search({"q": "pour s'endormir"})["moods"]])
        self.assertIn("froh", [m["id"] for m in web.api_search({"q": "fröhlich"})["moods"]])   # the search words keep their umlauts
        i18n.use("de")
        with mock.patch.dict(ml._cache, {"instr": {"1": {"flute": 0.9}}}), mock.patch.object(ml, "_refresh"):
            for q in ("flöte", "flote"):
                self.assertEqual([x["ids"] for x in ml.search_instruments(q, self.lib)], [["flute"]], q)
        cfg = {"welten": [{"name": "Weihnachten für alle"}], "stile": []}
        with mock.patch.object(ml, "search_themes", return_value=[{"id": "christmas"}]):
            self.assertEqual(web._search_themes("fur alle", cfg, self.lib), [])   # the interface lists the world

    def test_the_titles_are_prepared_once_per_song_list(self):
        with mock.patch.object(scenes, "searchable", wraps=scenes.searchable) as fn:
            web.api_search({"q": "elodie"})
            first = fn.call_count
            web.api_search({"q": "elodie"})
            self.assertLessEqual(fn.call_count - first, first - len(TITLES))


class LyricLineTest(unittest.TestCase):
    def test_the_line_shown_is_the_one_typed(self):
        liedtext.DB_FILE.unlink(missing_ok=True)
        self.addCleanup(liedtext.DB_FILE.unlink, missing_ok=True)
        lib = Library([song("a")])
        lib.path_loader = lambda: ({}, {"a": "The first line of it\nUne impression de déjà vu\nAnd you can’t stop now"})   # embedded
        liedtext.update(lib, base_config())
        for q, line in (("deja vu", "Une impression de déjà vu"), ("déjà vu", "Une impression de déjà vu"),
                        ("can't stop", "And you can’t stop now"), ("can’t stop", "And you can’t stop now")):
            self.assertEqual([(h["line"], h["exact"]) for h in liedtext.search(q)], [(line, True)], q)


if __name__ == "__main__":
    unittest.main()

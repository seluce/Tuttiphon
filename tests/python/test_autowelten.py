"""app/autowelten.py: music worlds emerge by themselves from genres, Last.fm tags, language and decade.
Without network and without real data – Last.fm, taste and lyrics language are replaced or empty."""
from tests.python import env  # noqa: F401  (before app.*)

import json
import unittest
from unittest import mock

from app import autowelten, config, lastfm, rules, taste
from app.rules import Library, BuildContext
from tests.python.factory import base_config, song


def band(name, n, genres=(), year=2010, titles="Lied", album=None):
    return [song(f"{name}-{k}", f"{titles} {k}", artist=name, album=album or f"{name} Album", genres=list(genres), year=year)
            for k in range(n)]


def library():
    songs = []
    for name in ("Euro A", "Euro B", "Euro C", "Euro D"):
        songs += band(name, 20, ["Eurodance", "Pop"], 1995)
    for name in ("Rap Eins", "Rap Zwei"):
        songs += band(name, 15, ["Hip Hop"], 2015, titles="Ich bin nicht der und die")
    for name in ("Rapper One", "Rapper Two"):
        songs += band(name, 15, ["Hip Hop"], 2015, titles="I love you and the night")
    for name in ("Synth 1", "Synth 2", "Synth 3", "Synth 4", "Synth 5"):
        songs += band(name, 20, ["Synth-Pop"], 1984)
    songs += band("Kelly", 3, ["Pop"], 2018)
    return Library(songs)


class AutoWorldsTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        autowelten._memo.clear()
        lastfm._mem.update(stamp=None, data=None)
        lastfm.STATE_FILE.write_text(json.dumps({"artists": {
            "Kelly": {"tags": [["80s", 100], ["pop", 80]]},
        }}))
        self.addCleanup(lastfm.STATE_FILE.unlink, missing_ok=True)
        p = mock.patch.object(taste, "profile", return_value=None)
        p.start()
        self.addCleanup(p.stop)
        self.lib = library()

    def test_profiles_language_and_era(self):
        prof = autowelten.profiles(self.lib)
        self.assertEqual(prof["Rap Eins"]["lang"], "de")
        self.assertEqual(prof["Rapper One"]["lang"], "en")
        self.assertEqual(prof["Euro A"]["era"], 1995)
        self.assertEqual(prof["Kelly"]["decades"], {1980})

    def test_assign_uses_language_and_decades(self):
        a = autowelten.assign(self.lib)
        self.assertEqual(a["primary"]["Euro A"][0], "eurodance")
        self.assertEqual(a["primary"]["Rap Eins"][0], "deutschrap")
        self.assertEqual(a["primary"]["Rapper One"][0], "hiphop")
        self.assertIn("Synth 1", a["members"]["achtziger"])
        self.assertIn("Kelly", a["members"]["achtziger"])        # Last.fm says 80s, even if the years are recent
        self.assertNotIn("Euro A", a["members"].get("achtziger", []))

    def test_candidates_and_sync(self):
        cfg = base_config()
        config.save_config(cfg)
        found = {c["scene"]["id"]: c for c in autowelten.candidates(cfg, self.lib)}
        self.assertIn("eurodance", found)
        self.assertIn("achtziger", found)
        self.assertNotIn("deutschrap", found)     # too few: 2 bands, and nobody listens to them much
        made = autowelten.sync(self.lib)
        self.assertEqual({m["id"] for m in made}, {"eurodance", "achtziger"})
        cfg = config.load_config()
        w = next(x for x in cfg["welten"] if x["id"] == "eurodance")
        self.assertTrue(w["autoScene"] and w["auto"])
        self.assertEqual(set(rules.welt_artists(w, BuildContext(self.lib))), {"Euro A", "Euro B", "Euro C", "Euro D"})
        self.assertEqual(autowelten.sync(self.lib), [])   # already there

    def test_dismissed_and_switched_off(self):
        cfg = base_config()
        cfg["dismissed"] = ["scene|eurodance"]
        cfg["settings"]["welten"] = {"auto": False}
        config.save_config(cfg)
        self.assertEqual(autowelten.sync(self.lib), [])
        cfg["settings"]["welten"] = {"auto": True}
        config.save_config(cfg)
        self.assertEqual({m["id"] for m in autowelten.sync(self.lib)}, {"achtziger"})

    def test_existing_world_with_same_bands_is_not_duplicated(self):
        cfg = base_config()
        cfg["welten"].append({"id": "dance", "name": "Dance", "artists": ["Euro A", "Euro B", "Euro C"]})
        config.save_config(cfg)
        self.assertNotIn("eurodance", {c["scene"]["id"] for c in autowelten.candidates(cfg, self.lib)})

    def test_heard_lowers_the_bar(self):
        cfg = base_config()
        with mock.patch.object(autowelten, "_heard_shares", return_value={"Jonas": {"Rap Eins": 0.3, "Rap Zwei": 0.1}}):
            found = {c["scene"]["id"]: c for c in autowelten.candidates(cfg, self.lib)}
        self.assertEqual(found["deutschrap"]["heard"], ["Jonas"])


class LanguagesTest(unittest.TestCase):
    """Worlds for every language of the interface – not only German and English."""

    def setUp(self):
        env.reset_caches()
        autowelten._memo.clear()
        lastfm._mem.update(stamp=None, data=None)
        lastfm.STATE_FILE.write_text(json.dumps({"artists": {
            "Thrash One": {"tags": [["thrash metal", 100]]},
            "Seoul Girls": {"tags": [["k-pop", 100], ["pop", 60]]},
            "Mystery Rap": {"tags": [["deutschrap", 100]]},
        }}))
        self.addCleanup(lastfm.STATE_FILE.unlink, missing_ok=True)
        p = mock.patch.object(taste, "profile", return_value=None)
        p.start()
        self.addCleanup(p.stop)
        songs = (band("Chanteuse", 12, ["Pop"], titles="Je suis toujours avec toi dans la nuit")
                 + band("Rappeur", 12, ["Hip Hop"], titles="Je suis pas comme toi, c'est tout")
                 + band("Cantante", 12, ["Pop"], titles="Io voglio stare con te perché sei il mio amore")
                 + band("Rapero", 12, ["Hip Hop"], titles="Yo soy así, siempre contigo cuando estoy")
                 + band("Zanger", 12, ["Pop"], titles="Ik weet het niet, jij bent altijd voor mijn hart")
                 + band("Raper", 12, ["Hip Hop"], titles="Tylko ciebie, kiedy jestem już tak jak ty")
                 + band("Cantora", 12, ["Samba"], titles="Eu não sei, você é meu coração, estou aqui")
                 + band("Thrash One", 12, ["Metal"], titles="Kill the light")
                 + band("Seoul Girls", 12, ["K-Pop"], titles="사랑해 Love Shot")
                 + band("Rapper One", 12, ["Hip Hop"], titles="I love you and the night")
                 + band("Nameless Rap", 12, ["Hip Hop"], titles="Track")        # no lyrics, titles say nothing
                 + band("Nameless Pop", 12, ["Pop"], titles="Track")
                 + band("Mystery Rap", 12, [], titles="Track")
                 + band("Groupe Indé", 12, ["Indie Rock"], titles="Je suis toujours avec toi dans la nuit")
                 + band("Indieband", 12, ["Indie Rock"], titles="Ich bin nicht der und die")
                 + band("Bossa", 12, ["Bossa Nova"], titles="Eu não sei, você é meu coração, estou aqui"))
        self.lib = Library(songs)

    def test_language_of_titles(self):
        prof = autowelten.profiles(self.lib)
        self.assertEqual({a: prof[a]["lang"] for a in ("Chanteuse", "Cantante", "Rapero", "Zanger", "Raper", "Cantora")},
                         {"Chanteuse": "fr", "Cantante": "it", "Rapero": "es", "Zanger": "nl", "Raper": "pl",
                          "Cantora": "pt"})

    def test_an_album_name_counts_once(self):
        songs = band("Liedermacher", 12, titles="Ich bin da", album="Com com com com com")   # "com": Portuguese
        self.assertEqual(autowelten.profiles(Library(songs))["Liedermacher"]["lang"], "de")

    def test_each_language_finds_its_world(self):
        primary = {a: w for a, (w, _) in autowelten.assign(self.lib)["primary"].items()}
        self.assertEqual(primary["Chanteuse"], "fr-chanson")
        self.assertEqual(primary["Rappeur"], "fr-rap")
        self.assertEqual(primary["Cantante"], "it-pop")
        self.assertEqual(primary["Rapero"], "es-rap")
        self.assertEqual(primary["Zanger"], "nl-pop")
        self.assertEqual(primary["Raper"], "pl-rap")
        self.assertEqual(primary["Cantora"], "pt-mpb")
        self.assertEqual(primary["Thrash One"], "metal-modern")
        self.assertEqual(primary["Seoul Girls"], "asia-pop")
        self.assertEqual(primary["Rapper One"], "hiphop")        # English rap stays where it was
        self.assertEqual(primary["Bossa"], "pt-mpb")

    def test_unknown_language_goes_to_the_international_worlds(self):
        primary = {a: w for a, (w, _) in autowelten.assign(self.lib)["primary"].items()}
        self.assertEqual(primary["Nameless Rap"], "hiphop")     # not the German, French … rap world that comes first
        self.assertNotIn("Nameless Pop", primary)                # not Spanish pop: "pop" alone is too broad
        self.assertEqual(primary["Mystery Rap"], "deutschrap")  # what marks a language's world still counts

    def test_international_worlds_take_every_language(self):
        primary = {a: w for a, (w, _) in autowelten.assign(self.lib)["primary"].items()}
        self.assertEqual(primary["Groupe Indé"], "indie-rock")   # no French indie world – the international one
        self.assertEqual(primary["Indieband"], "deutsch-indie")  # a world of the band's language comes first
        self.assertEqual(primary["Rappeur"], "fr-rap")

    def test_every_scene_is_translated(self):
        from app import scenes
        for lang in ("de", "fr", "nl", "es", "it", "pt", "pl"):
            words = json.loads((config.ROOT / "app" / "locales" / lang / "scenes.json").read_text(encoding="utf-8"))
            for sc in scenes._raw():
                self.assertIn(sc["name"], words, lang)
                self.assertIn(sc["description"], words, lang)

if __name__ == "__main__":
    unittest.main()

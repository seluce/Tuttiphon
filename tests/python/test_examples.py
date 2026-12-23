"""A mix from examples (sonic.examples(), playlist "examples"): songs that sound like these, but not like those – every
example with its own closest songs, the closest more often, a song gone found again by band and title, without a sound
the band and similar bands; and where the format shows up (pool and weights of the mix, name, description, summary,
validation, duplicates)."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from unittest import mock

from app import classify, config, mixer, rules, sonic, suggest
from app.rules import Library
from tests.python.factory import song
from tests.python.test_similar import reset, vector, write_vectors
from tests.python.test_sonic import BANDS, config as sonic_config, library


def ref(lib, song_id):
    s = lib.songs[lib.index_of()[song_id]]
    return {"id": s["id"], "title": s["title"], "artist": s["artist"]}


class ExamplesTest(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        sonic._memo.clear()
        self.cfg, self.lib = sonic_config(), library()   # 8 bands × 6 songs: metal, folk, the children's music
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})
        self.all = frozenset(range(len(self.lib.songs)))
        small = mock.patch.object(sonic, "EXAMPLE_MIN", 8)   # 48 songs: a quarter per example (12)
        small.start()
        self.addCleanup(small.stop)

    def scenes(self, got):
        return {BANDS[self.lib.songs[i]["artist"]] for i in got}

    def ex(self, like, unlike=()):
        out = {"like": [ref(self.lib, x) for x in like]}
        if unlike:
            out["unlike"] = [ref(self.lib, x) for x in unlike]
        return out

    def test_songs_like_one_example(self):
        got = sonic.examples(self.lib, self.all, self.ex(["Eisen-0"]))
        self.assertEqual(len(got), 12)                                         # a quarter of the songs
        self.assertEqual(self.scenes(got), {"metal"})
        me = self.lib.index_of()["Eisen-0"]
        self.assertEqual(got[me], sonic.EXAMPLE_WEIGHT[0])                     # the example itself: the closest
        self.assertTrue(all(sonic.EXAMPLE_WEIGHT[1] <= w <= sonic.EXAMPLE_WEIGHT[0] for w in got.values()))
        self.assertGreater(len(set(got.values())), 5)                          # the closer, the more often

    def test_every_example_brings_its_own_songs(self):
        got = sonic.examples(self.lib, self.all, self.ex(["Eisen-0", "Harfe-0"]))
        scenes = [BANDS[self.lib.songs[i]["artist"]] for i in got]
        self.assertEqual((scenes.count("metal"), scenes.count("folk")), (12, 12))   # both alike, not the closer one
        within = frozenset(i for i in self.all if BANDS[self.lib.songs[i]["artist"]] == "folk")
        self.assertTrue(set(sonic.examples(self.lib, within, self.ex(["Eisen-0", "Harfe-0"]))) <= within)

    def test_but_not_like_those(self):
        before = sonic.examples(self.lib, self.all, self.ex(["Eisen-0", "Harfe-0"]))
        got = sonic.examples(self.lib, self.all, self.ex(["Eisen-0", "Harfe-0"], ["Stahl-0"]))
        metal = lambda x: sum(BANDS[self.lib.songs[i]["artist"]] == "metal" for i in x)   # noqa: E731
        self.assertNotIn(self.lib.index_of()["Stahl-0"], got)                   # never the song itself …
        self.assertLess(metal(got), metal(before) / 2)                          # … and hardly what sounds like it
        self.assertEqual({i for i in got if i not in before}, set())
        self.assertEqual({i for i in before if BANDS[self.lib.songs[i]["artist"]] == "folk"} - set(got), set())

    def test_a_song_gone_is_found_by_band_and_title(self):
        moved = {**ref(self.lib, "Harfe-0"), "id": "old-flac-id"}              # converted: a new id in Navidrome
        got = sonic.examples(self.lib, self.all, {"like": [moved]})
        self.assertEqual(self.scenes(got), {"folk"})
        self.assertEqual(sonic.examples(self.lib, self.all, {"like": [{**moved, "title": "Gibt es nicht"}]}), {})

    def test_a_song_gone_is_not_replaced_by_its_live_version(self):
        songs = [song("live", title="Song (Live in Berlin)", artist="Harfe"), song("mix", title="Song - Club Mix", artist="Harfe"),
                 song("other", title="Song", artist="Dudel"), song("studio", title="song", artist="Harfe")]

        def found(title, songs):
            return songs[sonic.example_song(Library(songs), {"id": "old", "title": title, "artist": "Harfe"})]["id"]
        self.assertEqual(found("Song", songs), "studio")
        self.assertEqual(found("Song - Club Mix", songs), "mix")
        self.assertEqual(found("Song", songs[:3]), "live")   # the plain one is gone: another version

    def test_without_any_sound_the_band_and_similar_bands(self):
        write_vectors({})
        sonic._memo.clear()
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: [seeds[0], "Dudel"]):
            got = sonic.examples(self.lib, self.all, self.ex(["Harfe-0"]))
        self.assertEqual({self.lib.songs[i]["artist"] for i in got}, {"Harfe", "Dudel"})


class ExampleMixTest(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        sonic._memo.clear()
        mixer.MIX_STATE.unlink(missing_ok=True)
        self.addCleanup(mixer.MIX_STATE.unlink, missing_ok=True)
        self.cfg, self.lib = sonic_config(), library()
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})
        small = mock.patch.object(sonic, "EXAMPLE_MIN", 8)
        small.start()
        self.addCleanup(small.stop)
        self.p = {"id": "wie", "person": "niklas", "welt": rules.ALL, "stil": rules.ALL, "type": "mix",
                  "examples": {"like": [ref(self.lib, "Eisen-0"), ref(self.lib, "Harfe-0")],
                               "unlike": [ref(self.lib, "Stahl-0")]},
                  "mix": {"size": 10, "perArtist": 2, "every": "week"}}

    def test_the_mix_takes_its_songs_from_the_examples(self):
        res = rules.preview(self.cfg, self.lib, self.p, sample=40)
        pool = sonic.examples(self.lib, frozenset(self.lib.match(res["nsp"])), self.p["examples"])
        chosen = [self.lib.index_of()[x["id"]] for x in res["sample"]]
        self.assertEqual(res["pool"], len(pool))
        self.assertTrue(chosen)
        self.assertTrue(set(chosen) <= set(pool))
        self.assertFalse({"Kita", "Sandkasten", "Stahl"} & {self.lib.songs[i]["artist"] for i in chosen})
        adjust = {}
        mixer.example_sound(self.lib, frozenset(pool) | {self.lib.index_of()["Kita-0"]}, self.p["examples"], adjust)
        self.assertEqual(adjust["Eisen-0"], sonic.EXAMPLE_WEIGHT[0])            # the closest more often
        self.assertLess(adjust["Kita-0"], 1)

    def test_name_description_and_summary(self):
        self.assertEqual(rules.playlist_name(self.cfg, self.p), "Sounds like “Eisen Lied 0” & “Harfe Lied 0”")
        three = {**self.p, "welt": "metal", "person": "jonas",
                 "examples": {"like": [ref(self.lib, x) for x in ("Eisen-0", "Harfe-0", "Dudel-1")]}}
        self.assertEqual(rules.playlist_name(self.cfg, three), "Jonas · Sounds like “Eisen Lied 0” & “Harfe Lied 0” … · Metal")
        self.assertIn("songs like “Eisen Lied 0” & “Harfe Lied 0”, not like “Stahl Lied 0”", rules.describe(self.cfg, self.p))
        self.assertIn("songs like “Eisen Lied 0”, “Harfe Lied 0” & “Dudel Lied 1”,", rules.describe(self.cfg, three))
        lines = rules.summary(self.cfg, self.p)
        self.assertTrue(any(x.startswith("Sounds like “Eisen Lied 0” by Eisen and “Harfe Lied 0” by Harfe – ") for x in lines))
        self.assertTrue(any(x.startswith("But not like “Stahl Lied 0” by Stahl – ") for x in lines))

    def test_a_mix_from_the_sound_map_is_named_after_its_bands(self):
        area = {**self.p, "examples": {"like": self.p["examples"]["like"], "area": ["Eisen", "Harfe", "Dudel"]}}
        self.assertEqual(rules.playlist_name(self.cfg, area), "Sound map · Eisen & Harfe …")
        self.assertEqual(rules.playlist_name(self.cfg, {**area, "welt": "metal", "person": "jonas"}),
                         "Jonas · Sound map · Eisen & Harfe … · Metal")
        self.assertIn("songs like the area of the sound map around Eisen, Harfe & Dudel", rules.describe(self.cfg, area))
        lines = rules.summary(self.cfg, area)
        self.assertIn("From the sound map: the area around Eisen, Harfe and Dudel", lines)
        self.assertTrue(any(x.startswith("Sounds like “Eisen Lied 0” by Eisen") for x in lines))   # the examples too
        one = {**area, "examples": {**area["examples"], "area": ["Eisen"]}}
        self.assertEqual(rules.playlist_name(self.cfg, one), "Sound map · Eisen")
        # “but not like” added in the editor: the songs name it again
        self.assertTrue(rules.playlist_name(self.cfg, {**self.p, "examples": {**self.p["examples"], "area": ["Eisen"]}})
                        .startswith("Sounds like “Eisen Lied 0”"))

    @env.german
    def test_the_name_in_german(self):
        area = {**self.p, "examples": {"like": self.p["examples"]["like"], "area": ["Eisen", "Harfe", "Dudel"]}}
        self.assertEqual(rules.playlist_name(self.cfg, area), "Klangkarte · Eisen & Harfe …")
        self.assertIn("Songs wie die Gegend der Klangkarte rund um Eisen, Harfe & Dudel", rules.describe(self.cfg, area))

    def test_validation(self):
        def check(p):
            config.validate_config({**self.cfg, "playlists": [p]})
        check(self.p)                                                           # “All × Everything” is fine with examples
        song = ref(self.lib, "Eisen-0")
        check({**self.p, "examples": {"like": [song], "area": ["Eisen", "Harfe", "Dudel"]}})   # from the sound map
        for bad in ({"like": []}, {"like": [song] * 11}, {"like": [{"title": "ohne id"}]}, {"unlike": [song]},
                    {"like": [{**song, "title": 5}]}, [song], {"like": [song], "area": []}, {"like": [song], "area": "Eisen"},
                    {"like": [song], "area": ["a", "b", "c", "d"]}, {"like": [song], "area": [""]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check({**self.p, "examples": bad})
        with self.assertRaises(ValueError):
            check({**self.p, "type": None})                                     # only as a mix

    def test_other_examples_are_another_mix(self):
        other = {**self.p, "id": "wie-2", "examples": {"like": [ref(self.lib, "Dudel-0")]}}
        cfg = {**self.cfg, "playlists": [self.p, other]}
        self.assertEqual(suggest.duplicate_playlists(cfg), [])
        self.assertNotEqual(suggest.key_of(self.p), suggest.key_of(other))
        self.assertNotEqual(mixer.settings_key(cfg, self.p), mixer.settings_key(cfg, other))
        self.assertEqual(len(suggest.duplicate_playlists({**cfg, "playlists": [self.p, {**self.p, "id": "wie-3"}]})), 1)


if __name__ == "__main__":
    unittest.main()

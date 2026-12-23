"""Sound map (app/soundmap.py, the page “Sound map”): songs that sound alike lie close together, a later map stays where
the last one was, songs that got a vector later are placed without a new map, a marked part of the map is split into
areas – and the endpoints: kid-safe mode, the account's own plays, the examples of a mix from a part of the map.

The vectors are made up like in test_similar: four scenes with their own direction, a large common part, a little
noise per song. No Essentia needed."""
from tests.python import env  # noqa: F401  (before app.*)

import errno
import json
import math
import random
import statistics
import threading
import time
import unittest
from unittest import mock

from app import auth, config, similar, soundmap, web
from app.navidrome import NavidromeError
from app.rules import Library
from tests.python.factory import base_config, song
from tests.python.test_similar import reset as reset_vectors, write_vectors as write_raw

DIM = similar.DIM
_rnd = random.Random(5)
COMMON = [_rnd.gauss(0, 1) for _ in range(DIM)]
SCENES = {name: [_rnd.gauss(0, 1) for _ in range(DIM)] for name in ("metal", "kinder", "folk", "pop")}
# three bands per scene – the first of metal, kinder and folk are in the music worlds of base_config()
BANDS = {"Iron Test": "metal", "Stahl": "metal", "Blech": "metal", "Band A": "kinder", "Band B": "kinder",
         "Kita": "kinder", "Spielleute": "folk", "Harfe": "folk", "Dudel": "folk", "Popband": "pop",
         "Schlager": "pop", "Disco": "pop"}
PER_BAND = 20   # 240 songs: more than soundmap.MIN_SONGS
ADMIN = {"user": "admin", "role": "admin", "own": None, "persons": [], "local": True}
JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}
NOBODY = {"user": None, "role": "none", "own": None, "persons": [], "local": False}


def vector(scene, seed):
    rnd = random.Random(seed)
    return [1.5 * c + s + 0.35 * rnd.gauss(0, 1) for c, s in zip(COMMON, SCENES[scene])]


def songs(per_band=PER_BAND, start=0):
    """{song id: (band, scene)} – song id "<band>-<n>"."""
    return {f"{band}-{n}": (band, scene) for band, scene in BANDS.items() for n in range(start, start + per_band)}


def write_vectors(ids):
    write_raw({sid: vector(scene, sid) for sid, (_band, scene) in ids.items()})


def reset():
    reset_vectors()
    soundmap.STATE_FILE.unlink(missing_ok=True)
    soundmap._mem.update(stamp=None, map=None, pause=0.0)
    soundmap._job.update(thread=None, again=0.0)


def centre(points):
    return (statistics.fmean(p[0] for p in points), statistics.fmean(p[1] for p in points))


class Base(unittest.TestCase):
    def setUp(self):
        self.assertIn(env.ROOT, soundmap.STATE_FILE.parents)   # never the real data
        reset()
        self.addCleanup(reset)
        self.ids = songs()
        write_vectors(self.ids)

    def by_scene(self, places):
        out = {}
        for sid, xy in places.items():
            out.setdefault(self.ids[sid][1], []).append(xy)
        return out


class MapTest(Base):
    def test_songs_that_sound_alike_lie_together(self):
        data = soundmap._build()
        places = data["songs"]
        self.assertEqual(set(places), set(self.ids))
        self.assertTrue(all(0 <= v <= soundmap.SCALE for xy in places.values() for v in xy))
        self.assertEqual(len(data["centres"]), soundmap.AREAS_MIN)          # 240 songs: the fewest areas
        scenes = self.by_scene(places)
        middle = {s: centre(p) for s, p in scenes.items()}
        apart = min(math.dist(middle[a], middle[b]) for a in middle for b in middle if a < b)
        for scene, points in scenes.items():
            spread = statistics.fmean(math.dist(p, middle[scene]) for p in points)
            self.assertLess(spread, apart / 2, scene)                       # a scene is a region of its own
            # every song lies closer to its own scene than to any other
            self.assertTrue(all(min(middle, key=lambda s: math.dist(p, middle[s])) == scene for p in points))

    def test_the_same_songs_give_the_same_map(self):
        first = soundmap._build()["songs"]
        soundmap._mem.update(stamp=None, map=None)
        self.assertEqual(soundmap._build()["songs"], first)

    def test_a_later_map_stays_where_the_last_one_was(self):
        old = soundmap._build()
        soundmap._save(old)
        self.assertFalse(soundmap._due(old))
        more = {**self.ids, **songs(per_band=3, start=PER_BAND)}            # 36 new songs: 15 % more
        write_vectors(more)
        self.assertTrue(soundmap._due(old))
        new = soundmap._build(old)
        moved = [math.dist(old["songs"][sid], new["songs"][sid]) for sid in self.ids]
        self.assertLess(statistics.median(moved), soundmap.SCALE * 0.08)    # turned and moved back onto the old one
        self.ids = more
        scenes = self.by_scene(new["songs"])
        middle = {s: centre(p) for s, p in scenes.items()}
        for sid in set(more) - set(old["songs"]):                            # the new songs: with their scene
            p = new["songs"][sid]
            self.assertEqual(min(middle, key=lambda s: math.dist(p, middle[s])), more[sid][1])

    def test_songs_analysed_later_are_placed_without_a_new_map(self):
        soundmap._save(soundmap._build())
        more = {**self.ids, **{f"Harfe-{n}": ("Harfe", "folk") for n in range(PER_BAND, PER_BAND + 6)}}
        write_vectors(more)
        self.assertFalse(soundmap._due(soundmap._load()))                    # 6 more: no new map
        self.assertFalse(soundmap.prepare())
        places = soundmap.current()
        self.assertEqual(set(places), set(more))
        self.ids = more
        middle = {s: centre(p) for s, p in self.by_scene(places).items()}
        for n in range(PER_BAND, PER_BAND + 6):
            p = places[f"Harfe-{n}"]
            self.assertEqual(min(middle, key=lambda s: math.dist(p, middle[s])), "folk")
        stored = json.loads(soundmap.STATE_FILE.read_text())["songs"]
        self.assertIn(f"Harfe-{PER_BAND}", stored)                          # kept for next time
        write_vectors({sid: self.ids[sid] for sid in list(self.ids)[:-6]})   # a song without a vector is left out
        self.assertNotIn(f"Harfe-{PER_BAND}", soundmap.current())

    def test_states_and_the_first_map_in_the_background(self):
        write_vectors({})
        self.assertEqual(soundmap.state(), "none")
        write_vectors(dict(list(self.ids.items())[:soundmap.MIN_SONGS - 1]))
        self.assertEqual(soundmap.state(), "few")
        self.assertFalse(soundmap.prepare())
        self.assertIsNone(soundmap.current())
        write_vectors(self.ids)
        self.assertEqual(soundmap.state(), "preparing")
        self.assertTrue(soundmap.prepare())
        soundmap._job["thread"].join(60)
        self.assertFalse(soundmap.building())
        self.assertEqual(soundmap.state(), "ready")
        self.assertEqual(set(soundmap.current()), set(self.ids))
        self.assertFalse(soundmap.prepare())                                 # not due again

    def drawn(self):
        """prepare(), and wait for the drawing it may have started."""
        soundmap.prepare()
        thread = soundmap._job["thread"]
        if thread:
            thread.join(60)

    def test_a_map_that_cannot_be_saved_is_drawn_once_and_shown(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(soundmap, "_build", wraps=soundmap._build) as build, \
                mock.patch.object(soundmap.events, "say") as say:
            with mock.patch.object(soundmap, "write_atomic", side_effect=full):
                for _ in range(3):                                           # the open page asks again
                    self.drawn()
                    self.assertEqual(set(soundmap.current()), set(self.ids))
                soundmap._job["again"] -= soundmap.RETRY                     # ten minutes later: still full
                self.drawn()
            self.assertEqual((build.call_count, say.call_count, soundmap.state()), (1, 1, "ready"))
            self.assertFalse(soundmap.STATE_FILE.exists())
            soundmap._job["again"] -= soundmap.RETRY
            self.drawn()                                                     # room again: saved, not drawn again
            self.assertEqual((build.call_count, say.call_count), (1, 1))
        self.assertEqual(set(json.loads(soundmap.STATE_FILE.read_text())["songs"]), set(self.ids))

    def test_a_drawing_that_fails_is_not_started_again_at_once(self):
        with mock.patch.object(soundmap, "_build", side_effect=ValueError("broken")) as build, \
                mock.patch.object(soundmap.events, "say") as say:
            for _ in range(3):
                self.drawn()
            self.assertEqual((build.call_count, say.call_count), (1, 1))
            soundmap._job["again"] -= soundmap.RETRY
            self.drawn()
            self.assertEqual((build.call_count, say.call_count), (2, 1))
        soundmap._job["again"] -= soundmap.RETRY
        self.drawn()
        self.assertEqual((soundmap.state(), soundmap._job["again"]), ("ready", 0.0))

    def test_a_map_that_cannot_be_read_for_a_moment_is_not_drawn_anew(self):
        self.drawn()
        known, stored = soundmap.current(), soundmap.STATE_FILE.read_text()
        failing = OSError(errno.EMFILE, "Too many open files")
        for text, in_memory in (("its file changed", known), ("right after a start", None)):
            with self.subTest(text), mock.patch.object(soundmap, "_build", wraps=soundmap._build) as build:
                soundmap._mem.update(stamp=None, map=soundmap._mem["map"] if in_memory else None, pause=0.0)
                with mock.patch.object(soundmap, "read_text", side_effect=failing) as read:
                    for _ in range(2):                                       # the open page asks again
                        self.drawn()
                        self.assertEqual(soundmap.current(), in_memory)
                    self.assertEqual(read.call_count, 1)                     # each try takes a second
                later = time.monotonic() + config.READ_AGAIN + 1
                with mock.patch.object(soundmap.time, "monotonic", return_value=later):
                    self.drawn()
                    self.assertEqual({s: list(xy) for s, xy in soundmap.current().items()}, {s: list(xy) for s, xy in known.items()})
                self.assertEqual((build.call_count, soundmap.STATE_FILE.read_text()), (0, stored))

    def test_a_page_does_not_put_its_older_map_over_a_new_one(self):
        """The page places songs that are new on the map while the new map is saved."""
        old = {**soundmap._build(), "built": "2026-12-01T10:00:00", "count": 100}   # the songs grew: due
        old["songs"] = dict(list(old["songs"].items())[:100])
        soundmap._save(old)
        placing, saved, place = threading.Event(), threading.Event(), soundmap._place

        def slow(sids, *a):
            if threading.current_thread() is page:
                placing.set()
                saved.wait(60)
            return place(sids, *a)
        got = {}
        page = threading.Thread(target=lambda: got.update(soundmap.current()))
        with mock.patch.object(soundmap, "_place", slow):
            page.start()
            self.assertTrue(placing.wait(60))
            self.drawn()
            saved.set()
            page.join(60)
        stored = json.loads(soundmap.STATE_FILE.read_text())
        self.assertNotEqual(stored["built"], old["built"])
        self.assertFalse(soundmap._due(soundmap._load()))
        self.assertEqual({sid: list(xy) for sid, xy in got.items()}, stored["songs"])


class PartsTest(Base):
    def test_a_marked_part_is_split_by_sound(self):
        picked = [sid for sid, (_b, scene) in self.ids.items() if scene in ("metal", "folk")]
        got = soundmap.parts(picked + ["unknown"], 2)
        self.assertEqual(len(got), 2)
        self.assertEqual(sorted(len(p) for p in got), [60, 60])
        self.assertEqual(sorted({self.ids[sid][1] for sid in p}.pop() for p in got), ["folk", "metal"])
        for part in got:                                                     # one scene each, the most typical first
            self.assertEqual(len({self.ids[sid][1] for sid in part}), 1)
        self.assertEqual(len(soundmap.parts(picked[:3], 10)), 3)            # never more areas than songs
        self.assertEqual(soundmap.parts(["unknown"], 2), [])


class EndpointTest(Base):
    def setUp(self):
        super().setUp()
        self.lib = Library([song(sid, title=f"Lied {sid}", artist=band, album=band) for sid, (band, _s) in self.ids.items()])
        self.cfg = base_config()
        self.cfg["personen"][1]["clean"] = True                              # Jonas: kid-safe mode
        for x in (mock.patch.object(web.CACHE, "get", lambda **_kw: self.lib), mock.patch.object(web, "load_config", lambda: self.cfg),
                  mock.patch.object(web.liedtext, "derb", lambda allow=(): frozenset({"Kita-0", "Harfe-0"}))):
            x.start()
            self.addCleanup(x.stop)
        self.addCleanup(auth.set_current, NOBODY)
        auth.set_current(ADMIN)

    def test_the_map_while_it_is_being_drawn(self):
        with mock.patch.object(soundmap, "prepare") as prepare:
            got = web.api_soundmap()
        prepare.assert_called_once()
        self.assertEqual(got, {"state": "preparing", "analysed": len(self.ids), "needed": soundmap.MIN_SONGS})
        write_vectors(dict(list(self.ids.items())[:10]))
        self.assertEqual(web.api_soundmap()["state"], "few")

    def test_the_map_with_bands_worlds_and_kid_safe_mode(self):
        soundmap._save(soundmap._build())
        got = web.api_soundmap()
        self.assertEqual(got["state"], "ready")
        cols = got["points"]
        self.assertEqual({len(v) for v in cols.values()}, {len(self.ids)})
        self.assertEqual(set(got["bands"]), set(BANDS))
        worlds = [w["id"] for w in got["worlds"]]
        self.assertEqual(worlds, ["kinder", "metal", "mittelalter"])
        world = {got["bands"][b]: w for b, w in zip(cols["band"], cols["world"])}
        self.assertEqual(world["Iron Test"], worlds.index("metal"))
        self.assertEqual(world["Band B"], worlds.index("kinder"))
        self.assertEqual(world["Popband"], -1)                               # in no music world
        self.assertIn("Kita-0", cols["id"])                                  # the administrator sees every song
        auth.set_current(JONAS)
        cols = web.api_soundmap()["points"]
        self.assertEqual(len(cols["id"]), len(self.ids) - 2)
        self.assertNotIn("Kita-0", cols["id"])                               # kid-safe mode: rude songs stay off the map

    def test_what_the_account_listens_to(self):
        played = Library([song("Stahl-1", plays=4), song("Stahl-2", plays=0), song("Dudel-3", plays=1)])
        auth.set_current(JONAS)
        with mock.patch.object(web.stats, "songs_for", return_value=played) as songs_for:
            self.assertEqual(sorted(web.api_soundmap_heard()["ids"]), ["Dudel-3", "Stahl-1"])
        self.assertEqual(songs_for.call_args.args[0], "Jonas")              # the plays of their own person
        auth.set_current(ADMIN)                                              # no person of their own
        self.assertEqual(web.api_soundmap_heard(), {"ids": None})
        auth.set_current(JONAS)
        for error in (NavidromeError("offline"), ValueError("No password is stored for “Jonas”")):   # not “nothing played”
            with mock.patch.object(web.stats, "songs_for", side_effect=error), self.assertRaises(type(error)):
                web.api_soundmap_heard()

    def test_a_part_of_the_map_as_examples(self):
        auth.set_current(JONAS)
        picked = [sid for sid, (_b, scene) in self.ids.items() if scene in ("metal", "folk")]
        got = web.api_soundmap_area({"ids": picked})
        self.assertEqual((got["songs"], got["bands"]), (119, 6))            # Harfe-0: kid-safe mode
        self.assertEqual(len(got["like"]), round(119 / web.MAP_PER_EXAMPLE))
        bands = [x["artist"] for x in got["like"]]
        self.assertEqual(len(bands), len(set(bands)))                        # a band only once while others are at hand
        self.assertTrue(all(self.ids[x["id"]][1] in ("metal", "folk") and x["id"] != "Harfe-0" for x in got["like"]))
        self.assertEqual(got["like"][0]["title"], f"Lied {got['like'][0]['id']}")
        # the biggest bands name the mix: 20 songs each, Harfe 19 (kid-safe mode) – then by name
        self.assertEqual(got["area"], ["Blech", "Dudel", "Iron Test"])
        many = web.api_soundmap_area({"ids": list(self.ids)})
        self.assertLessEqual(len(many["like"]), web.EXAMPLES_MAX)
        for bad in ({}, {"ids": []}, {"ids": "Stahl-1"}, {"ids": ["unknown", 3]}, {"ids": ["Harfe-0"]}):
            with self.assertRaises(ValueError):
                web.api_soundmap_area(bad)


if __name__ == "__main__":
    unittest.main()

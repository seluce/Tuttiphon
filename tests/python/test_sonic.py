"""Sound similarity for the Navidrome plugin (app/sonic.py): similar songs, songs like a band or an album, similar
bands, a sound path between two songs – from made-up sound vectors (see test_similar.py) – and the plugin's key."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import json
import time
import unittest
from unittest import mock

from app import auth, classify, playlists, rueckblick, sonic, web
from app.rules import Library
from tests.python.factory import base_config, song
from tests.python.test_audit_server import request
from tests.python.test_similar import reset, vector, write_vectors

# bands of three scenes – the children's bands are in the separate world "kinder"
BANDS = {"Eisen": "metal", "Stahl": "metal", "Blech": "metal", "Kita": "kinder", "Sandkasten": "kinder",
         "Harfe": "folk", "Dudel": "folk", "Flöte": "folk"}


def library(per_band=6):
    return Library([song(f"{b}-{n}", title=f"{b} Lied {n}", artist=b, album=f"Album {b} {n // 3}", album_id=f"al-{b}-{n // 3}")
                    for b in BANDS for n in range(per_band)])


def config():
    cfg = base_config()
    cfg["welten"][0].update(artists=["Kita", "Sandkasten"], genres=[])   # the children's music
    cfg["settings"]["allMinRating"] = 0
    return cfg


class SonicTest(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        sonic._memo.clear()
        self.cfg, self.lib = config(), library()
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})

    def bands(self, scored):
        return [self.lib.songs[i]["artist"] for i, _sc in scored]

    def test_similar_songs_sound_alike_and_stay_out_of_the_children_music(self):
        got = sonic.similar_songs(self.cfg, self.lib, "Eisen-0", 12)
        bands = self.bands(got)
        self.assertTrue(got)
        self.assertNotIn("Eisen-0", [self.lib.songs[i]["id"] for i, _sc in got])
        self.assertTrue(set(bands[:6]) <= {"Eisen", "Stahl", "Blech"})        # the nearest: metal
        self.assertFalse({"Kita", "Sandkasten"} & set(bands))                 # a separate world stays out …
        self.assertTrue(all(0 <= sc <= 1 for _i, sc in got))
        self.assertLessEqual(max(bands.count(b) for b in set(bands)), 3)      # a few per band
        kids = self.bands(sonic.similar_songs(self.cfg, self.lib, "Kita-0", 6))
        self.assertTrue(set(kids[:3]) <= {"Kita", "Sandkasten"})              # … unless the song is from it

    def test_without_a_vector_the_radio_fills_in(self):
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs) if s["artist"] != "Harfe"})
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: ["Harfe", "Dudel"]):
            got = self.bands(sonic.similar_songs(self.cfg, self.lib, "Harfe-0", 6))
        self.assertTrue(got)
        self.assertTrue(set(got) <= {"Harfe", "Dudel"})

    def test_artist_album_and_similar_bands(self):
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: [seeds[0], "Stahl", "Blech", "Kita"]):
            radio = self.bands(sonic.songs_like_artist(self.cfg, self.lib, name="Eisen", count=12))
            by_id = self.bands(sonic.songs_like_artist(self.cfg, self.lib, artist_id="ar-Eisen", count=12))
            near = sonic.similar_artists(self.cfg, self.lib, name="Eisen", limit=5)
        self.assertIn("Eisen", radio)
        self.assertLessEqual(radio.count("Eisen"), 4)                         # the band itself: up to a third
        self.assertTrue(set(radio) <= {"Eisen", "Stahl", "Blech", "Harfe", "Dudel", "Flöte"})
        self.assertEqual(radio, by_id)
        self.assertEqual(near, [("Stahl", "ar-Stahl"), ("Blech", "ar-Blech")])   # never itself, no children's band
        album = sonic.songs_like_album(self.cfg, self.lib, album_id="al-Harfe-0", count=6)
        ids = [self.lib.songs[i]["id"] for i, _sc in album]
        self.assertTrue(ids)
        self.assertFalse({"Harfe-0", "Harfe-1", "Harfe-2"} & set(ids))      # not from the album itself
        self.assertTrue(set(self.bands(album)[:3]) <= {"Harfe", "Dudel", "Flöte"})

    def test_an_artist_who_only_takes_part(self):
        self.lib.songs[0]["artists"].append({"id": "ar-Gast", "name": "Gast"})   # on one Eisen song
        sonic._memo.clear()
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: [seeds[0], "Stahl"]):
            by_id = self.bands(sonic.songs_like_artist(self.cfg, self.lib, artist_id="ar-Gast", count=6))
            by_name = sonic.similar_artists(self.cfg, self.lib, name="gast", limit=3)
        self.assertTrue(by_id)
        self.assertTrue(set(by_id) <= {"Eisen", "Stahl", "Blech"})   # the band it plays with: Eisen
        self.assertEqual(by_name, [("Stahl", "ar-Stahl")])

    def test_path_from_metal_to_folk(self):
        got = sonic.path(self.cfg, self.lib, "Eisen-0", "Harfe-0", 8)
        ids = [self.lib.songs[i]["id"] for i, _sc in got]
        self.assertEqual((ids[0], ids[-1], len(ids)), ("Eisen-0", "Harfe-0", 8))
        self.assertEqual(len(set(ids)), 8)
        scenes = [BANDS[self.lib.songs[i]["artist"]] for i, _sc in got]
        self.assertEqual(scenes[1], "metal")                                  # starts close to the start …
        self.assertEqual(scenes[-2], "folk")                                  # … and ends close to the end
        self.assertEqual(sonic.path(self.cfg, self.lib, "Eisen-0", "gibt-es-nicht", 8), [])

    def test_path_without_any_sound(self):
        write_vectors({})
        sonic._memo.clear()
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: list(seeds)):
            songs = sonic.answer(self.cfg, self.lib, "path", {"from": "Eisen-0", "to": "Harfe-0", "count": "8"})["songs"]
            self.assertEqual(sonic.answer(self.cfg, self.lib, "path", {"from": "Eisen-0", "to": "-", "count": "8"})["songs"], [])
        self.assertEqual((songs[0]["id"], songs[-1]["id"], len(songs)), ("Eisen-0", "Harfe-0", 8))
        self.assertEqual([x["artist"] for x in songs], ["Eisen"] * 4 + ["Harfe"] * 4)   # like the start, then like the end

    def test_a_song_without_a_vector_takes_the_sound_of_its_album(self):
        vecs = {x["id"]: vector(BANDS[x["artist"]], k) for k, x in enumerate(self.lib.songs) if x["id"] != "Harfe-0"}
        write_vectors(vecs)
        sonic._memo.clear()
        got = sonic.similar_songs(self.cfg, self.lib, "Harfe-0", 8)
        scores = [sc for _i, sc in got]
        self.assertEqual(scores, sorted(scores, reverse=True))                 # most similar first
        self.assertGreater(scores[0], 0.5)                                     # real closeness, not a placeholder
        self.assertTrue(set(self.bands(got)[:3]) <= {"Harfe", "Dudel", "Flöte"})
        ids = [self.lib.songs[i]["id"] for i, _sc in sonic.path(self.cfg, self.lib, "Harfe-0", "Eisen-0", 6)]
        self.assertEqual((ids[0], ids[-1], len(ids)), ("Harfe-0", "Eisen-0", 6))   # a path also without its own vector

    def test_radio_scores_stay_below_the_real_ones(self):
        write_vectors({x["id"]: vector(BANDS[x["artist"]], k) for k, x in enumerate(self.lib.songs)
                       if x["artist"] != "Harfe"})   # a whole band without vectors: no stand-in either
        sonic._memo.clear()
        with mock.patch.object(sonic.similar.Index, "centroid", lambda self, artist: None), \
                mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: ["Harfe", "Dudel"]):
            got = sonic.similar_songs(self.cfg, self.lib, "Harfe-0", 6)
        scores = [sc for _i, sc in got]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertLessEqual(scores[0], 0.5)
        self.assertGreater(scores[0], scores[-1])                              # falling over the places, not all 0.5

    def test_path_has_few_songs_per_band(self):
        got = sonic.path(self.cfg, self.lib, "Eisen-0", "Harfe-0", 16)
        bands = self.bands(got[1:-1])
        self.assertLessEqual(max(bands.count(b) for b in set(bands)), 2)      # round(16 / 8)
        same = sonic.path(self.cfg, self.lib, "Eisen-0", "Eisen-0", 5)
        self.assertEqual(self.lib.songs[same[0][0]]["id"], "Eisen-0")
        self.assertEqual(len({i for i, _sc in same}), 5)                       # not the song twice

    def test_recordings(self):
        seen = sonic._Seen()
        base = {"artist": "Eisen", "duration": 200}
        self.assertTrue(seen.add({**base, "title": "Lied"}))
        self.assertFalse(seen.add({**base, "title": "Lied (Remastered)", "duration": 202}))   # the same recording
        self.assertTrue(seen.add({**base, "title": "Lied (Teil 2)"}))                          # a part of its own
        self.assertTrue(seen.add({**base, "title": "Intro", "duration": 40}))
        self.assertTrue(seen.add({**base, "title": "Intro", "duration": 75}))                  # another album's intro

    def test_artist_ids_and_guests(self):
        self.lib.songs[0]["albumArtists"] = [{"id": "ar-Komponist", "name": "Komponist"}]   # a soundtrack: the
        self.lib.songs[0]["artists"] = [{"id": "ar-Sängerin", "name": "Sängerin"}]          # singer on its first song
        self.lib._artist_ids_all = None
        sonic._memo.clear()
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: [seeds[0], "Komponist", "Stahl"]):
            near = sonic.similar_artists(self.cfg, self.lib, name="Blech", limit=5)
        self.assertIn(("Komponist", "ar-Komponist"), near)                     # its own id, not the singer's
        found, band = sonic._artist_songs(self.lib, artist_id="ar-Eisen")
        self.assertEqual(band, "Eisen")                                         # its own band, not a guest spot

    def test_kid_safe_with_a_child_profile(self):
        explicit = self.lib.songs[1]   # Eisen-1, the nearest of Eisen-0
        explicit["explicitStatus"] = "explicit"
        sonic._memo.clear()
        self.assertIn("Eisen-1", [s["id"] for s in sonic.as_songs(self.lib, sonic.similar_songs(self.cfg, self.lib, "Eisen-0", 12))])
        for flag in ("child", "clean"):   # a child profile or kid-safe mode on any profile: someone listening could be a child
            cfg = config()
            cfg["personen"][1][flag] = True
            sonic._memo.clear()
            self.assertNotIn("Eisen-1", [s["id"] for s in sonic.as_songs(self.lib, sonic.similar_songs(cfg, self.lib, "Eisen-0", 12))])
        cfg["personen"] = [x for x in cfg["personen"] if not x.get("family")]   # also without a family
        sonic._memo.clear()
        self.assertNotIn("Eisen-1", [s["id"] for s in sonic.as_songs(self.lib, sonic.similar_songs(cfg, self.lib, "Eisen-0", 12))])

    def test_answer(self):
        out = sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "3"})
        self.assertEqual(len(out["songs"]), 3)
        self.assertEqual(set(out["songs"][0]), {"id", "title", "artist", "album", "durationMs", "similarity"})
        self.assertEqual(out["songs"][0]["durationMs"], 200000)
        with self.assertRaises(KeyError):
            sonic.answer(self.cfg, self.lib, "unknown", {})

    def test_a_journey_keeps_to_the_person(self):
        """The sound journey of the song window: the signed-in person's dislikes, kid-safe only by their own profile."""
        jonas = self.cfg["personen"][1]
        jonas["dislikes"] = {"artists": ["Stahl", "Blech"], "genres": []}
        family = self.bands(sonic.path(self.cfg, self.lib, "Eisen-0", "Harfe-0", 12))
        mine = sonic.path(self.cfg, self.lib, "Eisen-0", "Harfe-0", 12, who="jonas")
        ids = [self.lib.songs[i]["id"] for i, _sc in mine]
        self.assertEqual((ids[0], ids[-1]), ("Eisen-0", "Harfe-0"))
        self.assertTrue({"Stahl", "Blech"} & set(family))                     # the plugin's view of the family …
        self.assertFalse({"Stahl", "Blech"} & set(self.bands(mine)))           # … and Jonas's own one
        # the plugin plays it safe as soon as there is a child profile; the interface knows who is signed in
        self.lib.songs[1]["explicitStatus"] = "explicit"                      # Eisen-1
        jonas["child"] = jonas["clean"] = True                                # a child profile (config.py: always kid-safe)
        sonic._memo.clear()
        self.assertNotIn(1, sonic._pool(self.cfg, self.lib, who=("niklas", False)))
        self.assertIn(1, sonic._pool(self.cfg, self.lib, who=("niklas", False), own=True))
        self.assertNotIn(1, sonic._pool(self.cfg, self.lib, who=("jonas", False), own=True))


class ListenerTest(unittest.TestCase):
    """The answer for whoever is listening (listen.listener()): their dislikes, without what they just heard or rated
    1 star, skipped songs further down – the family's when that is unclear, kid-safe as for the family."""

    def setUp(self):
        reset()
        self.addCleanup(reset)
        self.clean()
        self.addCleanup(self.clean)
        self.cfg, self.lib = config(), library()
        self.cfg["personen"][2]["dislikes"] = {"artists": ["Blech"], "genres": []}   # Niklas
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})

    def clean(self):
        import shutil
        from app import listen, rueckblick
        shutil.rmtree(rueckblick.PLAYS_DIR, ignore_errors=True)
        listen._seen["pruned"].clear()
        listen._active.clear()
        sonic._memo.clear()
        sonic._stars.clear()
        sonic._given.clear()
        sonic._tastes.clear()
        sonic._skips.clear()
        rueckblick._ever.clear()

    def play(self, user, sid, ago=0):
        from app import listen
        import time
        self.assertTrue(listen.record(user, "report", sid, position=20, state="playing", player="phone", cfg=self.cfg,
                                      now=time.time() - ago))

    def ask(self, sid="Eisen-0", count=12):
        out = sonic.answer(self.cfg, self.lib, "similar", {"id": sid, "count": str(count)})
        return [x["id"] for x in out["songs"]], [x["artist"] for x in out["songs"]]

    def test_for_the_one_listening(self):
        family_ids, family_bands = self.ask()
        self.assertIn("Blech", family_bands)
        heard = family_ids[0]
        self.play("niklas", heard, ago=3000)   # heard an hour ago
        self.play("niklas", "Eisen-0")         # and now Eisen-0 – the smart queue asks about it
        ids, bands = self.ask()
        self.assertNotIn("Blech", bands)       # his dislike
        self.assertNotIn(heard, ids)           # just heard
        self.assertEqual(sonic.status()["lastFor"], "Niklas")
        self.play("oma", "Harfe-0")            # someone else playing another song: still Niklas for Eisen-0
        self.assertNotIn("Blech", self.ask()[1])
        self.assertEqual(sonic.status()["lastFor"], "Niklas")

    def test_a_play_does_not_say_who_is_listening(self):
        from app import listen
        now = time.mktime(dt.datetime(2026, 10, 20, 12, 0).timetuple())

        def ev(user, kind, sid, ago=0, late=0, **kw):   # late: it arrives so many seconds after its time
            if kind == "play":
                kw["t"] = now - ago
            listen.record(user, kind, sid, now=now - ago + late, cfg=self.cfg, **kw)

        def who(sid):
            return listen.listener({sid}, now=now)
        ev("oma", "report", "Harfe-0", ago=240, position=0, state="playing", player="web")
        ev("oma", "report", "Harfe-0", state="stopped", position=240, player="web")
        ev("oma", "play", "Harfe-0")                          # the web player: "stopped" and the play in one second
        self.assertEqual(who("Eisen-0"), (None, False, False))
        self.assertEqual(who("Harfe-0"), ("oma", False, False))   # she did play it
        ev("niklas", "report", "Eisen-0", ago=30, state="playing", position=0, player="phone")
        self.assertEqual(who("Stahl-0"), ("niklas", False, True))
        ev("oma", "play", "Harfe-1", ago=26 * 3600, late=26 * 3600)   # a phone hands in what it played offline yesterday
        ev("root", "play", "Harfe-1", ago=26 * 3600, late=26 * 3600)
        self.assertEqual(who("Stahl-0"), ("niklas", False, True))
        ev("niklas", "start", "Eisen-1", position=0)          # the next song and the play of the last one
        ev("niklas", "play", "Eisen-0")
        self.assertEqual(who("Eisen-1"), ("niklas", True, True))
        self.assertEqual(who("Eisen-0"), ("niklas", False, True))

    def test_an_app_that_only_reports_plays_is_listening(self):
        from app import listen
        now = time.mktime(dt.datetime(2026, 10, 20, 12, 0).timetuple())
        listen.record("niklas", "report", "Eisen-0", state="stopped", player="web", cfg=self.cfg, now=now - 500)
        self.assertEqual(listen.listener({"Stahl-0"}, now=now), (None, False, False))
        for user in ("niklas", "root"):                       # root: nobody's account, only known to be playing
            for ago in (400, 100):
                listen.record(user, "play", f"Eisen-{ago}", t=now - ago, cfg=self.cfg, now=now - ago + 60)
            if user == "niklas":
                self.assertEqual(listen.listener({"Stahl-0"}, now=now), ("niklas", False, True))
        self.assertEqual(listen.listener({"Stahl-0"}, now=now), (None, False, False))   # two playing: unclear

    def test_for_the_account_asking(self):
        """Navidrome 0.65 says who asks for an Instant Mix or a radio: the answer is for that person, whoever is playing."""
        questions = (("similar", {"id": "Eisen-0"}), ("artist", {"name": "Eisen"}), ("album", {"id": "al-Eisen-0"}))

        def ask(what, query, **more):
            out = sonic.answer(self.cfg, self.lib, what, {**query, "count": "30", **more})
            st = sonic.status()
            return (st["lastFor"], st["lastGuess"]), {x["artist"] for x in out["songs"]}
        for playing in (None, "oma"):                      # nobody else listening – and someone else
            if playing:
                self.play(playing, "Harfe-0")
            for what, query in questions:
                for user in ("niklas", "Niklas"):
                    who, bands = ask(what, query, user=user)
                    self.assertEqual(who, ("Niklas", False), (what, playing))
                    self.assertNotIn("Blech", bands)       # his dislike
        who, bands = ask("similar", {"id": "Eisen-0"})      # without a name: the one playing, as before
        self.assertEqual(who, ("Oma", True))
        self.assertIn("Blech", bands)

    def test_an_account_without_a_person_gets_nobody_else_s_answer(self):
        family = next(p["name"] for p in self.cfg["personen"] if p.get("family"))
        self.play("oma", "Harfe-0")
        self.cfg["accounts"] = {"jonas": {"role": "none"}}
        for user in ("gast", "jonas"):                     # no person, blocked: the family's answer, not Oma's
            sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "12", "user": user})
            self.assertEqual((sonic.status()["lastFor"], sonic.status()["lastGuess"]), (family, False), user)

    def test_unclear_is_for_the_family(self):
        self.assertIn("Blech", self.ask()[1])
        self.assertEqual(sonic.status()["lastFor"], "Familie")   # nobody playing: the family's answer
        self.play("niklas", "Stahl-0")         # the only one playing anything: his – also for another song
        self.assertNotIn("Blech", self.ask()[1])
        self.play("oma", "Harfe-0")            # two playing, neither Eisen-0: unclear
        self.assertIn("Blech", self.ask()[1])
        self.play("niklas", "Eisen-0")
        self.play("oma", "Eisen-0")            # both on the same song: unclear
        self.assertIn("Blech", self.ask()[1])
        self.assertEqual(sonic.status()["lastFor"], "Familie")
        self.cfg["personen"] = [p for p in self.cfg["personen"] if not p.get("family")]
        self.ask()
        self.assertIsNone(sonic.status()["lastFor"])   # without a family: for everyone

    def test_skipped_further_down_and_one_star_out(self):
        from app import feedback
        family = self.ask()[0]
        self.lib = Library(self.lib.songs, ratings_exact=True, user="niklas")   # the stars of his account
        rated = family[1]
        next(x for x in self.lib.songs if x["id"] == rated)["userRating"] = 1   # 1 star by hand (no Deezer rank)
        skipped = family[0]
        self.play("niklas", "Eisen-0")
        with mock.patch.object(feedback, "factors", lambda user, today=None: {skipped: 0.1}):
            ids = self.ask()[0]
        self.assertNotIn(rated, ids)
        self.assertTrue(skipped not in ids or ids.index(skipped) > family.index(skipped))   # further down (or out)
        with mock.patch.object(feedback, "factors", lambda user, today=None: {skipped: 0.1}):
            self.cfg["settings"]["mixLearn"] = False   # "Mixes that learn" off: no skips
            self.assertEqual(self.ask()[0].index(skipped), 0)

    def test_stars_of_another_account_load_in_the_background(self):
        from app import stats

        class Now:   # the background thread right away
            def __init__(self, target, daemon=None):
                self.target = target

            def start(self):
                self.target()
        theirs = Library([dict(x) for x in self.lib.songs], ratings_exact=True, user="oma")
        theirs.songs[3]["userRating"] = 1
        with mock.patch.object(sonic.threading, "Thread", Now), \
                mock.patch.object(stats, "songs_for", lambda user, base, old_ok=False: theirs):
            self.assertEqual(sonic._rated_one(self.lib, "oma"), frozenset())   # loading
            self.assertEqual(sonic._rated_one(self.lib, "Oma"), {theirs.songs[3]["id"]})

    def test_the_family_s_account_on_a_shared_device(self):
        """The family's own account playing (a tablet in the car): the family's answer – its dislikes, for sure."""
        self.cfg["personen"][0]["dislikes"] = {"artists": ["Stahl"], "genres": []}
        self.play("familie", "Eisen-0")
        bands = self.ask()[1]
        self.assertNotIn("Stahl", bands)                 # the family's dislike
        self.assertIn("Blech", bands)                    # not Niklas' – it is not his account
        self.assertEqual((sonic.status()["lastFor"], sonic.status()["lastGuess"]), ("Familie", False))

    def test_a_guess_never_brings_a_child_s_music(self):
        """root (no person, plays not kept) asks about a metal song while a child listens: not the child's answer."""
        self.cfg["personen"][1]["child"] = True   # Jonas
        self.cfg["personen"][1]["dislikes"] = {"artists": [], "genres": []}
        self.play("jonas", "Kita-0")
        from app import listen
        import time
        self.assertFalse(listen.record("root", "report", "Eisen-0", position=5, state="playing", player="web",
                                       cfg=self.cfg, now=time.time()))   # not kept, but playing
        bands = self.ask("Eisen-0")[1]
        self.assertEqual(sonic.status()["lastFor"], "Familie")   # two playing: unclear – the family's answer
        self.assertFalse({"Kita", "Sandkasten"} & set(bands))
        listen._active.pop("root")
        bands = self.ask("Eisen-0")[1]                  # only Jonas playing: a guess for him …
        self.assertEqual((sonic.status()["lastFor"], sonic.status()["lastGuess"]), ("Jonas", True))
        self.assertFalse({"Kita", "Sandkasten"} & set(bands))   # … but without the children's music of his profile

    def test_not_one_band_all_the_time(self):
        self.play("niklas", "Eisen-0")
        bands = self.ask()[1]
        self.assertIn("Eisen", bands[:3])                    # the first song of a band: its own songs may follow
        self.clean()
        self.play("niklas", "Eisen-1", ago=500)
        self.play("niklas", "Eisen-2", ago=250)
        self.play("niklas", "Eisen-0")                       # the third Eisen song in a row
        bands = self.ask()[1]
        self.assertNotIn("Eisen", bands[:2])                 # now other bands first
        self.assertIn("Eisen", bands)                        # … but still there, further down
        self.assertEqual(sonic.status()["lastFor"], "Niklas")

    def test_skips_turn_the_queue_elsewhere(self):
        """Two metal songs skipped right before Eisen-0, a folk song listened to on: the next songs sound like folk."""
        self.play("niklas", "Eisen-0")
        self.assertTrue(set(self.ask()[1][:3]) <= {"Eisen", "Stahl"})   # without skips: metal like the song
        self.clean()
        self.play("niklas", "Harfe-1", ago=300)
        self.play("niklas", "Stahl-1", ago=30)   # after 4:30 minutes of the harp: on to Stahl-1 …
        self.play("niklas", "Stahl-2", ago=20)   # … left after 10 s …
        self.play("niklas", "Eisen-0")           # … and Stahl-2 after 20 s
        from app import listen
        self.assertEqual(listen.moment("niklas")["streak"], 2)
        ids, bands = self.ask()
        self.assertTrue(set(bands[:3]) <= {"Harfe", "Dudel", "Flöte"}, bands)   # somewhere else at once
        self.assertTrue(all(k >= len(bands) // 2 for k, b in enumerate(bands) if b == "Stahl"), bands)   # skipped band: far down
        self.assertEqual(sonic.status()["lastFor"], "Niklas")

    def test_never_played_songs_come_in(self):
        """Every 5th song one the account has never played (the person's "newEvery") – the smart queue, which takes
        the first song of each answer, gets one every 5 songs – only ones that sound alike (the folk songs are too far
        from metal to come in)."""
        new = {"Stahl-3", "Stahl-4", "Stahl-5", "Eisen-5", "Harfe-3", "Harfe-4", "Harfe-5", "Dudel-5", "Flöte-5"}
        folder = rueckblick._dir("niklas")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "first.json").write_text(json.dumps({s["id"]: "2026-10-01" for s in self.lib.songs
                                                       if s["id"] not in new}))
        self.play("niklas", "Eisen-0")           # the first song: the 4th of the answer is a new one
        ids = self.ask(count=12)[0]
        self.assertTrue(ids[3] in new and ids[8] in new, ids)   # (a new one may be among the nearest anyway)
        scores = [x["similarity"] for x in sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "12"})["songs"]]
        self.assertEqual(scores, sorted(scores, reverse=True))   # the order holds where a player sorts by them
        brought = ids[3]
        self.clean()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "first.json").write_text(json.dumps({s["id"]: "2026-10-01" for s in self.lib.songs if s["id"] not in new}))
        sonic._given["niklas"] = {brought: 0}
        self.play("niklas", "Eisen-1", ago=60)
        self.play("niklas", brought)             # the new song plays now: the next new one only as 5th
        ids = self.ask(brought, count=12)[0]
        self.assertIn(ids[4], new)
        self.cfg["personen"][2]["newEvery"] = 3  # often: every 3rd
        sonic._given["niklas"] = {brought: 0}
        self.assertIn(self.ask(brought, count=12)[0][2], new)
        self.cfg["personen"][2]["newEvery"] = 0  # never: as without anything known
        sonic._given.clear()
        ids = self.ask(brought, count=12)[0]
        rueckblick._ever.clear()
        (folder / "first.json").unlink()
        self.assertEqual(ids, self.ask(brought, count=12)[0])

    def test_kid_safe_stays(self):
        self.lib.songs[1]["explicitStatus"] = "explicit"   # Eisen-1, the nearest of Eisen-0
        self.cfg["personen"][1]["child"] = True            # Jonas
        self.play("niklas", "Eisen-0")
        ids = self.ask()[0]
        self.assertEqual(sonic.status()["lastFor"], "Niklas")
        self.assertNotIn("Eisen-1", ids)                    # someone listening could be a child – never on a guess
        self.assertNotIn("Kita-0", ids)

    def test_artist_and_album_radio(self):
        self.play("niklas", "Eisen-2")
        with mock.patch.object(classify, "radio_artists", lambda seeds, lib, limit=25: [seeds[0], "Stahl", "Blech"]):
            bands = [x["artist"] for x in sonic.answer(self.cfg, self.lib, "artist", {"name": "Eisen", "count": "12"})["songs"]]
        self.assertNotIn("Blech", bands)
        ids = [x["id"] for x in sonic.answer(self.cfg, self.lib, "album", {"id": "al-Eisen-0", "count": "12"})["songs"]]
        self.assertEqual(sonic.status()["lastFor"], "Niklas")
        self.assertFalse({"Blech-0", "Eisen-2"} & set(ids))


class SmartQueueTest(unittest.TestCase):
    """The smart queue asks about every new song – often before that song's "now playing" arrives: the only account
    playing still gets variety, steering and never played songs; what it listened to in the last half hour keeps a
    common thread; what it heard earlier today comes further down."""
    setUp, clean, play, ask = ListenerTest.setUp, ListenerTest.clean, ListenerTest.play, ListenerTest.ask

    def test_the_question_before_its_now_playing(self):
        self.play("niklas", "Eisen-1", ago=500)
        self.play("niklas", "Eisen-2", ago=250)    # two Eisen songs in a row – Symfonium asks about Eisen-0 next
        bands = self.ask("Eisen-0")[1]
        self.assertTrue(sonic.status()["lastGuess"])   # Eisen-0 has not arrived as playing: a guess …
        self.assertNotIn("Eisen", bands[:2])       # … but the only account playing: variety as when sure
        self.assertNotIn("Blech", bands)           # his dislike
        self.play("niklas", "Eisen-0", ago=700)    # played on his account a while ago, and Oma plays too: careful
        self.play("oma", "Harfe-0")
        with mock.patch.object(sonic, "_variety", side_effect=AssertionError("no variety on a careful guess")), \
                mock.patch.object(sonic, "_steer", side_effect=AssertionError("no steering on a careful guess")):
            self.ask("Eisen-0")
        self.assertEqual((sonic.status()["lastFor"], sonic.status()["lastGuess"]), ("Niklas", True))

    def test_a_skip_steers_before_the_next_song_arrived(self):
        self.play("niklas", "Harfe-1", ago=300)
        self.play("niklas", "Stahl-1", ago=30)     # after 4:30 minutes of the harp: on to Stahl-1 …
        self.play("niklas", "Stahl-2", ago=20)     # … left after 10 s, Stahl-2 after 20 s – Eisen-0 not arrived yet
        from app import listen
        self.assertEqual(listen.moment("niklas")["streak"], 1)                    # Stahl-2 still playing …
        self.assertEqual(listen.moment("niklas", next_id="Eisen-0")["streak"], 2)  # … or left for Eisen-0
        bands = self.ask("Eisen-0")[1]
        self.assertTrue(sonic.status()["lastGuess"])
        self.assertTrue(set(bands[:3]) <= {"Harfe", "Dudel", "Flöte"}, bands)    # somewhere else at once

    def test_never_played_songs_before_the_next_song_arrived(self):
        new = {"Stahl-3", "Stahl-4", "Stahl-5", "Eisen-5", "Harfe-3", "Harfe-4", "Harfe-5", "Dudel-5", "Flöte-5"}
        folder = rueckblick._dir("niklas")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "first.json").write_text(json.dumps({s["id"]: "2026-10-01" for s in self.lib.songs
                                                       if s["id"] not in new}))
        self.play("niklas", "Stahl-0", ago=60)
        self.assertEqual((sonic._since_new("niklas"), sonic._since_new("niklas", "Eisen-0")), (1, 2))
        ids = self.ask("Eisen-0", count=12)[0]     # Eisen-0 counts as the second song: the 3rd place is a new one
        self.assertTrue(ids[2] in new and ids[7] in new, ids)

    def test_a_common_thread(self):
        from app import similar
        self.play("niklas", "Eisen-0")
        idx = similar.index(self.lib)
        index = self.lib.index_of()
        seed = sonic._sound(self.lib, idx, index["Eisen-0"])
        self.assertEqual(list(sonic._anchor(self.lib, idx, "niklas", seed, "Eisen-0")), list(seed))   # nothing heard yet
        self.clean()
        for k, sid in enumerate(["Harfe-1", "Dudel-1", "Flöte-1"]):   # listened to on, 5 minutes each
            self.play("niklas", sid, ago=1200 - k * 300)
        self.play("niklas", "Stahl-1", ago=250)
        self.play("niklas", "Stahl-2", ago=240)    # Stahl-1 skipped after 10 s: no part of the thread
        self.play("niklas", "Eisen-0")
        folk = similar.mean_unit([sonic._sound(self.lib, idx, index[s]) for s in ("Harfe-1", "Dudel-1", "Flöte-1",
                                                                                  "Stahl-2")])
        got = sonic._anchor(self.lib, idx, "niklas", seed, "Eisen-0")

        def close(a, b):
            return sum(x * y for x, y in zip(a, b))
        self.assertAlmostEqual(close(got, folk), close(similar.unit([x + sonic.ANCHOR * c for x, c in zip(seed, folk)]), folk))
        self.assertGreater(close(got, folk), close(seed, folk))   # a little toward what was listened to …
        self.assertGreater(close(got, seed), 0.9)                 # … the song asked about still leads
        with mock.patch.object(sonic, "ANCHOR_SECONDS", 200):     # all of it older than the window: no thread
            self.assertEqual(list(sonic._anchor(self.lib, idx, "niklas", seed, "Eisen-0")), list(seed))
        sims = [x["similarity"] for x in sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "6"})["songs"]]
        with mock.patch.object(sonic, "ANCHOR", 0):
            plain = [x["similarity"] for x in sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "6"})["songs"]]
        self.assertLess(sims[0], plain[0])         # the metal songs are a little less close to the target now

    def test_heard_earlier_today_comes_further_down(self):
        import time
        self.play("niklas", "Eisen-0")
        first = self.ask(count=40)[0][0]
        self.clean()
        self.play("niklas", first, ago=5 * 3600)   # heard five hours ago: not left out any more …
        self.play("niklas", "Eisen-0")
        with mock.patch.object(sonic, "_day_start", return_value=time.time() - 10 * 3600):   # … but today
            ids = self.ask(count=40)[0]
        self.assertIn(first, ids)
        self.assertGreater(ids.index(first), 0)

    def test_heard_in_the_last_days_comes_further_down(self):
        self.play("niklas", "Eisen-0")
        first = self.ask(count=40)[0][0]
        for days, at_top in ((1, False), (sonic.RECENT_DAYS + 1, True)):   # tomorrow another song follows Eisen-0 …
            self.clean()
            self.play("niklas", first, ago=days * 86400)
            self.play("niklas", "Eisen-0")
            ids = self.ask(count=40)[0]
            self.assertIn(first, ids)                                      # … it may still come, only later …
            self.assertEqual(ids[0] == first, at_top, days)                # … and after two weeks as before
        day = 1_800_000_000
        self.assertEqual(sonic._recent_factor(day + 60, day), sonic.TODAY_FACTOR)
        self.assertEqual(sonic._recent_factor(day - 60, day), sonic.RECENT_FACTOR)
        steps = [sonic._recent_factor(day - 60 - d * 86400, day) for d in range(sonic.RECENT_DAYS + 3)]
        self.assertEqual((steps, steps[-1]), (sorted(steps), 1.0))         # rising day by day, never above 1

    def test_the_next_song_follows_smoothly(self):
        self.play("niklas", "Eisen-0")
        index = self.lib.index_of()
        first, second = self.ask()[0][:2]
        calm = {"bpm": 80, "energy": 0.2, "camelot": "8A"}
        feats = {index["Eisen-0"]: calm, index[second]: calm, index[first]: {"bpm": 170, "energy": 0.9, "camelot": "2B"}}
        with mock.patch.object(classify, "song_features", lambda lib: feats), \
                mock.patch.object(sonic, "RECENT_FACTOR", 1), mock.patch.object(sonic, "FLOW", 0.9):
            ids = self.ask()[0]
            self.assertLess(ids.index(second), ids.index(first) if first in ids else 99)   # no hard break
        sims = [x["similarity"] for x in sonic.answer(self.cfg, self.lib, "similar", {"id": "Eisen-0", "count": "12"})["songs"]]
        self.assertEqual(sims, sorted(sims, reverse=True))   # the order holds where a player sorts by the similarity

    def test_the_taste_of_the_one_listening(self):
        from app import taste
        self.play("niklas", "Eisen-0")
        before = self.ask(count=20)[0]
        low = before[3]
        index = self.lib.index_of()
        with mock.patch.object(sonic, "_taste_of", lambda cfg, lib, person: {"enough": True} if person["id"] == "niklas" else None), \
                mock.patch.object(taste, "matcher", lambda prof, lib: (lambda j: float(j == index[low])) if prof else None):
            with mock.patch.object(sonic, "LIKE", 0.9):
                self.assertLess(self.ask(count=20)[0].index(low), 3)      # what they like moves up …
            self.clean()
            self.assertEqual(sonic.status()["lastFor"], "Niklas")
            self.ask(count=20)                                            # … nobody listening: no taste involved
            self.assertEqual(sonic.status()["lastFor"], "Familie")

    def test_the_taste_is_computed_in_the_background(self):
        import threading
        from app import taste
        go, person = threading.Event(), self.cfg["personen"][2]

        def slow(cfg, lib, who):
            go.wait(10)
            return {"enough": True, "user": who["user"]}
        with mock.patch.object(taste, "for_person", side_effect=slow) as asked:
            self.assertIsNone(sonic._taste_of(self.cfg, self.lib, person))   # the answer never waits for it …
            self.assertIsNone(sonic._taste_of(self.cfg, self.lib, person))
            go.set()
            for _ in range(200):
                if sonic._taste_of(self.cfg, self.lib, person):
                    break
                threading.Event().wait(0.01)
            self.assertEqual(sonic._taste_of(self.cfg, self.lib, person)["user"], person["user"])
            self.assertEqual(asked.call_count, 1)                            # … and asks once an hour


class ThemeTest(unittest.TestCase):
    """Songs hidden everywhere else (Christmas, lullabies …): whoever plays one gets more of them – nobody else does."""
    clean, play, ask = ListenerTest.clean, ListenerTest.play, ListenerTest.ask

    def setUp(self):
        ListenerTest.setUp(self)
        xmas = [song(f"X-{n}", title=f"Jingle Bell {n}", artist=f"Sänger {n}", album="Winter", album_id="al-x") for n in range(8)]
        xmas.append(song("Eisen-x", title="Jingle Bell Eisen", artist="Eisen", album="Album Eisen 0", album_id="al-Eisen-0"))
        self.lib = Library(self.lib.songs + xmas)
        write_vectors({s["id"]: vector(BANDS.get(s["artist"], "folk"), k) for k, s in enumerate(self.lib.songs)})

    def test_christmas_after_christmas_only(self):
        ids = self.ask("X-0", count=8)[0]
        self.assertEqual({x[:2] for x in ids}, {"X-", "Ei"})       # first all the Christmas songs – of another sound too
        self.assertIn("Eisen-x", ids)
        more = self.ask("X-0", count=14)[0]
        self.assertTrue(all(x.startswith(("X-", "Eisen-x")) for x in more[:8]))
        self.assertGreater(len(more), 8)                           # too few of them: others fill up after them
        for sid in ("Harfe-0", "Eisen-0"):
            self.assertFalse([x for x in self.ask(sid, count=40)[0] if x.startswith("X-") or x == "Eisen-x"])

    def test_album_and_band(self):
        album = [self.lib.songs[i]["id"] for i, _sc in sonic.songs_like_album(self.cfg, self.lib, album_id="al-x", count=1)]
        self.assertEqual(album, ["Eisen-x"])                       # a Christmas album
        band = [self.lib.songs[i]["id"] for i, _sc in sonic.songs_like_artist(self.cfg, self.lib, name="Eisen", count=20)]
        self.assertNotIn("Eisen-x", band)                          # a band with one Christmas song: none of them

    def test_children_songs_lead_to_children_songs(self):
        kids = {s["id"] for s in self.lib.songs if s["artist"] in ("Kita", "Sandkasten")}
        write_vectors({s["id"]: vector("folk" if s["id"] in ("Kita-0", "Harfe-0", "Dudel-0") else BANDS.get(s["artist"], "folk"), k)
                       for k, s in enumerate(self.lib.songs)})          # Kita-0 sounds like folk
        self.assertTrue(set(self.ask("Kita-0", count=6)[0]) <= kids)
        self.play("niklas", "Kita-1", ago=30)
        self.play("niklas", "Kita-2", ago=20)                            # two skipped in a row: other children's songs
        self.play("niklas", "Kita-0")
        self.assertTrue(set(self.ask("Kita-0", count=4)[0]) <= kids)
        self.assertFalse(set(self.ask("Harfe-0", count=40)[0]) & kids)   # never after other music

    def test_two_skips_in_a_row_are_enough(self):
        self.play("niklas", "Harfe-1", ago=400)
        self.play("niklas", "X-1", ago=30)
        self.play("niklas", "X-2", ago=20)                          # two Christmas songs left after 10 seconds …
        self.play("niklas", "X-0")
        self.assertTrue(any(not x.startswith(("X-", "Eisen-x")) for x in self.ask("X-0", count=6)[0]))


class FlowTest(unittest.TestCase):
    """Instant Mix and the radios play the answer as it comes: each song follows the one before well (sonic._flow())."""
    setUp, clean = ListenerTest.setUp, ListenerTest.clean

    def flow(self, out, feats, **kw):
        with mock.patch.object(classify, "song_features", lambda lib: feats), \
                mock.patch.object(sonic.similar, "index", lambda lib: None):
            return sonic._flow(self.lib, out, **kw)

    def test_fast_and_slow_songs_no_longer_take_turns(self):
        index = self.lib.index_of()
        songs = [index[f"{b}-{n}"] for n in range(2) for b in ("Eisen", "Harfe", "Stahl", "Dudel")]
        out = [(i, 0.9 - 0.01 * k) for k, i in enumerate(songs)]                 # rough, calm, rough, calm …
        feats = {i: {"bpm": 170, "energy": 0.9, "camelot": "2B"} if k % 2 == 0 else {"bpm": 80, "energy": 0.2, "camelot": "8A"}
                 for k, i in enumerate(songs)}
        got = self.flow(out, feats)
        order = [i for i, _sc in got]
        self.assertEqual(order[0], songs[0])                                      # what the smart queue takes stays first
        self.assertEqual(sorted(order), sorted(songs))
        self.assertEqual(sum(feats[a] != feats[b] for a, b in zip(order, order[1:])), 1)   # one change instead of seven
        band = [self.lib.songs[i]["artist"] for i in order]
        self.assertTrue(all(a != b for a, b in zip(band, band[1:])))
        sims = [sc for _i, sc in got]
        self.assertEqual(sims, sorted(sims, reverse=True))
        kept = self.flow(out, feats, keep=(3,))                                   # a never played song keeps its place
        self.assertEqual(kept[3][0], songs[3])
        theirs = [i for i, _sc in self.flow(out, feats, kin=[frozenset(songs[:5])])]
        self.assertEqual(set(theirs[:5]), set(songs[:5]))                         # what belongs together stays together

    def test_songs_that_fit_much_less_stay_behind(self):
        index = self.lib.index_of()
        near, far = [index[f"{b}-0"] for b in ("Eisen", "Stahl", "Blech")], index["Harfe-0"]
        feats = {near[0]: {"bpm": 80, "energy": 0.2}, far: {"bpm": 80, "energy": 0.2},
                 near[1]: {"bpm": 170, "energy": 0.9}, near[2]: {"bpm": 170, "energy": 0.9}}
        got = self.flow([(near[0], 0.9), (near[1], 0.85), (near[2], 0.8), (far, 0.2)], feats)
        self.assertEqual(got[-1][0], far)                                         # follows well, but hardly similar

    def test_without_any_data_the_order_stays(self):
        out = [(k * 6, 0.9 - 0.01 * k) for k in range(6)]
        self.assertEqual([i for i, _sc in self.flow(out, {})], [i for i, _sc in out])


class KeyTest(unittest.TestCase):
    def setUp(self):
        sonic.remove_key()
        self.addCleanup(sonic.remove_key)

    def test_key(self):
        self.assertFalse(sonic.check_key("tp_x"))
        self.assertFalse(sonic.status()["key"])
        key = sonic.new_key()
        self.assertTrue(key.startswith("tp_") and len(key) > 40)
        self.assertNotIn(key, sonic.KEY_FILE.read_text())          # only its hash is stored
        self.assertTrue(sonic.check_key(key))
        self.assertFalse(sonic.check_key(key + "x"))
        self.assertFalse(sonic.check_key(""))
        self.assertTrue(sonic.status()["key"])
        again = sonic.new_key()
        self.assertFalse(sonic.check_key(key))                     # a new key ends the old one
        self.assertTrue(sonic.check_key(again))
        self.assertEqual(set(json.loads(sonic.KEY_FILE.read_text())), {"sha256", "at"})


class JourneyTest(unittest.TestCase):
    """The sound journey of the song window: /api/song/journey and keeping it as a fixed playlist."""
    JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}

    def setUp(self):
        reset()
        sonic._memo.clear()
        self.addCleanup(reset)
        self.lib, self.cfg = library(), config()
        self.cfg["personen"][1]["dislikes"] = {"artists": [], "genres": []}
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})
        for x in (mock.patch.object(web.CACHE, "get", lambda **_kw: self.lib), mock.patch.object(web, "load_config", lambda: self.cfg),
                  mock.patch.object(web, "load_env", dict)):
            x.start()
            self.addCleanup(x.stop)
        self.addCleanup(auth.set_current, {"user": None, "role": "none", "own": None, "persons": [], "local": False})
        auth.set_current(self.JONAS)

    def keep(self):
        with mock.patch.object(playlists, "save_fixed") as save:
            try:
                return web.api_song_journey_keep({"from": "Eisen-0", "to": "Harfe-0"}), save
            except ValueError as e:
                return e, save

    def test_journey_and_keeping_it(self):
        songs = web.api_song_journey({"from": "Eisen-0", "to": "Harfe-0"})["songs"]
        self.assertEqual((songs[0]["id"], songs[-1]["id"]), ("Eisen-0", "Harfe-0"))
        self.assertGreater(len(songs), 10)
        out, save = self.keep()
        _env, person, name, ids, comment, public = save.call_args[0]
        self.assertEqual(name, "Jonas · Sound journey: Eisen Lied 0 → Harfe Lied 0")
        self.assertEqual(ids, [x["id"] for x in songs])                       # the journey as shown
        self.assertEqual((person["id"], public, out), ("jonas", False, {"name": name, "count": len(ids)}))
        self.assertIn("“Eisen Lied 0” by Eisen to “Harfe Lied 0” by Harfe", comment)
        self.assertEqual(save.call_args[1], {"once": True})                   # not the same playlist twice (test_keep_recap.py)

    def test_kid_safe_and_who_may_keep(self):
        self.assertNotIn("/api/song/journey", web.Handler.ADMIN_ONLY)
        self.assertNotIn("/api/song/journey/keep", web.Handler.ADMIN_ONLY)   # everyone for their own person
        with self.assertRaises(ValueError):
            web.api_song_journey({"from": "Eisen-0", "to": "gibt-es-nicht"})
        self.cfg["personen"][1]["clean"] = True                               # Jonas: kid-safe mode
        self.lib.songs[6 * 5]["explicitStatus"] = "explicit"                  # Harfe-0
        with self.assertRaises(PermissionError):
            web.api_song_journey({"from": "Eisen-0", "to": "Harfe-0"})
        auth.set_current({"user": "gast", "role": "user", "own": None, "persons": [], "local": False})
        self.cfg["personen"][1]["clean"] = False
        err, save = self.keep()                                               # an account without a person
        self.assertIsInstance(err, ValueError)
        save.assert_not_called()


class EndpointTest(unittest.TestCase):
    """GET /api/sonic/<what> through web.Handler: only with the plugin's key; the admin functions."""

    def setUp(self):
        reset()
        sonic._memo.clear()
        sonic.remove_key()
        self.addCleanup(reset)
        self.addCleanup(sonic.remove_key)
        self.lib = library()
        write_vectors({s["id"]: vector(BANDS[s["artist"]], k) for k, s in enumerate(self.lib.songs)})
        for x in (mock.patch.object(web.CACHE, "get", lambda **_kw: self.lib), mock.patch.object(web, "load_config", config)):
            x.start()
            self.addCleanup(x.stop)

    def get(self, path, key=None):
        status, _h, body = request("GET", path, headers={"Authorization": f"Bearer {key}"} if key else {})
        return int(status.split()[1]), json.loads(body or b"null")

    def test_only_with_the_key(self):
        self.assertEqual(self.get("/api/sonic/similar?id=Eisen-0")[0], 401)            # no key set up at all
        key = sonic.new_key()
        self.assertEqual(self.get("/api/sonic/similar?id=Eisen-0")[0], 401)            # none sent
        self.assertEqual(self.get("/api/sonic/similar?id=Eisen-0", "tp_wrong")[0], 401)
        status, body = self.get("/api/sonic/similar?id=Eisen-0&count=4", key)
        self.assertEqual((status, len(body["songs"])), (200, 4))
        self.assertEqual(self.get("/api/sonic/path?from=Eisen-0&to=Harfe-0&count=5", key)[1]["songs"][-1]["id"], "Harfe-0")
        self.assertEqual(self.get("/api/sonic/artists?name=Eisen&count=3", key)[0], 200)
        self.assertEqual(self.get("/api/sonic/whatever", key)[0], 400)

    def test_admin_functions(self):
        for path in ("/api/plugin", "/api/plugin/key", "/api/plugin/key/remove", "/plugin/tuttiphon.ndp"):
            self.assertIn(path, web.Handler.ADMIN_ONLY)
        status, body = self.get("/api/plugin")   # local without a password: the administrator
        self.assertEqual((status, body["key"]), (200, False))
        with mock.patch.object(sonic, "PLUGIN_FILES", (env.ROOT / "nothing.ndp",)):
            self.assertEqual(request("GET", "/plugin/tuttiphon.ndp")[0].split()[1], "404")
        ndp = env.ROOT / "tuttiphon.ndp"
        ndp.write_bytes(b"PK-test")
        self.addCleanup(ndp.unlink)
        with mock.patch.object(sonic, "PLUGIN_FILES", (ndp,)):
            status, headers, body = request("GET", "/plugin/tuttiphon.ndp")
        self.assertEqual((status.split()[1], headers["content-type"], body), ("200", "application/octet-stream", b"PK-test"))
        status, _h, body = request("POST", "/api/plugin/key", b"{}")
        key = json.loads(body)["key"]
        self.assertTrue(sonic.check_key(key))


if __name__ == "__main__":
    unittest.main()

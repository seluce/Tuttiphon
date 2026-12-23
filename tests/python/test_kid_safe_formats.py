"""Kid-safe mode in the formats that take whole albums or keep their selection for the week (“Album of the week”, “Mixtape
of the week”, “Next episode”): no explicit song in the written file – not in a new edition and not in one written before
the mode was turned on."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import unittest
from unittest import mock

from app import feedback, liedtext, mixer, playlists, rules, similar
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song
from tests.python.test_mixtape import TABLE, FakeIndex

MONDAY = dt.date(2026, 10, 19)
TUESDAY = MONDAY + dt.timedelta(days=1)


class FormatCase(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        self.cfg = base_config()
        self.cfg["settings"]["allMinRating"] = 0
        self.family = self.cfg["personen"][0]
        self.rude = set()
        p = mock.patch.object(liedtext, "derb", lambda allow=(): frozenset(self.rude) - set(allow))
        p.start()
        self.addCleanup(p.stop)

    def clean(self):
        env.clear_dir(env.PLAYLISTS)
        for f in (mixer.MIX_STATE, feedback.HISTORY, playlists.MANAGED_FILE):
            f.unlink(missing_ok=True)
        mixer._mixtapes.clear()

    def library(self, songs):
        lib = Library(songs, user="familie")
        lib.path_loader = lambda: ({s["id"]: s["path"] for s in songs}, set())
        return lib

    def playlist(self, **kw):
        self.cfg["playlists"] = [{"id": "p", "person": "familie", "welt": "*", "stil": "*", "type": "mix",
                                  "status": "aktiv", **kw}]
        return self.cfg["playlists"][0]

    def write(self, lib, day):
        """Write the playlists on `day` -> song ids in the file; the page has to agree with it."""
        ctx = BuildContext(lib, day)
        out = playlists.write(self.cfg, ctx, log=lambda *_: None)
        self.assertEqual(out["failed"], [])
        self.assertEqual([p["state"] for p in playlists.status(self.cfg, BuildContext(lib, day))["playlists"]], ["aktuell"])
        text = (env.PLAYLISTS / self.cfg["playlists"][0]["file"]).read_text(encoding="utf-8")
        return [line.rsplit("/", 1)[1].rsplit(".", 1)[0] for line in text.splitlines() if line.startswith("../")]


class AlbumTest(FormatCase):
    def setUp(self):
        super().setUp()
        self.playlist(album=True, mix={"every": "week"})

    def album(self, name, n=10, **kw):
        return [{**song(f"{name}-{k}", title=f"Titel {name} {k}", artist=f"Gruppe {name}", album=f"Platte {name}", **kw),
                 "track": k + 1} for k in range(n)]

    def test_only_the_other_songs_of_the_album(self):
        self.family["clean"] = True
        songs = self.album("a")
        self.rude = {"a-1", "a-4"}                     # by their lyrics …
        songs[6]["explicitStatus"] = "explicit"        # … and marked in the file
        self.assertEqual(self.write(self.library(songs), MONDAY), [f"a-{k}" for k in (0, 2, 3, 5, 7, 8, 9)])

    def test_turned_on_in_the_middle_of_the_week(self):
        lib = self.library(self.album("a"))
        self.rude = {"a-1", "a-4", "a-6"}
        self.assertEqual(len(self.write(lib, MONDAY)), 10)
        self.family["clean"] = True
        self.assertEqual(self.write(lib, TUESDAY), [f"a-{k}" for k in (0, 2, 3, 5, 7, 8, 9)])

    def test_another_album_when_nothing_is_left(self):
        lib = self.library(self.album("a", rating=5) + self.album("b"))
        with mock.patch.object(mixer, "_u", lambda seed, x: 0.5):   # by weight alone: the album with the stars
            self.assertEqual(self.write(lib, MONDAY)[0], "a-0")
            self.family["clean"], self.rude = True, {f"a-{k}" for k in range(10)}
            self.assertEqual(self.write(lib, TUESDAY), [f"b-{k}" for k in range(10)])


class MixtapeTest(FormatCase):
    def setUp(self):
        super().setUp()
        self.p = self.playlist(mixtape=True, mix={"every": "week"})
        songs = [song(f"a{k}", title=f"Lied a{k}", artist=f"Band a{k}", album=f"Platte a{k}", plays=3) for k in range(25)]
        songs += [song(f"b{k}", title=f"Lied b{k}", artist=f"Band b{k}", album=f"Platte b{k}") for k in range(40)]
        self.lib = self.library(songs)
        idx = FakeIndex(self.lib, {"a": "a", "b": "b"}, TABLE)
        p = mock.patch.object(similar, "index", lambda lib: idx)
        p.start()
        self.addCleanup(p.stop)

    def test_the_written_one_loses_them(self):
        before = self.write(self.lib, MONDAY)
        seed = mixer._load_state()["p"]["seed"]
        self.family["clean"], self.rude = True, {*before[1:4], seed}
        after = self.write(self.lib, TUESDAY)
        self.assertEqual(after, [x for x in before if x not in self.rude])
        self.assertNotIn("seed", mixer._load_state()["p"])   # the page no longer names a song that is not in it

    def test_looked_at_before_it_is_written(self):
        ctx = BuildContext(self.lib, MONDAY)
        seen, _n = mixer.pick(self.cfg, self.lib, self.p, rules.build_nsp(self.cfg, self.p, ctx), MONDAY)
        self.family["clean"], self.rude = True, {self.lib.songs[i]["id"] for i in seen[:5]}
        written = self.write(self.lib, MONDAY)
        self.assertEqual(len(written), mixer.MIXTAPE_SONGS)
        self.assertFalse(self.rude & set(written))


class EpisodeTest(FormatCase):
    def test_the_remembered_episode_loses_them(self):
        self.playlist(episodes=True, mix={"every": "day"})
        lib = self.library([song(f"e{k}", title=f"Teil {k}", artist="Reihe", album="Folge 1") for k in range(4)])
        with mock.patch.object(mixer, "_listened", lambda *_: ({"e0": 1.0}, set())):
            self.assertEqual(len(self.write(lib, MONDAY)), 4)
            self.family["clean"], self.rude = True, {"e2"}
            self.assertEqual(sorted(self.write(lib, MONDAY)), ["e0", "e1", "e3"])


if __name__ == "__main__":
    unittest.main()

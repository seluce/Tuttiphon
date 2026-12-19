"""“Mixtape of the week” (mixer.mixtape_*): songs of several bands that belong together like an album, around a song
the account likes – how alike the songs are (a target, not "as similar as possible"), the preferences (era, length,
vocals), the order of an album, one seed per week that does not come back, and where the format shows up (validation,
cover, summary, weekly push)."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import statistics
import unittest
from unittest import mock

from app import config, covers, feedback, mixer, notify, rules, similar, webpush
from app.rules import Library
from tests.python.factory import base_config, song

MONDAY = dt.date(2026, 10, 19)


class FakeIndex:
    """Sound similarity by group: songs of one group are this alike, of two groups that alike."""

    def __init__(self, lib, groups, table):
        self.group = {i: groups[s["id"][0]] for i, s in enumerate(lib.songs) if s["id"][0] in groups}
        self.table = table

    def has(self, i):
        return i in self.group

    def cos(self, i, j):
        if i not in self.group or j not in self.group:
            return None
        a, b = sorted((self.group[i], self.group[j]))
        return self.table[a, b]

    def neighbors(self, i, k=50, within=None):
        cands = [j for j in (within if within is not None else self.group) if j in self.group and j != i]
        return sorted(((j, self.cos(i, j)) for j in cands), key=lambda x: (-x[1], x[0]))[:k]


# a: very alike (like one band's songs), b: as alike as an album, c: far away from everything
TABLE = {("a", "a"): 0.9, ("a", "b"): 0.5, ("b", "b"): 0.45, ("a", "c"): 0.0, ("b", "c"): 0.0, ("c", "c"): 0.95}


def songs_of(prefix, n, **kw):
    """n songs, each of its own band and album – so only the sound decides."""
    return [song(f"{prefix}{k}", title=f"Lied {prefix}{k}", artist=f"Band {prefix}{k}", album=f"Platte {prefix}{k}", **kw)
            for k in range(n)]


def mean_cos(idx, ids):
    return statistics.mean(idx.cos(a, b) for n, a in enumerate(ids) for b in ids[n + 1:])


def flat(i):
    return 0.5


class SongsTest(unittest.TestCase):
    def setUp(self):
        self.lib = Library(songs_of("a", 30) + songs_of("b", 30) + songs_of("c", 30))
        self.idx = FakeIndex(self.lib, {"a": "a", "b": "b", "c": "c"}, TABLE)
        self.pool = frozenset(range(len(self.lib.songs)))

    def take(self, seed=0, prefer=flat, chance=flat):
        return mixer.mixtape_songs(self.lib, self.idx, seed, self.pool, prefer, chance)

    def test_as_alike_as_an_album_not_as_alike_as_possible(self):
        out = self.take()
        self.assertEqual(len(out), mixer.MIXTAPE_SONGS)
        self.assertEqual(out[0], 0)   # the seed first
        self.assertLess(abs(mean_cos(self.idx, out) - mixer.MIXTAPE_COHESION), 0.05)
        nearest = [0] + [j for j, _ in self.idx.neighbors(0, 11)]   # only the closest: far too alike
        self.assertGreater(mean_cos(self.idx, nearest), 0.85)
        self.assertFalse(any(self.lib.songs[i]["id"].startswith("c") for i in out))   # below the floor: never

    def test_bands_albums_and_recordings_once(self):
        lib = Library(songs_of("a", 30) + [song("aL", title="Lied a0 (Live)", artist="Band a0", album="Live")]
                      + [song(f"aB{k}", title=f"Zwei {k}", artist="Band a1", album=f"Platte X{k}") for k in range(3)]
                      + [song(f"aC{k}", title=f"Drei {k}", artist=f"Band C{k}", album="Sampler") for k in range(3)])
        idx = FakeIndex(lib, {"a": "a"}, TABLE)
        out = mixer.mixtape_songs(lib, idx, 0, frozenset(range(len(lib.songs))), flat, flat)
        ids = [lib.songs[i]["id"] for i in out]
        self.assertNotIn("aL", ids)   # the seed song live: the same recording
        bands = [lib._main_artist(lib.songs[i]) for i in out]
        self.assertLessEqual(max(bands.count(b) for b in bands), mixer.MIXTAPE_PER_BAND)
        albums = [lib.songs[i]["albumId"] for i in out]
        self.assertEqual(len(albums), len(set(albums)))

    def test_era_and_length_preferred_while_enough_remain(self):
        lib = Library(songs_of("a", 40, year=2012) + songs_of("o", 20, year=1975) + songs_of("k", 10, year=2012, duration=50))
        idx = FakeIndex(lib, {"a": "a", "o": "a", "k": "a"}, TABLE)
        out = mixer.mixtape_songs(lib, idx, 0, frozenset(range(len(lib.songs))), flat, flat)
        self.assertTrue(all(lib.songs[i]["id"][0] == "a" for i in out))
        few = Library(songs_of("a", 5, year=2012) + songs_of("o", 20, year=1975))   # too few from the seed's years
        idx = FakeIndex(few, {"a": "a", "o": "a"}, TABLE)
        out = mixer.mixtape_songs(few, idx, 0, frozenset(range(len(few.songs))), flat, flat)
        self.assertEqual(len(out), mixer.MIXTAPE_SONGS)

    def test_at_most_two_songs_of_the_other_kind(self):
        instrumental = {i for i, s in enumerate(self.lib.songs) if s["id"][0] == "b" and int(s["id"][1:]) % 2}
        with mock.patch.object(mixer, "_sung", lambda i, lib, mlf: i not in instrumental):
            out = self.take()
        self.assertLessEqual(len(set(out) & instrumental), mixer.MIXTAPE_OTHER_VOICE)

    def test_taste_decides_between_songs_that_fit_alike(self):
        liked = {i for i, s in enumerate(self.lib.songs) if s["id"] in ("b7", "b8", "b9")}
        out = self.take(prefer=lambda i: 1.0 if i in liked else 0.0)
        self.assertTrue(liked <= set(out))


class SequenceTest(unittest.TestCase):
    def setUp(self):
        bands = ["Eins", "Eins", "Zwei", "Zwei", "Drei", "Vier", "Fünf", "Sechs", "Sieben", "Acht", "Neun", "Zehn"]
        self.lib = Library([song(f"s{k}", artist=b, album=f"P{k}", duration=200 + 10 * k) for k, b in enumerate(bands)])
        self.idx = FakeIndex(self.lib, {"s": "a"}, TABLE)
        # liveliness: s0 and s1 (one band) the liveliest, s11 the calmest, s9 and s10 calm too
        self.lively = {k: v for k, v in enumerate((1.0, 0.95, 0.9, 0.7, 0.65, 0.6, 0.55, 0.5, 0.45, 0.2, 0.1, 0.0))}

    def order(self):
        with mock.patch.object(mixer, "_lively", lambda lib, chosen, feats: dict(self.lively)):
            return mixer.mixtape_sequence(self.lib, list(range(12)), self.idx)

    def test_like_an_album(self):
        out = self.order()
        self.assertEqual(sorted(out), list(range(12)))
        self.assertEqual(out[-1], 11)   # the calmest (and longest) at the end
        self.assertTrue({out[1], out[2]} & {0, 1})   # the strongest on places 2 and 3 …
        bands = [self.lib._main_artist(self.lib.songs[i]) for i in out]
        self.assertTrue(all(a != b for a, b in zip(bands, bands[1:])))   # … but never one band twice in a row
        calm = [self.lively[i] < 0.25 for i in out]
        self.assertFalse(any(a and b for a, b in zip(calm, calm[1:])))   # no two calm songs next to each other
        middle = [self.lively[i] for i in out[3:-1] if self.lively[i] >= 0.25]
        self.assertEqual(middle, sorted(middle, reverse=True))   # in between: getting calmer

    def test_short_lists_stay(self):
        self.assertEqual(mixer.mixtape_sequence(self.lib, [3, 1, 2], self.idx), [3, 1, 2])


class WeekTest(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        self.cfg = base_config()
        self.cfg["settings"]["allMinRating"] = 0
        self.p = {"id": "mt-niklas", "person": "niklas", "welt": "*", "stil": "*", "type": "mix", "mixtape": True,
                  "mix": {"every": "week"}, "name": "Mixtape der Woche"}
        self.cfg["playlists"] = [self.p]
        liked = [song(f"a{k}", title=f"Lied a{k}", artist=f"Band a{k}", album=f"Platte a{k}", plays=3) for k in range(25)]
        self.lib = Library(liked + songs_of("b", 40), user="niklas")
        idx = FakeIndex(self.lib, {"a": "a", "b": "b"}, TABLE)
        patch = mock.patch.object(similar, "index", lambda lib: idx)
        patch.start()
        self.addCleanup(patch.stop)

    def clean(self):
        mixer.MIX_STATE.unlink(missing_ok=True)
        feedback.HISTORY.unlink(missing_ok=True)
        mixer._mixtapes.clear()

    def pick(self, day, keep=False):
        ctx = rules.BuildContext(self.lib, day)
        return mixer.pick(self.cfg, self.lib, self.p, rules.build_nsp(self.cfg, self.p, ctx), day, keep=keep)

    def test_valid_only_as_a_mix(self):
        cfg = base_config()
        cfg["playlists"] = [dict(self.p)]
        config.validate_config(cfg)   # “All × Everything” is right for it
        cfg["playlists"] = [{**self.p, "type": None}]
        with self.assertRaises(ValueError):
            config.validate_config(cfg)

    @env.german
    def test_one_seed_per_week_that_does_not_come_back(self):
        order, seeds = self.pick(MONDAY, keep=True)
        self.assertEqual(len(order), mixer.MIXTAPE_SONGS)
        self.assertEqual(seeds, 25)   # every played song could be the seed
        saved = mixer._load_state()[self.p["id"]]
        seed = saved["seed"]
        self.assertEqual(saved["ids"], [self.lib.songs[i]["id"] for i in order])
        self.assertTrue(seed.startswith("a") and seed in saved["ids"])
        self.assertEqual(self.pick(MONDAY + dt.timedelta(days=3))[0], order)   # the same all week
        summary = rules.summary(self.cfg, self.p, rules.BuildContext(self.lib, MONDAY))
        self.assertIn("Diese Woche rund um „Lied " + seed + "“ von Band " + seed, summary)
        nxt, _n = self.pick(MONDAY + dt.timedelta(days=7), keep=True)
        later = mixer._load_state()[self.p["id"]]["seed"]
        self.assertNotIn(later, saved["ids"])   # not a song of last week's mixtape
        self.assertNotEqual(nxt, order)

    def test_without_sound_vectors_nothing(self):
        with mock.patch.object(similar, "index", lambda lib: None):
            self.assertEqual(self.pick(MONDAY)[0], [])

    @env.german
    def test_cover(self):
        self.assertEqual(covers.format_kind(self.p), "mixtape")
        self.assertEqual(covers.format_title(self.cfg, self.p, "x"), "Mixtape der Woche")

    @env.german
    def test_weekly_push_names_the_seed(self):
        self.p["person"] = "jonas"
        state = {self.p["id"]: {"day": MONDAY.isoformat(), "ids": ["b1", "a3", "b2"], "seed": "a3"}}
        sent = []
        with mock.patch.object(mixer, "_load_state", lambda: state), \
                mock.patch.object(mixer, "mix_day", lambda now=None: MONDAY), \
                mock.patch.object(notify, "send", lambda *a, **k: True), \
                mock.patch.object(notify, "once", lambda key, go: go()), \
                mock.patch.object(webpush, "send_to", lambda title, text, path, **k: sent.append(k["make"]()) or True):
            jonas = next(x for x in self.cfg["personen"] if x["id"] == "jonas")
            self.assertEqual(notify._weekly(self.cfg, self.lib, jonas, None, MONDAY), 1)
        self.assertEqual(sent[0][1], "Mixtape der Woche: rund um „Lied a3“ von Band a3")


if __name__ == "__main__":
    unittest.main()

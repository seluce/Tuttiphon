"""New music in mixes and playlists (app/fresh.py): the share of songs the account has never played, the break for what was
in a mix lately, the albums that join smart playlists every week – and that looking at a mix changes nothing."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import datetime as dt
import json
import unittest
from unittest import mock

from app import classify, feedback, fresh, listen, mixer, nextsong, playlists, rules, sonic, taste
from app.config import write_atomic
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song

DAY = dt.date(2026, 12, 9)   # a Wednesday


def library():
    """World "rock": 8 bands with 5 known (4 stars) and 20 lesser-known songs each; 2 similar bands, children's songs and
    a band that has nothing to do with it. The account has played most of the known ones."""
    out = []
    for b in range(8):
        for k in range(25):
            known = k < 5
            out.append(song(f"r{b}-{k}", title=f"Stein {b}-{k}", artist=f"Rock {b}", album=f"Rock {b} Album {k // 5}",
                            rating=4 if known else 2, plays=3 if known and k < 4 else 0))
    for name in ("Nachbar 1", "Nachbar 2", "Fremd", "Kita"):
        out += [song(f"{name}-{k}", title=f"{name} {k}", artist=name, album=f"{name} {k // 5}", rating=2,
                     genres=("Children",) if name == "Kita" else ()) for k in range(20)]
    return Library(out, user="niklas")


class FreshCase(unittest.TestCase):
    def setUp(self):
        self.cfg = base_config()
        self.cfg["welten"].append({"id": "rock", "name": "Rock", "artists": [f"Rock {b}" for b in range(8)], "minRating": 3})
        self.lib = library()
        self.clean()
        self.addCleanup(self.clean)
        similar = ["Nachbar 1", "Kita", "Nachbar 2"]
        for target, name, value in ((mixer, "person_lib", lambda cfg, p, base: base),
                                    (taste, "profile", lambda *a, **k: None),
                                    (classify, "radio_artists", lambda seeds, lib, limit=25: list(seeds) + similar)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def clean(self):
        for f in (mixer.MIX_STATE, feedback.HISTORY):
            f.unlink(missing_ok=True)
        feedback._cache.clear()
        fresh._learned.clear()
        fresh._memo.clear()
        mixer._looks.clear()

    def mix(self, **more):
        return {"id": "m", "person": "niklas", "welt": "rock", "stil": "*", "type": "mix",
                "mix": {"size": 30, "perArtist": 4, "perAlbum": 0, **more.pop("mix", {})}, **more}

    def pick(self, p, day=DAY, keep=False):
        ctx = BuildContext(self.lib, day)
        return mixer.pick(self.cfg, self.lib, p, rules.build_nsp(self.cfg, p, ctx), day, keep=keep)[0]

    def band(self, i):
        return self.lib.songs[i]["artist"]


class MixTest(FreshCase):
    def test_every_third_song_is_new(self):
        order = self.pick(self.mix())
        self.assertEqual(len(order), 30)
        lesser = [k for k, i in enumerate(order) if self.lib.songs[i]["userRating"] == 2]
        self.assertEqual(len(lesser), 9)                                   # 30 % whatever their stars …
        self.assertFalse(any(self.lib.songs[order[k]]["playCount"] for k in lesser))
        self.assertGreater(lesser[0], 0)                                   # … after a familiar start …
        self.assertLessEqual(max(b - a for a, b in zip(lesser, lesser[1:])), 5)   # … and all along the mix
        bands = [self.band(i) for i in order]
        self.assertTrue(set(bands) & {"Nachbar 1", "Nachbar 2"})            # by similar bands too
        self.assertFalse(set(bands) & {"Fremd", "Kita"})                    # children's music keeps to itself
        self.assertFalse(any(a == b for a, b in zip(bands, bands[1:])))

    def test_bands_taken_out_and_separate_worlds(self):
        self.cfg["welten"][-1]["excludedArtists"] = ["Nachbar 1"]
        for day in range(5):
            self.assertNotIn("Nachbar 1", {self.band(i) for i in self.pick(self.mix(), DAY + dt.timedelta(days=day))})
        self.cfg["welten"][-1]["separate"] = True
        self.assertEqual({self.band(i)[:4] for i in self.pick(self.mix())}, {"Rock"})

    def test_not_where_something_else_decides(self):
        self.assertAlmostEqual(fresh.share(self.cfg, self.mix(), DAY), 0.3)
        self.assertGreater(fresh.share(self.cfg, self.mix(mix={"flavor": "entdecken"}), DAY), 0.5)
        for p in (self.mix(hits=True), self.mix(mix={"flavor": "hits"}), self.mix(stil="klang-ruhig"),
                  self.mix(stil="lieblinge"), self.mix(stil="tophits"), self.mix(notPlayedDays=90), self.mix(person=None)):
            self.assertEqual(fresh.share(self.cfg, p, DAY), 0, p)
        self.assertTrue(all(self.lib.songs[i]["userRating"] == 4 for i in self.pick(self.mix(mix={"flavor": "hits"}))))

    def test_an_account_without_known_plays_stays_with_the_known_songs(self):
        for s in self.lib.songs:
            s["playCount"] = 0
        self.assertTrue(all(self.lib.songs[i]["userRating"] == 4 for i in self.pick(self.mix())))

    def test_stars_set_on_the_mix_stay(self):
        self.assertTrue(all(self.lib.songs[i]["userRating"] == 4 for i in self.pick(self.mix(minRating=3))))

    def test_the_same_recording_is_not_new(self):
        lib = Library([song("a", title="Lied", artist="X", plays=2), song("b", title="Lied (Remastered)", artist="X"),
                       song("c", title="Neu", artist="X"), song("d", title="Neu", artist="X", album="Best of"),
                       song("e", title="Neu", artist="Y")])
        self.assertEqual(fresh.unknown(lib, range(5), {"a"}), {2: False, 4: True})   # Y was never heard

    def test_fixed_length(self):
        order = self.pick(self.mix(mix={"minutes": 60}))
        total = sum(self.lib.songs[i]["duration"] for i in order)
        self.assertGreaterEqual(total, 3600)
        self.assertLess(total, 3600 + 2 * 200)
        self.assertTrue(4 <= sum(self.lib.songs[i]["userRating"] == 2 for i in order) <= 8)

    def test_a_long_new_song_does_not_fill_a_fixed_length_mix(self):
        for s in self.lib.songs:
            if s["userRating"] == 2:
                s["duration"] = 2400                                       # 40 minutes each
        order = self.pick(self.mix(mix={"minutes": 30}))
        self.assertGreater(len(order), 5)
        self.assertTrue(all(self.lib.songs[i]["userRating"] == 4 for i in order))

    def test_discovered_takes_the_whole_library_and_new_bands_first(self):
        p = self.mix(welt="*", unheard=True, mix={"size": 10, "perArtist": 2, "perAlbum": 1})
        self.assertNotIn("rating", str(rules.build_nsp(self.cfg, p, BuildContext(self.lib, DAY))))
        new = sum(self.band(i) in ("Nachbar 1", "Nachbar 2", "Fremd")
                  for day in range(6) for i in self.pick(p, DAY + dt.timedelta(days=7 * day)))
        self.assertGreaterEqual(new, 20)                                   # 3 of 11 bands – at most 6 of 10 songs each time


class BreakTest(FreshCase):
    def test_what_was_in_a_mix_lately_takes_a_break(self):
        feedback.record("other", "niklas", "day", DAY - dt.timedelta(days=1), ["yesterday", "both"])
        feedback.record("other", "niklas", "day", DAY - dt.timedelta(days=7), ["last week", "both"])
        feedback.record("week", "niklas", "week", DAY - dt.timedelta(days=2), ["this week"])
        feedback.record("other", "niklas", "day", DAY, ["today"])
        feedback.record("hers", "oma", "day", DAY - dt.timedelta(days=1), ["hers"])
        got = fresh.rested("Niklas", "day", DAY)
        self.assertEqual({got["yesterday"], got["both"], got["this week"]}, {fresh.PAUSE})
        self.assertTrue(0.4 < got["last week"] < 0.7)
        self.assertFalse({"today", "hers"} & got.keys())
        self.assertLess(fresh.rested("niklas", "week", DAY)["last week"], got["last week"])   # a weekly mix waits longer

    def test_the_break_follows_avoid_recently_played(self):
        feedback.record("other", "niklas", "day", DAY - dt.timedelta(days=4), ["a"])
        short, normal, long = (fresh.rested("niklas", "day", DAY, days)["a"] for days in (3, 7, 30))
        self.assertTrue(fresh.PAUSE < long < normal < short < 1)           # 30 days: longer, 3 days: shorter
        self.assertEqual(fresh.rested("niklas", "day", DAY, 0), {})        # "no": nothing takes a break
        again = []
        for days in (0, 30):
            self.clean()
            p = self.mix(mix={"size": 20, "avoidRecent": days})
            yesterday = self.pick(p, DAY - dt.timedelta(days=1), keep=True)
            again.append(len(set(yesterday) & set(self.pick(p))))
        self.assertLess(again[1], again[0])

    def test_a_mix_changes_from_day_to_day(self):
        days = [set(self.pick(self.mix(mix={"size": 20}), DAY + dt.timedelta(days=k), keep=True)) for k in range(4)]
        with mock.patch.object(fresh, "rested", lambda *a: {}):
            self.clean()
            plain = [set(self.pick(self.mix(mix={"size": 20}), DAY + dt.timedelta(days=k), keep=True)) for k in range(4)]

        def same(x):
            return sum(len(a & b) for a, b in zip(x, x[1:]))
        self.assertLess(same(days), same(plain))


class DamagedTest(FreshCase):
    """A damaged entry in the mix history or in state/mixes.json: chosen anew, never a mix or playlist left out."""
    def test_damaged_history(self):
        good = {"day": (DAY - dt.timedelta(days=1)).isoformat(), "every": "day", "user": "niklas", "ids": ["r0-9"],
                "new": ["r0-9"]}
        for bad in (None, 5, ["x"], {**good, "day": None}, {**good, "day": "x"}, {**good, "ids": None}, {**good, "new": 5},
                    {k: v for k, v in good.items() if k != "ids"}, {**good, "user": 5}, {**good, "every": 5}):
            write_atomic(feedback.HISTORY, json.dumps({"m": [bad, good]}))
            feedback._cache.clear()
            fresh._learned.clear()
            mixer._looks.clear()
            self.assertEqual(len(self.pick(self.mix(mix={"size": 20}))), 20, bad)
            self.assertEqual(fresh.rested("niklas", "day", DAY), {"r0-9": fresh.PAUSE}, bad)

    def test_damaged_state(self):
        p = {"id": "s", "person": "niklas", "welt": "rock", "stil": "*"}
        self.cfg["playlists"] = [p, self.mix()]
        week = mixer.period_start("week", DAY).isoformat()
        key = mixer.settings_key(self.cfg, p)
        for bad in (["x"], 5, "x", {"day": week, "key": key, "fresh": [5, None, {"a": 1}]}, {"past": 5},
                    {"past": [["a", {"x": 1}]]}, {"day": "2026-11-30", "fresh": "abc"}, {"day": "2026-11-30", "fresh": 5},
                    {"day": DAY.isoformat(), "key": mixer.settings_key(self.cfg, self.mix()), "ids": 5, "albums": "x"}):
            write_atomic(mixer.MIX_STATE, json.dumps({"s": bad, "m": bad}))
            fresh._memo.clear()
            mixer._looks.clear()
            rule = json.dumps(rules.build_nsp(self.cfg, p, BuildContext(self.lib, DAY)))
            self.assertNotRegex(rule, r'"album": (\d|null|\{)', bad)
            self.assertEqual(len(self.pick(self.mix())), 30, bad)


class LookingTest(FreshCase):
    def test_looking_at_a_mix_remembers_nothing(self):
        self.pick(self.mix())
        self.assertFalse(mixer.MIX_STATE.exists() or feedback.HISTORY.exists())

    def test_what_was_seen_is_what_is_written(self):
        seen = self.pick(self.mix())
        feedback.record("other", "niklas", "day", DAY - dt.timedelta(days=1), [self.lib.songs[i]["id"] for i in seen])
        self.assertEqual(self.pick(self.mix(), keep=True), seen)

    def test_trying_something_in_the_editor_keeps_the_written_selection(self):
        first = self.pick(self.mix(mix={"every": "week"}), keep=True)
        for i in first[:10]:
            self.lib.songs[i]["userRating"] = 2                            # the stars changed meanwhile
        self.lib = Library(self.lib.songs, user="niklas")
        self.assertEqual(len(self.pick(self.mix(mix={"every": "week", "size": 12}))), 12)
        self.assertEqual(self.pick(self.mix(mix={"every": "week"})), first)
        self.assertEqual(len(feedback.history()["m"][0]["ids"]), 30)       # and the mixes learn from the written one

    def test_the_history_knows_the_new_songs(self):
        order = self.pick(self.mix(), keep=True)
        new = set(feedback.history()["m"][0]["new"])
        self.assertTrue({self.lib.songs[i]["id"] for i in order if self.lib.songs[i]["userRating"] == 2} <= new)
        self.assertFalse(any(s["playCount"] for s in self.lib.songs if s["id"] in new))


class LearnedTest(FreshCase):
    def rows(self, new_skips, other_skips, n=90):
        """How n new and n other songs of a mix were received: every x-th skipped."""
        new, others = [f"n{k}" for k in range(n)], [f"o{k}" for k in range(n)]
        feedback.record("m", "niklas", "day", DAY - dt.timedelta(days=1), new + others, new)
        rows = [(sid, 0, "x", k % new_skips == 0) for k, sid in enumerate(new)] \
            + [(sid, 0, "x", k % other_skips == 0) for k, sid in enumerate(others)]
        fresh._learned.clear()
        with mock.patch.object(listen, "judged", lambda user, day: rows + [("elsewhere", 0, "x", True)]
                               if day == DAY - dt.timedelta(days=1) else []), \
                mock.patch.object(nextsong, "received", lambda user, day: []):
            return fresh.share(self.cfg, self.mix(), DAY)

    def test_skips_decide_how_many_new_songs_come(self):
        self.assertLess(self.rows(new_skips=2, other_skips=12), 0.25)      # new ones are skipped much more often
        self.assertGreater(self.rows(new_skips=12, other_skips=2), 0.35)
        self.assertAlmostEqual(self.rows(new_skips=5, other_skips=5), 0.3)
        self.cfg["settings"]["mixLearn"] = False
        self.assertAlmostEqual(self.rows(new_skips=2, other_skips=12), 0.3)


class AlbumsTest(FreshCase):
    def setUp(self):
        super().setUp()
        self.p = {"id": "s", "person": "niklas", "welt": "rock", "stil": "*"}
        self.cfg["playlists"] = [self.p]

    def build(self, day=DAY, **more):
        self.ctx = BuildContext(self.lib, day)
        return rules.build_nsp(self.cfg, {**self.p, **more}, self.ctx)

    def test_songs_never_played_join_every_week(self):
        nsp = self.build()
        ids = self.lib.match(nsp)
        new = [self.lib.songs[i] for i in ids if self.lib.songs[i]["userRating"] == 2]
        self.assertEqual(len(ids) - len(new), 40)
        self.assertEqual(len(new), 20)                                     # every third one
        self.assertEqual(self.build(DAY + dt.timedelta(days=3)), nsp)      # the same until Sunday
        new[0]["playCount"] = 1                                            # heard: gone (Navidrome checks it itself)
        self.assertEqual(len(Library(self.lib.songs).match(nsp)), 59)

    def test_written_ones_stay_and_others_follow(self):
        seen = []
        for week in range(6):
            day = DAY + dt.timedelta(days=7 * week)
            nsp = self.build(day)
            self.assertFalse(mixer.MIX_STATE.exists() and "s" in mixer._load_state()
                             and mixer._load_state()["s"]["day"] == mixer.period_start("week", day).isoformat())
            playlists.render(self.cfg, self.ctx, self.p, nsp, keep=True)
            for s in self.lib.songs[:60]:
                s["starred"] = "x" if week % 2 else None                    # what is in it meanwhile changes nothing
            fresh._memo.clear()
            self.assertEqual(self.build(day + dt.timedelta(days=1)), nsp)
            seen.append(set(mixer._load_state()["s"]["fresh"]))
        self.assertFalse(any(a & b for k, a in enumerate(seen) for b in seen[:k]))

    def test_only_where_the_stars_were_inherited_and_the_order_is_random(self):
        self.assertIn("playcount", str(self.build()))
        for more in ({"minRating": 3}, {"hits": True}, {"sort": "beliebt"}, {"sort": "neu"}, {"stil": "tophits"}, {"id": None},
                     {"person": None}, {"notPlayedDays": 30}, {"welt": "kinder"}):
            self.assertNotIn("playcount", str(self.build(**more)), more)

    def test_the_switch_turns_it_off(self):
        self.assertTrue(fresh.can_grow(self.cfg, self.p))
        self.assertNotIn("playcount", str(self.build(weeklyNew=False)))
        self.assertTrue(fresh.can_grow(self.cfg, {**self.p, "weeklyNew": False}))   # the editor still offers the switch
        self.assertIn("playcount", str(self.build(weeklyNew=True)))
        preview = rules.preview(self.cfg, self.lib, {**self.p, "weeklyNew": False}, today=DAY)
        self.assertTrue(preview["canGrow"])
        for more in ({"minRating": 3}, {"sort": "neu"}, {"welt": "kinder"}, {"person": None}):
            self.assertFalse(rules.preview(self.cfg, self.lib, {**self.p, **more}, today=DAY)["canGrow"], more)

    def test_albums_with_a_disliked_song_stay_out(self):
        for s in self.lib.songs:
            if s["artist"] != "Rock 0" and s["userRating"] == 2 and s["id"].endswith(("5", "0")):
                s["userRating"] = 1                                        # one per album, by hand
        names = {a["album"] for a in self.lib.songs if a["userRating"] == 1}
        self.build()
        self.assertTrue(self.ctx.fresh["s"]["fresh"])
        self.assertFalse(set(self.ctx.fresh["s"]["fresh"]) & names)

    def test_missing_files_bring_no_album(self):
        for s in self.lib.songs:
            if s["userRating"] == 2 and s["artist"] != "Rock 5":
                s["missing"] = True
        self.build()
        self.assertEqual({a[:6] for a in self.ctx.fresh["s"]["fresh"]}, {"Rock 5"})

    def test_kid_safe_mode_covers_them(self):
        self.cfg["personen"][2]["clean"] = True
        bad = copy.copy(next(s for s in self.lib.songs if s["id"] == "r3-9"))
        self.lib.songs[self.lib.index_of()["r3-9"]]["explicitStatus"] = "explicit"
        self.assertIn({"isNot": {"title": bad["title"]}}, self.build()["all"])

    def test_the_summary_says_so(self):
        with mock.patch.object(sonic, "_played", lambda user: {s["id"] for s in self.lib.songs if s["playCount"]}):
            text = "\n".join(rules.summary(self.cfg, self.p, BuildContext(self.lib, DAY)))
            self.assertIn("Every week songs this account has never played", text)
            text = "\n".join(rules.summary(self.cfg, self.mix(), BuildContext(self.lib, DAY)))
            self.assertIn("Always with songs this account has never played", text)
        text = "\n".join(rules.summary(self.cfg, self.mix(), BuildContext(self.lib, DAY)))
        self.assertIn("Always with", text)                                 # Navidrome's counters of the account count too
        for s in self.lib.songs:
            s["playCount"] = 0
        text = "\n".join(rules.summary(self.cfg, self.mix(), BuildContext(self.lib, DAY)))
        self.assertNotIn("Always with", text)                              # nothing known about the account yet


if __name__ == "__main__":
    unittest.main()

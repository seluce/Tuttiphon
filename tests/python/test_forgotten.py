"""“Forgotten favorites” on the statistics page: the playlist its button creates holds the songs the card counts."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from pathlib import Path

from app import config, fresh, mixer, rules, stats, suggest
from app.library import Library
from tests.python.factory import base_config, iso_days_ago
from tests.python.factory import song as any_song

PAGE = Path(__file__).resolve().parents[2] / "frontend/src/pages/stats/Overall.svelte"
OLD, NEW = iso_days_ago(200), iso_days_ago(7)


def song(sid, **more):   # a band outside the separate worlds: those are never part of “All”
    return any_song(sid, artist="The Testers", **more)


class ForgottenFavoritesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = base_config()
        self.person = next(p for p in self.cfg["personen"] if p.get("user"))
        self.playlist = {"id": "forgotten", "name": "Forgotten favorites", "person": self.person["id"], "welt": "*", "stil": "*",
                         "minRating": 4, "heard": True, "notPlayedDays": 90, "status": "aktiv", "created": "2026-01-01",
                         "source": "statistik"}   # as createForgotten() in Overall.svelte
        self.lib = Library([
            *(song(f"stars{i}", rating=4 + i % 2, plays=3, played=OLD) for i in range(5)),   # well-liked, not heard for long
            *(song(f"heart{i}", rating=2, starred=True, plays=1, played=OLD) for i in range(3)),
            song("heart-new", starred=True),                                                   # a favorite never played
            *(song(f"never{i}", rating=5) for i in range(7)),                                  # stars from Deezer only
            *(song(f"recent{i}", rating=4, plays=9, played=NEW) for i in range(2)),
            song("recent-heart", starred=True, plays=9, played=NEW),
            song("plain", rating=3, plays=5, played=OLD)], user=self.person["user"])

    def names(self, playlist):
        nsp = rules.build_nsp(self.cfg, playlist, rules.BuildContext(self.lib))
        return {self.lib.songs[i]["id"] for i in self.lib.match(nsp)}

    def test_the_playlist_holds_what_the_card_counts(self):
        card = stats.compute(self.cfg, self.lib)["forgotten"]
        self.assertEqual(card["count"], 5 + 3 + 1)
        self.assertEqual(rules.count(self.cfg, self.lib, self.playlist, rules.BuildContext(self.lib)), card["count"])
        self.assertEqual(self.names(self.playlist), {s["id"] for s in card["sample"]})

    def test_the_page_creates_this_playlist(self):
        page = PAGE.read_text(encoding="utf-8")
        self.assertRegex(page, r"welt: '\*', stil: '\*',\s+minRating: 4, heard: true, notPlayedDays: 90, status: 'aktiv'")

    def test_it_can_be_saved_and_is_described(self):
        self.cfg["playlists"] = [self.playlist]
        config.validate_config(self.cfg)   # “All × Everything” is fine here
        for wrong in ("yes", 1):
            with self.assertRaises(ValueError):
                config.validate_config({**self.cfg, "playlists": [{**self.playlist, "heard": wrong}]})
        with self.assertRaises(ValueError):   # without it, it would be everything with many stars
            config.validate_config({**self.cfg, "playlists": [{**self.playlist, "heard": False}]})
        made = rules.summary(self.cfg, self.playlist)   # “How it is made” on the playlist page
        self.assertIn("Only songs this account has played before or marked as favorite", made)
        self.assertIn("Not played for 90 days", made)
        self.assertIn("already played", rules.build_nsp(self.cfg, self.playlist)["comment"])

    def test_it_counts_as_part_of_the_selection(self):
        other = {**self.playlist, "id": "stars"}
        del other["heard"]
        self.cfg["playlists"] = [self.playlist, other]
        self.assertEqual(suggest.duplicate_playlists(self.cfg), [])
        mix = {"id": "m", "type": "mix", "person": self.person["id"], "welt": "metal", "stil": "*"}
        self.assertNotEqual(mixer.settings_key(self.cfg, mix), mixer.settings_key(self.cfg, {**mix, "heard": True}))
        self.assertGreater(fresh.share(self.cfg, mix), 0)
        self.assertEqual(fresh.share(self.cfg, {**mix, "heard": True}), 0)   # no songs never played


if __name__ == "__main__":
    unittest.main()

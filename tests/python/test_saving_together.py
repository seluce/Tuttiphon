"""Several people and devices save at the same time: a page sends only what was changed on it (PUT /api/config with
"changes", built by frontend/src/lib/sync.js), so a page open since yesterday does not undo what others did meanwhile.
A complete configuration (without "changes") still replaces everything the account may change. Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import json
import unittest
from unittest import mock

from app import auth, config, web
from tests.python.factory import base_config

ADMIN = {"user": "ferris", "role": "admin", "own": None, "persons": [], "local": False}
IRIS = {"user": "Iris", "role": "user", "own": "iris", "persons": ["iris"], "local": False}
JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}


def playlist(pid, person, **more):
    return {"id": pid, "name": pid, "person": person, "welt": "metal", "stil": "*", "status": "aktiv", **more}


class SavingCase(unittest.TestCase):
    def setUp(self):
        cfg = base_config()
        cfg["personen"] = [{"id": p, "name": p.title(), "user": p.title(), "likes": {}, "dislikes": {}} for p in ("iris", "jonas")]
        cfg["playlists"] = [playlist("iris-1", "iris"), playlist("jonas-1", "jonas")]
        cfg["dismissed"], cfg["ignored"], cfg["accounts"] = ["old"], [], {}
        config.stamp_dismissed(cfg, None)
        config.save_config(cfg)
        for p in (mock.patch.object(web.AUTO, "schedule"), mock.patch.object(web, "schedule_warm")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(auth.set_current, None)

    def view(self, m):
        auth.set_current(m)
        out = json.loads(json.dumps(web.api_config()))
        self.assertTrue(out.pop("rev"))
        return out

    def put(self, m, body):
        auth.set_current(m)
        web.api_save_config(copy.deepcopy(body))
        return config.load_config()

    @staticmethod
    def ids(cfg, kind="playlists"):
        return [x["id"] for x in cfg[kind]]


class ChangesTest(SavingCase):
    def test_what_others_did_stays(self):
        """Iris adds a playlist on the phone, Jonas renames theirs; the administrator's page is still from before."""
        self.put(IRIS, {"changes": {"playlists": {"items": [{"item": playlist("iris-2", "iris"), "after": "iris-1"}], "deleted": []}}})
        self.put(JONAS, {"changes": {"playlists": {"items": [{"item": playlist("jonas-1", "jonas", name="Loud"), "fields": {"name": True}}]}}})
        cfg = self.put(ADMIN, {"changes": {
            "playlists": {"items": [{"item": playlist("jonas-1", "jonas", limit=9), "fields": {"limit": True}}]},
            "welten": {"items": [{"item": {"id": "metal", "artists": ["X"]}, "fields": {"artists": {"add": ["X"], "remove": []}}}]},
            "settings": {"item": {"limit": 33}, "fields": {"limit": True}}}})
        self.assertEqual(self.ids(cfg), ["iris-1", "jonas-1", "iris-2"])   # new ones of a user: at the end
        self.assertEqual((cfg["playlists"][1]["name"], cfg["playlists"][1]["limit"]), ("Loud", 9))
        self.assertEqual(next(w for w in cfg["welten"] if w["id"] == "metal")["artists"], ["Iron Test", "X"])
        self.assertEqual(cfg["settings"]["limit"], 33)

    def test_two_devices_of_one_person(self):
        self.put(IRIS, {"changes": {"playlists": {"items": [{"item": playlist("phone", "iris"), "after": "iris-1"}]},
                                    "dismissed": {"add": ["a"], "remove": []}}})
        cfg = self.put(IRIS, {"changes": {"playlists": {"items": [], "deleted": ["iris-1"]}, "dismissed": {"add": ["b"], "remove": []}}})
        self.assertEqual(self.ids(cfg), ["jonas-1", "phone"])
        self.assertEqual(cfg["accounts"]["iris"]["dismissed"], ["a", "b"])
        self.assertEqual(cfg["dismissed"], ["old"])   # the administrator's own list

    def test_the_answer_got_lost(self):
        """The page did not hear that its change arrived and sends it again: the same result."""
        change = {"changes": {"playlists": {"items": [{"item": playlist("new", "iris"), "after": "iris-1"}], "deleted": ["iris-1"]},
                              "ignored": {"add": ["tip"], "remove": []}}}
        first = self.put(IRIS, change)
        self.assertEqual(self.put(IRIS, change), first)

    def test_a_change_brings_back_what_was_deleted_elsewhere(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [], "deleted": ["iris-1"]}}})
        cfg = self.put(IRIS, {"changes": {"playlists": {"items": [{"item": playlist("iris-1", "iris", name="Mine"), "fields": {"name": True}}]}}})
        self.assertEqual(sorted(self.ids(cfg)), ["iris-1", "jonas-1"])

    def test_undo_puts_it_back_where_it_was(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [], "deleted": ["iris-1"]}}})
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("iris-1", "iris"), "after": None}]}}})
        self.assertEqual(self.ids(cfg), ["iris-1", "jonas-1"])
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("a", "iris"), "after": "iris-1"},
                                                                   {"item": playlist("b", "iris"), "after": "gone"}]}}})
        self.assertEqual(self.ids(cfg), ["iris-1", "a", "jonas-1", "b"])

    def test_a_field_can_go(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("iris-1", "iris", limit=5), "fields": {"limit": True}}]}}})
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("iris-1", "iris"), "fields": {"limit": True}}]}}})
        self.assertNotIn("limit", cfg["playlists"][0])

    def test_the_rights_stay_the_same(self):
        """A user changes only their own things – also this way."""
        before = self.put(IRIS, {"changes": {}})   # the empty lists of hidden suggestions are there now
        cfg = self.put(IRIS, {"changes": {
            "playlists": {"items": [{"item": playlist("jonas-1", "jonas", name="Hacked"), "fields": {"name": True}},
                                    {"item": playlist("for-jonas", "jonas"), "after": None}], "deleted": ["jonas-1"]},
            "personen": {"items": [{"item": {"id": "jonas", "name": "Hacked"}, "fields": {"name": True}}], "deleted": ["jonas"]},
            "welten": {"items": [], "deleted": ["metal"]}, "stile": {"items": [], "deleted": ["80er"]},
            "settings": {"item": {"limit": 1, "familyEdit": "all"}, "fields": {"limit": True, "familyEdit": True}}}})
        self.assertEqual(cfg, before)

    def test_nonsense_is_refused(self):
        before = config.load_config()
        for bad in ([], "x", {"playlists": [1]}, {"playlists": {"items": [{}]}}, {"playlists": {"items": ["x"]}}, {"settings": {"fields": ["limit"]}},
                    {"welten": {"items": [{"item": {"id": "metal"}, "fields": {"artists": {"add": [1]}}}]}},
                    {"dismissed": {"add": [{}]}}, {"personen": {"deleted": 5}}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.put(ADMIN, {"changes": bad})
        self.assertEqual(config.load_config(), before)

    def test_nothing_changed(self):
        before = config.load_config()
        self.assertEqual(self.put(ADMIN, {"changes": {}}), before)


class CompleteTest(SavingCase):
    def test_a_complete_configuration_still_works(self):
        """Scripts, and a page that was loaded before the update."""
        page = self.view(IRIS)
        page["playlists"] = [playlist("iris-1", "iris", name="Renamed")]
        cfg = self.put(IRIS, {**page, "rev": "x"})
        self.assertEqual([p["name"] for p in cfg["playlists"]], ["Renamed", "jonas-1"])
        page = self.view(ADMIN)
        page["playlists"].pop()
        self.assertEqual(self.ids(self.put(ADMIN, {**page, "rev": "x"})), ["iris-1"])
        self.assertNotIn("rev", json.loads(config.CONFIG_FILE.read_text()))


class RevisionTest(SavingCase):
    def test_every_change_is_told(self):
        auth.set_current(IRIS)
        first = web.api_config()["rev"]
        self.assertEqual(web.api_task_status({})["config"], first)
        self.put(ADMIN, {"changes": {"settings": {"item": {"limit": 34}, "fields": {"limit": True}}}})
        auth.set_current(IRIS)
        self.assertNotEqual(web.api_task_status({})["config"], first)


if __name__ == "__main__":
    unittest.main()

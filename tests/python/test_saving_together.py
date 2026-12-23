"""Several people and devices save at the same time: a page sends only what was changed on it (PUT
/api/config/changes, built by frontend/src/lib/sync.js), so a page open since yesterday does not undo what others did meanwhile.
A complete configuration (without "changes") still replaces everything the account may change. Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import json
import os
import unittest
from unittest import mock

from app import auth, classify, config, covers, web
from app.rules import Library
from app.tasks import TaskRunner
from tests.python.factory import base_config

ADMIN = {"user": "niklas", "role": "admin", "own": None, "persons": [], "local": False}
ANNA = {"user": "Anna", "role": "user", "own": "anna", "persons": ["anna"], "local": False}
JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}


def playlist(pid, person, **more):
    return {"id": pid, "name": pid, "person": person, "welt": "metal", "stil": "*", "status": "aktiv", **more}


class SavingCase(unittest.TestCase):
    def setUp(self):
        cfg = base_config()
        cfg["personen"] = [{"id": p, "name": p.title(), "user": p.title(), "likes": {}, "dislikes": {}} for p in ("anna", "jonas")]
        cfg["playlists"] = [playlist("anna-1", "anna"), playlist("jonas-1", "jonas")]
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


class CommandLineTest(SavingCase):
    """“tuttiphon.py run” next to the server: two processes, and the lock on the configuration only works within one."""

    def test_saved_while_bands_are_classified(self):
        self.addCleanup(classify.AUTO_FILE.unlink, missing_ok=True)
        bands = ("New Band", "By Hand", "Unwanted")
        guess = [{"artist": a, "welt": "metal", "score": 0.95, "why": "x", "songs": 5} for a in bands]

        def suggest(*_):
            if asked.call_count > 1:
                return guess
            cfg = json.loads(config.CONFIG_FILE.read_text())
            cfg["playlists"].append(playlist("anna-2", "anna"))
            cfg["welten"][0].setdefault("artists", []).append("By Hand")
            cfg["welten"][0].setdefault("excludedArtists", []).append("Unwanted")
            config.CONFIG_FILE.write_text(json.dumps(cfg))
            return guess
        for mode in ("auto", "suggest"):
            classify.AUTO_FILE.unlink(missing_ok=True)
            self.setUp()
            out = {}
            with self.subTest(mode), mock.patch.object(classify, "suggestions", side_effect=suggest) as asked, \
                    mock.patch.object(classify, "new_artists", return_value=set(bands)):
                TaskRunner()._classify({"classify": mode}, None, out)
                cfg = config.load_config()
                self.assertIn("anna-2", self.ids(cfg))
                self.assertEqual(out["assignedBands"], [["New Band", "metal"]])
                self.assertIn("New Band", next(w for w in cfg["welten"] if w["id"] == "metal")["artists"])
                self.assertEqual([a for w in cfg["welten"] for a in w.get("artists") or [] if a in bands[1:]], ["By Hand"])
                self.assertEqual(list(classify.auto_log()), ["new band"])


class ChangesTest(SavingCase):
    def test_what_others_did_stays(self):
        """Anna adds a playlist on the phone, Jonas renames theirs; the administrator's page is still from before."""
        self.put(ANNA, {"changes": {"playlists": {"items": [{"item": playlist("anna-2", "anna"), "after": "anna-1"}], "deleted": []}}})
        self.put(JONAS, {"changes": {"playlists": {"items": [{"item": playlist("jonas-1", "jonas", name="Loud"), "fields": {"name": True}}]}}})
        cfg = self.put(ADMIN, {"changes": {
            "playlists": {"items": [{"item": playlist("jonas-1", "jonas", limit=9), "fields": {"limit": True}}]},
            "welten": {"items": [{"item": {"id": "metal", "artists": ["X"]}, "fields": {"artists": {"add": ["X"], "remove": []}}}]},
            "settings": {"item": {"limit": 33}, "fields": {"limit": True}}}})
        self.assertEqual(self.ids(cfg), ["anna-1", "jonas-1", "anna-2"])   # new ones of a user: at the end
        self.assertEqual((cfg["playlists"][1]["name"], cfg["playlists"][1]["limit"]), ("Loud", 9))
        self.assertEqual(next(w for w in cfg["welten"] if w["id"] == "metal")["artists"], ["Iron Test", "X"])
        self.assertEqual(cfg["settings"]["limit"], 33)

    def test_two_devices_of_one_person(self):
        self.put(ANNA, {"changes": {"playlists": {"items": [{"item": playlist("phone", "anna"), "after": "anna-1"}]},
                                    "dismissed": {"add": ["a"], "remove": []}}})
        cfg = self.put(ANNA, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}, "dismissed": {"add": ["b"], "remove": []}}})
        self.assertEqual(self.ids(cfg), ["jonas-1", "phone"])
        self.assertEqual(cfg["accounts"]["anna"]["dismissed"], ["a", "b"])
        self.assertEqual(cfg["dismissed"], ["old"])   # the administrator's own list

    def test_the_answer_got_lost(self):
        """The page did not hear that its change arrived and sends it again: the same result."""
        change = {"changes": {"playlists": {"items": [{"item": playlist("new", "anna"), "after": "anna-1"}], "deleted": ["anna-1"]},
                              "ignored": {"add": ["tip"], "remove": []}}}
        first = self.put(ANNA, change)
        self.assertEqual(self.put(ANNA, change), first)

    def test_an_item_without_a_change(self):
        """Without a changed field nothing happens to it – an older copy replaces it only as a new one (no "fields")."""
        before = config.load_config()
        old = {"item": playlist("anna-1", "anna", name="Before"), "fields": {}}
        self.assertEqual(self.put(ADMIN, {"changes": {"playlists": {"items": [old]}}}), before)
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [old], "deleted": ["anna-1"]}}})
        self.assertEqual(self.ids(cfg), ["jonas-1"])
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("jonas-1", "jonas", name="Again"), "after": None}]}}})
        self.assertEqual([p["name"] for p in cfg["playlists"]], ["Again"])

    def test_a_change_brings_back_what_was_deleted_elsewhere(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}})
        cfg = self.put(ANNA, {"changes": {"playlists": {"items": [{"item": playlist("anna-1", "anna", name="Mine"), "fields": {"name": True}}]}}})
        self.assertEqual(self.ids(cfg), ["jonas-1", "anna-1"])   # at the end
        self.put(ADMIN, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}})
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("anna-1", "anna", name="Mine"), "fields": {"name": True}}]}}})
        self.assertEqual(self.ids(cfg), ["jonas-1", "anna-1"])

    def test_undo_puts_it_back_where_it_was(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}})
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("anna-1", "anna"), "after": None}]}}})
        self.assertEqual(self.ids(cfg), ["anna-1", "jonas-1"])
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("a", "anna"), "after": "anna-1"},
                                                                   {"item": playlist("b", "anna"), "after": "gone"}]}}})
        self.assertEqual(self.ids(cfg), ["anna-1", "a", "jonas-1", "b"])

    def test_undo_brings_the_cover_back(self):
        """The cover belongs to the server: it comes back as it was, never the one a page sends."""
        cover = {"style": "eigenes", "nid": "n1", "at": "2026-12-01", "rev": 1}
        config.update_config(lambda cfg: cfg["playlists"][0].update(cover=dict(cover)))
        delete = {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}}

        def back(m, person="anna"):
            item = {**playlist("anna-1", person), "cover": {"style": "farbe", "nid": "forged"}}
            cfg = self.put(m, {"changes": {"playlists": {"items": [{"item": item, "after": None}]}}})
            return next(p for p in cfg["playlists"] if p["id"] == "anna-1").get("cover")
        self.put(ANNA, delete)
        self.assertEqual(back(ANNA), cover)
        self.assertIsNone(config.recently_deleted("anna-1"))   # it is there again
        self.put(ANNA, delete)
        self.assertIsNone(back(JONAS, "jonas"))   # the same id for someone else
        config.update_config(lambda cfg: cfg["playlists"][0].update(person="anna", cover=dict(cover)))
        self.put(ADMIN, delete)
        with mock.patch.object(config.time, "monotonic", lambda now=config.time.monotonic(): now + config.UNDO_SECS + 1):
            self.assertIsNone(back(ADMIN))   # too long ago

    def test_undo_brings_back_what_only_the_server_sets(self):
        """“Delete permanently” by a user, then “Undo”: a handmade playlist taken over keeps its rules, “What everyone likes” its
        people – also when both are deleted at once. Nobody gets the rules of someone else's playlist this way."""
        taken = playlist("trip", "anna", welt="*", rules=[{"is": {"artist": "Band A"}}], sortRaw="title", originalName="Road trip",
                         takeover={"backup": "Road trip.orig"}, file="Road trip.nsp")
        everyone = playlist("all", "fam", welt="*", type="mix", mix={"size": 40}, together=["anna", "jonas", "ben"])

        def prepare(cfg):
            cfg["personen"] += [{"id": "ben", "name": "Ben", "user": "Ben"}, {"id": "fam", "name": "Family", "user": "fam", "family": True}]
            cfg["playlists"] += [taken, everyone]
        config.update_config(prepare)
        page = self.view(ANNA)["playlists"]
        gone = [p for p in page if p["id"] != "jonas-1"]
        delete = {"changes": {"playlists": {"items": [], "deleted": [p["id"] for p in gone]}}}

        def undo(m, items):
            cfg = self.put(m, {"changes": {"playlists": {"items": [{"item": p, "after": None} for p in items]}}})
            return {p["id"]: p for p in cfg["playlists"]}
        self.assertEqual(self.ids(self.put(ANNA, delete)), ["jonas-1"])
        back = undo(ANNA, gone)
        self.assertEqual(back["trip"], taken)
        self.assertEqual({**back["all"], "together": sorted(back["all"]["together"])}, {**everyone, "together": ["anna", "ben", "jonas"]})
        self.assertIn("anna-1", back)
        self.put(ANNA, delete)
        self.assertFalse({"rules", "sortRaw", "originalName"} & set(undo(JONAS, [{**taken, "person": "jonas", "welt": "metal"}])["trip"]))
        config.update_config(lambda cfg: cfg["playlists"].__setitem__(slice(None), [taken]))
        self.put(ANNA, delete)
        with mock.patch.object(config.time, "monotonic", lambda now=config.time.monotonic(): now + config.UNDO_SECS + 1), \
                self.assertRaises(ValueError):
            undo(ANNA, [taken])   # too long ago: “All × Everything” without its rules

    def test_undo_after_a_run(self):
        """The run after the deletion removes the playlist from Navidrome; brought back, it gets a new id there – and its own
        image again."""
        config.update_config(lambda cfg: cfg["playlists"][0].update(file="a.nsp", cover={"style": "eigenes", "nid": "n1"}))
        covers.keep_own("anna-1", b"\xff\xd8\xffmine")
        self.addCleanup(covers.forget_own, "anna-1")
        os.utime(covers._own_file("anna-1"), (1, 1))   # uploaded long ago

        def run(there):
            native, cfg = mock.Mock(), config.load_config()
            covers.refresh_auto(cfg, Library([]), native, there, log=lambda *_: None)
            return [c[0][:2] for c in native.upload_playlist_image.call_args_list]
        deleted = next(p for p in config.load_config()["playlists"] if p["id"] == "anna-1")
        self.put(ANNA, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}})
        self.assertEqual(run({}), [])
        self.put(ANNA, {"changes": {"playlists": {"items": [{"item": deleted, "after": None}]}}})
        self.assertEqual(run({"a.nsp": {"id": "n2", "name": "A"}}), [("n2", b"\xff\xd8\xffmine")])
        self.put(ANNA, {"changes": {"playlists": {"items": [], "deleted": ["anna-1"]}}})
        with mock.patch.object(config, "UNDO_SECS", -1):   # “Undo” is over: the copy goes
            run({})
        self.assertFalse(covers._own_file("anna-1").exists())

    def test_a_field_can_go(self):
        self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("anna-1", "anna", limit=5), "fields": {"limit": True}}]}}})
        cfg = self.put(ADMIN, {"changes": {"playlists": {"items": [{"item": playlist("anna-1", "anna"), "fields": {"limit": True}}]}}})
        self.assertNotIn("limit", cfg["playlists"][0])

    def test_a_list_that_is_a_single_value_by_now(self):
        """One music world is stored as text, several as a list: one added here, all but one removed elsewhere."""
        self.put(ADMIN, {"changes": {"welten": {"items": [{"item": {"id": x, "name": x, "artists": [x]}, "after": "metal"} for x in "abc"]}}})
        cfg = self.put(ANNA, {"changes": {"playlists": {"items": [   # stored: "metal"
            {"item": playlist("anna-1", "anna", welt=["a", "b", "c"]), "fields": {"welt": {"add": ["c"], "remove": []}}}]}}})
        self.assertEqual(cfg["playlists"][0]["welt"], ["a", "b", "c"])

    def test_the_rights_stay_the_same(self):
        """A user changes only their own things – also this way."""
        before = self.put(ANNA, {"changes": {}})   # the empty lists of hidden suggestions are there now
        cfg = self.put(ANNA, {"changes": {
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
        page = self.view(ANNA)
        page["playlists"] = [playlist("anna-1", "anna", name="Renamed")]
        cfg = self.put(ANNA, {**page, "rev": "x"})
        self.assertEqual([p["name"] for p in cfg["playlists"]], ["Renamed", "jonas-1"])
        page = self.view(ADMIN)
        page["playlists"].pop()
        self.assertEqual(self.ids(self.put(ADMIN, {**page, "rev": "x"})), ["anna-1"])
        self.assertNotIn("rev", json.loads(config.CONFIG_FILE.read_text()))


class RevisionTest(SavingCase):
    def test_every_change_is_told(self):
        auth.set_current(ANNA)
        first = web.api_config()["rev"]
        self.assertEqual(web.api_task_status({})["config"], first)
        self.put(ADMIN, {"changes": {"settings": {"item": {"limit": 34}, "fields": {"limit": True}}}})
        auth.set_current(ANNA)
        self.assertNotEqual(web.api_task_status({})["config"], first)


if __name__ == "__main__":
    unittest.main()

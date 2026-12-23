"""Playlists made after the backup that was restored: their files stay in the playlist folder, but neither the configuration
nor the list of the own files knows them. “To review” shows them and can have them removed."""
from tests.python import env  # noqa: F401  (before app.*)

import unittest
from unittest import mock

from app import config, playlists, web
from app.rules import BuildContext
from tests.python.test_takeover import TakeoverCase

NEW = [{"id": "since", "name": "Since then", "person": "familie", "welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0},
       {"id": "mix", "name": "Mix since then", "person": "familie", "welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0,
        "type": "mix", "mix": {"size": 20, "every": "week"}}]


class StraysTest(TakeoverCase):
    def setUp(self):
        super().setUp()
        self.others = []
        self.scheduled = mock.Mock(return_value=True)
        for target, name, new in ((web, "other_instances", lambda **k: self.others), (web.AUTO, "schedule", self.scheduled)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.file("Handmade.nsp", {"name": "Handmade", "all": [{"is": {"artist": "Iron Test"}}]})
        self.write()
        self.old = {f: f.read_bytes() for f in (config.CONFIG_FILE, playlists.MANAGED_FILE)}
        self.known = self.files()
        config.update_config(lambda c: c["playlists"].extend(dict(p) for p in NEW))
        self.write()
        self.new = self.files() - self.known
        for f, data in self.old.items():   # the restore
            f.write_bytes(data)
        env.reset_caches()
        web._memo.clear()

    def files(self):
        return {f.name for f in env.PLAYLISTS.iterdir()}

    def notes(self):
        return [x for x in web.api_inbox() if x["key"].startswith("stray|")]

    def test_shown_but_left_alone(self):
        self.assertEqual({f.rsplit(".")[-1] for f in self.new}, {"nsp", "m3u"})
        note, = self.notes()
        self.assertEqual((note["key"], set(note["actions"][0]["files"])), ("stray|2", self.new))
        self.assertTrue(all(name in note["text"] for name in ("Since then", "Mix since then")))
        self.assertEqual((web.api_playlists()["orphans"], web.pending_count()), ([], 0))
        self.write()
        self.assertEqual(self.files(), self.known | self.new)

    def test_all_of_them_are_named(self):
        """Removing cannot be undone. Files that come later are noticed too."""
        self.assertEqual(self.notes()[0]["key"], "stray|2")
        text = next((env.PLAYLISTS / f).read_text() for f in self.new if f.endswith(".nsp"))
        for k in range(6):
            self.file(f"More {k}.nsp", text.replace("Since then", f"More {k}"))
        note, = self.notes()
        self.assertEqual((note["key"], [k for k in range(6) if f"More {k}" not in note["text"]]), ("stray|8", []))

    def test_removed_with_the_next_run(self):
        self.assertEqual(web.pending_count(), 0)
        asked = [*self.new, "Handmade.nsp", *(self.known - {"Handmade.nsp"}), "../data/config.json", None]
        self.assertEqual(web.api_strays_remove({"files": asked})["count"], 2)   # only what belongs to nobody
        self.scheduled.assert_called_once()
        self.assertEqual((set(web.api_playlists()["orphans"]), web.pending_count(), self.notes()), (self.new, 2, []))
        self.write()
        self.assertEqual((self.files(), web.pending_count()), (self.known, 0))
        rows = [{"id": f"nd-{f}", "name": f, "path": f"{env.PLAYLISTS.name}/{f}", "comment": ""} for f in self.known | self.new]
        native = mock.Mock(playlists=lambda **k: rows, users=lambda **k: [])
        with mock.patch.object(playlists, "native_api", lambda *a: native):
            playlists.sync_navidrome(config.load_config(), {}, BuildContext(self.lib), log=lambda *_: None)
        self.assertEqual({c.args[0] for c in native.delete_playlist.call_args_list}, {f"nd-{f}" for f in self.new})

    def test_a_new_playlist_with_the_name_goes_on_with_the_file(self):
        config.update_config(lambda c: c["playlists"].append(dict(NEW[0])))
        self.write()
        self.assertEqual(self.files(), self.known | self.new)
        self.assertEqual([x["key"] for x in self.notes()], ["stray|1"])

    def test_not_while_the_files_may_be_someone_elses(self):
        self.others = [{"host": "nas", "docker": True}]   # another Tuttiphon with the same folder
        self.assertEqual(self.notes(), [])
        self.others = []
        with mock.patch.object(web.RUNNER, "running", lambda: True), mock.patch.object(web.RUNNER, "can_pause", lambda: False):
            self.assertEqual(self.notes(), [])            # a run may just have written them
            with self.assertRaises(RuntimeError):
                web.api_strays_remove({"files": list(self.new)})
        config.update_config(lambda c: c["ignored"].append("stray|2"))
        self.assertEqual(self.notes(), [])
        self.assertIn("/api/strays/remove", web.Handler.ADMIN_ONLY)


if __name__ == "__main__":
    unittest.main()

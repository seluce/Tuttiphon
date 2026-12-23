"""Every playlist has a file of its own – also when a deleted one comes back while a run gives its file name to a new
playlist, and when two already share one."""
from tests.python import env

import unittest
from unittest import mock

from app import config, playlists, tasks
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song


def rock(pid, **more):
    return {"id": pid, "person": "jonas", "welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0, "name": "Rock", **more}


class SameFileTest(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        self.runner = tasks.TaskRunner()
        self.runner.log = lambda *a: None
        self.runner._build_ctx = lambda: BuildContext(Library([song(f"s{k}", artist="Iron Test", rating=5) for k in range(20)]))

    def clean(self):
        env.clear_dir(env.PLAYLISTS)
        for f in (config.CONFIG_FILE, playlists.MANAGED_FILE):
            f.unlink(missing_ok=True)
        env.reset_caches()

    def save(self, *items):
        cfg = base_config()
        cfg["playlists"] = list(items)
        config.save_config(cfg)

    def run_it(self):
        """-> {playlist id: file} after the step “Write playlists”"""
        self.runner._step_playlists({"summary": {}})
        return {p["id"]: p.get("file") for p in config.load_config()["playlists"]}

    def on_disk(self):
        return sorted(f.name for f in env.PLAYLISTS.glob("*.nsp"))

    def change(self, item, **fields):
        config.save_from_ui(lambda c: config.apply_changes(c, {"playlists": {"items": [
            {"item": {**item, **fields}, "fields": {k: True for k in fields}} if fields else {"item": item, "after": None}]}}))

    def test_a_deleted_one_comes_back_during_the_run(self):
        self.save(rock("old"))
        self.run_it()
        old = config.load_config()["playlists"][0]
        config.save_from_ui(lambda c: {**c, "playlists": []})
        self.run_it()
        self.assertEqual(self.on_disk(), [])
        self.change(rock("new"))
        real, waiting = playlists.write_atomic, [lambda: self.change(old, minRating=3)]   # from a device with an older copy

        def write(path, *a, **k):
            if waiting and str(path).endswith(".nsp"):
                waiting.pop()()
            return real(path, *a, **k)
        with mock.patch.object(playlists, "write_atomic", write):
            self.assertEqual(self.run_it(), {"new": None, "old": "Auto – Rock.nsp"})
        files = {"new": "Auto – Rock (2).nsp", "old": "Auto – Rock.nsp"}
        self.assertEqual((self.run_it(), self.on_disk()), (files, sorted(files.values())))
        self.assertEqual(self.run_it(), files)   # and stays that way

    def test_two_that_already_share_one(self):
        """The one written last keeps the file (its playlist in Navidrome goes on), whatever their order."""
        self.save(rock("a", file="Auto – Rock.nsp"), rock("b", file="Auto – Rock.nsp"), rock("c", file="Auto – Rock.nsp", status="pausiert"))
        self.assertEqual(self.run_it(), {"a": "Auto – Rock.nsp", "b": "Auto – Rock (2).nsp", "c": "Auto – Rock.nsp"})
        config.update_config(lambda c: (c["playlists"][1].update(file="Auto – Rock.nsp"), c["playlists"][2].update(status="aktiv")))
        playlists.save_managed({"current": {"Auto – Rock.nsp": "b"}, "ever": []})
        got = self.run_it()
        self.assertEqual((got["b"], len(set(got.values()))), ("Auto – Rock.nsp", 3))
        self.assertEqual(self.on_disk(), sorted(got.values()))
        self.assertEqual(self.run_it(), got)


if __name__ == "__main__":
    unittest.main()

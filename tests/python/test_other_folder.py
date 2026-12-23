"""The playlist folder changes: every playlist moves into the new one – none is left behind in the old folder or twice in
Navidrome. Real files, a Navidrome that reads the folders like the real one: it keeps a playlist whose file is gone."""
from tests.python import env

import json
import os
import shutil
import unittest
from unittest import mock

from app import config, instances, playlists
from app.navidrome import NavidromeError
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song


class FakeNavidrome:
    def __init__(self, root="/library"):   # the music folder as Navidrome sees it
        self.root, self.lists, self.refuses, self.n = root, {}, False, 0

    def scan(self):
        for f in sorted([*env.MUSIC.rglob("*.nsp"), *env.MUSIC.rglob("*.m3u")]):
            path = f"{self.root}/{f.relative_to(env.MUSIC)}"
            if path not in self.lists:
                self.n += 1
                self.lists[path] = {"id": f"n{self.n}", "path": path, "name": f.stem, "comment": "", "public": False, "ownerName": "root"}

    def playlists(self, timeout=None):
        return [dict(p) for p in self.lists.values()]

    def users(self, timeout=None):
        return []

    def update_playlist(self, pid, fields):
        next(p for p in self.lists.values() if p["id"] == pid).update(fields)

    def delete_playlist(self, pid):
        if self.refuses:
            raise NavidromeError("not now")
        self.lists = {k: p for k, p in self.lists.items() if p["id"] != pid}

    def paths(self):
        return sorted(p.removeprefix(self.root + "/") for p in self.lists)


class OtherFolderTest(unittest.TestCase):
    OLD = env.PLAYLISTS.name

    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        cfg = base_config()
        common = {"person": "jonas", "welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0}
        cfg["playlists"] = [{**common, "id": "rock", "name": "Rock"},
                            {**common, "id": "mix", "name": "Mix", "type": "mix", "mix": {"size": 20, "every": "week"}}]
        config.save_config(cfg)
        self.lib = Library([song(f"s{k}", artist="Iron Test", rating=4) for k in range(30)], ratings_exact=False)
        self.lib.path_loader = lambda: ({s["id"]: s["path"] for s in self.lib.songs}, set())
        self.nav = FakeNavidrome()
        p = mock.patch.object(playlists, "native_api", lambda *a: self.nav)
        p.start()
        self.addCleanup(p.stop)
        self.hand = env.PLAYLISTS / "Handmade.nsp"
        self.hand.write_text(json.dumps({"name": "Handmade", "all": [{"is": {"artist": "Iron Test"}}]}))
        self.run_it()
        self.files = ["Auto – Mix.m3u", "Auto – Rock.nsp"]
        self.assertEqual(self.nav.paths(), self.there(self.OLD, "Handmade.nsp"))

    def clean(self):
        for d in ("Lists", "A", "B"):
            shutil.rmtree(env.MUSIC / d, ignore_errors=True)
        env.clear_dir(env.PLAYLISTS)
        for f in (config.CONFIG_FILE, playlists.MANAGED_FILE):
            f.unlink(missing_ok=True)
        env.reset_caches()

    def there(self, folder, *more):
        return sorted([f"{folder}/{f}" for f in [*self.files, *more]])

    def run_it(self, folder=None, scan=True, music=None):
        """The steps “Write playlists” and “Navidrome scan & sync” – after choosing this folder (and this music folder)."""
        chosen = {k: v for k, v in (("playlists", folder), ("music", music and str(music))) if v}
        if chosen:
            config.update_config(lambda c: c["settings"].setdefault("paths", {}).update(chosen))
        cfg = config.load_config()
        out = playlists.write(cfg, BuildContext(self.lib), log=lambda *_: None)
        config.update_config(lambda c: c.update(playlists=cfg["playlists"]))
        if scan:
            self.nav.scan()
            playlists.sync_navidrome(config.load_config(), {}, BuildContext(self.lib), log=lambda *_: None)
        return out

    def test_there_and_back(self):
        hand = f"{self.OLD}/Handmade.nsp"
        self.run_it("Lists")
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), hand]))
        self.assertEqual([f.name for f in env.PLAYLISTS.iterdir() if f.is_file()], ["Handmade.nsp"])
        managed = playlists.load_managed()
        self.assertEqual((managed["folder"], managed["old"], sorted(managed["current"])), ("Lists", {}, self.files))
        config.update_config(lambda c: c["playlists"][0].update(status="pausiert"))
        self.run_it(self.OLD)   # one of them paused meanwhile
        self.assertEqual(self.nav.paths(), [f"{self.OLD}/Auto – Mix.m3u", hand])
        self.assertEqual(list((env.MUSIC / "Lists").glob("*.*")), [])

    def test_folders_of_the_same_name(self):
        self.run_it("A/Lists")
        self.run_it("B/Lists")
        self.assertEqual(self.nav.paths(), sorted([*self.there("B/Lists"), f"{self.OLD}/Handmade.nsp"]))
        self.run_it("Lists")   # “…/B/Lists/x” also ends with “Lists/x”
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))
        self.run_it("A/Lists")
        self.assertEqual(self.nav.paths(), sorted([*self.there("A/Lists"), f"{self.OLD}/Handmade.nsp"]))

    def test_what_could_not_be_written_keeps_its_old_copy(self):
        real = playlists.write_atomic

        def full(path, *a, **k):
            if str(path).endswith(".m3u"):
                raise OSError("no space left")
            return real(path, *a, **k)
        with mock.patch.object(playlists, "write_atomic", full):
            self.assertEqual(len(self.run_it("Lists")["failed"]), 1)
        self.assertEqual(self.nav.paths(), ["00_SmartPlaylists/Auto – Mix.m3u", "00_SmartPlaylists/Handmade.nsp", "Lists/Auto – Rock.nsp"])
        self.run_it()
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))

    def test_navidrome_refuses_once(self):
        self.nav.refuses = True
        self.run_it("Lists")
        self.assertEqual(len(self.nav.lists), 5)
        self.nav.refuses = False
        self.run_it()
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))
        self.assertEqual(playlists.load_managed()["old"], {})

    def test_a_file_of_the_same_name_in_the_new_folder(self):
        """Someone else's: backed up before it is overwritten, as always."""
        (env.MUSIC / "Lists").mkdir()
        (env.MUSIC / "Lists" / "Auto – Rock.nsp").write_text('{"name": "Mine", "all": []}')
        before = set(playlists.BACKUP_DIR.glob("*Rock.nsp")) if playlists.BACKUP_DIR.exists() else set()
        self.run_it("Lists")
        new, = set(playlists.BACKUP_DIR.glob("*Rock.nsp")) - before
        self.assertIn("Mine", new.read_text())

    def test_only_the_place_of_the_music_changes(self):
        """The music folder is mounted elsewhere, the playlist folder in it is the same one: nothing to do."""
        with mock.patch.object(playlists, "_clear_old_folders") as clear:
            link = env.ROOT / "mounted-elsewhere"
            link.symlink_to(env.MUSIC)
            self.addCleanup(link.unlink)
            with mock.patch.dict(os.environ, {"MUSIC_DIR": str(link)}):
                self.run_it()
            clear.assert_not_called()
        self.assertEqual(self.nav.paths(), self.there(self.OLD, "Handmade.nsp"))

    # the playlist folder as seen from the music folder and from the one above it
    INSIDE, ABOVE = (OLD, env.MUSIC), (f"{env.MUSIC.name}/{OLD}", env.BASE)

    def start_over(self, root, folder, music):
        """Navidrome sees the music folder as `root`, the playlists are written with these settings."""
        self.nav.lists, self.nav.root = {}, root
        self.run_it(folder, music=music)
        return {p["id"]: path for path, p in self.nav.lists.items()}

    def test_the_music_folder_setting_moves_up_or_down(self):
        """The playlist folder on the disk stays the same one: no playlist gets a new ID."""
        for root in ("/library", f"/library/{env.MUSIC.name}"):
            for first, then in ((self.INSIDE, self.ABOVE), (self.ABOVE, self.INSIDE)):
                with self.subTest(navidrome=root, now=then[0]):
                    before = self.start_over(root, *first)
                    self.assertEqual(len(before), 3)
                    for _again in range(2):
                        self.run_it(then[0], music=then[1])
                        self.assertEqual({p["id"]: path for path, p in self.nav.lists.items()}, before)
                    managed = playlists.load_managed()
                    self.assertEqual((managed["folder"], managed["music"], managed["old"]), (then[0], str(then[1].resolve()), {}))

    def test_both_folders_change(self):
        """The playlists move, and none is left behind where they were."""
        name = env.MUSIC.name
        for first, then in ((self.INSIDE, (f"{name}/Lists", env.BASE)), (self.ABOVE, ("Lists", env.MUSIC))):
            with self.subTest(now=then[0]):
                self.start_over(f"/library/{name}", *first)
                self.run_it(then[0], music=then[1])
                self.assertEqual([f.name for f in env.PLAYLISTS.iterdir() if f.is_file()], ["Handmade.nsp"])
                self.nav.scan()   # a full one: it finds every file that is still there
                self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))
                self.assertEqual(playlists.load_managed()["old"], {})

    def test_the_music_folder_changes_before_the_old_folder_is_empty(self):
        """Another Tuttiphon still reports from there: its files are found again from the new music folder."""
        name = env.MUSIC.name
        self.start_over(f"/library/{name}", *self.ABOVE)
        with mock.patch.object(instances, "others", lambda **_k: [{"id": "other"}]):
            self.run_it(f"{name}/Lists", music=env.BASE)
        self.assertEqual(list(playlists.load_managed()["old"]), [f"{name}/{self.OLD}"])
        self.run_it("Lists", music=env.MUSIC)
        self.nav.scan()
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))
        self.assertEqual(playlists.load_managed()["old"], {})

    def test_the_same_folder_under_another_name(self):
        """“lists” after “Lists” on a drive that does not tell them apart: these files are the new ones, too."""
        self.run_it("Lists")
        with mock.patch.object(playlists.os.path, "samefile", lambda a, b: {a.name, b.name} == {"Lists", "lists"}):
            self.addCleanup(shutil.rmtree, env.MUSIC / "lists", True)
            self.run_it("lists", scan=False)
        self.assertEqual({f.name for f in (env.MUSIC / "Lists").glob("*.*")}, set(self.files))
        self.assertEqual((playlists.load_managed()["folder"], playlists.load_managed()["old"]), ("lists", {}))

    def test_a_list_of_files_from_before(self):
        """As version 2.6.0 wrote it: without the folder. It counts as the one of now."""
        data = json.loads(playlists.MANAGED_FILE.read_text())
        playlists.MANAGED_FILE.write_text(json.dumps({k: data[k] for k in ("current", "ever")}))
        self.run_it()
        self.assertEqual((playlists.load_managed()["folder"], self.nav.paths()), (self.OLD, self.there(self.OLD, "Handmade.nsp")))

    def test_a_test_server_leaves_the_real_folder_alone(self):
        before = {f.name: f.read_bytes() for f in env.PLAYLISTS.iterdir() if f.is_file()}
        box = env.ROOT / "sandbox-folder"
        self.addCleanup(shutil.rmtree, box, True)
        with mock.patch.dict(os.environ, {"TUTTIPHON_SANDBOX": str(box)}):
            self.run_it("Lists", scan=False)
            playlists.sync_navidrome(config.load_config(), {}, BuildContext(self.lib), log=lambda *_: None)
        self.assertEqual({f.name: f.read_bytes() for f in env.PLAYLISTS.iterdir() if f.is_file()}, before)
        self.assertEqual(self.nav.paths(), self.there(self.OLD, "Handmade.nsp"))
        self.assertEqual(playlists.load_managed()["folder"], self.OLD)

    def test_another_tuttiphon_is_running_there(self):
        """Started on a copy of the data with a folder of its own: the playlists of the original stay."""
        there = env.PLAYLISTS / ".tuttiphon"
        there.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, there, True)
        note = there / "instance-other.json"
        note.write_text(json.dumps({"id": "docker:other", "ts": instances.time.time(), "install": instances.install_id()}))
        self.run_it("Lists")
        self.assertEqual(self.nav.paths(), sorted([*self.there(self.OLD, "Handmade.nsp"), *self.there("Lists")]))
        note.unlink()   # it was this one before the restart – by now nobody reports there any more
        self.run_it()
        self.assertEqual(self.nav.paths(), sorted([*self.there("Lists"), f"{self.OLD}/Handmade.nsp"]))


if __name__ == "__main__":
    unittest.main()

"""What Navidrome names anew – song IDs after a new database, an account, a second library – and folders that are not what they
seem: an empty mount point, files left half-written (moves.py, library.py, playlists.py, tasks.tidy())."""
from tests.python import env

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import time
import types
import unittest
from unittest import mock

from app import (audio, auth, config, deezer, deezerapi, events, feedback, fingerprint, langzeit, lautstaerke, library, lyrics, ml, moves,
                 playlists, rueckblick, similar, stats, tasks, web)
from app.navidrome import NavidromeError
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song

TODAY = dt.date(2026, 12, 30)


def lib(ids, end=".flac"):
    out = Library([song(f"{ids}{k}", title=f"Song {k}", artist="Band A") for k in range(10)])
    out.path_loader = lambda: ({f"{ids}{k}": f"Band A/Album/{k}{end}" for k in range(10)}, {})
    return out


def put(test, path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    test.addCleanup(path.unlink, missing_ok=True)


def read(path):
    return json.loads(path.read_text())


class NewSongIdsTest(unittest.TestCase):
    """Navidrome's database is gone, the music is still there: every song has another ID afterwards."""

    def setUp(self):
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.addCleanup(moves.PATHS_FILE.unlink, missing_ok=True)
        self.addCleanup(shutil.rmtree, rueckblick.PLAYS_DIR / "anna", True)
        moves.remember(lib("old"))
        self.lines = []

    def follow(self, now, today=TODAY):
        return moves.follow_songs(now, log=lambda x: self.lines.append(str(x)), today=today)

    def test_what_is_known_goes_along(self):
        entry = {f"old{k}": {"v": 1, "path": f"Band A/Album/{k}.flac"} for k in range(10)}
        files = (audio.STATE_FILE, ml.STATE_FILE, lautstaerke.STATE_FILE, similar.STATE_FILE, lyrics.STATE_FILE, fingerprint.STATE_FILE)
        for path in files:
            put(self, path, {"v": 1, "songs": dict(entry)})
        put(self, deezer.STATE_FILE, {"version": 1, "caughtUp": ["anna"], "songs": {
            "old1": {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}}, "old2": {"r": 90, "s": 1, "t": 5, "u": {}},
            "new2": {"r": 800, "s": 1, "t": 9}, "new1": {"r": None, "t": 9}}})   # asked again meanwhile – 1: Deezer said nothing
        put(self, feedback.FEEDBACK_DIR / "anna.json", {"old3": {"s": ["2026-12-01"]}})
        plays = rueckblick.PLAYS_DIR / "anna"
        put(self, plays / "first.json", {"old4": "2026-03-01", "new4": "2026-12-29"})
        put(self, plays / "2026-12-29.json", {"old4": 2, "new4": 1, "gone": 5})
        put(self, plays / "baseline.json", {"since": "2026-01-01", "counts": {"old4": 50}})
        self.assertEqual(self.follow(lib("new")), 10)
        for path in files:
            self.assertEqual(set(read(path)["songs"]), {f"new{k}" for k in range(10)}, path.name)
        ranks = read(deezer.STATE_FILE)
        self.assertEqual(ranks["songs"], {"new1": {"r": 700000, "s": 4, "t": 5}, "new2": {"r": 800, "s": 1, "t": 9}})
        self.assertEqual(ranks["caughtUp"], [])                  # the new database has no stars: they are given again
        self.assertEqual(read(feedback.FEEDBACK_DIR / "anna.json"), {"new3": {"s": ["2026-12-01"]}})
        self.assertEqual(read(plays / "first.json"), {"new4": "2026-03-01"})
        self.assertEqual(read(plays / "2026-12-29.json"), {"new4": 3, "gone": 5})
        self.assertEqual(read(plays / "baseline.json")["counts"], {"old4": 50})   # Navidrome counts from 0 again
        self.assertIn("10 songs a new ID", self.lines[0])
        self.assertEqual(self.follow(lib("new")), 0)             # once

    def test_converted_since_then(self):
        put(self, audio.STATE_FILE, {"songs": {"old1": {"v": 1}}})
        self.assertEqual(self.follow(lib("new", ".opus")), 10)
        self.assertEqual(read(audio.STATE_FILE)["songs"], {"new1": {"v": 1}})

    def test_while_the_first_scan_is_going_on(self):
        put(self, audio.STATE_FILE, {"songs": {f"old{k}": {"v": k} for k in range(10)}})
        part, whole = lib("new"), lib("new")
        part.songs = part.songs[:4]
        self.assertEqual(self.follow(part), 4)
        self.assertEqual(self.follow(whole, TODAY + dt.timedelta(days=2)), 6)
        self.assertEqual(read(audio.STATE_FILE)["songs"], {f"new{k}": {"v": k} for k in range(10)})

    def test_single_songs_and_an_empty_list_change_nothing(self):
        """Another song may have taken the place of a file – and right after the start Navidrome has none at all."""
        put(self, audio.STATE_FILE, {"songs": {"old1": {"v": 1}}})
        some = lib("old")
        some.songs[1] = song("other", title="Another song", artist="Band A")
        some.path_loader = lambda: ({**{f"old{k}": f"Band A/Album/{k}.flac" for k in range(10) if k != 1}, "other": "Band A/Album/1.flac"}, {})
        self.assertEqual((self.follow(some), self.follow(Library([]))), (0, 0))
        self.assertEqual(read(audio.STATE_FILE)["songs"], {"old1": {"v": 1}})

    def test_other_music_under_the_same_names_of_folders(self):
        other = lib("new")
        other.path_loader = lambda: ({f"new{k}": f"Band B/Album/{k}.flac" for k in range(10)}, {})
        self.assertEqual((self.follow(other), self.lines), (0, []))

    def test_noted_once_a_week_and_followed_at_the_start_of_a_run(self):
        moves.PATHS_FILE.unlink()
        self.addCleanup(langzeit.STATE_FILE.unlink, missing_ok=True)
        put(self, langzeit.STATE_FILE, {"at": "2026-12-20", "missing": {}, "maxSongs": 10})
        config.save_config(base_config())
        langzeit.run(lib("old"), log=lambda *_: None, today=TODAY)
        self.assertEqual(len(read(moves.PATHS_FILE)["songs"]), 10)
        runner = tasks.TaskRunner()
        with mock.patch.object(tasks.CACHE, "get", side_effect=NavidromeError("away")), mock.patch.object(runner, "log") as said:
            runner._new_ids({})
        said.assert_not_called()                                    # the steps that need Navidrome say so
        with mock.patch.object(tasks.CACHE, "get", return_value=lib("new")), mock.patch.object(runner, "log"):
            runner._new_ids({"dry_run": True})
            self.assertIn("old1", read(moves.PATHS_FILE)["songs"])
            runner._new_ids({})
        self.assertEqual(set(read(moves.PATHS_FILE)["songs"]), {f"new{k}" for k in range(10)})

    def test_ranks_are_kept_while_deezer_gives_no_new_ones(self):
        config.save_config(base_config())
        self.addCleanup(langzeit.STATE_FILE.unlink, missing_ok=True)
        for since, kept in ((None, set()), ("01.12.2026 08:00", {"gone"})):
            put(self, deezer.STATE_FILE, {"songs": {"gone": {"r": 5, "s": 1}, "never": {"r": None}}})
            put(self, langzeit.STATE_FILE, {"at": "2026-12-20", "maxSongs": 10, "missing": dict.fromkeys(("gone", "never"), "2026-10-01")})
            with mock.patch.object(deezerapi, "since", return_value=since):
                langzeit.run(lib("old"), log=lambda *_: None, today=TODAY)
            self.assertEqual(set(read(deezer.STATE_FILE)["songs"]), kept)


class RenamedAccountTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.before = base_config()
        self.before["personen"] = [{**self.before["personen"][0], "id": "p1", "user": "jonas"}]
        self.after = {**self.before, "personen": [{**self.before["personen"][0], "user": "jonas.k"}]}
        for name in ("jonas", "jonas-k"):
            self.addCleanup(shutil.rmtree, rueckblick.PLAYS_DIR / name, True)
            self.addCleanup((feedback.FEEDBACK_DIR / f"{name}.json").unlink, missing_ok=True)
        put(self, rueckblick.PLAYS_DIR / "jonas" / "baseline.json", {"counts": {"a": 3}})
        put(self, rueckblick.PLAYS_DIR / "jonas" / "2026-12-01.json", {"a": 3})
        put(self, feedback.FEEDBACK_DIR / "jonas.json", {"a": {"s": ["2026-12-01"]}})

    def follow(self, *there):
        with mock.patch.object(auth, "navidrome_users", lambda **k: [{"name": n, "admin": False} for n in there]), \
                mock.patch.object(events, "say"):
            return moves.follow_accounts(self.before, self.after)

    def test_the_plays_come_along(self):
        put(self, rueckblick.PLAYS_DIR / "jonas-k" / "live-2026-12-30.jsonl", {})   # one came in just now
        self.assertEqual(self.follow("root", "jonas.k"), [("jonas", "jonas.k")])
        self.assertEqual(read(rueckblick.PLAYS_DIR / "jonas-k" / "baseline.json"), {"counts": {"a": 3}})
        self.assertEqual(read(feedback.FEEDBACK_DIR / "jonas-k.json"), {"a": {"s": ["2026-12-01"]}})
        self.assertFalse((rueckblick.PLAYS_DIR / "jonas").exists())

    def test_another_account_is_not_another_name(self):
        self.assertEqual(self.follow("root", "jonas", "jonas.k"), [])        # both exist
        self.assertEqual(self.follow(), [])                                  # Navidrome does not answer
        put(self, rueckblick.PLAYS_DIR / "jonas-k" / "baseline.json", {"counts": {}})
        self.assertEqual(self.follow("root", "jonas.k"), [])                 # it has plays of its own
        self.assertEqual(read(rueckblick.PLAYS_DIR / "jonas" / "2026-12-01.json"), {"a": 3})

    def test_accounts_that_are_too_much_alike(self):
        person = self.before["personen"][0]
        for a, b in (("anna.m", "anna-m"), ("anna_m", "Anna.M"), ("🎸", "🎹")):
            both = {**self.before, "personen": [{**person, "user": a}, {**person, "id": "p2", "user": b}]}
            with self.assertRaisesRegex(ValueError, "too much alike"):
                config.same_files(both, {**self.before, "personen": both["personen"][:1]})
            config.same_files(both, both)                                    # there already: everything else can be saved
        config.same_files(self.after, self.before)

    def test_saving_does_both(self):
        config.save_config(self.before)
        self.addCleanup(auth.set_current, None)
        auth.set_current({"user": "root", "role": "admin", "own": None, "persons": [], "local": True})
        with mock.patch.object(auth, "navidrome_users", lambda **k: [{"name": "jonas.k", "admin": False}]), \
                mock.patch.object(web, "AUTO"), mock.patch.object(web, "schedule_warm"), mock.patch.object(web, "stars_for_new_accounts"), \
                mock.patch.object(events, "say"):
            person = self.before["personen"][0]
            web.api_save_config({**config.load_config(), "personen": [{**person, "user": "jonas.k"}]})
            self.assertTrue((rueckblick.PLAYS_DIR / "jonas-k" / "baseline.json").exists())
            with self.assertRaisesRegex(ValueError, "too much alike"):
                web.api_save_config({**config.load_config(), "personen": [{**person, "user": "jonas.k"},
                                                                          {**person, "id": "p2", "user": "jonas-k"}]})


class LibrariesTest(unittest.TestCase):
    """Navidrome with several libraries names every path relative to the library's own folder."""

    def setUp(self):
        library._said.clear()
        self.root = env.MUSIC
        self.made = self.root / "zz-lib"
        shutil.rmtree(self.made, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.made, True)
        for name in ("Band/1.opus", "Band/2.opus", "Second/Band/1.opus", "Second/Other/3.opus"):
            (self.made / name).parent.mkdir(parents=True, exist_ok=True)
            (self.made / name).write_bytes(b"x")

    def paths(self, *songs):
        rows = [{"id": sid, "path": path, "libraryId": n, "libraryName": name, "libraryPath": folder} for sid, path, n, name, folder in songs]
        native = types.SimpleNamespace(_request=lambda *_a: rows)
        with mock.patch("app.navidrome.native_session", return_value=native), mock.patch.object(events, "say") as said:
            with mock.patch.object(library, "music_paths", return_value={"music": self.made}):
                return library.real_paths({"NAV_URL": "http://x"})[0], [str(c.args[0]) for c in said.call_args_list]

    FIRST = ("a", "Band/1.opus", 1, "Music", "/music"), ("b", "Band/2.opus", 1, "Music", "/music")

    def test_one_that_lies_elsewhere_is_left_out(self):
        got, said = self.paths(*self.FIRST, ("c", "Band/1.opus", 2, "Books", "/books"), ("d", "Else/4.opus", 2, "Books", "/books"))
        self.assertEqual(got, {"a": "Band/1.opus", "b": "Band/2.opus"})     # “c” is not the file of the first library
        self.assertEqual(len(said), 1)
        self.assertIn("“Books”", said[0])

    def test_one_in_a_folder_of_the_music_folder(self):
        got, said = self.paths(*self.FIRST, ("c", "Band/1.opus", 2, "Second", "/music/Second"), ("d", "Other/3.opus", 2, "Second", "/music/Second"))
        self.assertEqual((got["c"], got["d"], got["a"]), ("Second/Band/1.opus", "Second/Other/3.opus", "Band/1.opus"))
        self.assertEqual(said, [])

    def test_the_music_folder_is_not_mounted(self):
        shutil.rmtree(self.made)
        got, said = self.paths(*self.FIRST, ("c", "Band/1.opus", 2, "Books", "/books"))
        self.assertEqual((len(got), said), (3, []))


class FoldersTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.addCleanup(env.reset_caches)

    def test_nothing_is_written_into_an_empty_mount_point(self):
        root = env.ROOT / "mount"
        shutil.rmtree(root, ignore_errors=True)
        self.addCleanup(shutil.rmtree, root, True)
        folder = root / "Playlists"
        folder.mkdir(parents=True)
        files = {"Rock.nsp": "p1"}
        self.assertTrue(playlists._nothing_there(root, folder, files))
        folder.rmdir()
        self.assertTrue(playlists._nothing_there(root, folder, files))
        self.assertTrue(playlists._nothing_there(root, env.ROOT / "elsewhere", files))
        folder.mkdir()
        (folder / "Rock.nsp").write_text("{}")                               # only this folder is mounted: fine
        self.assertFalse(playlists._nothing_there(root, folder, files))
        (folder / "Rock.nsp").unlink()                                       # deleted by hand – the music is there
        (root / "Band").mkdir()
        self.assertFalse(playlists._nothing_there(root, folder, files))

    def test_a_share_that_does_not_tell_capitals_apart(self):
        """“Rock” and “rock” would be one file on a Windows or macOS share: each would overwrite the other in every run."""
        cfg = base_config()
        me = cfg["personen"][0]["id"]
        cfg["playlists"] = [{"id": f"p{k}", "welt": "metal", "stil": "*", "person": me, "status": "aktiv", "name": name}
                            for k, name in enumerate(("Rock", "rock", "ROCK"))]
        config.save_config(cfg)
        files = [f for _p, f, _n in playlists.plan(cfg, BuildContext(lib("s")))]
        self.assertEqual(len({f.lower() for f in files}), 3)

    def test_what_a_power_cut_left_half_written_goes_after_a_day(self):
        cfg = base_config()
        config.save_config(cfg)
        folder = playlists.playlist_dir(cfg)
        folder.mkdir(parents=True, exist_ok=True)
        old = time.time() - 2 * 86400
        gone, stay = [], []
        for d in (config.DATA_DIR, config.STATE_DIR, rueckblick.PLAYS_DIR / "anna", folder):
            d.mkdir(parents=True, exist_ok=True)
            for name, age, box in ((".a.json.12.345.0011aabb.tmp", old, gone), (".b.json.12.345.0011aabb.tmp", time.time(), stay),
                                   (".mine.tmp", old, stay), ("notes.tmp", old, stay)):
                (d / name).write_text("x")
                os.utime(d / name, (age, age))
                self.addCleanup((d / name).unlink, missing_ok=True)
                box.append(d / name)
        tasks.tidy()
        self.assertEqual([p for p in gone if p.exists()], [])
        self.assertEqual([p for p in stay if not p.exists()], [])

    def test_the_playlists_of_a_deleted_account_are_not_read_in_again(self):
        """They would come back – as the administrator's."""
        cfg = base_config()
        cfg["playlists"] = [{"id": f"p{p['id']}", "welt": "metal", "stil": "*", "person": p["id"], "status": "aktiv"} for p in cfg["personen"]]
        config.save_config(cfg)
        folder = playlists.playlist_dir(cfg)
        folder.mkdir(parents=True, exist_ok=True)
        ctx = BuildContext(lib("s"))
        plans = playlists.plan(cfg, ctx)
        owner = {f: next(p["user"] for p in cfg["personen"] if p["id"] == pl["person"]) for pl, f, _n in plans}
        gone = sorted(set(owner.values()))[0]
        old = time.time() - 9999
        for f in owner:
            (folder / f).write_text("x")
            os.utime(folder / f, (old, old))
            self.addCleanup((folder / f).unlink, missing_ok=True)
        native = mock.Mock(users=lambda: [{"userName": u, "id": u} for u in owner.values() if u != gone])
        with mock.patch.object(playlists, "native_api", return_value=native), mock.patch.object(playlists, "navidrome_index", return_value={}), \
                mock.patch.object(playlists, "_drop_old_playlists", return_value=0):
            playlists.sync_navidrome(cfg, {}, ctx, log=lambda *_: None)
        for f, user in owner.items():
            self.assertEqual((folder / f).stat().st_mtime > old + 5, user != gone, f)


class RefusedPasswordTest(unittest.TestCase):
    def test_the_counters_are_not_read_every_hour_because_of_it(self):
        cfg = base_config()
        users = [p["user"] for p in cfg["personen"]]
        config.save_config(cfg)

        def songs_for(user, base):
            if user == users[0]:
                raise stats.Refused("wrong password", user)
            raise stats.NotRead("away", user)
        with mock.patch.object(stats, "songs_for", songs_for), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rueckblick.snapshot_all(cfg, Library([])), {users[0]: None})   # the other one waits for the next try


if __name__ == "__main__":
    unittest.main()

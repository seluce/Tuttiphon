"""Test servers (TUTTIPHON_SANDBOX, tools/testserver.sh): playlists go into the sandbox, Navidrome is only read.

No requests: the tests' network block stops every call that gets past the guard (it then fails as "not reachable",
which tells it apart from the refusal)."""
from tests.python import env

import os
import types
import unittest
from unittest import mock

from app import navidrome, playlists, tasks
from app.navidrome import NavidromeError
from tests.python.factory import base_config

BOX = {"TUTTIPHON_SANDBOX": str(env.ROOT / "sandbox")}


def native():
    """A NativeApi without logging in (that would be a request)."""
    api = object.__new__(navidrome.NativeApi)
    api.url, api.token, api._user, api._password = "http://127.0.0.1:9", "token", "admin", "secret"
    return api


class PlaylistFolderTest(unittest.TestCase):
    def test_sandbox_takes_the_files(self):
        cfg = base_config()
        self.assertEqual(playlists.playlist_dir(cfg), env.PLAYLISTS.resolve())
        with mock.patch.dict(os.environ, BOX):
            self.assertEqual(playlists.playlist_dir(cfg), (env.ROOT / "sandbox" / env.PLAYLISTS.name).resolve())
            self.assertEqual(playlists.real_playlist_dir(cfg), env.PLAYLISTS.resolve())

    def test_m3u_paths_stay_those_of_the_real_folder(self):
        cfg = base_config()
        real = playlists.music_root_rel(cfg)
        with mock.patch.dict(os.environ, BOX):
            self.assertEqual(playlists.music_root_rel(cfg), real)
        self.assertEqual(real, "..")


class ReadOnlyTest(unittest.TestCase):
    def refused(self, call, what):
        with self.assertRaises(NavidromeError) as got:
            call()
        self.assertIn("Test server", str(got.exception))
        self.assertIn(what, str(got.exception))

    def reached_the_network(self, call):
        with self.assertRaises(NavidromeError) as got:
            call()
        self.assertNotIn("Test server", str(got.exception))

    def test_subsonic_writes_are_refused(self):
        nav = navidrome.Navidrome("http://127.0.0.1:9", "admin", "secret")
        with mock.patch.dict(os.environ, BOX):
            self.refused(lambda: nav.call("createPlaylist", post=True, name="x", songId=["1"]), "createPlaylist")
            self.refused(lambda: nav.set_rating("1", 5), "setRating")
            self.refused(lambda: nav.start_scan(), "startScan")
            self.reached_the_network(lambda: nav.scan_status())   # reading is allowed
        self.reached_the_network(lambda: nav.start_scan())       # a real instance sends it

    def test_native_writes_are_refused(self):
        api = native()
        with mock.patch.dict(os.environ, BOX):
            self.refused(lambda: api.update_playlist("abc", {"name": "x"}), "PUT /api/playlist/abc")
            self.refused(lambda: api.delete_playlist("abc"), "DELETE /api/playlist/abc")
            self.refused(lambda: api.create_user("kid", "Kid", "pw"), "POST /api/user")
            self.refused(lambda: api.upload_playlist_image("abc", b"img"), "POST /api/playlist/abc/image")
            self.reached_the_network(lambda: api.playlists())
            self.reached_the_network(lambda: api._login())   # signing in only reads
        self.reached_the_network(lambda: api.delete_playlist("abc"))


class ScanStepTest(unittest.TestCase):
    def test_no_scan_and_no_sync(self):
        lines = []
        runner = types.SimpleNamespace(log=lines.append)
        with mock.patch.dict(os.environ, BOX), \
                mock.patch.object(tasks, "admin_client", side_effect=AssertionError("Navidrome asked")), \
                mock.patch.object(playlists, "sync_navidrome", side_effect=AssertionError("synced")):
            self.assertTrue(tasks.TaskRunner._step_scan(runner, {"summary": {}}))
        self.assertEqual(len(lines), 1)
        self.assertIn("Test server", str(lines[0]))


if __name__ == "__main__":
    unittest.main()

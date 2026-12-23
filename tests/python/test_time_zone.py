"""Times the interface turns into "x min ago" carry the offset of the server: the browser may be in another time zone."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import json
import os
import shutil
import time
import unittest
from unittest import mock

from app import auth, backup, config, rueckblick, web
from app.library import Library
from tests.python.factory import song

USER = "anna"


class TimeZoneTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        zone = mock.patch.dict(os.environ, {"TZ": "America/New_York"})
        zone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(zone.stop)

    def assert_moment(self, text, moment):
        got = dt.datetime.fromisoformat(text)
        self.assertIsNotNone(got.tzinfo, text)
        self.assertLess(abs(got.timestamp() - moment), 60, text)

    def test_backup(self):
        folder = env.ROOT / "zone-backups"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder, True)
        file = folder / f"{backup.PREFIX}2026-01-15_120000.zip"
        file.write_bytes(b"PK")
        moment = dt.datetime(2026, 1, 15, 17, tzinfo=dt.timezone.utc).timestamp()
        os.utime(file, (moment, moment))
        cfg = config.load_config()
        cfg["settings"]["backup"] = {"enabled": True, "keep": 14, "dir": str(folder)}
        self.assertEqual(backup.items(cfg)[0]["time"], "2026-01-15T12:00-05:00")

    def test_last_sign_in(self):
        users = [{"name": n, "fullName": n, "admin": False} for n in (USER, "niklas")]
        cfg = config.load_config()
        cfg["accounts"] = {USER: {"lastLogin": "2026-07-15 08:15"}}   # as auth.login() stores it, in summer
        with mock.patch.object(auth, "navidrome_users", return_value=users), mock.patch.object(web, "load_config", lambda: cfg):
            got = {a["name"]: a["lastLogin"] for a in web.api_accounts()}
        self.assertEqual(got, {USER: "2026-07-15T08:15:00-04:00", "niklas": None})

    def test_last_record_of_the_plays(self):
        folder = rueckblick._dir(USER)
        shutil.rmtree(folder, ignore_errors=True)
        self.addCleanup(shutil.rmtree, folder, True)
        lib = Library([song("s1", plays=3)])
        rueckblick.snapshot(USER, lib.songs)
        stored = json.loads((folder / "baseline.json").read_text())["at"]
        self.assertIsNone(dt.datetime.fromisoformat(stored).tzinfo)   # stays as it was: compared with local times
        self.assert_moment(rueckblick.summary(config.load_config(), lib, USER, "woche")["lastSnapshot"], time.time())

    def test_anything_else_stays(self):
        self.assertEqual([config.with_offset(x) for x in (None, "", "never")], [None, "", "never"])
        self.assertEqual(config.with_offset("2026-01-15T17:00:00+00:00"), "2026-01-15T12:00:00-05:00")


if __name__ == "__main__":
    unittest.main()

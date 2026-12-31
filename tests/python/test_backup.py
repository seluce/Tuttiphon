"""app/backup.py: backup as ZIP – content, permissions, cleanup, names."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import os
import shutil
import stat
import time
import unittest
import zipfile
from unittest import mock

from app import backup, config, events, web


class BackupTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.folder = env.ROOT / "sicherungen-test"
        shutil.rmtree(self.folder, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cfg = config.load_config()
        self.cfg["settings"]["backup"] = {"enabled": True, "keep": 14, "dir": str(self.folder)}

    def fake(self, *days):
        self.folder.mkdir(parents=True, exist_ok=True)
        names = [f"{backup.PREFIX}{d}_120000.zip" for d in days]
        for n in names:
            (self.folder / n).write_bytes(b"PK")
        return names

    def names(self):
        return sorted(p.name for p in self.folder.iterdir())


class TestCreate(BackupTest):
    def setUp(self):
        super().setUp()
        made = []

        def put(path, text="x"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            made.append(path)
        put(config.ENV_FILE, "NAV_URL=http://test.invalid\n")
        put(config.STATE_DIR / "test-lyrics.json", "{}")
        put(config.STATE_DIR / "test-sub" / "werte.json", "[]")
        put(config.STATE_DIR / "cache" / "img" / "ab" / "bild.png")
        put(config.STATE_DIR / "task.lock", "")
        put(config.STATE_DIR / "instance-pc_test.json", "{}")
        put(config.STATE_DIR / "install_id", "0123456789abcdef\n")
        put(config.STATE_DIR / ".versteckt")
        put(config.STATE_DIR / "halb.json.123.tmp")
        put(config.BACKUP_DIR / "notiz.json", "{}")
        self.sessions_existed = (config.STATE_DIR / "sessions.json").exists()
        if not self.sessions_existed:
            put(config.STATE_DIR / "sessions.json", "{}")

        def cleanup():
            for p in made:
                p.unlink(missing_ok=True)
            shutil.rmtree(config.STATE_DIR / "test-sub", ignore_errors=True)
        self.addCleanup(cleanup)

    def test_content_and_permissions(self):
        log = []
        info = backup.create(self.cfg, log=log.append)
        path = self.folder / info["name"]
        self.assertRegex(info["name"], backup.NAME)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)   # contains credentials
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            self.assertEqual(z.read("config.json"), config.CONFIG_FILE.read_bytes())
            self.assertEqual(z.read(".env"), b"NAV_URL=http://test.invalid\n")
            self.assertEqual({x.compress_type for x in z.infolist()}, {zipfile.ZIP_DEFLATED})
        self.assertEqual((info["files"], info["skipped"]), (len(names), []))
        self.assertEqual(backup.status(self.cfg)["last"]["skipped"], [])
        self.assertLessEqual({"config.json", ".env", "state/test-lyrics.json", "state/test-sub/werte.json"}, names)
        self.assertNotIn("backup/notiz.json", names)   # backup/: only original playlists
        for skipped in ("state/cache/img/ab/bild.png", "state/sessions.json", "state/task.lock",
                        "state/instance-pc_test.json", "state/install_id", "state/.versteckt", "state/halb.json.123.tmp"):
            self.assertNotIn(skipped, names)
        self.assertFalse(any(n.startswith(("logs/", "sicherungen")) for n in names))
        self.assertEqual([p.name for p in self.folder.iterdir()], [info["name"]])   # no temporary file left
        self.assertTrue(log and info["name"] in log[-1])

    def test_a_file_dated_before_1980(self):
        # a ZIP knows no earlier date: a playlist original copied without its time, a state file from before the clock was set
        old = [config.BACKUP_DIR / "2026-01-01_120000_Alt.nsp", config.STATE_DIR / "test-lyrics.json"]
        old[0].write_text("{}")
        self.addCleanup(old[0].unlink)
        for path in old:
            os.utime(path, (0, 0))
        info = backup.create(self.cfg, log=lambda *_: None)
        with zipfile.ZipFile(self.folder / info["name"]) as z:
            self.assertIsNone(z.testzip())
            self.assertLessEqual({"backup/2026-01-01_120000_Alt.nsp", "state/test-lyrics.json"}, set(z.namelist()))

    def test_a_name_that_is_not_valid_utf_8(self):
        # e.g. an old playlist someone copied there; a ZIP cannot hold such a name
        path = config.BACKUP_DIR / os.fsdecode(b"2026-01-01_120000_K\xe4se.nsp")
        path.write_text("{}")
        self.addCleanup(path.unlink)
        info = backup.create(self.cfg, log=lambda *_: None)
        with zipfile.ZipFile(self.folder / info["name"]) as z:
            self.assertEqual(z.read("backup/2026-01-01_120000_K%E4se.nsp"), b"{}")

    def lock(self, path, mode=0):
        old = stat.S_IMODE(path.stat().st_mode)
        path.chmod(mode)
        self.addCleanup(path.chmod, old)

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_what_cannot_be_read_is_named(self):
        plays = config.STATE_DIR / "plays"
        self.addCleanup(shutil.rmtree, plays, True)
        for account in ("anna", "niklas", "mia"):
            (plays / account).mkdir(parents=True, exist_ok=True)
            (plays / account / "baseline.json").write_text("{}")
        self.lock(config.STATE_DIR / "test-lyrics.json")
        self.lock(plays / "anna")
        self.lock(plays / "niklas", 0o400)   # can be listed, not entered
        wanted = ["state/plays/anna", "state/plays/niklas/baseline.json", "state/test-lyrics.json"]
        self.cfg["settings"]["dailyAt"] = "00:00"
        config.save_config(self.cfg)
        said = []
        with mock.patch.object(backup, "WAITS", (0, 0)), mock.patch.object(events, "say", said.append), \
                mock.patch.dict(web._backup_fail, {"at": 0.0}):
            web._backup_daily()
        last = backup.status(self.cfg)["last"]   # for the settings, also after a restart
        self.assertEqual(sorted(last["skipped"]), wanted)
        with zipfile.ZipFile(self.folder / last["name"]) as z:
            self.assertLessEqual({"config.json", "state/plays/mia/baseline.json", "state/test-sub/werte.json"}, set(z.namelist()))
            self.assertFalse(set(wanted) & set(z.namelist()))
        self.assertEqual(len(said), 2, said)
        for name in wanted:
            self.assertIn(name, str(said[1]))

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_file_that_is_readable_again_a_moment_later(self):
        path = config.STATE_DIR / "test-lyrics.json"   # e.g. just being replaced on a NAS share
        self.lock(path)
        with mock.patch("time.sleep", lambda seconds: seconds and path.chmod(0o640)):
            info = backup.create(self.cfg, log=lambda *_: None)
        self.assertEqual(info["skipped"], [])
        with zipfile.ZipFile(self.folder / info["name"]) as z:
            self.assertEqual(z.read("state/test-lyrics.json"), b"{}")
            self.assertEqual(len(z.namelist()), len(set(z.namelist())))

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_no_backup_without_the_credentials(self):
        self.lock(config.ENV_FILE)
        with mock.patch.object(backup, "WAITS", (0, 0)), self.assertRaises(PermissionError):
            backup.create(self.cfg, log=lambda *_: None)
        self.assertEqual(self.names(), [])

    def test_no_backup_without_the_settings(self):
        # gone while Tuttiphon is running (it keeps working with the last good state): never a backup that only looks complete
        kept = config.CONFIG_FILE.read_bytes()
        config.CONFIG_FILE.unlink()
        self.addCleanup(config.CONFIG_FILE.write_bytes, kept)
        with mock.patch.object(backup, "WAITS", (0, 0)), self.assertRaises(FileNotFoundError):
            backup.create(self.cfg, log=lambda *_: None)
        self.assertEqual(self.names(), [])

    @unittest.skipUnless(os.path.exists("/proc/self/mem"), "needs a file that can be opened but not read")
    def test_a_read_error_leaves_no_part_of_the_file(self):
        path = config.STATE_DIR / "test-broken.json"
        path.symlink_to("/proc/self/mem")   # opens like any file, reading ends with "Input/output error"
        self.addCleanup(path.unlink)
        with mock.patch.object(backup, "WAITS", (0, 0)):
            info = backup.create(self.cfg, log=lambda *_: None)
        with zipfile.ZipFile(self.folder / info["name"]) as z:
            self.assertNotIn("state/test-broken.json", z.namelist())
        self.assertEqual(info["skipped"], ["state/test-broken.json"])

    def test_backup_folder_inside_the_data_folder_does_not_nest(self):
        # e.g. BACKUP_DIR=/config/backup in docker-compose.yaml: the folder of the playlist originals
        made = [config.BACKUP_DIR / "2026-01-01_120000_Lieder.nsp", config.BACKUP_DIR / "notiz.txt",
                config.BACKUP_DIR / "tuttiphon-sicherung-2025-01-01_120000 (1).zip"]
        for p in made:
            p.write_text("x")
            self.addCleanup(p.unlink, missing_ok=True)
        self.cfg["settings"]["backup"]["dir"] = ""

        def ours():
            return sorted(p for p in config.BACKUP_DIR.iterdir() if backup.NAME.match(p.name))
        self.addCleanup(lambda: [p.unlink() for p in ours()])
        with mock.patch.dict(os.environ, {"BACKUP_DIR": str(config.BACKUP_DIR)}):
            self.assertEqual(backup.folder(self.cfg), config.BACKUP_DIR)
            first = backup.create(self.cfg, log=lambda *_: None)
            time.sleep(1.05)   # the name has the time to the second
            second = backup.create(self.cfg, log=lambda *_: None)
        self.assertEqual(len(ours()), 2)
        self.assertEqual(first["files"], second["files"])
        with zipfile.ZipFile(config.BACKUP_DIR / second["name"]) as z:
            names = z.namelist()
        self.assertFalse(any(n.endswith(".zip") for n in names), names)   # never earlier backups
        self.assertIn("backup/2026-01-01_120000_Lieder.nsp", names)
        self.assertNotIn("backup/notiz.txt", names)   # backup/ holds only playlist originals
        inner = config.STATE_DIR / "sicherungen"   # a folder inside state/: nothing from it
        inner.mkdir()
        self.addCleanup(shutil.rmtree, inner, True)
        (inner / "kopie.bin").write_bytes(b"x" * 1000)
        with mock.patch.dict(os.environ, {"BACKUP_DIR": str(inner)}):
            third = backup.create(self.cfg, log=lambda *_: None)
        with zipfile.ZipFile(inner / third["name"]) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith("state/sicherungen")])

    def test_backup_folder_in_state_or_backup_is_refused(self):
        for bad in (str(config.STATE_DIR / "sicherungen"), str(config.BACKUP_DIR), str(config.STATE_DIR)):
            self.cfg["settings"]["backup"]["dir"] = bad
            with self.assertRaises(ValueError, msg=bad):
                config.validate_config(self.cfg)
        for good in (str(self.folder), "Sicherungen", str(config.DATA_DIR / "sicherungen")):
            self.cfg["settings"]["backup"]["dir"] = good
            config.validate_config(self.cfg)
        self.cfg["settings"]["backup"]["dir"] = str(config.BACKUP_DIR)   # saved before the check: other saves still work
        with mock.patch.dict(config._cfg_cache, {"cfg": self.cfg}):
            config.validate_config(self.cfg)

    def test_create_prunes_old_backups(self):
        self.cfg["settings"]["backup"]["keep"] = 2
        self.fake("2026-01-01", "2026-01-02", "2026-01-03")
        info = backup.create(self.cfg, log=lambda *_: None)
        self.assertEqual(self.names(), sorted([f"{backup.PREFIX}2026-01-03_120000.zip", info["name"]]))

    def test_files_dated_before_1980(self):
        """ZIP has no such dates – one file with one must not stop the backup."""
        old = {config.STATE_DIR / "test-lyrics.json": "state/test-lyrics.json",
               config.BACKUP_DIR / "2026-01-01_120000_Lieder.nsp": "backup/2026-01-01_120000_Lieder.nsp"}
        for path, seconds in zip(old, (0, -86400)):
            path.write_text("{}")
            self.addCleanup(path.unlink, missing_ok=True)
            os.utime(path, (seconds, seconds))
        info = backup.create(self.cfg, log=lambda *_: None)
        with zipfile.ZipFile(self.folder / info["name"]) as z:
            self.assertIsNone(z.testzip())
            self.assertLessEqual(set(old.values()), set(z.namelist()))


class TestHousekeeping(BackupTest):
    def test_prune_keeps_the_newest(self):
        names = self.fake("2025-12-31", "2026-01-05", "2026-01-01", "2026-02-01", "2026-01-10")
        (self.folder / "eigene-datei.zip").write_bytes(b"")
        self.cfg["settings"]["backup"]["keep"] = 3
        backup.prune(self.cfg)
        self.assertEqual(self.names(), sorted([names[1], names[3], names[4], "eigene-datei.zip"]))
        self.assertEqual([x["name"] for x in backup.items(self.cfg)], [names[3], names[4], names[1]])

    def test_keep_at_least_one(self):
        self.fake("2026-01-01", "2026-01-02")
        self.cfg["settings"]["backup"]["keep"] = 0   # invalid/empty -> default, never delete everything
        backup.prune(self.cfg)
        self.assertEqual(len(self.names()), 2)

    def test_path_of_accepts_only_existing_backup_names(self):
        (name,) = self.fake("2026-03-04")
        self.assertEqual(backup.path_of(name, self.cfg), self.folder / name)
        for bad in ("../config.json", f"../{name}", f"{name}/../../x", "x.zip", "tuttiphon-sicherung-2026-03-04.zip",
                    f"{backup.PREFIX}2026-03-05_120000.zip", "", None):
            with self.assertRaises(ValueError, msg=bad):
                backup.path_of(bad, self.cfg)

    def test_done_today(self):
        self.assertFalse(backup.done_today(self.cfg))
        yesterday = dt.date.today() - dt.timedelta(days=1)
        self.fake(yesterday.isoformat(), "2099-01-01")                     # and one made while the clock was wrong
        self.assertFalse(backup.done_today(self.cfg))
        self.assertTrue(backup.done_today(self.cfg, dt.datetime.combine(yesterday, dt.time(11))))
        self.assertFalse(backup.done_today(self.cfg, dt.datetime.combine(yesterday, dt.time(13))))
        self.fake(dt.date.today().isoformat())
        self.assertTrue(backup.done_today(self.cfg))

    def test_the_folder_is_away_for_a_while(self):
        """A share or a USB disk that is only there at times: what was seen in it still counts, until it is seen again."""
        self.fake(dt.date.today().isoformat())
        self.assertTrue(backup.done_today(self.cfg))
        away = self.folder.with_name("away")
        self.folder.rename(away)
        self.addCleanup(shutil.rmtree, away, True)
        self.assertTrue(backup.done_today(self.cfg))
        self.assertEqual((len(backup.known(self.cfg)), backup.items(self.cfg)), (1, []))
        self.folder.mkdir()                                                # back, and empty
        self.assertFalse(backup.done_today(self.cfg))
        self.folder.rmdir()
        away.rename(self.folder)
        self.assertTrue(backup.done_today(self.cfg))
        self.cfg["settings"]["backup"]["dir"] = str(self.folder) + "-new"   # another folder: nothing is known about it
        self.assertEqual(backup.known(self.cfg), [])

    def test_folder(self):
        st = self.cfg["settings"]["backup"]
        st["dir"] = ""
        self.assertEqual(backup.folder(self.cfg), config.DATA_DIR / "sicherungen")
        st["dir"] = "Sicherungen/Tuttiphon"
        self.assertEqual(backup.folder(self.cfg), env.BASE / "Sicherungen" / "Tuttiphon")
        st["dir"] = str(self.folder)
        self.assertEqual(backup.folder(self.cfg), self.folder)


if __name__ == "__main__":
    unittest.main()

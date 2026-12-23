"""The clock of the NAS is wrong for a few minutes after a start (no network time yet) – years ahead or in 1970. What is
noted in that time must not switch anything off until the wrong date, and nothing old is thrown away at once. (The folder
watch: test_failures.py.) Temp folders, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import json
import os
import shutil
import threading
import time
import unittest
from unittest import mock

from app import (albumcover, auth, config, images, instances, langzeit, library, listen, listenclock, rueckblick, sonic,
                 stats, web)
from app.navidrome import NavidromeError
from app.rules import Library
from tests.python.factory import base_config, song

NOW = dt.datetime(2026, 12, 21, 7, 0)
AHEAD, BEHIND = dt.datetime(2035, 1, 1, 7, 0), dt.datetime(1970, 1, 2, 7, 0)
DAY = dt.timedelta(days=1)
USER = "anna"


def iso(t):
    """As Navidrome writes it (UTC)."""
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class PlaysTest(unittest.TestCase):
    def setUp(self):
        self.folder = rueckblick._dir(USER)
        shutil.rmtree(self.folder, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        listen._seen["pruned"].clear()
        self.addCleanup(listen._seen["pruned"].clear)

    def snapshot(self, now, plays, played):
        rueckblick.snapshot(USER, [{"id": "a", "playCount": plays, "played": iso(played)}], now)

    def counted(self):
        return {p.stem: json.loads(p.read_text())["a"] for p in self.folder.glob("????-??-??.json")}

    def test_plays_count_for_the_day_they_were_played(self):
        for wrong in (AHEAD, BEHIND):
            with self.subTest(wrong):
                shutil.rmtree(self.folder, ignore_errors=True)
                self.snapshot(NOW, 1, NOW - DAY)
                self.snapshot(wrong, 3, NOW + dt.timedelta(hours=12))         # the start with the wrong clock
                self.snapshot(NOW + 2 * DAY, 7, NOW + 1.5 * DAY)              # right again
                self.assertEqual(self.counted(), {"2026-12-21": 2, "2026-12-22": 4})
                self.snapshot(NOW + 3 * DAY, 8, NOW + 2.5 * DAY)
                self.assertEqual(self.counted()["2026-12-23"], 1)

    def test_live_plays_and_moments_stay(self):
        for back in range(1, 150, 10):
            t = (NOW - back * DAY).timestamp()
            listen.append(self.folder / f"live-{NOW - back * DAY:%Y-%m-%d}.jsonl", {"t": t, "k": "play", "id": "a"})
        listenclock.record(USER, [{"id": f"s{k}", "played": iso(NOW - k * DAY)} for k in range(1, 100)],
                           {f"s{k}" for k in range(1, 100)}, NOW)
        files = {p.name for p in self.folder.glob("live-*")}
        listen.record(USER, "start", "b", now=AHEAD.timestamp())
        listenclock.record(USER, [{"id": "b", "played": iso(NOW)}], {"b"}, AHEAD)
        self.assertLessEqual(files, {p.name for p in self.folder.glob("live-*")})
        self.assertEqual(len(listenclock._stored(USER)), 100)
        listen.record(USER, "start", "b", now=NOW.timestamp())                # right again: only what is too old goes
        old = {n for n in files if n[5:15] < f"{NOW - listen.KEEP_DAYS * DAY:%Y-%m-%d}"}
        self.assertTrue(old)
        self.assertEqual({p.name for p in self.folder.glob("live-2026*")} - {f"live-{NOW:%Y-%m-%d}.jsonl"}, files - old)


class DueTest(unittest.TestCase):
    def test_long_term_maintenance(self):
        config.save_config(base_config())
        self.addCleanup(langzeit.STATE_FILE.unlink, missing_ok=True)
        lib, quiet, today = Library([song("a")]), lambda *_: None, NOW.date()
        for wrong in (AHEAD.date(), BEHIND.date()):
            with self.subTest(wrong):
                langzeit.STATE_FILE.unlink(missing_ok=True)
                self.assertIsNotNone(langzeit.run(lib, log=quiet, today=today))
                self.assertTrue(langzeit.due(wrong))
                self.assertIsNone(langzeit.run(lib, log=quiet, today=wrong))   # nothing is thrown away on such a date
                self.assertTrue(langzeit.due(today + DAY))
                self.assertIsNone(langzeit.run(lib, log=quiet, today=today + DAY))
                self.assertFalse(langzeit.due(today + 2 * DAY))
                self.assertIsNotNone(langzeit.run(lib, log=quiet, today=today + 8 * DAY))

    def test_search_for_covers(self):
        albumcover.STATE_FILE.write_text("{}")
        self.addCleanup(albumcover.STATE_FILE.unlink, missing_ok=True)
        self.assertFalse(albumcover.due())
        os.utime(albumcover.STATE_FILE, (time.time() + 3e8,) * 2)
        self.assertTrue(albumcover.due())

    def test_counters_for_the_recap(self):
        for seconds, older in ((60, False), (3600, True), (-3e8, True)):
            at = dt.datetime.now() - dt.timedelta(seconds=seconds)
            self.assertEqual(web._older_than(at.isoformat(timespec="seconds"), 1800), older)

    def test_report_of_another_instance(self):
        env.clear_dir(env.SHARED)
        env.reset_caches()
        self.addCleanup(env.clear_dir, env.SHARED)
        path = env.SHARED / "instance-docker_old.json"
        for seconds, busy, stays in ((3600, True, True), (3 * 86400, False, True), (3e8, False, False)):
            with self.subTest(seconds):                                       # its clock may differ by hours
                path.write_text(json.dumps({"id": "docker:old", "ts": time.time() + seconds, "host": "old", "running": True}))
                self.assertEqual((instances.busy_elsewhere(), path.exists()), (busy, stays))


class MemoryTest(unittest.TestCase):
    """What was noted in memory with a clock years ahead does not last until the next restart – that may be months away."""

    def setUp(self):
        self.later = time.time() + 3e8

    def test_covers_after_navidrome_did_not_answer(self):
        with mock.patch.dict(images._away, at=self.later, failed=images.AWAY_AFTER), \
                mock.patch.object(images, "_client") as client:
            client.return_value.cover_art.return_value = (b"x", "image/png")
            self.assertEqual(images._ask("al-1", 300), (b"x", "image/png"))

    def test_biography_that_did_not_come(self):
        self.addCleanup(images.INFO_FILE.unlink, missing_ok=True)
        info = {"artistInfo2": {"biography": "Four people."}}
        for name, away, known in (("Navidrome did not answer", self.later, {}),
                                  ("it had none without a network", 0.0, {"ar-1": {"t": self.later, "bio": "", "similar": []}})):
            with self.subTest(name), mock.patch.dict(images._no_info, at=away), mock.patch.dict(images._away, at=0.0), \
                    mock.patch.object(images, "_info", known), mock.patch.object(images, "silent", return_value=None), \
                    mock.patch.object(images, "_client") as client:
                client.return_value.call.return_value = info
                self.assertEqual(images.artist_info("ar-1")["bio"], "Four people.")

    def test_image_on_disk(self):
        self.addCleanup(env.clear_dir, images.CACHE_DIR)
        with mock.patch.object(images, "_ask", return_value=(b"old", "image/png")):
            images.get_image("ar-1", 300)
        for path in images.CACHE_DIR.glob("*/*.png"):
            os.utime(path, (self.later,) * 2)
        with mock.patch.object(images, "_ask", side_effect=NavidromeError("not reachable", away=True)):
            self.assertEqual(images.get_image("ar-1", 300), (b"old", "image/png"))
        with mock.patch.object(images, "_ask", return_value=(b"new", "image/png")) as ask:
            for _visit in range(2):                                           # from now on the copy counts again
                self.assertEqual(images.get_image("ar-1", 300), (b"new", "image/png"))
        self.assertEqual(ask.call_count, 1)

    def test_accounts_of_navidrome(self):
        for noted in ({"at": self.later, "failed": 0}, {"at": 0, "failed": self.later}):
            with self.subTest(noted), mock.patch.dict(auth._users, {"list": [{"name": "admin"}], "asking": None, **noted}), \
                    mock.patch.object(auth, "_ask_users", side_effect=lambda: auth._users.update(list=[{"name": USER}])):
                self.assertEqual(auth.navidrome_users(), [{"name": USER}])

    def test_check_of_a_stored_password(self):
        auth.PASSWORDS_FILE.write_text(json.dumps({USER: {"ok": True, "at": int(self.later)}}))
        self.addCleanup(auth.PASSWORDS_FILE.unlink, missing_ok=True)
        known = {"NAV_URL": "http://127.0.0.1:9", config.pass_key(USER): "x"}
        with mock.patch.dict(auth._pw, key=None, data={}, checking={}), mock.patch.object(auth, "Navidrome") as nav, \
                mock.patch.object(auth.threading, "Thread", side_effect=lambda target, **_: mock.Mock(start=target)):
            for _ in range(3):
                auth.check_password_soon(USER, known)
        self.assertEqual(nav.return_value.ping.call_count, 1)
        self.assertAlmostEqual(json.loads(auth.PASSWORDS_FILE.read_text())[USER]["at"], time.time(), delta=60)

    def test_song_list(self):
        old, new = Library([song("a")]), Library([song("b")])
        with mock.patch.object(library, "_load", return_value=(new, None)), mock.patch.object(library, "_unchanged", return_value=False):
            for noted, ask in (({"_at": self.later, "_checked": self.later}, {}), ({"_failed": self.later}, {}),
                               ({"_at": self.later, "_checked": self.later}, {"force": True})):
                with self.subTest(noted, **ask):
                    cache = library.LibraryCache()
                    vars(cache).update(_lib=old, **noted)
                    cache.get(**ask)
                    for t in threading.enumerate():
                        if t.name == "songliste":
                            t.join(5)
                    self.assertIs(cache.get(), new)

    def test_song_list_of_an_account(self):
        base, now = Library([song("a")]), {"plays": 1, "newest": "2026-12-20T10:00:00Z"}
        self.addCleanup(stats._cache.clear)
        self.addCleanup(stats._seen.clear)

        def heard():
            return stats.account_list({"NAV_URL": ""}, USER, "x", base).songs[0]["playCount"]

        def opened_with_the_wrong_clock(at=self.later, before=False):
            stats._cache.clear()
            stats._seen.clear()
            if before:
                heard()
            with mock.patch.object(stats.time, "time", return_value=at):
                heard()

        with mock.patch.object(stats, "_marks", side_effect=lambda *_a, **_k: (now["newest"], ())), \
                mock.patch.object(stats, "user_password", return_value="x"), mock.patch.object(stats, "Navidrome") as nav:
            nav.return_value.iter_songs.side_effect = lambda: iter([song("a", plays=now["plays"])])
            opened_with_the_wrong_clock()
            now.update(plays=2, newest="2026-12-21T10:00:00Z")
            self.assertEqual(heard(), 2)
            opened_with_the_wrong_clock()
            now.update(plays=3)                                               # delivered later: only a new list knows it
            self.assertEqual(heard(), 3)
            opened_with_the_wrong_clock(time.time() + 3600, before=True)      # read before, only asked again then
            now.update(plays=4, newest="2026-12-21T11:00:00Z")
            self.assertEqual(heard(), 4)
            opened_with_the_wrong_clock()
            now.update(plays=5, newest="2026-12-22T10:00:00Z")
            at = stats.revision()
            stats.look()                                                      # the prepared pages follow as well
            self.assertEqual(stats.revision(), at + 1)
            opened_with_the_wrong_clock()
            stats.purge()                                                     # nobody has needed it since
            self.assertEqual(stats._cache, {})

    def test_what_the_plugin_knows_about_an_account(self):
        box, done = {USER: (self.later, "old")}, threading.Event()
        self.assertEqual(sonic._later(box, USER, lambda: done.set() or "new"), "old")
        self.assertTrue(done.wait(5))
        with mock.patch.dict(sonic._memo, in_use=(self.later, False)), mock.patch.dict(sonic._seen, at=0), \
                mock.patch.object(sonic, "has_key", return_value=True), \
                mock.patch.object(listen, "status", return_value={"lastEvent": None}), \
                mock.patch.object(listen, "played_lately", return_value=True):
            self.assertTrue(sonic.in_use())

    def test_the_next_test_notification(self):
        with mock.patch.dict(web._notify_tests, {"": self.later, "anna": self.later, "push|anna": self.later}, clear=True), \
                mock.patch.object(auth, "current", return_value={"role": "user", "user": "anna", "person": "anna"}), \
                mock.patch.object(web, "_push_account", return_value=("anna",)), \
                mock.patch.object(web.notify, "settings", return_value={}):
            with self.assertRaisesRegex(ValueError, "turned off"):            # past the pause between two of them
                web.api_push_test({})
            with self.assertRaisesRegex(ValueError, "for the topic"):
                web.api_notify_test({"topic": "not allowed"})


if __name__ == "__main__":
    unittest.main()

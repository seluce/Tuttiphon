"""An account's song list cannot be read while a run chooses a new edition (Navidrome busy, a timeout): the list in memory
serves – without one the playlist stays as it is and the run tries again, instead of a week chosen from the shared list."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import io
import json
import socket
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from app import config, feedback, i18n, liedtext, mixer, navidrome, playlists, stats, tasks
from app.rules import BuildContext, Library
from tests.python.factory import base_config, iso_days_ago, song

MONDAY = dt.date(2026, 10, 19)
PLAIN = [song(f"s{b:02}-{k}", title=f"Titel {b}-{k}", artist=f"Band {b}", album=f"Album {b}", avg=4 if k < 5 else 1)
         for b in range(60) for k in range(10)]
HEARD = {s["id"] for s in PLAIN[:400]}


class AccountCase(unittest.TestCase):
    """niklas has played the first 400 of 600 songs and rated 20 others 1 star; oma answers with the plain list."""

    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        self.base = Library(PLAIN, ratings_exact=False)
        self.base.path_loader = lambda: ({s["id"]: s["path"] for s in PLAIN}, set())
        self.mine = [{**s, **({"playCount": 4, "played": iso_days_ago(40)} if s["id"] in HEARD else {}),
                      "userRating": 1 if 400 <= i < 420 else 4 if i % 10 < 2 else 2} for i, s in enumerate(PLAIN)]
        self.trouble, self.passwords, self.day, self.lines = {}, {"niklas": "x", "oma": "x"}, MONDAY, []
        self.cfg = base_config()
        self.run = tasks.TaskRunner()
        for target, name, new in (
                (navidrome.urllib.request, "urlopen", self.urlopen), (stats, "_marks", lambda *a: None),
                (stats, "user_password", lambda e, u: self.passwords.get(u.lower())),
                (stats, "load_env", lambda: {"NAV_URL": "http://127.0.0.1:1"}),
                (self.run, "_build_ctx", lambda: BuildContext(self.base, self.day)),
                (self.run, "log", lambda text="": self.lines.append(str(text)))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def clean(self):
        env.clear_dir(env.PLAYLISTS)
        for f in (config.CONFIG_FILE, playlists.MANAGED_FILE, mixer.MIX_STATE, feedback.HISTORY):
            f.unlink(missing_ok=True)
        for memory in (stats._cache, mixer._looks):
            memory.clear()
        env.reset_caches()

    def urlopen(self, req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        trouble = self.trouble.get(q["u"])
        if trouble == "timeout":
            raise urllib.error.URLError(socket.timeout("timed out"))
        if trouble == "500":
            raise urllib.error.HTTPError(url, 500, "Internal Server Error", {}, None)
        if trouble == "refused":
            answer = {"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}}
        else:
            at, songs = int(q["songOffset"]), self.mine if q["u"] == "niklas" else PLAIN
            answer = {"status": "ok", "searchResult3": {"song": songs[at:at + int(q["songCount"])]}}
        out = io.BytesIO(json.dumps({"subsonic-response": answer}).encode())
        out.headers = {}
        return out

    def mix(self, pid="found", **p):
        out = {"id": pid, "welt": "*", "stil": "*", "person": "niklas", "type": "mix", "unheard": True, "status": "aktiv",
               "minRating": 0, "mix": {"every": "week", "size": 30, "perArtist": 2, "perAlbum": 1}, **p}
        return {k: v for k, v in out.items() if v is not None}

    def save(self, *items):
        self.cfg["playlists"] = [*items, {"id": "plain", "welt": "metal", "stil": "*", "person": "familie", "status": "aktiv",
                                          "minRating": 0}]
        config.save_config(self.cfg)

    def write(self, day):
        """One run of the step -> the error it ends with, or None."""
        self.day = day
        try:
            self.run._step_playlists({"summary": {}})
        except RuntimeError as e:
            return str(e)
        return None

    def text(self, pid="found"):
        name = next(p.get("file") for p in config.load_config()["playlists"] if p["id"] == pid)
        return (env.PLAYLISTS / name).read_text(encoding="utf-8") if name and (env.PLAYLISTS / name).exists() else None

    def ids(self, pid="found"):
        return [line.rsplit("/", 1)[1].split(".")[0] for line in self.text(pid).splitlines() if line.startswith("../")]


class NewEditionTest(AccountCase):
    def test_the_list_in_memory_serves(self):
        self.save(self.mix())
        stats.songs_for("niklas", self.base)
        for trouble in ("timeout", "500"):
            with self.subTest(trouble):
                self.trouble = {"niklas": trouble}
                stats._cache["niklas"].update(checked=0, loaded=0)
                self.assertIsNone(self.write(MONDAY if trouble == "timeout" else MONDAY + dt.timedelta(days=7)))
                self.assertTrue(self.ids())
                self.assertEqual(set(self.ids()) & HEARD, set())

    def test_without_one_it_waits(self):
        self.save(self.mix(), self.mix("later", mix={"every": "week", "size": 10}))
        self.assertIsNone(self.write(MONDAY))
        for k, trouble in enumerate(("timeout", "500"), 1):
            with self.subTest(trouble):
                before, remembered = self.text(), mixer.MIX_STATE.read_text()
                self.assertTrue(before)
                self.lines.clear()
                stats._cache.clear()
                self.trouble = {"niklas": trouble}
                (env.PLAYLISTS / next(p["file"] for p in config.load_config()["playlists"] if p["id"] == "plain")).unlink()
                self.assertIn("2 playlists stay as they are", self.write(MONDAY + dt.timedelta(days=7 * k)))
                self.assertEqual((self.text(), mixer.MIX_STATE.read_text()), (before, remembered))
                self.assertTrue(self.text("plain"))   # the others are written
                self.assertEqual(sum("the account “niklas” cannot be read" in x for x in self.lines), 2)
                self.trouble = {}
                self.assertIsNone(self.write(MONDAY + dt.timedelta(days=7 * k)))   # the next try
                self.assertNotEqual(self.text(), before)
                self.assertEqual(set(self.ids()) & HEARD, set())

    @env.german
    def test_the_server_log_says_why_in_english(self):
        self.save(self.mix())
        self.trouble, lines = {"niklas": "timeout"}, []
        with mock.patch.object(self.run, "log", lambda text="": lines.append((str(text), i18n.english(text)))):
            self.assertIn("bleibt, wie sie ist", self.write(MONDAY))
        local, english = next(x for x in lines if "niklas" in x[0])
        self.assertIn("gerade nicht lesen (Navidrome nicht erreichbar", local)
        self.assertIn("cannot be read right now (Navidrome not reachable", english)

    def test_an_edition_already_written_needs_no_account(self):
        self.save(self.mix())
        self.write(MONDAY)
        before = self.text()
        stats._cache.clear()
        self.trouble = {"niklas": "timeout"}
        self.assertIsNone(self.write(MONDAY + dt.timedelta(days=3)))
        self.assertEqual(self.text(), before)

    def test_an_edition_whose_songs_are_gone_waits_too(self):
        """Most of its songs have a new id: it is chosen anew in the middle of the week – not from the shared list."""
        self.save(self.mix())
        self.write(MONDAY)
        before, gone = self.text(), set(self.ids()[:20])
        self.base = Library([{**s, "id": "new-" + s["id"]} if s["id"] in gone else s for s in PLAIN], ratings_exact=False)
        self.base.path_loader = lambda: ({s["id"]: s["path"] for s in self.base.songs}, set())
        stats._cache.clear()
        self.trouble = {"niklas": "timeout"}
        self.assertIn("1 playlist stays as it is", self.write(MONDAY + dt.timedelta(days=3)))
        self.assertEqual(self.text(), before)

    def test_without_a_working_password_the_shared_list_serves(self):
        self.save(self.mix())
        self.trouble = {"niklas": "refused"}
        self.assertIsNone(self.write(MONDAY))
        self.assertEqual(len(self.ids()), 30)
        self.trouble, self.passwords = {}, {}
        self.assertIsNone(self.write(MONDAY + dt.timedelta(days=7)))
        self.assertEqual(len(self.ids()), 30)

    def test_the_members_of_a_family_mix(self):
        self.save(self.mix("all", person="familie", unheard=None, together=["niklas", "oma"]))
        self.trouble = {"niklas": "timeout"}
        self.assertIn("1 playlist stays as it is", self.write(MONDAY))
        self.assertIsNone(self.text("all"))
        self.trouble = {}
        self.assertIsNone(self.write(MONDAY))
        self.assertEqual(set(self.ids("all")) & {s["id"] for s in PLAIN[400:420]}, set())   # what one dislikes

    def test_new_albums_of_a_smart_playlist(self):
        self.cfg["welten"].append({"id": "many", "name": "Viele", "artists": [f"Band {b}" for b in range(60)], "minRating": 3})
        self.save({"id": "week", "welt": "many", "stil": "*", "person": "niklas", "status": "aktiv"})
        self.assertIsNone(self.write(MONDAY))
        before = self.text("week")
        self.assertTrue('"playcount": 0' in before)   # songs never played join in
        stats._cache.clear()
        self.trouble = {"niklas": "timeout"}
        self.assertIn("1 playlist stays", self.write(MONDAY + dt.timedelta(days=7)))
        self.assertTrue(self.text("week") == before)
        self.trouble = {}
        self.assertIsNone(self.write(MONDAY + dt.timedelta(days=7)))
        self.assertTrue(self.text("week") != before)

    def test_the_pages_do_not_ask_again_and_again(self):
        self.trouble = {"niklas": "timeout"}
        self.assertRaises(stats.NotRead, stats.songs_for, "niklas", self.base, old_ok=True)
        with mock.patch.object(stats, "account_list", side_effect=AssertionError("asked again too soon")):
            self.assertRaises(stats.NotRead, stats.songs_for, "niklas", self.base, old_ok=True)
        self.trouble = {}
        navidrome.in_a_run()
        self.addCleanup(env.reset_caches)
        self.assertIsNone(stats.unread("niklas", self.base))   # a run asks


class LyricsTest(AccountCase):
    def test_the_scan_goes_on_and_the_run_tries_again(self):
        """New explicit lyrics: the playlists are written once more within the scan step."""
        self.cfg["personen"][1]["clean"] = True
        self.save(self.mix())
        self.trouble = {"niklas": "timeout"}
        nav, found = mock.Mock(), iter([frozenset(), frozenset({"s01-1"})])
        with mock.patch.object(liedtext, "status", lambda: {"running": False}), mock.patch.object(liedtext, "ready", lambda: True), \
                mock.patch.object(liedtext, "update", lambda *a, **k: None), \
                mock.patch.object(liedtext, "derb", lambda allow=(): next(found, frozenset())), \
                mock.patch.object(playlists, "sync_navidrome") as sync:
            unread = self.run._lyrics_index({}, {}, self.run._build_ctx(), nav)
        self.assertEqual((nav.start_scan.call_count, sync.call_count), (1, 1))
        self.assertRaisesRegex(RuntimeError, "cannot be read right now", self.run._all_written, unread)


if __name__ == "__main__":
    unittest.main()

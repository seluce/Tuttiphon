"""What people see while Navidrome is gone or does not answer (it is restarted, backed up, busy): the pages stay there,
nobody waits for minutes, nobody is told their password is wrong. A real small HTTP server on the loopback address."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app import auth, config, i18n, images, library, mixer, navidrome, playlists, rueckblick, sonic, stats, tasks, taste, web
from tests.python.factory import base_config, song
from tests.python.test_audit_server import request

PEOPLE = [{"userName": "admin", "isAdmin": True, "name": "Admin"}, {"userName": "Anna", "isAdmin": False, "name": "Anna"}]


class FakeNavidrome(http.server.ThreadingHTTPServer):
    """mode: "ok", "hang" (takes the connection and never answers), "wrong" (wrong password), "starting" (a proxy
    without Navidrome behind it) or "page" (another page answers, e.g. the sign-in of a proxy)"""
    daemon_threads = True
    mode = "ok"

    def __init__(self):
        self.asked, self.release = [], threading.Event()
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, *a):
        pass   # whoever asked did not wait for the answer

    def end(self):
        self.release.set()
        self.shutdown()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.form = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?")[0]
        self.server.asked.append(path)
        if self.server.mode == "hang":
            self.server.release.wait(30)
            return
        if path == "/auth/login" and self.server.mode == "wrong":
            return self.send_error(401)
        if self.server.mode == "starting":
            return self.send_error(503)
        if self.server.mode == "page":
            return self.reply(b"<html>sign in</html>")
        if path == "/auth/login":
            return self.reply({"token": json.loads(self.form)["username"]})
        if path == "/api/user":
            who = (self.headers.get("X-ND-Authorization") or "").removeprefix("Bearer ")
            if not any(p["isAdmin"] and p["userName"] == who for p in PEOPLE):
                return self.send_error(403)
            return self.reply(PEOPLE)
        if path.startswith("/api/"):
            return self.reply([])
        if self.server.mode == "wrong":
            return self.reply({"subsonic-response": {"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}}})
        body = {"status": "ok"}
        if path == "/rest/search3":
            body["searchResult3"] = {"song": [song("s1"), song("s2")]}
        if path == "/rest/getScanStatus":
            body["scanStatus"] = {"scanning": False, "lastScan": "2026-12-20T10:00:00Z", "count": 2}
        return self.reply({"subsonic-response": body})


class AwayCase(unittest.TestCase):
    def setUp(self):
        for name, fn in (("connect", env._real_connect), ("connect_ex", env._real_connect_ex)):
            p = mock.patch.object(socket.socket, name, fn)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("socket.create_connection", self.connect)
        p.start()
        self.addCleanup(p.stop)
        self.nav = FakeNavidrome()
        self.addCleanup(self.nav.end)
        cfg = base_config()
        cfg["personen"] = [{"id": "anna", "name": "Anna", "user": "Anna", "likes": {}, "dislikes": {}}]
        config.save_config(cfg)
        self.use(self.nav.url)
        self.addCleanup(config.ENV_FILE.unlink, missing_ok=True)
        self.addCleanup(env.reset_caches)
        self.addCleanup(auth.USERS_FILE.unlink, missing_ok=True)
        self.addCleanup(navidrome._sessions.clear)
        navidrome._sessions.clear()
        env.reset_caches()
        self.addCleanup(self.forget_silence)

    @staticmethod
    def forget_silence():
        navidrome._silence.update(at=0.0, waited=0)

    @staticmethod
    def connect(address, timeout=None, source_address=None, **_kw):
        if address[0] != "127.0.0.1":
            raise env.NetworkBlocked("only the loopback address")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if isinstance(timeout, (int, float)):
            s.settimeout(timeout)
        s.connect(address)
        return s

    @staticmethod
    def use(url):
        config.write_atomic(config.ENV_FILE, f"NAV_URL={url}\nNAV_ADMIN_USER=admin\nNAV_ADMIN_PASS=x\nNAV_PASS_ANNA=y\n")
        env.reset_caches()

    def quick(self, fn, seconds=5):
        """fn() must be over within `seconds` -> its result"""
        out = {}

        def run():
            try:
                out["result"] = fn()
            except Exception as e:   # noqa: BLE001
                out["error"] = e
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(seconds)
        self.assertFalse(t.is_alive(), "still waiting for Navidrome")
        if "error" in out:
            raise out["error"]
        return out["result"]


class SignedInTest(AwayCase):
    def test_nobody_waits_for_the_accounts(self):
        """Who is signed in and with which role: asked with every request – the known state is good enough."""
        self.assertEqual(auth.role_of("Anna"), "user")
        self.nav.mode = "hang"
        auth._users["at"] = 0.0   # older than ten minutes
        start = time.time()
        workers = [threading.Thread(target=auth.role_of, args=("Anna",), daemon=True) for _k in range(8)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(6)
        self.assertFalse(any(w.is_alive() for w in workers), "requests wait for Navidrome")
        self.assertLess(time.time() - start, 6)
        self.assertEqual(self.quick(lambda: auth.role_of("Anna")), "user")

    def test_one_hanging_sign_in_does_not_hold_up_other_accounts(self):
        self.nav.mode = "hang"
        threading.Thread(target=lambda: self.assertRaises(Exception, navidrome.native_session, self.nav.url, "admin", "x"), daemon=True).start()
        time.sleep(.3)
        second = FakeNavidrome()
        self.addCleanup(second.end)
        self.assertEqual(len(self.quick(lambda: navidrome.native_session(second.url, "admin", "x").users())), 2)

    def test_changes_are_noticed_at_once(self):
        """Navidrome answers: an account that is gone loses its access with the next request, as before."""
        self.assertEqual(auth.role_of("Anna"), "user")
        auth._users["at"] = 0.0
        with mock.patch.dict(PEOPLE[1], userName="Someone"):
            self.assertEqual(auth.role_of("Anna"), "none")


class PagesTest(AwayCase):
    def test_the_last_song_list_stays_for_the_pages(self):
        cache = library.LibraryCache()
        lib = cache.get()
        self.assertEqual(len(lib.songs), 2)
        cache.invalidate()   # a run set stars, Navidrome scanned …
        self.nav.end()       # … and is gone
        self.assertIs(self.quick(cache.get), lib)
        self.assertRaises(navidrome.NavidromeError, cache.current)   # a run needs the real one
        self.assertRaises(navidrome.NavidromeError, cache.get, force=True)

    def test_it_is_asked_again(self):
        cache = library.LibraryCache()
        first = cache.get()
        cache.invalidate()
        with mock.patch.object(library, "_load", side_effect=navidrome.NavidromeError("away")) as load:
            for _k in range(5):
                self.assertIs(cache.get(), first)
            self.assertEqual(load.call_count, 1)   # not with every request
            cache._failed -= 120
            self.assertIs(cache.get(), first)
            self.assertEqual(load.call_count, 2)
        cache._failed -= 120
        self.assertIsNot(cache.get(), first)

    def test_without_any_list_it_says_so(self):
        self.nav.end()
        self.assertRaises(navidrome.NavidromeError, self.quick, library.LibraryCache().get)


class AccountListTest(AwayCase):
    def test_own_statistics_stay(self):
        """The list of an account (plays, stars): the pages show the last one, a run learns that it is not the current one."""
        base = library.LibraryCache().get()
        first = stats.songs_for("Anna", base)
        self.addCleanup(stats._cache.clear)
        stats._cache["anna"].update(checked=0, loaded=0)
        self.nav.end()
        self.assertIs(self.quick(lambda: stats.songs_for("Anna", base, old_ok=True)), first)
        self.assertRaises(ValueError, stats.songs_for, "Anna", base)
        with mock.patch.object(stats, "account_list", side_effect=AssertionError("asked again too soon")):
            self.assertIs(stats.songs_for("Anna", base, old_ok=True), first)

    def hanging(self):
        """An account's list in memory, last looked at long ago, and Navidrome no longer answers. A page waits a third
        of a second here instead of navidrome.QUICK. -> (shared list, the account's)"""
        self.addCleanup(stats._cache.clear)
        self.addCleanup(stats._missed.clear)
        base = library.LibraryCache().get()
        mine = stats.songs_for("Anna", base)
        stats._cache["anna"].update(checked=0, marks=("", ((0, None),) * 6))
        for module in (navidrome, playlists):
            p = mock.patch.object(module, "QUICK", .3)
            p.start()
            self.addCleanup(p.stop)
        self.nav.mode, self.nav.asked[:] = "hang", []
        return base, mine

    def test_pages_wait_once_and_shortly(self):
        """Navidrome takes the connection and never answers: one short question, then a minute's peace – for every page."""
        base, mine = self.hanging()
        got = []
        pages = [threading.Thread(target=lambda: got.append(stats.songs_for("Anna", base, old_ok=True)), daemon=True)
                 for _k in range(3)]
        for t in pages:
            t.start()
        for t in pages:
            t.join(5)
        self.assertEqual([x is mine for x in got], [True] * 3)
        cfg = config.load_config()
        self.assertIs(self.quick(lambda: taste._person_lib(cfg, base, "Anna")), mine)   # suggestions, mixes: as last known
        self.assertIs(self.quick(lambda: mixer.person_lib(cfg, {"person": "anna"}, base)), mine)
        self.assertEqual(self.nav.asked, ["/api/song"])
        navidrome._silence["at"] -= navidrome.AWAY_RETRY                 # a minute later: asked again
        self.nav.mode = "ok"
        with mock.patch.object(navidrome, "QUICK", 15):
            self.assertIsNot(stats.songs_for("Anna", base, old_ok=True), mine)
        self.assertTrue(navidrome.answering())

    def test_everyone_reads_it_in_their_language(self):
        """What one page (or the background, in the server language) found out is said to the next one in its language."""
        self.addCleanup(i18n.use, None)
        i18n.use("fr")
        navidrome.note_silence(15, navidrome.NavidromeError(i18n._("Navidrome not reachable: {reason}", reason="timed out"), away=True))
        i18n.use("en")
        self.assertEqual(str(navidrome.silent(15)), "Navidrome cannot be reached right now – please try again later.")

    def test_users_read_no_technical_errors(self):
        """In every language: no address, path or error number for users, whichever page asks first – and a password
        Navidrome refuses is not "cannot be reached"."""
        self.addCleanup(i18n.use, None)
        self.addCleanup(stats._cache.clear)
        self.addCleanup(stats._missed.clear)
        base = library.LibraryCache().get()
        away = "Navidrome cannot be reached right now – please try again later."
        refused = "The password stored for “{user}” no longer works – personal statistics need the current one."
        texts = {"starting": away, "page": away, "wrong": refused}

        def ask(path, lang, role):
            self.forget_silence()
            navidrome._sessions.clear()
            me = {"user": "Anna", "role": role, "own": "anna", "persons": ["anna"], "local": False}
            with mock.patch.object(auth, "me", lambda user: me):
                status, _h, content = request("GET", path, headers={"X-Lang": lang})
            self.assertIn(" 400 ", status + " ")
            return json.loads(content)["error"]
        with mock.patch.object(navidrome, "RETRY_PAUSE", 0), mock.patch.object(web.CACHE, "get", lambda *a, **k: base):
            for mode, text in texts.items():
                self.nav.mode = mode
                for lang in i18n.LANGS:
                    for path in ("/api/stats", "/api/rueckblick", "/api/soundmap/heard"):
                        with self.subTest(mode=mode, lang=lang, path=path):
                            self.assertEqual(ask(path, lang, "user"), i18n.tr(text, lang).replace("{user}", "Anna"))
            self.assertIn("Navidrome error 40", ask("/api/stats", "en", "admin"))   # administrators: the reason

    def test_the_recap_counts_nothing_from_an_old_list(self):
        """The evening's plays are not known yet: a snapshot now would let them count for the time after it."""
        base, mine = self.hanging()
        self.addCleanup(env.clear_dir, rueckblick._dir("Anna"))
        before = (dt.datetime.now() - dt.timedelta(hours=12)).replace(microsecond=0)
        rueckblick.snapshot("Anna", mine.songs, before)
        recap = lambda: dt.datetime.fromisoformat(web.api_rueckblick({"person": "anna"})["lastSnapshot"])   # noqa: E731
        with mock.patch.object(web.CACHE, "get", lambda **k: base), mock.patch.object(web, "_own_person", lambda *a, **k: None):
            self.assertEqual(self.quick(recap), before.astimezone())
            self.nav.mode = "ok"
            self.forget_silence()
            with mock.patch.object(navidrome, "QUICK", 15):
                self.assertGreater(recap(), before.astimezone())

    def test_the_playlists_page_waits_once_and_shortly(self):
        base, _mine = self.hanging()
        cfg = config.load_config()
        cfg["playlists"] = [{"id": "m", "person": "anna", "welt": "*", "stil": "*", "type": "mix", "status": "aktiv",
                             "file": "m.m3u", "name": "Mix"}]
        self.addCleanup(web._memo.clear)
        with mock.patch.object(web.CACHE, "get", lambda **k: base), mock.patch.object(web, "load_config", lambda: cfg):
            for asked in ("/api/playlist", "/auth/login"):
                if asked == "/auth/login":   # not signed in, and no list of the account in memory
                    navidrome._sessions.clear()
                    stats._cache.clear()
                self.forget_silence()
                self.nav.asked[:] = []
                for error in ("timed out", "try again later"):           # the second visit: not even that question
                    web._memo.clear()
                    out = self.quick(web.api_playlists)
                    self.assertIn(error, out["navidromeError"])
                    self.assertEqual(len(out["playlists"]), 1)
                self.assertEqual(self.nav.asked, [asked])

    def test_a_run_is_patient(self):
        """Navidrome is only slow: a page has given up, a run waits as long as always and gets the current list."""
        base, mine = self.hanging()
        page = lambda: stats.songs_for("Anna", base, old_ok=True)   # noqa: E731
        self.assertIs(self.quick(page), mine)
        self.nav.mode = "ok"
        self.assertIs(page(), mine)                                      # not asked again for a minute
        got = []
        with mock.patch.object(stats, "account_session", wraps=navidrome.account_session) as ask:
            runner = threading.Thread(target=tasks.TaskRunner()._run, args=([], {}, mock.Mock()))
            with mock.patch.object(tasks.TaskRunner, "_run_locked", lambda *_a: got.append(page())):
                runner.start()
                runner.join(30)
        self.assertEqual([lib is mine for lib in got], [False])
        self.assertEqual(ask.call_args.kwargs["timeout"], 60)

    def test_pages_computed_without_a_list_are_computed_again(self):
        """The list was not in memory while Navidrome was away (suggestions without the person's listening)."""
        base, _mine = self.hanging()
        stats._cache.clear()
        before = stats.revision()
        self.assertRaises(ValueError, stats.songs_for, "Anna", base, old_ok=True)
        self.assertEqual(stats.revision(), before)                       # still away: it would be no better
        self.nav.mode = "ok"
        navidrome.Navidrome(self.nav.url, "admin", "x").ping()
        self.assertEqual([stats.revision(), stats.revision()], [before + 1] * 2)

    def test_the_background_tries_again_soon(self):
        box, done = {}, threading.Event()

        def work():
            done.set()
            raise navidrome.NavidromeError("away")
        self.assertEqual(sonic._later(box, "Anna", work, 0), 0)
        done.wait(5)
        time.sleep(.05)
        self.assertAlmostEqual(time.time() - box["anna"][0], sonic.STARS_AGE - sonic.FAILED_AGE, delta=5)


class PasswordTest(AwayCase):
    def test_away_is_not_wrong(self):
        auth.set_current({"user": "Anna", "role": "user", "own": "anna", "persons": ["anna"], "local": False})
        self.addCleanup(auth.set_current, None)
        self.nav.mode = "wrong"
        with self.assertRaisesRegex(auth.LoginError, "password is wrong") as e:
            web.api_me_password({"password": "new"})
        self.assertTrue(e.exception.counts)
        self.nav.end()
        with self.assertRaises(navidrome.NavidromeError) as e:   # the interface: "Navidrome cannot be reached …"
            web.api_me_password({"password": "new"})
        self.assertTrue(e.exception.away)


    def test_a_refused_password_is_not_tried_for_every_playlist(self):
        """The password was changed in Navidrome: two questions, then five minutes' peace – a page asks for every playlist,
        and Navidrome limits sign-ins for all accounts together."""
        base = library.LibraryCache().get()
        self.addCleanup(stats._cache.clear)
        cfg = config.load_config()
        once = ["/auth/login", "/rest/search3"]

        def asked(n=1, **kw):
            self.nav.asked[:] = []
            for _k in range(n):
                with self.assertRaisesRegex(ValueError, "Navidrome error 40: Wrong username or password"):
                    stats.songs_for("Anna", base, **kw)
            return self.nav.asked
        self.nav.mode = "wrong"
        self.assertEqual(asked(5, old_ok=True), once)
        self.assertIsNone(mixer.owner_lib(cfg, {"person": "anna"}, base))
        self.assertEqual(asked(5), [])
        self.addCleanup(i18n.use, None)
        i18n.use("de")                                           # everyone reads it in their language
        self.assertRaisesRegex(ValueError, "Navidrome-Fehler 40", stats.songs_for, "Anna", base)
        i18n.use(None)
        navidrome.in_a_run()                                     # a run asks itself – once
        self.assertEqual(asked(5), once)
        self.assertRaises(navidrome.NavidromeError, stats.account_list, config.load_env(), "Anna", "y", base, now=True)
        self.assertEqual(self.nav.asked, once * 2)
        navidrome._local.run = False
        with mock.patch.object(stats, "REFUSED_AGE", 0):         # later: asked again
            self.assertEqual(asked(), once)
        auth.note_password("Anna", True)                         # the same password works again
        self.addCleanup(auth.PASSWORDS_FILE.unlink, missing_ok=True)
        self.nav.mode = "ok"
        self.assertEqual(stats.songs_for("Anna", base).user, "Anna")

    def test_a_new_password_is_tried_at_once(self):
        base = library.LibraryCache().get()
        self.addCleanup(stats._cache.clear)
        self.nav.mode = "wrong"
        self.assertRaises(ValueError, stats.songs_for, "Anna", base)
        self.nav.mode = "ok"
        self.assertRaises(ValueError, stats.songs_for, "Anna", base)
        config.save_env({"NAV_PASS_ANNA": "new"})
        self.assertEqual(stats.songs_for("Anna", base).user, "Anna")


class AccountsPagesTest(AwayCase):
    def test_the_accounts_do_not_wait_for_long(self):
        """The administrator's lists of accounts: known from before, or an error – after one short question."""
        self.assertEqual(len(web.api_accounts()), 2)
        navidrome._sessions.clear()
        self.nav.mode, self.nav.asked[:] = "hang", []
        with mock.patch.object(navidrome, "QUICK", .3), mock.patch.object(playlists, "QUICK", .3):
            self.assertEqual(len(self.quick(web.api_accounts)), 2)
            self.assertRaises(RuntimeError, self.quick, web.api_users)
        self.assertEqual(self.nav.asked, ["/auth/login"])

    def test_a_corrected_address_is_asked_at_once(self):
        with socket.socket() as s:   # a port nobody listens on
            s.bind(("127.0.0.1", 0))
            self.use(f"http://127.0.0.1:{s.getsockname()[1]}")
        self.assertRaises(RuntimeError, web.api_users)
        with mock.patch.object(web, "schedule_warm"):
            web.api_env_save({"NAV_URL": self.nav.url})
        self.assertEqual(len(web.api_users()), 2)


class ImagesTest(AwayCase):
    def setUp(self):
        super().setUp()
        for when in (images._away, images._no_info):
            when["at"] = 0.0
            self.addCleanup(when.update, at=0.0)
        images._away["failed"] = 0

    def test_the_band_window_does_not_wait_for_the_biography(self):
        """/api/artist asks for it before it answers. Navidrome itself may be waiting for Last.fm – the covers come."""
        base, cfg = library.LibraryCache().get(), {**config.load_config(), "playlists": []}
        self.nav.mode, self.nav.asked[:] = "hang", []
        with mock.patch.object(navidrome, "QUICK", .3), mock.patch.object(web.CACHE, "get", lambda **k: base), \
                mock.patch.object(web, "load_config", lambda: cfg):
            for _visit in range(2):                                      # the second time it is not even asked for
                head, _headers, body = self.quick(lambda: request("GET", "/api/artist?name=Band%20A"))
                self.assertIn("200", head)
                self.assertEqual((json.loads(body)["songs"], json.loads(body)["bio"]), (2, ""))
        self.assertEqual(self.nav.asked, ["/rest/getArtistInfo2"])
        self.assertTrue(navidrome.answering())
        with mock.patch.object(navidrome.Navidrome, "cover_art", return_value=(b"x", "image/png")):
            self.assertEqual(images.get_image("al-bio", 300), (b"x", "image/png"))
        self.nav.mode = "ok"
        images._no_info["at"] -= images.AWAY
        with mock.patch.object(navidrome.Navidrome, "call", return_value={"artistInfo2": {"biography": "Four people."}}):
            self.assertEqual(images.artist_info("ar-1")["bio"], "Four people.")

    def test_no_answer_is_not_no_image(self):
        self.nav.end()
        with self.assertRaises(navidrome.NavidromeError):
            images.get_image("al-1", 300)
        head, headers, _body = request("GET", "/img/al-1?s=300")
        self.assertNotIn("max-age", headers.get("Cache-Control", ""))
        self.assertNotIn("404", head)

    def test_a_page_full_of_covers_does_not_wait_for_each(self):
        with mock.patch.object(navidrome.Navidrome, "cover_art", side_effect=navidrome.NavidromeError("slow", away=True)) as ask:
            for n in range(30):
                self.assertRaises(navidrome.NavidromeError, images.get_image, f"al-{n}", 300)
            self.assertEqual(ask.call_count, images.AWAY_AFTER)
            images._away["at"] -= 60
            self.assertRaises(navidrome.NavidromeError, images.get_image, "al-1", 300)
            self.assertEqual(ask.call_count, images.AWAY_AFTER + 1)

    def test_one_slow_image_does_not_hide_the_others(self):
        answers = [navidrome.NavidromeError("slow", away=True), (b"x", "image/png")] * 5
        with mock.patch.object(navidrome.Navidrome, "cover_art", side_effect=answers) as ask:
            for n in range(5):
                self.assertRaises(navidrome.NavidromeError, images.get_image, f"slow-{n}", 300)
                self.assertEqual(images.get_image(f"fine-{n}", 300), (b"x", "image/png"))
            self.assertEqual(ask.call_count, 10)


class ShutdownTest(unittest.TestCase):
    def test_a_question_without_an_answer_does_not_hold_up_the_end(self):
        """docker stop while a thread of a pool waits for Navidrome: Python would wait for it, up to the kill."""
        code = """
from tests.python import env
import concurrent.futures, sys, threading
import tuttiphon
from app import web

class Server:
    def serve_forever(self):
        asking = threading.Event()
        def ask():
            asking.set()
            threading.Event().wait(60)
        concurrent.futures.ThreadPoolExecutor(1).submit(ask)
        asking.wait()
        raise KeyboardInterrupt

web.serve = lambda *a, **k: Server()
sys.argv = ["tuttiphon.py", "serve", "--no-browser"]
sys.exit(tuttiphon.main())
"""
        folder = env.ROOT / "shutdown"   # its own temp folder – the end it is about leaves no time to remove it
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[2], capture_output=True, text=True,
                             timeout=30, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(folder)})
        self.assertEqual((out.returncode, out.stdout.splitlines()[-1][-10:]), (0, "Shut down."), out.stderr)


if __name__ == "__main__":
    unittest.main()

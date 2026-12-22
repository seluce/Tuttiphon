"""What people see while Navidrome is gone or does not answer (it is restarted, backed up, busy): the pages stay there,
nobody waits for minutes, nobody is told their password is wrong. A real small HTTP server on the loopback address."""
from tests.python import env  # noqa: F401  (before app.*)

import http.server
import json
import socket
import threading
import time
import unittest
from unittest import mock

from app import auth, config, images, library, navidrome, sonic, stats, web
from tests.python.factory import base_config, song
from tests.python.test_audit_server import request

PEOPLE = [{"userName": "admin", "isAdmin": True, "name": "Admin"}, {"userName": "Iris", "isAdmin": False, "name": "Iris"}]


class FakeNavidrome(http.server.ThreadingHTTPServer):
    """mode: "ok", "hang" (takes the connection and never answers) or "wrong" (wrong password)"""
    daemon_threads = True
    mode = "ok"

    def __init__(self):
        self.asked, self.release = [], threading.Event()
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def end(self):
        self.release.set()
        self.shutdown()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, data):
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?")[0]
        self.server.asked.append(path)
        if self.server.mode == "hang":
            self.server.release.wait(30)
            return
        if path == "/auth/login":
            return self.reply({"token": "t"})
        if path == "/api/user":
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
        cfg["personen"] = [{"id": "iris", "name": "Iris", "user": "Iris", "likes": {}, "dislikes": {}}]
        config.save_config(cfg)
        self.use(self.nav.url)
        self.addCleanup(config.ENV_FILE.unlink, missing_ok=True)
        self.addCleanup(env.reset_caches)
        self.addCleanup(auth.USERS_FILE.unlink, missing_ok=True)
        self.addCleanup(navidrome._sessions.clear)
        navidrome._sessions.clear()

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
        config.write_atomic(config.ENV_FILE, f"NAV_URL={url}\nNAV_ADMIN_USER=admin\nNAV_ADMIN_PASS=x\nNAV_PASS_IRIS=y\n")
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
        self.assertEqual(auth.role_of("Iris"), "user")
        self.nav.mode = "hang"
        auth._users["at"] = 0.0   # older than ten minutes
        start = time.time()
        workers = [threading.Thread(target=auth.role_of, args=("Iris",), daemon=True) for _k in range(8)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(6)
        self.assertFalse(any(w.is_alive() for w in workers), "requests wait for Navidrome")
        self.assertLess(time.time() - start, 6)
        self.assertEqual(self.quick(lambda: auth.role_of("Iris")), "user")

    def test_one_hanging_sign_in_does_not_hold_up_other_accounts(self):
        self.nav.mode = "hang"
        threading.Thread(target=lambda: self.assertRaises(Exception, navidrome.native_session, self.nav.url, "admin", "x"), daemon=True).start()
        time.sleep(.3)
        second = FakeNavidrome()
        self.addCleanup(second.end)
        self.assertEqual(len(self.quick(lambda: navidrome.native_session(second.url, "admin", "x").users())), 2)

    def test_changes_are_noticed_at_once(self):
        """Navidrome answers: an account that is gone loses its access with the next request, as before."""
        self.assertEqual(auth.role_of("Iris"), "user")
        auth._users["at"] = 0.0
        with mock.patch.dict(PEOPLE[1], userName="Someone"):
            self.assertEqual(auth.role_of("Iris"), "none")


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
        first = stats.songs_for("Iris", base)
        self.addCleanup(stats._cache.clear)
        self.addCleanup(stats._away.clear)
        stats._cache["iris"].update(checked=0, loaded=0)
        self.nav.end()
        self.assertIs(self.quick(lambda: stats.songs_for("Iris", base, old_ok=True)), first)
        self.assertRaises(ValueError, stats.songs_for, "Iris", base)
        with mock.patch.object(stats, "account_list", side_effect=AssertionError("asked again too soon")):
            self.assertIs(stats.songs_for("Iris", base, old_ok=True), first)

    def test_the_background_tries_again_soon(self):
        box, done = {}, threading.Event()

        def work():
            done.set()
            raise navidrome.NavidromeError("away")
        self.assertEqual(sonic._later(box, "Iris", work, 0), 0)
        done.wait(5)
        time.sleep(.05)
        self.assertAlmostEqual(time.time() - box["iris"][0], sonic.STARS_AGE - sonic.FAILED_AGE, delta=5)


class PasswordTest(AwayCase):
    def test_away_is_not_wrong(self):
        auth.set_current({"user": "Iris", "role": "user", "own": "iris", "persons": ["iris"], "local": False})
        self.addCleanup(auth.set_current, None)
        self.nav.mode = "wrong"
        with self.assertRaisesRegex(ValueError, "password is wrong"):
            web.api_me_password({"password": "new"})
        self.nav.end()
        with self.assertRaises(navidrome.NavidromeError) as e:   # the interface: "Navidrome cannot be reached …"
            web.api_me_password({"password": "new"})
        self.assertTrue(e.exception.away)


class ImagesTest(AwayCase):
    def setUp(self):
        super().setUp()
        images._away.update(at=0.0, failed=0)
        self.addCleanup(images._away.update, at=0.0, failed=0)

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


if __name__ == "__main__":
    unittest.main()

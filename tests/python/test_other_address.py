"""Not the service itself answers but a proxy in front of it: it leads to another address (http → https), or shows a page of
its own. What is sent there is lost – that must not count as delivered, and the test of a connection has to say so.
Real small HTTP servers on the loopback address."""
from tests.python import env  # noqa: F401  (before app.*)

import http.server
import json
import threading
import unittest
from unittest import mock

from app import auth, config, notify, web
from app.navidrome import NativeApi, Navidrome, NavidromeError
from tests.python.factory import base_config
from tests.python.test_navidrome_away import AwayCase


class Proxy(http.server.ThreadingHTTPServer):
    """`answer(path)` -> (status, headers, body) – and who asked for what."""
    daemon_threads = True

    def __init__(self, answer):
        self.answer, self.asked = answer, []
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def end(self):
        self.shutdown()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append((self.command, self.path.split("?")[0], self.headers.get("Authorization"), body))
        status, headers, out = self.server.answer(self.path)
        self.send_response(status)
        for k, v in {**headers, "Content-Length": str(len(out))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(out)

    do_POST = do_GET


def page(_path):
    return 200, {"Content-Type": "text/html"}, b"<!doctype html><title>Sign in</title>"


class ProxyCase(AwayCase):   # with a Navidrome that works: self.nav
    def proxy(self, answer):
        p = Proxy(answer)
        self.addCleanup(p.end)
        return p

    def leads_to(self, url, code):
        return self.proxy(lambda path: (code, {"Location": url + path}, b""))


class NavidromeTest(ProxyCase):
    @staticmethod
    def check(url):
        """“Test connection” with this address"""
        return web.api_env_test({"url": url, "user": "admin", "password": "x"})

    def test_an_address_that_redirects(self):
        for code in (301, 302, 307, 308):
            with self.subTest(code=code):
                got = self.check(self.leads_to(self.nav.url, code).url)
                self.assertFalse(got["ok"])
                self.assertIn(self.nav.url + " ", got["error"])          # the address to enter, without the path asked for
                self.assertNotIn("/auth/login", got["error"])

    def test_a_form_is_not_sent_on_empty(self):
        proxy = self.leads_to(self.nav.url, 301)
        with self.assertRaises(NavidromeError) as caught:
            Navidrome(proxy.url, "admin", "x").call("createPlaylist", post=True, name="x")
        self.assertIn(self.nav.url, str(caught.exception))
        self.assertNotIn("/rest/createPlaylist", self.nav.asked)

    def test_a_sign_in_page_in_front(self):
        """Only the way for music apps (/rest) leads to Navidrome."""
        for answer in (lambda path: (302, {"Location": "/sso?back=secret"}, b""), page):
            with self.subTest(answer=answer):
                proxy = self.proxy(lambda path, answer=answer: (
                    (307, {"Location": self.nav.url + path}, b"") if path.startswith("/rest/") else answer(path)))
                with self.assertRaises(NavidromeError) as caught:
                    NativeApi(proxy.url, "admin", "x")
                self.assertIn("another page", str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))
                self.assertFalse(self.check(proxy.url)["ok"])

    def test_the_right_address(self):
        self.assertTrue(self.check(self.nav.url)["ok"])
        self.assertIn("/auth/login", self.nav.asked)

    def test_a_password_alone_costs_no_sign_in(self):
        """People's passwords are checked without an address – Navidrome limits the sign-ins to its own API."""
        self.assertTrue(web.api_env_test({"user": "Anna", "password": "y"})["ok"])
        self.assertNotIn("/auth/login", self.nav.asked)

    def test_too_many_sign_ins_say_nothing_about_the_address(self):
        with mock.patch.object(web, "NativeApi", side_effect=NavidromeError("HTTP 429", code=429)):
            self.assertTrue(self.check(self.nav.url)["ok"])
            self.assertTrue(self.admin("Anna")["ok"])                    # nor about the account

    def admin(self, user):
        """“Test connection” with the admin access"""
        return web.api_env_test({"url": self.nav.url, "user": user, "password": "x", "admin": True})

    def test_the_admin_access_needs_an_administrator(self):
        """Everyone may ping – scans, accounts and the owners of playlists only work for an administrator."""
        got = self.admin("Anna")
        self.assertFalse(got["ok"])
        self.assertEqual(got["error"], "The account “Anna” is not an administrator in Navidrome.")
        self.assertTrue(self.admin("admin")["ok"])

    def test_the_status_knows_it_without_asking_every_time(self):
        """An access set in docker-compose.yaml is never tested in the interface."""
        self.addCleanup(web._admin_access.update, {"of": None, "at": 0.0, "is": None})
        auth.set_current({"user": "root", "role": "admin", "own": None, "persons": [], "local": True})
        self.addCleanup(auth.set_current, None)
        for user, yes in (("Anna", False), ("admin", True)):
            with self.subTest(user), mock.patch.object(web, "load_env", lambda user=user: {
                    "NAV_URL": self.nav.url, "NAV_ADMIN_USER": user, "NAV_ADMIN_PASS": "x"}):
                self.nav.asked.clear()
                for _ in range(3):
                    got = web.api_status()["navidrome"]
                    self.assertEqual((got["ok"], got["admin"]), (True, yes))
                self.assertEqual(self.nav.asked.count("/api/user"), 1)


class NtfyTest(ProxyCase):
    def setUp(self):
        super().setUp()
        notify.SENT_FILE.unlink(missing_ok=True)
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)

    def cfg(self, server):
        cfg = base_config()
        cfg["settings"]["notify"] = {"enabled": True, "server": server, "topic": "tuttiphon-test"}
        return cfg

    def test_a_redirect_is_not_delivered(self):
        ntfy = self.proxy(page)                                          # GET / shows ntfy's web page
        for code in (301, 302, 303, 308):
            with self.subTest(code=code):
                cfg = self.cfg(self.leads_to(ntfy.url, code).url)
                self.assertFalse(notify.once("run|1", lambda: notify.send("tuttiphon-test", "Title", "Text", cfg=cfg)))
                self.assertFalse(notify.SENT_FILE.exists())              # tried again the next time
                got = notify.test(cfg=cfg)
                self.assertEqual((got["ok"], ntfy.url in got["error"]), (False, True))
                self.assertNotIn(ntfy.url, notify.test("own-topic", cfg, fallback=False)["error"])   # not for users
        self.assertEqual(ntfy.asked, [])
        cfg = self.cfg(ntfy.url)
        self.assertTrue(notify.send("tuttiphon-test", "Title", "Text", cfg=cfg))
        self.assertEqual(json.loads(ntfy.asked[0][3])["message"], "Text")

    def test_the_token_is_only_sent_over_https(self):
        ntfy = self.proxy(lambda _path: (403, {}, b'{"code": 40301}'))
        cfg = self.cfg(ntfy.url)
        self.assertNotIn("https", notify.test(cfg=cfg)["error"])
        config.save_env({"NTFY_TOKEN": "tk_test"})
        env.reset_caches()
        self.assertIn("https", notify.test(cfg=cfg)["error"])
        self.assertEqual([asked[2] for asked in ntfy.asked], [None, None])


if __name__ == "__main__":
    unittest.main()

"""A sign-in renews itself while Tuttiphon is used (auth.renew_token, web.Handler): signed out is only who was away for
90 days. It stays the same session – signing out ends it everywhere, also for older copies of the cookie."""
from tests.python import env  # noqa: F401  (before app.*)

import json
import re
import threading
import unittest
from unittest import mock

from app import auth, config, web
from tests.python.factory import base_config
from tests.python.test_audit_server import request

DAY = 86400
NOW = 1_800_000_000
USERS = [{"name": "Jonas", "admin": False, "fullName": "Jonas"}, {"name": "niklas", "admin": True, "fullName": "Niklas"}]


class Clock:
    """The time as auth.py sees it."""

    def __init__(self, test):
        self.now = NOW
        patch = mock.patch.object(auth.time, "time", lambda: self.now)
        patch.start()
        test.addCleanup(patch.stop)

    def later(self, days):
        self.now += int(days * DAY)


def sessions():
    return json.loads(auth.SESSIONS_FILE.read_text())


class RenewTokenTest(unittest.TestCase):
    def setUp(self):
        auth.SESSIONS_FILE.unlink(missing_ok=True)
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.addCleanup(auth.SESSIONS_FILE.unlink, missing_ok=True)
        self.clock = Clock(self)

    def test_used_every_week_it_never_ends(self):
        token = auth.make_token("Jonas")
        for _week in range(60):
            self.clock.later(7)
            self.assertEqual(auth.read_token(token), "Jonas")
            token = auth.renew_token(token)
        self.assertEqual(len(sessions()), 1)   # one sign-in, one session

    def test_away_for_90_days_it_ends(self):
        token = auth.make_token("Jonas")
        self.clock.later(60)
        token = auth.renew_token(token)
        self.clock.later(89)
        self.assertEqual(auth.read_token(token), "Jonas")
        self.clock.later(2)
        self.assertIsNone(auth.read_token(token))
        self.assertIsNone(auth.renew_token(token))

    def test_at_most_once_a_day(self):
        token = auth.make_token("Jonas")
        before = auth.SESSIONS_FILE.read_text()
        self.clock.later(0.9)
        with mock.patch.object(auth, "write_atomic") as write:
            self.assertIsNone(auth.renew_token(token))
        write.assert_not_called()
        self.assertEqual(auth.SESSIONS_FILE.read_text(), before)

    def test_requests_at_the_same_time_get_the_same_cookie(self):
        token = auth.make_token("Jonas")
        self.clock.later(5)
        got, real = [], auth.write_atomic
        with mock.patch.object(auth, "write_atomic", side_effect=real) as write:
            threads = [threading.Thread(target=lambda: got.append(auth.renew_token(token))) for _i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(got), 12)
        self.assertEqual(len(set(got)), 1)
        self.assertEqual(auth.read_token(got[0]), "Jonas")
        self.assertEqual(write.call_count, 1)

    def test_signing_out_ends_the_old_cookie_too(self):
        old = auth.make_token("Jonas")
        self.clock.later(5)
        new = auth.renew_token(old)
        self.assertEqual(auth.read_token(old), "Jonas")   # still on its way in another request
        auth.end_session(new)
        for token in (old, new):
            self.assertIsNone(auth.read_token(token))
            self.assertIsNone(auth.renew_token(token))

    def test_new_administrator_password_still_ends_it(self):
        with mock.patch.object(auth.localadmin, "identity", return_value="first"):
            token = auth.make_token(auth.NOTFALL)
            self.clock.later(5)
            token = auth.renew_token(token)
            self.assertEqual(auth.read_token(token), auth.NOTFALL)
        with mock.patch.object(auth.localadmin, "identity", return_value="second"):
            self.assertIsNone(auth.read_token(token))
            self.clock.later(5)
            self.assertIsNone(auth.renew_token(token))

    def test_file_trouble_changes_nothing(self):
        """Not readable, damaged, not writable: the sign-in stays as it is, the next request tries again."""
        token = auth.make_token("Jonas")
        other = auth.make_token("niklas")
        self.clock.later(5)
        secret = auth._secret()
        for name in ("read_text", "write_atomic"):
            with mock.patch.object(auth, name, side_effect=PermissionError(13, "Permission denied")), \
                    mock.patch.object(auth, "_secret", return_value=secret):
                self.assertIsNone(auth.renew_token(token), name)
            self.assertEqual(auth.read_token(token), "Jonas")
        good = auth.SESSIONS_FILE.read_text()
        auth.SESSIONS_FILE.write_text(good[:-9])
        self.assertIsNone(auth.renew_token(token))
        self.assertEqual(auth.SESSIONS_FILE.read_text(), good[:-9])   # not set aside: that would sign everyone out
        auth.SESSIONS_FILE.write_text(good)
        self.assertIsNotNone(auth.renew_token(token))
        self.assertEqual(auth.read_token(other), "niklas")

    def test_forged_tokens(self):
        token = auth.make_token("Jonas")
        self.clock.later(5)
        for bad in (token + "x", "a.b", "", None):
            self.assertIsNone(auth.renew_token(bad))


class CookieTest(unittest.TestCase):
    def setUp(self):
        auth.SESSIONS_FILE.unlink(missing_ok=True)
        config._write(base_config())
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.addCleanup(auth.SESSIONS_FILE.unlink, missing_ok=True)
        for patch in (mock.patch.object(web.Handler, "_admin", return_value=True),
                      mock.patch.object(auth, "navidrome_users", return_value=USERS)):
            patch.start()
            self.addCleanup(patch.stop)
        self.clock = Clock(self)

    def get(self, path, token, method="GET", **headers):
        return request(method, path, headers={"Cookie": f"tuttiphon={token}", **headers})

    def test_the_answer_brings_the_new_cookie(self):
        token = auth.make_token("Jonas")
        self.assertNotIn("set-cookie", self.get("/api/me", token)[1])
        self.clock.later(30)
        status, headers, body = self.get("/api/me", token)
        self.assertIn("200", status)
        self.assertEqual(json.loads(body)["user"], "Jonas")
        cookie = headers["set-cookie"]
        new = re.match(r"tuttiphon=([^;]+);", cookie).group(1)
        self.assertNotEqual(new, token)
        for part in ("Path=/", f"Max-Age={90 * DAY}", "HttpOnly", "SameSite=Lax"):
            self.assertIn(part, cookie)
        self.assertNotIn("Secure", cookie)
        self.assertNotIn("set-cookie", self.get("/api/me", new)[1])
        self.clock.later(80)   # 110 days after signing in
        self.assertIn("200", self.get("/api/me", new)[0])

    def test_via_https_it_stays_secure(self):
        token = auth.make_token("Jonas")
        self.clock.later(30)
        with mock.patch.object(web.Handler, "_client", return_value=("10.0.0.5", True)):
            self.assertIn("; Secure", self.get("/api/me", token)[1]["set-cookie"])

    def test_nothing_that_caches_may_keep_it(self):
        """Pictures and pages may lie in a proxy's cache – the cookie only comes with answers that are never stored."""
        token = auth.make_token("Jonas")
        self.clock.later(30)
        for path in ("/", "/img/al-1", "/favicon.svg"):
            with mock.patch.object(web.Handler, "_image", lambda h, p, q: h._send(b"x", "image/jpeg")):
                self.assertNotIn("set-cookie", self.get(path, token)[1], path)
        self.assertEqual(self.get("/api/me", token)[1]["cache-control"], "no-store")

    def test_signing_out_wins(self):
        token = auth.make_token("Jonas")
        self.clock.later(30)
        self.assertIn("Max-Age=0", self.get("/api/logout", token, "POST")[1]["set-cookie"])
        status, headers, _body = self.get("/api/me", token)
        self.assertIn("401", status)
        self.assertNotIn("set-cookie", headers)

    def test_no_access_no_new_cookie(self):
        token = auth.make_token("Jonas")
        self.clock.later(30)
        config.update_config(lambda cfg: cfg.setdefault("accounts", {}).update(jonas={"role": "none"}))
        env.reset_caches()
        status, headers, _body = self.get("/api/me", token)
        self.assertIn("401", status)
        self.assertNotIn("set-cookie", headers)


if __name__ == "__main__":
    unittest.main()

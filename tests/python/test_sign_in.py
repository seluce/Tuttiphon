"""POST /api/login with an unusual password or an odd user name: a correct password always gets in, whatever happens to
the copy kept for statistics and stars – and it never shows up in the server log."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import io
import json
import unittest
from unittest import mock

from app import auth, config, localadmin, navidrome, web
from tests.python.factory import base_config
from tests.python.test_audit_server import request, save


class SignInTest(unittest.TestCase):
    """POST /api/login with a Navidrome that accepts the password."""
    PASSWORD = "a\u00a0b\u200dc-geheim"

    def setUp(self):
        save(base_config())
        config.write_atomic(config.ENV_FILE, "NAV_URL=http://nav.test\nNAV_ADMIN_USER=root\nNAV_ADMIN_PASS=x\n")
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.addCleanup(config.ENV_FILE.unlink, missing_ok=True)
        self.addCleanup(auth.SESSIONS_FILE.unlink, missing_ok=True)
        self.addCleanup(auth.PASSWORDS_FILE.unlink, missing_ok=True)
        self.addCleanup(web._login_fails.clear)
        web._login_fails.clear()
        self.out = io.StringIO()
        for p in (mock.patch.object(navidrome.Navidrome, "ping", lambda nav, timeout=60: {}),
                  mock.patch.object(auth, "navidrome_users", lambda force=False: [{"name": "Jonas", "admin": False}]),
                  mock.patch.object(web.Handler, "_admin", lambda h: True), mock.patch.object(web.time, "sleep"),
                  contextlib.redirect_stdout(self.out)):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def sign_in(self, **body):
        head, headers, _content = request("POST", "/api/login", json.dumps(body).encode())
        return int(head.split()[1]), headers.get("set-cookie", "")

    def test_a_password_with_invisible_characters_is_remembered(self):
        status, cookie = self.sign_in(username="jonas", password=self.PASSWORD, remember=True)
        self.assertEqual(status, 200)
        self.assertIn("tuttiphon=", cookie)
        self.assertEqual(config.user_password(config.load_env(), "Jonas"), self.PASSWORD)

    def test_a_password_that_cannot_be_stored_does_not_stop_the_sign_in(self):
        real = config.write_atomic

        def full(path, data, mode=None):
            if path == config.ENV_FILE:
                raise OSError(28, "No space left on device")
            return real(path, data, mode)
        with mock.patch.object(config, "write_atomic", full):
            self.assertEqual(self.sign_in(username="jonas", password="geheim-1", remember=True)[0], 200)
        self.assertEqual(self.sign_in(username="jonas", password="geheim-2\u2028", remember=True)[0], 200)   # ends a line in .env
        self.assertIsNone(config.user_password(config.load_env(), "Jonas"))
        self.assertEqual(self.out.getvalue().count("could not be stored"), 2)
        self.assertNotIn("geheim", self.out.getvalue())

    def test_a_user_name_that_is_not_text(self):
        for name in (["x"], {"a": 1}, 5, True):
            self.assertEqual(self.sign_in(username=name, password="x")[0], 400, name)
        self.assertEqual(self.out.getvalue(), "")
        with mock.patch.object(localadmin, "check", lambda pw: False):
            self.assertEqual(self.sign_in(username=None, password="x")[0], 401)   # the local administrator


if __name__ == "__main__":
    unittest.main()

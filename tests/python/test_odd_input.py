"""What a hand-made request or an odd file name can do: the answer is an error for the one who sent it – never a server
that no longer works for everyone."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import datetime as dt
import io
import json
import os
import sys
import unittest
from unittest import mock

import tuttiphon
from app import auth, config, langzeit, web
from app.library import Library
from tests.python.factory import base_config, song
from tests.python.test_audit_server import NOBODY, request, save

JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}
OMA = {"user": "oma", "role": "user", "own": "oma", "persons": ["oma"], "local": False}
ADMIN = {"user": auth.NOTFALL, "role": "admin", "own": None, "persons": [], "local": True}
MINE = {"id": "b", "person": "jonas", "welt": "kinder", "stil": "*", "status": "aktiv"}


def nested(depth):
    out = []
    for _n in range(depth):
        out = [out]
    return out


class RequestCase(unittest.TestCase):
    """Requests through web.Handler as one of the accounts, without a network."""

    def setUp(self):
        cfg = base_config()
        cfg["playlists"] = [{**MINE, "id": "a"}]
        save(cfg)
        self.lib = Library([song("s1"), song("s2", artist="Band B")], ratings_exact=False)
        self.out = io.StringIO()
        for p in (mock.patch.object(web.CACHE, "get", lambda **_kw: self.lib), mock.patch.object(web.AUTO, "schedule"),
                  mock.patch.object(web, "schedule_warm"), mock.patch.object(web.images, "artist_info", lambda aid: {}),
                  mock.patch.object(web.Handler, "_admin", lambda h: True), contextlib.redirect_stdout(self.out),
                  mock.patch.object(web.playlists, "native_api", side_effect=web.NavidromeError("offline"))):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        web._memo.clear()
        self.addCleanup(web._memo.clear)
        self.addCleanup(auth.set_current, NOBODY)
        self.addCleanup(save, base_config())

    def ask(self, m, method, path, body=None):
        """-> (status code, answer)"""
        with mock.patch.object(web.Handler, "_session_user", lambda h: m["user"]), \
                mock.patch.object(auth, "me", lambda user, cfg=None: m), mock.patch.object(auth, "renew_token", lambda t: None):
            head, _h, content = request(method, path, json.dumps(body).encode() if body is not None else b"")
        return int(head.split()[1]), json.loads(content)

    def save_playlist(self, m=JONAS, **fields):
        return self.ask(m, "PUT", "/api/config", {"changes": {"playlists": {"items": [{"item": {**MINE, **fields}}]}}})


class SavingTest(RequestCase):
    def test_changes_have_an_address_of_their_own(self):
        """A page of this version may still be open when the server is back at 2.6.0: that one does not know the address and
        answers 404. On /api/config it would take {"changes"} for a configuration without playlists – and delete them all."""
        config.update_config(lambda cfg: cfg["playlists"].append({**MINE, "id": "f", "person": "familie"}))
        change = {"playlists": {"items": [{"item": {**MINE, "id": "a", "status": "pausiert"}, "fields": {"status": True}}], "deleted": []}}
        self.assertEqual(self.ask(JONAS, "PUT", "/api/config/changes", {"changes": change}), (200, {"ok": True}))
        states = {p["id"]: p["status"] for p in config.load_config()["playlists"]}
        self.assertEqual(states, {"a": "pausiert", "f": "aktiv"})
        self.assertEqual(self.ask(JONAS, "PUT", "/api/config", {"something": "else"})[0], 200)   # no list: nothing deleted
        self.assertEqual({p["id"]: p["status"] for p in config.load_config()["playlists"]}, states)

    def test_a_deeply_nested_value_is_refused(self):
        before = config.CONFIG_FILE.read_bytes()
        for value in (nested(500), nested(60), {"x": nested(700)}):
            for m in (JONAS, ADMIN):
                self.assertEqual(self.save_playlist(m, unknown=value)[0], 400)
                self.assertEqual(self.save_playlist(m, type="mix", mix={"size": 20, "x": value})[0], 400)
        self.assertEqual(config.CONFIG_FILE.read_bytes(), before)
        env.reset_caches()   # as after a restart
        config.load_config()
        self.assertEqual(self.ask(OMA, "GET", "/api/config")[0], 200)

    def test_an_ordinary_mix_is_saved(self):
        like = [{"id": "s1", "title": "Lied", "artist": "Band A"}]
        status, answer = self.save_playlist(type="mix", mix={"size": 20, "every": "day"}, examples={"like": like},
                                            sound={"energy": [0.1, 0.5]}, excludeArtists=["Band X"])
        self.assertEqual((status, answer), (200, {"ok": True}))
        self.assertEqual(config.load_config()["playlists"][-1]["examples"], {"like": like})

    def test_one_account_cannot_fill_the_configuration(self):
        before = config.CONFIG_FILE.read_bytes()
        with mock.patch.object(auth, "MAX_USER_SIZE", 5000):
            self.assertEqual(self.save_playlist(unknown=[[]] * 3000)[0], 400)
            change = {"dismissed": {"add": ["x" * 6000]}}
            self.assertEqual(self.ask(JONAS, "PUT", "/api/config", {"changes": change})[0], 400)
            self.assertEqual(config.CONFIG_FILE.read_bytes(), before)
            self.assertEqual(self.save_playlist(ADMIN, unknown=[[]] * 3000)[0], 200)   # there already …
            self.assertEqual(self.ask(JONAS, "PUT", "/api/config", {"changes": {"playlists": {"deleted": ["a"]}}})[0], 200)   # … less works

    def test_a_missing_list_does_not_break_pages_of_others(self):
        self.assertEqual(self.save_playlist(addArtists=None, excludeArtists=None, excludeTitles=None)[0], 200)
        person = {"item": {"id": "jonas", "prefix": None, "likes": None, "dislikes": None},
                  "fields": {"prefix": True, "likes": True, "dislikes": True}}
        self.assertEqual(self.ask(JONAS, "PUT", "/api/config", {"changes": {"personen": {"items": [person]}}})[0], 200)
        for path in ("/api/inbox", "/api/playlists", "/api/suggestions", "/api/artist?name=Band%20A"):
            for m in (ADMIN, OMA):
                status, answer = self.ask(m, "GET", path)
                self.assertEqual(status, 200, (path, answer))
        self.assertNotIn("Error at", self.out.getvalue())

    def test_a_wrong_day_in_the_trash_does_not_stop_the_maintenance(self):
        old = (dt.date.today() - dt.timedelta(days=90)).isoformat()
        cfg = config.load_config()
        cfg["playlists"].append({**MINE, "id": "alt", "person": "oma", "status": "papierkorb", "deletedAt": old})
        save(cfg)
        self.assertEqual(self.save_playlist(status="papierkorb", deletedAt={"x": 1})[0], 200)
        self.assertEqual(len(langzeit.expire_trash(dt.date.today())), 1)
        left = {p["id"]: p for p in config.load_config()["playlists"]}
        self.assertNotIn("alt", left)
        self.assertEqual(left["b"]["deletedAt"], dt.date.today().isoformat())
        cfg = config.load_config()   # saved like this before the check
        cfg["playlists"][-1]["deletedAt"] = {"x": 1}
        save(cfg)
        self.assertEqual(langzeit.expire_trash(dt.date.today()), [])

    def test_wrong_types_are_an_error_400(self):
        for fields in ({"person": ["jonas"]}, {"person": {"x": 1}}, {"stil": []}, {"welt": {"x": 1}}, {"id": ["b"]},
                       {"type": ["mix"]}):
            self.assertEqual(self.save_playlist(**fields)[0], 400, fields)
        self.assertNotIn("Error at", self.out.getvalue())


class AnswerTest(RequestCase):
    def test_a_file_name_that_is_not_utf8(self):
        name = os.fsdecode(b"K\xe4fer.flac")
        with mock.patch.object(web.RUNNER, "lines", []):
            web.RUNNER.log(f"Converted: {name}")
            web.RUNNER.log("The next line")
            status, answer = self.ask(ADMIN, "GET", "/api/task?since=0")
        self.assertEqual(status, 200)
        self.assertTrue(any("K?fer.flac" in x["text"] for x in answer["lines"]), answer["lines"])
        self.assertTrue(any("The next line" in x["text"] for x in answer["lines"]))

    def test_such_a_name_does_not_end_the_program(self):
        # outside the container the console takes valid UTF-8 only – a run that names the file must not fail because of it
        console = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="strict")
        with mock.patch.object(sys, "stdout", console), mock.patch.object(sys, "argv", ["tuttiphon.py", "run"]), \
                mock.patch.object(config, "ensure_dirs", lambda: os.fsdecode(b"K\xe4fer.flac")):
            self.assertEqual(tuttiphon.main(), 2)
        self.assertIn(b"K?fer.flac", console.buffer.getvalue())


if __name__ == "__main__":
    unittest.main()

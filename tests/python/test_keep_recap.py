"""Keeping a recap as a fixed playlist: it ends up in the person's account or not at all, once per person – whoever else has
one of the same name."""
from tests.python import env  # noqa: F401  (before app.*)

import threading
import unittest
from unittest import mock

from app import auth, config, playlists, rueckblick, web
from app.navidrome import NavidromeError
from app.rules import Library
from tests.python.factory import base_config, song


class FakeNavidrome:
    """createPlaylist gives a playlist to the administrator, who then hands it on."""

    def __init__(self, accounts):
        self.accounts, self.lists, self.fails, self.together = accounts, [], None, None

    def answer(self, what):
        if self.fails == what:
            self.fails = None
            raise NavidromeError("Navidrome cannot be reached right now")

    def call(self, endpoint, /, post=False, **params):
        self.answer(endpoint)
        if self.together:   # two at once: the other one comes this far too – unless it waits for its turn
            try:
                self.together.wait(0.1)
            except threading.BrokenBarrierError:
                pass
        self.lists.append({"id": f"n{len(self.lists)}", "name": params["name"], "ownerName": "root", "songs": params["songId"]})
        return {"playlist": self.lists[-1]}

    def users(self, timeout=None):
        self.answer("users")
        return [{"userName": u, "id": f"id-{u}"} for u in self.accounts]

    def playlists(self, timeout=None):
        self.answer("playlists")
        return [dict(p) for p in self.lists]

    def update_playlist(self, pid, fields):
        self.answer("update")
        next(p for p in self.lists if p["id"] == pid).update(ownerName=fields.get("ownerId", "id-root")[3:], public=fields["public"])

    def delete_playlist(self, pid):
        self.lists = [p for p in self.lists if p["id"] != pid]


class KeepRecapTest(unittest.TestCase):
    def setUp(self):
        cfg = base_config()
        cfg["personen"] = [{**p, "prefix": ""} for p in cfg["personen"]]   # nobody's name in front
        config.save_config(cfg)
        self.addCleanup(lambda: config.save_config(base_config()))
        self.account = {p["id"]: p["user"] for p in cfg["personen"]}
        self.nav = FakeNavidrome(["root", self.account["jonas"].upper(), self.account["niklas"]])
        lib = Library([song(f"s{k}") for k in range(5)])
        for target, name, new in ((playlists, "Navidrome", lambda *a: self.nav), (playlists, "native_api", lambda *a: self.nav),
                                  (web.CACHE, "get", lambda **k: lib), (web, "load_env", lambda: {"NAV_URL": "http://nav", "NAV_ADMIN_USER": "Root"}),
                                  (rueckblick, "plays_between", lambda *a: ({"s1": 3, "s2": 5}, {}, {})),
                                  (web, "_own_person", lambda *a, **k: None)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(auth.set_current, None)

    def keep(self, person):
        try:
            return web.api_rueckblick_keep({"person": person, "kind": "jahr", "year": 2025})["count"]
        except (NavidromeError, ValueError) as e:
            return str(e)

    def owners(self):
        return sorted(p["ownerName"].lower() for p in self.nav.lists)

    def test_navidrome_goes_away_in_between(self):
        for step in ("users", "playlists", "createPlaylist", "update"):
            with self.subTest(step):
                self.nav.lists, self.nav.fails = [], step
                self.assertIn("cannot be reached", self.keep("jonas"))
                self.assertEqual(self.nav.lists, [])
                self.assertEqual((self.keep("jonas"), self.owners()), (2, [self.account["jonas"].lower()]))

    def test_once_per_person(self):
        self.assertEqual((self.keep("jonas"), self.keep("niklas")), (2, 2))
        self.assertIn("already exists", self.keep("jonas"))
        self.assertEqual(self.owners(), sorted(self.account[p].lower() for p in ("jonas", "niklas")))
        self.assertEqual(self.nav.lists[0]["songs"], ["s2", "s1"])   # played most first

    def test_an_account_navidrome_does_not_know(self):
        """Then it lies in the administrator's – once as well."""
        self.nav.accounts = ["root"]
        self.assertEqual(self.keep("jonas"), 2)
        self.assertIn("already exists", self.keep("jonas"))
        self.assertEqual(self.owners(), ["root"])

    def test_two_devices_at_once(self):
        self.nav.together, got = threading.Barrier(2), []
        both = [threading.Thread(target=lambda: got.append(self.keep("jonas"))) for _ in range(2)]
        for t in both:
            t.start()
        for t in both:
            t.join(5)
        self.assertEqual((len(self.nav.lists), sum(x == 2 for x in got)), (1, 1))


if __name__ == "__main__":
    unittest.main()

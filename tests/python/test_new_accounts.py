"""People who come later: a first run before the first person, and the stars of an account that has just joined – before its
first playlists are written. Temp folders; Navidrome and Deezer are fakes (StarsCase), the runs are real."""
from tests.python import env  # noqa: F401  (before app.*)

import json
from pathlib import Path
from unittest import mock

from app import auth, config, deezer, mixer, tasks, web
from tests.python.factory import base_config
from tests.python.test_deezer_away import StarsCase


class NoPeopleTest(StarsCase):
    """The assistant's first run comes before the first person signs in."""

    def setUp(self):
        super().setUp()
        self.services.search = {"a": 700000}
        self.cfg["settings"]["deezer"]["users"] = None
        self.people, self.cfg["personen"] = self.cfg["personen"][:1], []

    def test_the_ranks_are_saved_and_the_stars_follow(self):
        self.assertEqual(self.rate()["found"], 1)
        self.assertEqual(self.entries()["a"]["s"], 4)
        self.assertTrue(any("no people yet" in x for x in self.lines))
        self.cfg["personen"] = [{**self.people[0], "user": "anna"}]
        self.services.asked.clear()
        self.rate()
        self.assertEqual((self.stars["anna"], self.services.asked), ({"a": 4}, []))

    def test_turned_off_for_everyone_is_no_error(self):
        self.cfg["personen"] = [{**self.people[0], "user": "anna"}]
        self.cfg["settings"]["deezer"]["users"] = []
        self.assertEqual((self.rate()["found"], self.stars["anna"]), (1, {}))
        self.assertTrue(any("No account gets stars" in x for x in self.lines))
        self.assertFalse(any("no people yet" in x for x in self.lines))
        self.cfg["settings"]["deezer"]["users"] = ["oma"]
        self.assertRaisesRegex(RuntimeError, "passwords are missing", self.rate)


class NewAccountTest(StarsCase):
    ACCOUNTS = ("anna", "ben")
    SONGS = ("a", "b")
    ALL = {"a": 4, "b": 4}

    def setUp(self):
        super().setUp()
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.addCleanup(config.save_config, base_config())
        self.addCleanup(lambda: config.ENV_FILE.unlink(missing_ok=True))
        self.person = {**base_config()["personen"][0], "id": "ben", "name": "Ben", "user": "ben"}
        self.person.pop("family", None)
        self.save(settings={"deezer": {"rate": 15, "topBoost": False}})
        config.save_env({"NAV_URL": "http://nav.test", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x", "NAV_PASS_ANNA": "x"})
        self.services.search = {"a": 700000, "b": 700000}
        self.known(**{sid: {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}} for sid in self.SONGS})
        self.stars["anna"] = dict(self.ALL)
        self.runner, self.seen, self.auto = tasks.TaskRunner(), [], mock.Mock()

        def step(name):
            def go(ctx, **_):
                self.seen.append((name, dict(self.stars["ben"])))
                return True
            return go
        for name in ("playlists", "scan"):
            setattr(self.runner, f"_step_{name}", step(name))
        self.runner._langzeit = lambda opts: None
        nothing = {"due": False, "created": set(), "first": False, "apply": False}
        web._new_accounts.update(nothing)
        self.addCleanup(web._new_accounts.update, nothing)
        self.addCleanup(mixer.MIX_STATE.unlink, missing_ok=True)
        mixer.MIX_STATE.write_text(json.dumps({"mix": {"day": "2026-12-21", "key": "k", "ids": ["a"]}}))
        auth.set_current({"user": "root", "role": "admin", "own": None, "persons": [], "local": True})
        self.addCleanup(auth.set_current, None)
        for p in (mock.patch.object(web, "RUNNER", self.runner), mock.patch.object(web, "AUTO", self.auto),
                  mock.patch.object(web, "schedule_warm"), mock.patch.object(web, "Navidrome"),
                  mock.patch.object(web.CACHE, "invalidate"), mock.patch("app.notify.after_run")):
            p.start()
            self.addCleanup(p.stop)

    def save(self, *people, settings=None):
        cfg = config.load_config() if config.CONFIG_FILE.exists() and not settings else base_config()
        anna = {**self.person, "id": "anna", "name": "Anna", "user": "anna"}
        cfg["personen"], cfg["playlists"] = [anna, *people], []
        cfg["settings"].update(settings or {})
        if settings:
            config.save_config(cfg)
        else:
            web.api_save_config(cfg)

    def ran(self):
        """-> the steps of the run that has started, None without one"""
        if not self.runner.thread:
            return None
        self.runner.thread.join(10)
        self.runner.thread = None
        return self.runner.steps

    def test_a_new_person_has_stars_before_the_playlists_are_written(self):
        config.save_env({"NAV_PASS_BEN": "x"})               # stored when signing in
        self.save(self.person)
        self.assertEqual(self.ran(), ["deezer", "playlists", "scan"])
        self.assertEqual(self.seen, [("playlists", self.ALL), ("scan", self.ALL)])
        self.assertEqual(self.services.asked, [])
        self.save({**self.person, "name": "Benno"})          # a change is no new person
        self.assertIsNone(self.ran())
        self.assertIn("mix", mixer._load_state())            # the others' mixes stay as they are

    def test_the_password_comes_later(self):
        for how in (lambda: web.api_env_save({"NAV_PASS_BEN": "x"}), lambda: self.own_password("x")):
            with self.subTest(how):
                config.save_env({"NAV_PASS_BEN": None})
                self.known(**{sid: {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}} for sid in self.SONGS})
                self.save()
                self.save(self.person)
                self.assertIsNone(self.ran())
                how()
                self.assertEqual(self.ran(), ["deezer", "playlists", "scan"])
                self.assertEqual(self.stars["ben"], self.ALL)
                how()
                self.assertIsNone(self.ran())

    def own_password(self, password):
        auth.set_current({"user": "ben", "role": "user", "own": "ben", "persons": ["ben"]})
        web.api_me_password({"password": password})
        auth.set_current({"user": "root", "role": "admin", "own": None, "persons": [], "local": True})

    def test_signing_in_for_the_first_time(self):
        handler = web.Handler.__new__(web.Handler)
        handler._body = lambda: {"username": "ben", "password": "x"}
        handler._client = lambda: ("127.0.0.1", False)
        handler._session_cookie = lambda user, https: ""
        handler._json = lambda *a, **k: None
        self.save(self.person)
        with mock.patch.object(auth, "Navidrome"), mock.patch.object(auth, "navidrome_users", lambda **k: [{"name": "ben", "admin": False}]):
            handler._login()
            self.assertEqual(self.ran(), ["deezer", "playlists", "scan"])
            handler._login()
            self.assertIsNone(self.ran())

    def test_without_ranks_the_library_comes_first(self):
        """No first run so far: that takes a while, so others may apply their changes in between – and afterwards."""
        deezer.STATE_FILE.unlink()
        config.save_env({"NAV_PASS_BEN": "x"})
        self.save(self.person)
        self.assertEqual(self.ran(), ["deezer"])
        self.auto.schedule.reset_mock()
        self.assertEqual(self.stars["ben"], self.ALL)
        self.assertIn("mix", mixer._load_state())
        web._stars_now()                                     # the schedule
        self.auto.schedule.assert_called_once_with()
        self.assertIsNone(self.ran())
        self.assertEqual(mixer._load_state(), {})            # written with the few stars there were by then: chosen anew

    def test_another_one_joins_while_the_library_is_rated(self):
        """The playlists written after that one's stars are chosen anew as well."""
        deezer.STATE_FILE.unlink()
        self.save()
        config.save_env({"NAV_PASS_BEN": "x"})
        web.stars_for_new_accounts()                         # Anna's run
        self.assertEqual(self.ran(), ["deezer"])
        with mock.patch.object(self.runner, "busy", lambda: True):
            self.save(self.person)
        self.runner._step_playlists = lambda ctx, **_: self.seen.append(mixer._load_state()) or True
        web._stars_now()
        self.assertEqual((self.ran(), self.seen[0], self.stars["ben"]), (["deezer", "playlists", "scan"], {}, self.ALL))

    def test_an_account_created_again(self):
        """Removed in Navidrome and set up anew under its name: the stars noted for it were the earlier one's."""
        def noted():
            self.known(**{sid: {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4, "ben": 4}} for sid in self.SONGS})
            self.stars.update(anna={"a": 4}, ben={})         # Anna took one of hers away
        config.save_env({"NAV_PASS_BEN": "x"})
        self.save(self.person)
        self.assertIsNotNone(self.ran())
        noted()
        web.stars_for_new_accounts()
        self.assertIsNone(self.ran())                        # nothing speaks for a new account …
        web.stars_for_new_accounts(created="ben")            # … but the one who has just created it knows
        self.assertEqual(self.ran(), ["deezer", "playlists", "scan"])
        self.assertEqual((self.stars["ben"], self.stars["anna"]), (self.ALL, {"a": 4}))
        noted()
        deezer.run(config.load_env(), log=lambda *_: None, cfg=config.load_config())   # any other run notices it, too
        self.assertEqual((self.stars["ben"], self.stars["anna"]), (self.ALL, {"a": 4}))

    def test_while_something_is_running(self):
        config.save_env({"NAV_PASS_BEN": "x"})
        with mock.patch.object(self.runner, "busy", lambda: True):
            self.save(self.person)
            web._stars_now()
            self.assertIsNone(self.ran())
        self.auto.schedule.reset_mock()
        for steps in (["deezer", "playlists", "scan"], None):     # once, and nothing on top
            web._stars_now()
            self.assertEqual(self.ran(), steps)
        self.auto.schedule.assert_not_called()

    def test_the_running_run_did_it_after_writing_the_playlists(self):
        config.save_env({"NAV_PASS_BEN": "x"})
        with mock.patch.object(self.runner, "busy", lambda: True):
            self.save(self.person)
        deezer.run(config.load_env(), log=lambda *_: None, cfg=config.load_config())
        self.auto.schedule.reset_mock()
        web._stars_now()
        self.assertIsNone(self.ran())
        self.auto.schedule.assert_called_once_with()

    def test_when_it_is_not_wanted(self):
        config.save_env({"NAV_PASS_BEN": "x"})
        for what, settings, sandbox, steps in (
                ("Deezer is off", {"pipeline": ["playlists", "scan"]}, None, None),
                ("nobody gets stars", {"deezer": {"users": []}}, None, None),
                ("a test server", {}, Path("/x"), None),
                ("applied by hand only", {"autoApply": False}, None, ["deezer"])):
            with self.subTest(what), mock.patch.object(web, "sandbox", lambda box=sandbox: box):
                self.save(settings={"deezer": {"rate": 15}, **settings})
                self.save(self.person)
                self.assertEqual(self.ran(), steps)

    def test_the_list_of_accounts_follows_the_people(self):
        """One account was switched off once: from then on there is a list, and nobody thinks of it when someone joins."""
        def listed():
            return config.load_config()["settings"]["deezer"]["users"]
        ben, oma = self.person, {**self.person, "id": "oma", "name": "Oma", "user": "oma"}
        self.save(oma, settings={"deezer": {"users": ["anna"]}})                       # oma: switched off
        self.save(oma, ben)
        self.assertEqual(listed(), ["anna", "ben"])
        self.save(oma, {**ben, "user": "benno"})                                       # another account for him
        self.assertEqual(listed(), ["anna", "benno"])
        self.save({**oma, "user": "grandma"}, {**ben, "user": "Benno"})                # she stays switched off
        self.assertEqual(listed(), ["anna", "benno"])
        self.save()
        self.assertEqual(listed(), ["anna"])
        self.save(settings={"deezer": {"users": []}})                                  # nobody – that is how it is wanted
        self.save(ben)
        self.assertEqual(listed(), [])
        self.save(settings={"deezer": {"users": None}})
        self.save(ben)
        self.assertIsNone(listed())

    def test_a_large_part_without_ranks_does_not_hold_up_the_playlists(self):
        self.known(a={"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}})
        config.save_env({"NAV_PASS_BEN": "x"})
        with mock.patch.object(web, "FEW_SONGS", 1), mock.patch.object(deezer, "run", wraps=deezer.run) as run:
            self.save(self.person)
            self.ran()
        self.assertEqual(run.call_args.kwargs["max_songs"], 1)
        self.assertIn("ben", json.loads(deezer.STATE_FILE.read_text())["caughtUp"])


if __name__ == "__main__":
    import unittest
    unittest.main()

"""One person per Navidrome account, the family as an entry with an account of its own: the rules, a configuration
from before 2.0 (not read), setting up the family (POST /api/family) and the family's kid-safe mode in the plugin's
answers."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import json
import unittest
from unittest import mock

from app import config, sonic, web
from app.navidrome import NavidromeError
from tests.python.factory import base_config


def without_family():
    cfg = base_config()
    cfg["personen"] = [p for p in cfg["personen"] if not p.get("family")]
    return cfg


class RulesTest(unittest.TestCase):
    def test_the_rules(self):
        cfg = base_config()
        for change in (lambda c: c["personen"][2].update(user=""),
                       lambda c: c["personen"][2].update(user="JONAS"),                    # the account twice
                       lambda c: c["personen"][2].update(family=True),                     # two families
                       lambda c: c["playlists"].append({"id": "x", "welt": "*", "stil": "80er"}),   # nobody's
                       lambda c: c["playlists"].append({"id": "y", "person": "oma", "welt": "*", "stil": "*",
                                                        "together": ["jonas", "oma"]}),     # only the family's
                       lambda c: c["settings"].update(familyEdit="alle")):
            bad = copy.deepcopy(cfg)
            change(bad)
            with self.assertRaises(ValueError):
                config.validate_config(bad)


class OlderConfigTest(unittest.TestCase):
    """A configuration of a version before 2.0 is not read: Tuttiphon does not start, and the file stays as it is."""

    def tearDown(self):
        config.save_config(base_config())

    def test_not_read(self):
        cfg = without_family()
        cfg["version"] = 12
        text = json.dumps(cfg, ensure_ascii=False)
        config.CONFIG_FILE.write_text(text, encoding="utf-8")
        env.reset_caches()
        with self.assertRaises(config.ConfigOutdated) as cm:
            config.load_config()
        self.assertIn("before Tuttiphon 2.0", str(cm.exception))
        with self.assertRaises(SystemExit):
            web.serve("127.0.0.1", 0)
        self.assertEqual(config.CONFIG_FILE.read_text(encoding="utf-8"), text)   # untouched


class FamilySetupTest(unittest.TestCase):
    def setUp(self):
        cfg = without_family()
        cfg["settings"]["deezer"] = {**cfg["settings"].get("deezer", {}), "users": ["Jonas"]}
        config.save_config(cfg)
        self.addCleanup(config.save_config, base_config())
        self.created, self.saved, self.runs = [], {}, []

        self.env = {"NAV_URL": "http://nav.test"}
        self.lost = None      # "answer": the account is created, but the answer does not arrive · "request": nothing is created
        self.away = False     # Navidrome does not answer at all · "then": from the lost answer on

        class Api:
            def users(api):
                if self.away is True:
                    raise NavidromeError("timed out", away=True)
                return [{"userName": "root", "isAdmin": True}, {"userName": "Taken"}, {"userName": "anna-lena"},
                        {"userName": "anna.lena"}, {"userName": "Jonas"}, {"userName": "Auto"},
                        *({"userName": name} for name, _full, _pw in self.created)]

            def create_user(api, name, full, password):
                if self.lost != "request":
                    self.created.append((name, full, password))
                self.away = bool(self.away)
                if self.lost:
                    raise NavidromeError("timed out", away=True)
                return "id-1"

        class Nav(PasswordNav):
            """... and the password of an account just created"""
            def ping(nav, timeout=60):
                return {} if (nav.user, nav.password) in [(n, p) for n, _f, p in self.created] else super().ping()
        patches = [mock.patch.object(web.playlists, "native_api", lambda env: Api()),
                   mock.patch.object(web, "save_env", lambda values: (self.saved.update(values), self.env.update(values))),
                   mock.patch.object(web.auth, "navidrome_users", lambda force=False: []),
                   mock.patch.object(web, "load_env", lambda: self.env),
                   mock.patch.object(web.RUNNER, "start", lambda steps, **opts: self.runs.append((steps, opts))),
                   mock.patch.object(web.auth, "note_password", lambda user, ok: None),
                   mock.patch.object(web, "Navidrome", Nav)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_set_up(self):
        out = web.api_family({"name": "Familie"})
        self.assertEqual((out["person"], out["account"]), ("familie", "familie"))
        self.assertEqual(self.created[0][:2], ("familie", "Familie"))
        self.assertEqual(self.saved, {config.pass_key("familie"): out["password"]})
        cfg = config.load_config()
        family = next(p for p in cfg["personen"] if p.get("family"))
        self.assertEqual((family["id"], family["user"], family["clean"]), ("familie", "familie", True))
        self.assertEqual(cfg["settings"]["deezer"]["users"], ["Jonas", "familie"])   # its stars too
        self.assertEqual([steps for steps, _opts in self.runs], [["deezer"]])   # its stars
        with self.assertRaises(ValueError):
            web.api_family({})                                       # only one family

    def test_account_names(self):
        config.update_config(lambda c: c["personen"][0].update(user="oma_2"))   # not in Navidrome's list
        for body in ({"account": "root"}, {"account": "taken"}, {"account": "jonas"}, {"account": "a b"},
                     {"account": "anna.lena"}, {"account": "oma.2"}):   # the same password key as "anna-lena", "oma_2"
            with self.assertRaises(ValueError, msg=body):
                web.api_family(body)
        with mock.patch.dict("os.environ", {"NAV_PASS_FAMILIE": "pw-test"}):
            self.assertRaisesRegex(ValueError, "NAV_PASS_FAMILIE is set in docker-compose.yaml", web.api_family, {"name": "Familie"})
        self.assertEqual(self.created, [])
        self.assertFalse(any(p.get("family") for p in config.load_config()["personen"]))

    def test_a_password_left_over_from_an_earlier_family(self):
        """Its account was removed in Navidrome, as the message after deleting the family suggests."""
        self.env["NAV_PASS_FAMILIE"] = "pw-old"
        out = web.api_family({"name": "Familie"})
        self.assertEqual((out["account"], self.env["NAV_PASS_FAMILIE"]), ("familie", out["password"]))

    def test_its_stars_are_not_taken_for_the_earlier_one_s(self):
        """Tuttiphon noted the stars of an account of this name – the new one has none."""
        from app import deezer
        self.addCleanup(deezer.STATE_FILE.unlink, missing_ok=True)
        cfg = config.load_config()
        for body, started in (({"name": "Familie"}, True), ({"account": "auto", "existing": True, "password": "pw-family"}, False)):
            with self.subTest(body):
                config.save_config(cfg)
                deezer.save_state({"version": 1, "songs": {"a": {"r": 1, "s": 4, "u": {"familie": 4, "Auto": 4, "Jonas": 4}}}})
                self.runs.clear()
                web.api_family(body)
                self.assertEqual(bool(self.runs), started)

    def test_only_the_answer_gets_lost(self):
        self.lost = "answer"
        out = web.api_family({"name": "Familie"})
        self.assertEqual((out["account"], self.env["NAV_PASS_FAMILIE"]), ("familie", self.created[0][2]))
        self.assertEqual(len(self.created), 1)

    def test_the_account_was_not_created(self):
        self.lost = "request"
        self.assertRaisesRegex(ValueError, "could not create the account: timed out", web.api_family, {"name": "Familie"})
        self.assertIsNone(self.env["NAV_PASS_FAMILIE"])                # forgotten again
        self.lost = None
        self.assertEqual(web.api_family({"name": "Familie"})["account"], "familie")

    def test_no_telling_whether_it_was_created(self):
        self.lost, self.away = "answer", "then"
        self.assertRaisesRegex(ValueError, "could not create the account", web.api_family, {"name": "Familie"})
        self.away = False
        self.assertEqual(web.api_family({"account": "familie", "existing": True})["account"], "familie")   # without typing it

    def test_an_existing_account(self):
        for body, why in (({"account": "nobody"}, "not in Navidrome"),
                          ({"account": "jonas", "password": "pw-family"}, "Jonas' account"),
                          ({"account": "root", "password": "pw-family"}, "an administrator"),
                          ({"account": "anna-lena", "password": "pw-family"}, "the same password key as anna.lena"),
                          ({"account": "auto"}, "no password"),
                          ({"account": "auto", "password": "wrong"}, "a wrong password")):
            with self.assertRaises(ValueError, msg=why):
                web.api_family({**body, "existing": True})
        with mock.patch.object(web.auth, "current", lambda: {"user": "Auto", "role": "admin"}), \
                self.assertRaises(ValueError):                         # the account one is signed in with
            web.api_family({"account": "auto", "existing": True, "password": "pw-family"})
        self.assertEqual(self.saved, {})
        out = web.api_family({"name": "Wir", "account": "auto", "existing": True, "password": "pw-family"})
        self.assertEqual(out, {"person": "familie", "account": "Auto"})   # as Navidrome spells it, no password
        self.assertEqual(self.created, [])                             # the account stays as it is
        self.assertEqual(self.saved, {config.pass_key("Auto"): "pw-family"})
        cfg = config.load_config()
        family = next(p for p in cfg["personen"] if p.get("family"))
        self.assertEqual((family["user"], family["name"]), ("Auto", "Wir"))
        self.assertEqual(cfg["settings"]["deezer"]["users"], ["Jonas", "Auto"])
        self.assertEqual([steps for steps, _opts in self.runs], [["deezer"]])   # its stars

    def test_an_administrator_in_tuttiphon(self):
        config.update_config(lambda c: c.setdefault("accounts", {}).update({"auto": {"role": "admin"}}))
        with self.assertRaises(ValueError):
            web.api_family({"account": "auto", "existing": True, "password": "pw-family"})
        self.assertEqual(self.saved, {})

    def test_an_existing_account_with_a_stored_password(self):
        self.env[config.pass_key("Auto")] = "pw-family"
        self.assertEqual(web.api_family({"account": "Auto", "existing": True})["account"], "Auto")
        self.assertEqual(self.saved, {})


class PasswordNav:
    """Navidrome for a password check: only "pw-family" works."""
    def __init__(self, url, user, password):
        self.user, self.password = user, password

    def ping(self, timeout=60):
        if self.password != "pw-family":
            raise NavidromeError("Wrong username or password", code=40)
        return {}


class SuggestionKeyTest(unittest.TestCase):
    """What counts as "already there": formats made from an account's own listening are never shared with the family,
    one-per-person formats do not depend on their worlds, two mixes of the same worlds differ by their flavor."""

    def test_keys(self):
        from app import suggest
        morning = {"person": "jonas", "welt": ["kinder"], "stil": "*", "type": "mix", "daytime": "morning"}
        self.assertEqual(suggest.key_of(morning), suggest.key_of({**morning, "welt": ["kinder", "metal"]}))
        daily = {"person": "jonas", "welt": ["kinder", "metal"], "stil": "*", "type": "mix", "mix": {"flavor": "ausgewogen"}}
        self.assertNotEqual(suggest.key_of(daily), suggest.key_of({**daily, "mix": {"flavor": "entdecken"}}))
        unheard = {"person": "familie", "welt": "*", "stil": "*", "type": "mix", "unheard": True}
        self.assertNotEqual(suggest._content_key(unheard), suggest._content_key({**unheard, "person": "jonas"}))
        plain = {"person": "familie", "welt": "kinder", "stil": "80er"}
        self.assertEqual(suggest._content_key(plain), suggest._content_key({**plain, "person": "jonas"}))

    def test_a_deleted_vibe_newly_added(self):
        from app import suggest
        from app.library import Library
        from tests.python.factory import random_songs
        cfg = base_config()
        cfg["stile"] = [s for s in cfg["stile"] if s["id"] != "neu"]
        cfg["personen"][1]["likes"]["welten"] = ["kinder", "metal"]
        out = suggest.suggestions(cfg, Library(random_songs(800, seed=4)), only_person="jonas")   # no KeyError
        self.assertFalse(any((x.get("playlist") or {}).get("stil") == "neu" for x in out))


class TogetherConsentTest(unittest.TestCase):
    """“What everyone likes” takes the members' taste and 1-star songs: a user only adds or removes themselves, and the
    preview takes the members as saved."""

    def setUp(self):
        from app import auth
        self.cfg = base_config()
        self.cfg["playlists"] = [{"id": "alle", "person": "familie", "welt": "*", "stil": "*", "type": "mix",
                                  "together": ["niklas", "oma"]}]
        self.jonas = {"user": "Jonas", "role": "user", "own": "jonas", "persons": ["jonas"], "local": False}
        self.auth = auth

    def merged(self, together, pid="alle"):
        incoming = copy.deepcopy(self.cfg)
        pl = next((x for x in incoming["playlists"] if x["id"] == pid), None)
        if pl is None:
            pl = {"id": pid, "person": "familie", "welt": "*", "stil": "*", "type": "mix"}
            incoming["playlists"].append(pl)
        pl["together"] = together
        out = self.auth.merge_user_changes(self.cfg, incoming, self.jonas)
        return next(x for x in out["playlists"] if x["id"] == pid).get("together")

    def test_only_themselves(self):
        self.assertEqual(self.merged(["niklas", "oma", "jonas"]), ["niklas", "oma", "jonas"])
        self.assertEqual(self.merged(["jonas"]), ["niklas", "oma", "jonas"])     # others stay, only themselves added …
        self.assertEqual(self.merged([]), ["niklas", "oma"])                     # … or removed
        self.assertIsNone(self.merged(["niklas", "oma"], pid="neu"))             # a new one: not with other people

    def test_a_member_saves_something_else(self):
        """The members keep their order – in another one the mix would be put together anew in the middle of its week."""
        self.cfg["playlists"][0]["together"] = ["jonas", "niklas", "oma"]
        self.assertEqual(self.merged(["jonas", "niklas", "oma"]), ["jonas", "niklas", "oma"])
        self.assertEqual(self.merged(["niklas", "oma"]), ["niklas", "oma"])

    def test_preview_takes_the_saved_members(self):
        body = {"id": "alle", "person": "familie", "together": ["jonas", "oma"]}
        with mock.patch.object(web.auth, "current", return_value=self.jonas), \
                mock.patch.object(web, "load_config", return_value=self.cfg):
            web._guard_preview(body, self.cfg)
            self.assertEqual(body["together"], ["niklas", "oma"])
            other = {"person": "familie", "together": ["niklas", "oma"]}         # not saved: no members
            web._guard_preview(other, self.cfg)
            self.assertNotIn("together", other)

    def test_only_what_a_user_can_take_is_suggested(self):
        """“What everyone likes” with its members only an administrator can create (the car ride as well)."""
        from app import auth, suggest, taste
        from tests.python.test_taste_exclude import library
        self.cfg["playlists"] = []

        def profile(cfg, base, user, today=None, exclude=()):
            return {"enough": True, "welten": [["metal", 0.4], ["kinder", 0.4]], "artists": [], "childShare": 0.0}
        config.save_config(self.cfg)
        self.addCleanup(config.save_config, base_config())
        web._memo.clear()
        self.addCleanup(web._memo.clear)
        self.addCleanup(auth.set_current, None)
        lib, got = library(), {}
        with mock.patch.object(taste, "profile", profile), mock.patch.object(taste, "_person_lib", lambda cfg, base, user: base), \
                mock.patch("app.listenclock.morning_of", lambda *a, **k: None), mock.patch.object(web.CACHE, "get", lambda *a, **k: lib):
            for m in ({"user": "niklas", "role": "admin", "own": "niklas", "local": False}, self.jonas):
                auth.set_current(m)
                got[m["role"]] = [x["playlist"] for x in web.api_suggestions() if x.get("playlist")]
        self.assertTrue([p for p in got["admin"] if p.get("together")])
        self.assertTrue([p for p in got["user"] if p["person"] == "familie"])
        for p in got["user"]:   # stored as it was offered
            incoming = {**self.cfg, "playlists": [{**copy.deepcopy(p), "id": "neu"}]}
            stored = auth.merge_user_changes(self.cfg, incoming, self.jonas)["playlists"][-1]
            self.assertEqual({k: stored.get(k) for k in suggest.CONTENT_FIELDS}, {k: p.get(k) for k in suggest.CONTENT_FIELDS})


class DeezerCatchUpTest(unittest.TestCase):
    def test_a_new_account_gets_the_stars_of_songs_rated_before(self):
        from app import deezer

        class Nav:
            def __init__(self):
                self.set = []

            def set_rating(self, sid, stars):
                self.set.append((sid, stars))
        old, fam = Nav(), Nav()
        entries = {"a": {"r": 1, "s": 5, "u": {"alex": 5}}, "b": {"r": 9, "s": 2, "u": {"alex": 2}},
                   "c": {"r": None, "s": None}, "d": {"r": 5, "s": 3, "u": {"alex": 3}}}
        state = {"songs": entries, "caughtUp": ["alex"]}
        users = {"alex": (old, {"a": 5, "b": 0, "d": 3}), "familie": (fam, {"d": 1})}   # d: 1 star by hand there
        result = {"set": 0, "kept": 0, "stopped": False}
        songs = [{"id": x, "artist": "A", "title": x} for x in "abcd"]
        deezer._catch_up(songs, {"a"}, entries, state, users, False, False, result, lambda *a: None, None)
        self.assertEqual(fam.set, [("b", 2)])            # a: rated in this run already, c: no stars, d: by hand
        self.assertEqual(old.set, [])                     # a known account: untouched (b was cleared by hand there)
        self.assertEqual((result["set"], result["kept"]), (1, 1))
        self.assertEqual(state["caughtUp"], ["alex", "familie"])
        deezer._catch_up(songs, set(), entries, state, users, False, False, result, lambda *a: None, None)
        self.assertEqual(fam.set, [("b", 2)])             # done once


class PluginKidSafeTest(unittest.TestCase):
    def test_the_family_s_kid_safe_mode_only_for_its_answers(self):
        cfg = base_config()
        cfg["personen"][0]["clean"] = True                     # the family: kid-safe (its default)
        self.assertFalse(next(p for p in sonic._view(cfg, ("niklas", False))[0]["personen"] if p["id"] == "niklas").get("clean"))
        self.assertTrue(next(p for p in sonic._view(cfg)[0]["personen"] if p["id"] == "familie").get("clean"))
        cfg["personen"][1]["child"] = True                     # a child profile: everyone's answers, as before
        self.assertTrue(next(p for p in sonic._view(cfg, ("niklas", False))[0]["personen"] if p["id"] == "niklas").get("clean"))


if __name__ == "__main__":
    unittest.main()

"""Taking over handmade playlists: comments in the file, files that cannot be read, rules only Navidrome can evaluate,
names like a sound vibe, and a playlist that becomes a mix before Tuttiphon has ever written it."""
from tests.python import env  # noqa: F401  (before app.*)

import json
import shutil
import unittest
from unittest import mock

from app import auth, config, playlists, rules, selfcheck, suggest, web
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song

RULES = """{
  %s"name": "Eighties // Best of",
  "all": [
    {"any": [{"is": {"artist": "Iron Test"}}, {"contains": {"filepath": "a//b"}}]}%s
  ],
  "limit": 30
}"""


class TakeoverCase(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        songs = [song(f"m{k}", title=f"Lied {k}", artist="Iron Test", album=f"Platte {k}", year=1980 + k, rating=4)
                 for k in range(40)]
        songs += [song(f"k{k}", title=f"Kind {k}", artist="Band A", album=f"Kinder {k}", rating=4) for k in range(30)]
        self.lib = Library(songs, ratings_exact=False)
        self.lib.path_loader = lambda: ({s["id"]: s["path"] for s in songs}, set())
        cfg = base_config()
        cfg["playlists"] = [{"id": "metal", "person": "familie", "welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0}]
        config.save_config(cfg)
        for target, name, new in ((web.CACHE, "get", lambda *a, **k: self.lib), (web.AUTO, "schedule", lambda *a, **k: True),
                                  (auth, "current", lambda: {"role": "admin", "own": "familie", "user": "familie"}),
                                  (web.playlists, "native_api", mock.Mock(side_effect=web.NavidromeError("offline")))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def clean(self):
        env.clear_dir(env.PLAYLISTS)
        for f in (config.CONFIG_FILE, playlists.MANAGED_FILE, selfcheck.FILE):
            f.unlink(missing_ok=True)
        web._memo.clear()
        env.reset_caches()

    def file(self, name, content):
        path = env.PLAYLISTS / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def take_over(self, name, **body):
        return web.api_takeover({"file": name, **body})["playlist"]

    def write(self):
        cfg = config.load_config()
        out = playlists.write(cfg, BuildContext(self.lib), log=lambda *_: None)
        config.update_config(lambda c: c.update(playlists=cfg["playlists"]))
        web._memo.clear()
        self.assertEqual(out["failed"], [])

    def state(self, pid):
        out = playlists.status(config.load_config(), BuildContext(self.lib))["playlists"]
        return next((p["state"], p["count"]) for p in out if p["id"] == pid)


class FileTest(TakeoverCase):
    def test_comments_as_navidrome_allows_them(self):
        for k, (top, end) in enumerate((("// on a line of its own\n", ""), ("", "   // behind a rule"),
                                        ("/* over\n two lines */", " /* and here */"))):
            with self.subTest(k):
                path = self.file(f"eighties{k}.nsp", RULES % (top, end))
                self.assertEqual(web.api_takeover_preview({"file": path.name})["originalCount"], 40)
                p = self.take_over(path.name)
                self.assertEqual((p["name"], p["limit"], len(p["rules"])), ("Eighties // Best of", 30, 1))
                self.write()
                written = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(written["all"], [{"any": [{"is": {"artist": "Iron Test"}}, {"contains": {"filepath": "a//b"}}]}])
                self.assertEqual(written["limit"], 30)

    def test_without_readable_rules_nothing_is_taken_over(self):
        self.file("broken.nsp", '{"name": "Broken", "all": [')
        self.file("empty.nsp", {"name": "Empty", "sort": "title"})
        self.file("fine.nsp", {"name": "Fine", "any": [{"is": {"artist": "Iron Test"}}]})
        before = config.load_config()["playlists"]
        real = playlists.read_text

        def away(path):   # the NAS does not give the file away right now
            if path.name == "fine.nsp":
                raise PermissionError(13, "Permission denied")
            return real(path)
        with mock.patch.object(playlists, "read_text", away):
            for name in ("broken.nsp", "empty.nsp", "fine.nsp"):
                with self.subTest(name), self.assertRaisesRegex(ValueError, "cannot be read"):
                    web.api_takeover_preview({"file": name})
                with self.subTest(name), self.assertRaisesRegex(ValueError, "cannot be read"):
                    self.take_over(name)
        self.assertEqual(config.load_config()["playlists"], before)
        fine = self.take_over("fine.nsp")   # readable again
        self.assertEqual((fine["rulesOp"], fine["sortRaw"]), ("any", "title"))   # what Navidrome sorts by without “sort”


class DryRunTest(TakeoverCase):
    def test_a_backup_is_only_announced(self):
        """First write of a takeover, a foreign file with the name of a playlist, a takeover paused before its first write."""
        rule = [{"any": [{"is": {"artist": "Iron Test"}}]}]
        for name in ("Taken", "Paused"):
            self.file(f"{name}.nsp", {"name": name, "all": rule})
            self.take_over(f"{name}.nsp")
        config.update_config(lambda c: (c["playlists"][0].update(file="Foreign.nsp"), c["playlists"][-1].update(status="pausiert")))
        self.file("Foreign.nsp", {"name": "Foreign", "all": rule})
        before = {f.name: f.read_bytes() for f in env.PLAYLISTS.iterdir()}
        shutil.rmtree(config.BACKUP_DIR, ignore_errors=True)
        self.addCleanup(config.BACKUP_DIR.mkdir, exist_ok=True)
        lines = []
        out = playlists.write(config.load_config(), BuildContext(self.lib), log=lines.append, dry_run=True)
        self.assertEqual((out["failed"], out["removed"]), ([], ["Paused"]))
        about = [x for x in lines if "backup/" in x]
        self.assertEqual((len(about), [x for x in about if not x.endswith("(dry run)")]), (3, []))
        self.assertFalse(config.BACKUP_DIR.exists())
        self.assertEqual({f.name: f.read_bytes() for f in env.PLAYLISTS.iterdir()}, before)

    def test_a_missing_folder_is_not_created(self):
        self.file("Taken.nsp", {"name": "Taken", "all": [{"any": [{"is": {"artist": "Iron Test"}}]}]})
        self.take_over("Taken.nsp")
        shutil.rmtree(env.PLAYLISTS)
        self.addCleanup(env.PLAYLISTS.mkdir, exist_ok=True)
        out = playlists.write(config.load_config(), BuildContext(self.lib), log=lambda *_: None, dry_run=True)
        self.assertEqual((out["written"], out["failed"], env.PLAYLISTS.exists()), (["Metal · All Sorts", "Taken"], [], False))


class OnlyNavidromeTest(TakeoverCase):
    """A field or operator the local evaluation does not know, a number written as text: no count, but no error either."""

    def setUp(self):
        super().setUp()
        self.ids = []
        for name, rule in (("hires", {"gt": {"bitrate": 900}}), ("text", {"gt": {"year": "1990"}}),
                           ("since", {"after": {"dateadded": "2020-01-01"}})):
            self.file(f"{name}.nsp", {"name": name, "all": [rule], "limit": 50})
            self.assertIsNone(web.api_takeover_preview({"file": f"{name}.nsp"})["originalCount"])
            self.ids.append(self.take_over(f"{name}.nsp")["id"])

    def test_the_pages_keep_working(self):
        self.assertIsInstance(web.api_inbox(), list)
        for pid in self.ids:
            d = web.api_playlist({"id": pid})
            self.assertEqual((d["count"], d["sample"], d["limit"]), (None, [], 50))
            self.assertEqual(self.state(pid), ("geändert", None))   # still to be written – counts as pending
        self.write()
        for pid in self.ids:
            self.assertEqual(self.state(pid), ("aktuell", None))
        self.assertIsInstance(web.api_inbox(), list)

    def test_any_other_playlist_that_fails_stays_an_error(self):
        cfg = config.load_config()
        cfg["playlists"][0]["welt"] = "gone"
        states = {p["id"]: p["state"] for p in playlists.status(cfg, BuildContext(self.lib))["playlists"]}
        self.assertEqual([states["metal"], states["hires"]], ["fehler", "geändert"])
        with self.assertRaises(KeyError):
            rules.preview(cfg, self.lib, cfg["playlists"][0])


class OddRulesTest(TakeoverCase):
    """A number, a list or null where a handmade file normally has text – no page fails, for nobody."""
    RULES = ('"all": [{"contains": {"album": 1989}}]', '"all": [{"is": {"genre": 80}}]', '"all": [{"contains": {"genre": null}}]',
             '"all": [{"is": {"artist": ["Iron Test", 5, null, {}]}}]', '"any": [{"is": {"artist": "Iron Test"}}], "all": null',
             '"all": [{"any": null}, null, "x", {"is": null}]', '"all": {"is": {"artist": "Iron Test"}}',
             *('"all": [{"is": {"genre": "Christmas"}}, %s]' % r for r in (
                 '{"gt": {"rating": [3, "4"]}}', '{"gt": {"rating": "high"}}', '{"gt": {"rating": null}}',
                 '{"gt": {"rating": 1e999}}', '{"gt": {"rating": 1' + "0" * 400 + '}}')))

    def test_suggestions_and_mapping(self):
        cfg = config.load_config()
        for text in self.RULES:
            with self.subTest(text[:80]):
                self.file("odd.nsp", '{"name": "Odd", %s}' % text)
                hand = playlists.handmade(cfg)
                self.assertEqual([h["name"] for h in hand], ["Odd"])
                playlists.guess_mapping(cfg, hand[0]["nsp"])
                self.assertIsInstance(suggest.suggestions(cfg, self.lib, handmade_list=hand), list)

    def test_what_can_be_used_still_counts(self):
        cfg = config.load_config()
        cfg["stile"].append({"id": "1989", "name": "Year", "albums": ["1989"], "excludeElsewhere": {"albums": ["1989"]}})
        for rule, expected in (([{"is": {"artist": ["Iron Test"]}}, {"gt": {"rating": [3, "5"]}}], ("metal", "*", 4)),
                               ([{"contains": {"album": 1989}}], ("*", "1989", None)),
                               ([{"is": {"artist": "Iron Test"}}, {"gt": {"rating": 7}}], ("metal", "*", 5))):
            m = playlists.guess_mapping(cfg, {"name": "x", "all": rule})
            self.assertEqual((m["welt"], m["stil"], m.get("minRating")), expected)

    def test_an_error_in_one_file_does_not_stop_the_suggestions(self):
        with mock.patch.object(playlists, "guess_mapping", side_effect=TypeError("odd")):
            out = suggest.suggestions(config.load_config(), self.lib, handmade_list=[{"file": "a.nsp", "name": "a", "nsp": {}}])
        self.assertIsInstance(out, list)

    def test_a_name_that_is_no_text(self):
        for k, (name, expected) in enumerate((("null", "odd0"), ("2024", "2024"), ('""', "odd2"))):
            with self.subTest(name):
                self.file(f"odd{k}.nsp", '{"name": %s, "all": [{"is": {"artist": "Iron Test"}}]}' % name)
                self.assertEqual(web.api_takeover_preview({"file": f"odd{k}.nsp"})["name"], expected)
                self.assertEqual(self.take_over(f"odd{k}.nsp")["name"], expected)
        self.write()


class BuilderTest(TakeoverCase):
    def test_a_name_like_a_sound_vibe(self):
        rule = [{"any": [{"is": {"artist": "Iron Test"}}]}]
        self.file("quiet.nsp", {"name": "Ruhig im Auto", "all": rule})   # “Ruhig” is a sound vibe: mixes only
        mapping = web.api_takeover_preview({"file": "quiet.nsp"})["mapping"]
        self.assertEqual((mapping["welt"], mapping["stil"], mapping["count"]), ("metal", "*", 40))
        self.assertEqual(self.take_over("quiet.nsp", mode="baukasten")["stil"], "*")
        self.assertEqual(web.api_mapping({"rules": rule, "name": "Ruhig im Auto"})["mapping"]["stil"], "*")   # in the editor
        self.assertIsNone(web.api_mapping({"rules": [{"is": {"loved": True}}], "name": "Ruhig im Auto"})["mapping"])

    def test_a_mix_before_the_first_write(self):
        self.file("Party.nsp", {"name": "Party", "all": [{"any": [{"is": {"artist": "Iron Test"}}]}]})
        self.take_over("Party.nsp", mode="baukasten")
        config.update_config(lambda c: c["playlists"][-1].update(type="mix", mix={"size": 20, "every": "week"}))
        self.write()
        p = config.load_config()["playlists"][-1]
        self.assertEqual(sorted(f.name for f in env.PLAYLISTS.iterdir() if f.stem.endswith("Party")), [p["file"]])
        self.assertTrue(p["file"].endswith(".m3u"))
        self.assertIn("Iron Test", (config.BACKUP_DIR / p["takeover"]["backup"]).read_text(encoding="utf-8"))
        self.assertEqual(playlists.handmade(config.load_config()), [])

    def test_the_original_stays_while_the_mix_cannot_be_written(self):
        self.file("Party.nsp", {"name": "Party", "all": [{"any": [{"is": {"artist": "Iron Test"}}]}]})
        self.take_over("Party.nsp", mode="baukasten")
        config.update_config(lambda c: c["playlists"][-1].update(type="mix", mix={"size": 20, "every": "week"}))
        cfg = config.load_config()
        with mock.patch.object(playlists.mixer, "m3u", side_effect=RuntimeError("no paths")):
            self.assertEqual(len(playlists.write(cfg, BuildContext(self.lib), log=lambda *_: None)["failed"]), 1)
        self.assertTrue((env.PLAYLISTS / "Party.nsp").exists())
        self.assertIsNone(cfg["playlists"][-1]["takeover"]["backup"])

    def test_a_changed_kind_keeps_the_old_file_until_the_new_one_is_there(self):
        self.write()
        old = config.load_config()["playlists"][0]["file"]
        config.update_config(lambda c: c["playlists"][0].update(type="mix", mix={"size": 20, "every": "week"}))
        config.update_config(lambda c: c["playlists"].append({"id": "kids", "person": "familie", "welt": "kinder", "stil": "*",
                                                              "status": "aktiv", "minRating": 0}))
        cfg = config.load_config()
        with mock.patch.object(playlists.mixer, "m3u", side_effect=RuntimeError("no paths")):
            playlists.write(cfg, BuildContext(self.lib), log=lambda *_: None)
        self.assertTrue((env.PLAYLISTS / old).exists())
        self.write()
        self.assertFalse((env.PLAYLISTS / old).exists())


if __name__ == "__main__":
    unittest.main()

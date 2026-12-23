"""Kid-safe mode holds: lyrics files in other encodings, a music folder that is not mounted, a damaged lyrics index, many
explicit titles in one smart playlist, songs with a subtitle, playlists taken over unchanged, a kept recap, songs allowed by
hand whose ID changes, explicit songs that turn up between two runs."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import io
import json
import shutil
import threading
import time
import unittest
from collections import Counter
from unittest import mock

from app import auth, config, library, liedtext, playlists, rueckblick, rules, tasks, web
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song

RUDE, FINE = "what the fuck", "the sun is shining on the river"


class KidSafeCase(unittest.TestCase):
    """Songs in Music/Kid/<folder>/ with their lyrics next to them; Jonas has kid-safe mode on."""

    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)
        self.cfg = base_config()
        self.cfg["settings"]["allMinRating"] = 0
        self.jonas = self.cfg["personen"][1]
        self.jonas["clean"] = True

    def clean(self):
        env.clear_dir(env.PLAYLISTS)
        shutil.rmtree(env.MUSIC / "Kid", ignore_errors=True)
        for f in [config.CONFIG_FILE, playlists.MANAGED_FILE, *config.STATE_DIR.glob("liedtexte*")]:
            f.unlink(missing_ok=True)
        liedtext._derb_cache.update(stamp=None, ids=frozenset())
        web._memo.clear()
        env.reset_caches()

    def lyrics(self, sid, text, folder="A", suffix="txt"):
        path = env.MUSIC / "Kid" / folder
        path.mkdir(parents=True, exist_ok=True)
        (path / f"{sid}.{suffix}").write_bytes(text if isinstance(text, bytes) else text.encode())
        return f"Kid/{folder}/{sid}.opus"

    def library(self, songs, paths, plain=None):
        lib = Library(songs, ratings_exact=False)
        lib.path_loader = lambda: (paths, {}, plain) if plain else (paths, {})
        return lib

    def small(self):
        """Six songs in three folders, r0 and r1 with explicit lyrics."""
        texts = {"r0": (RUDE, "A"), "f0": (FINE, "A"), "r1": (RUDE, "B"), "f1": (FINE, "B"), "f2": (FINE, "C"), "f3": (FINE, "C")}
        self.paths = {sid: self.lyrics(sid, text, folder) for sid, (text, folder) in texts.items()}
        self.songs = [song(sid, title=f"Title {sid}", artist=f"Group {sid}", album=f"Record {sid}") for sid in texts]
        return self.library(self.songs, self.paths)

    def playlist(self, **kw):
        self.cfg["playlists"] = [{"id": "p", "name": "For Jonas", "person": "jonas", "welt": "*", "stil": "*", "status": "aktiv",
                                  "minRating": 0, **kw}]
        return self.cfg["playlists"][0]

    def nsp(self, lib):
        return rules.build_nsp(self.cfg, self.cfg["playlists"][0], BuildContext(lib))

    def delivered(self, lib):
        return {lib.songs[i]["id"] for i in lib.match(self.nsp(lib))}


class IndexTest(KidSafeCase):
    def test_the_words_of_many_explicit_songs(self):
        """For the settings: the texts are looked through once – not once for every explicit song."""
        paths = {f"s{i:03}": self.lyrics(f"s{i:03}", RUDE if i % 2 else FINE) for i in range(300)}
        lib = self.library([song(sid) for sid in paths], paths)
        liedtext.update(lib, self.cfg)
        steps, connect = [], liedtext._connect

        def counted():
            con = connect()
            con.set_progress_handler(lambda: steps.append(1), 1000)   # every 1000 steps of SQLite
            return con
        with mock.patch.object(liedtext, "_connect", counted):
            found = liedtext.derb_details()
        self.assertEqual(set(found), {sid for i, sid in enumerate(paths) if i % 2})
        self.assertTrue(all(found.values()))
        self.assertLess(len(steps), 30)

    def test_a_first_reading_does_not_look_through_all_texts_for_every_song(self):
        paths = {f"s{i:03}": self.lyrics(f"s{i:03}", FINE) for i in range(60)}
        lib = self.library([song(sid) for sid in paths], paths)
        deleted, connect = [], liedtext._connect

        def traced():
            con = connect()
            con.set_trace_callback(lambda sql: deleted.append(sql) if sql.startswith("DELETE FROM texts") else None)
            return con
        with mock.patch.object(liedtext, "_connect", traced):
            self.assertEqual(liedtext.update(lib, self.cfg), (60, 0))
            self.assertEqual(deleted, [])
            self.lyrics("s000", RUDE, suffix="lrc")             # changed: the old text goes
            self.assertEqual(liedtext.update(lib, self.cfg), (1, 0))
            self.assertEqual(len(deleted), 1)
            self.assertEqual(liedtext.update(self.library(lib.songs[:5], paths), self.cfg), (0, 55))   # 55 songs are gone
        self.assertEqual(len(deleted), 2)
        self.assertEqual([liedtext.text_of(sid) is not None for sid in ("s000", "s004", "s005", "s059")], [True, True, False, False])

    def test_the_settings_follow_the_reading(self):
        """While lyrics are read in the page asks every few seconds: only how far it is, without the words of every song."""
        lib = self.small()
        liedtext.update(lib, self.cfg)
        with mock.patch.object(web.CACHE, "get", lambda *_, **__: lib):
            full = web.api_kinderschutz({})
            self.assertEqual({s["id"] for s in full["songs"]}, {"r0", "r1"})
            with mock.patch.object(liedtext, "derb_details", side_effect=AssertionError), mock.patch.dict(liedtext._state, running=True):
                self.assertEqual(web.api_kinderschutz({"status": "1"}), {"index": {**full["index"], "running": True}})

    def test_lyrics_files_in_other_encodings(self):
        line = "Du Hurensohn, schöne Grüße"
        raw = {"win": line.encode("cp1252"), "utf16": line.encode("utf-16"), "bom": line.encode("utf-8-sig"), "plain": line.encode()}
        paths = {sid: self.lyrics(sid, FINE) for sid in raw}
        lib = self.library([song(sid) for sid in raw], paths)
        self.assertEqual(liedtext.update(lib, self.cfg), (4, 0))
        self.assertEqual(liedtext.derb(), frozenset())
        for sid, data in raw.items():   # replaced by a file of another program
            self.lyrics(sid, data, suffix="lrc")
        self.assertEqual(liedtext.update(lib, self.cfg), (4, 0))
        self.assertEqual(liedtext.derb(), set(raw))
        self.assertEqual({sid: liedtext.text_of(sid) for sid in raw}, dict.fromkeys(raw, line))

    def test_the_music_folder_is_not_mounted(self):
        lib = self.small()
        root = self.library([*self.songs, song("top")], {**self.paths, "top": "top.opus"})
        top = env.MUSIC / "top.txt"
        top.write_text(RUDE)
        self.addCleanup(top.unlink, missing_ok=True)
        self.assertEqual(liedtext.update(root, self.cfg), (7, 0))
        known = liedtext.derb()
        self.assertEqual(known, {"r0", "r1", "top"})
        empty = env.ROOT / "empty"
        empty.mkdir()
        self.addCleanup(empty.rmdir)
        with mock.patch("app.opus.music_dir", lambda **_: empty):   # the mount point is there, but nothing in it
            self.assertEqual(liedtext.update(root, self.cfg), (0, 0))
        self.assertEqual(liedtext.update(Library([]), self.cfg), (0, 0))   # Navidrome lists nothing
        self.assertEqual(liedtext.update(self.library([*self.songs, song("top")], {}), self.cfg), (0, 0))   # … or no files
        shutil.move(env.MUSIC / "Kid" / "B", env.ROOT / "B")   # a part of it is on another drive that is away
        self.assertEqual(liedtext.update(root, self.cfg), (0, 0))
        self.assertEqual(liedtext.derb(), known)
        shutil.move(env.ROOT / "B", env.MUSIC / "Kid" / "B")
        (env.MUSIC / "Kid" / "A" / "r0.txt").unlink()           # really gone: the lyrics …
        self.assertEqual(liedtext.update(root, self.cfg), (0, 1))
        self.assertEqual(liedtext.update(lib, self.cfg), (0, 1))   # … or the song
        self.assertEqual(liedtext.derb(), {"r1"})

    def test_a_damaged_index_keeps_what_it_knew_until_it_is_built_again(self):
        config.save_config(self.cfg)
        lib = self.small()
        liedtext.update(lib, self.cfg)
        self.assertEqual(liedtext.derb(["r1"]), {"r0"})
        with mock.patch.object(web.CACHE, "get", lambda **_: lib), mock.patch.object(web.CACHE, "_at", 1000.0), \
                mock.patch.object(web, "_warmed", {"stamp": None, "failed": 0.0}), mock.patch.object(liedtext, "_after_index", []), \
                mock.patch.dict(liedtext._state, {"soon": time.time(), "running": False}), contextlib.redirect_stdout(io.StringIO()):
            for name in ("api_library", "api_playlists", "api_inbox", "api_suggestions", "_warm_learning", "_sync_welten"):
                p = mock.patch.object(web, name)
                p.start()
                self.addCleanup(p.stop)
            web._warm_check()
            for f in config.STATE_DIR.glob("liedtexte.db-*"):
                f.unlink()
            liedtext.DB_FILE.write_bytes(b"this is not a database" * 100)
            self.assertEqual(liedtext.derb(), {"r0", "r1"})   # found damaged here, set aside …
            self.assertEqual(liedtext.derb(["r1"]), {"r0"})   # … and from the new, empty one
            self.assertEqual(liedtext.status()["songs"], 0)
            web._warm_check()                                  # the watcher has it built again, not only the next search or run
            for t in [t for t in threading.enumerate() if t.name == "liedtexte"]:
                t.join(10)
            self.assertEqual((liedtext.status()["songs"], liedtext.complete()), (6, True))
        self.assertEqual(liedtext.derb(), {"r0", "r1"})
        self.lyrics("r0", FINE, suffix="lrc")   # from now on only the index counts
        liedtext.update(lib, self.cfg)
        self.assertEqual(liedtext.derb(), {"r1"})

    def restart(self):
        """Nothing is in memory any more."""
        liedtext._derb_cache.update(stamp=None, ids=frozenset())
        liedtext._kept["ids"] = None

    def test_damaged_in_the_middle_of_the_file(self):
        """The database still opens, reading fails – the very first answer already knows what the playlists left out last."""
        lib = self.small()
        liedtext.update(lib, self.cfg)
        liedtext.remember_blocked({"r0", "r1"})
        with contextlib.closing(liedtext._connect()) as con:
            page = con.execute("SELECT rootpage FROM sqlite_master WHERE name = 'files'").fetchone()[0]
            size = con.execute("PRAGMA page_size").fetchone()[0]
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with liedtext.DB_FILE.open("r+b") as f:
            f.seek((page - 1) * size)
            f.write(b"\xff" * size)
        self.restart()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(liedtext.derb(), {"r0", "r1"})
            self.assertEqual(liedtext.derb(["r1"]), {"r0"})
        self.restart()   # … and once more before the new index is there
        self.assertEqual(liedtext.derb(), {"r0", "r1"})
        liedtext.update(lib, self.cfg)
        self.assertEqual((liedtext.derb(), liedtext._kept["ids"]), ({"r0", "r1"}, frozenset()))

    def test_a_restored_backup_has_no_index(self):
        """What it left out when it was made counts from the start; once there is an index, the playlists are written again."""
        lib = self.small()
        liedtext.remember_blocked({"r0", "converted since"})
        self.assertEqual(liedtext.derb(), {"r0", "converted since"})
        with mock.patch.object(liedtext, "_after_index", [mock.Mock()]) as after, \
                mock.patch.dict(liedtext._state, {"soon": 0, "running": False}):
            liedtext.update_soon(lib)
            for t in [t for t in threading.enumerate() if t.name == "liedtexte"]:
                t.join(10)
            after[0].assert_called_once_with({"r0", "r1"})
        self.assertEqual(liedtext.derb(), {"r0", "r1"})

    def test_an_indexing_that_fails_found_nothing(self):
        liedtext.remember_blocked({"r0"})
        with mock.patch.object(liedtext, "_after_index", [mock.Mock()]) as after, \
                mock.patch.object(liedtext, "_update", side_effect=RuntimeError("Navidrome is away")), \
                mock.patch.dict(liedtext._state, {"soon": 0, "running": False}):
            liedtext.update_soon(self.small())
            for t in [t for t in threading.enumerate() if t.name == "liedtexte"]:
                t.join(10)
            after[0].assert_not_called()
        self.assertEqual(liedtext.derb(), {"r0"})

    def test_damaged_by_a_power_cut(self):
        """After the restart nothing is in memory – what the playlists left out last counts, until the text was read again."""
        lib = self.small()
        liedtext.remember_blocked({"r0", "r1"})
        liedtext.DB_FILE.write_bytes(b"this is not a database" * 100)
        shutil.move(env.MUSIC / "Kid" / "B", env.ROOT / "B")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(liedtext.derb(["r1"]), {"r0"})
            liedtext.update(lib, self.cfg)
        self.assertEqual(liedtext.derb(), {"r0", "r1"})
        shutil.move(env.ROOT / "B", env.MUSIC / "Kid" / "B")
        self.lyrics("r1", FINE, "B")
        liedtext.update(lib, self.cfg)
        self.assertEqual(liedtext.derb(), {"r0"})


class RulesTest(KidSafeCase):
    def explicit(self, *ids):
        p = mock.patch.object(liedtext, "derb", lambda allow=(): frozenset(ids) - set(allow))
        p.start()
        self.addCleanup(p.stop)

    def chains(self, node):
        """Lengths of all lists of rules in it."""
        for op, arg in node.items():
            if op in ("all", "any"):
                yield len(arg)
                for r in arg:
                    yield from self.chains(r)

    def test_many_explicit_titles_in_one_smart_playlist(self):
        """Navidrome's database takes at most 1000 conditions in a row, and Navidrome reads at most 100 KB of a file."""
        n = 1400
        lib = self.library([song(f"e{k}", title=f"An explicit title of usual length {k:04}") for k in range(n)]
                           + [song(f"f{k}", title=f"Fine {k}") for k in range(5)], {})
        self.explicit(*(f"e{k}" for k in range(n)))
        for p in (self.playlist(child=True), self.playlist(rules=[{"gt": {"duration": 1}}], rulesOp="all")):
            self.jonas["child"] = True   # the songs' band belongs to a children's world
            nsp = self.nsp(lib)
            self.assertLess(max(self.chains(nsp)), 500)
            self.assertEqual(self.delivered(lib), {f"f{k}" for k in range(5)})
            text = playlists.render(self.cfg, BuildContext(lib), p, nsp)
            self.assertLess(len(text.encode()), 100 * 1024)
            self.assertEqual(json.loads(text), nsp)

    def test_few_titles_stay_as_they_were(self):
        lib = self.library([song("e", title="Bad"), song("f", title="Fine")], {})
        self.explicit("e")
        self.playlist()
        self.jonas["child"] = True
        nsp = self.nsp(lib)
        self.assertIn({"isNot": {"title": "Bad"}}, nsp["all"])
        self.assertIn('\n  "all": [\n', playlists.render(self.cfg, BuildContext(lib), self.cfg["playlists"][0], nsp))

    def test_too_long_for_navidrome_is_said(self):
        lib = self.library([song(f"e{k}", title=f"{k:04} " + "long title " * 5) for k in range(1500)] + [song("f", title="Fine")], {})
        self.explicit("e0")
        self.cfg["welten"][0]["artists"], self.cfg["welten"][1]["artists"] = [], ["Band A"]
        self.playlist(welt="metal")
        self.jonas["child"] = True
        config.save_config(self.cfg)
        ctx, lines = BuildContext(lib), []
        playlists.write(self.cfg, ctx, log=lines.append)
        file = env.PLAYLISTS / self.cfg["playlists"][0]["file"]
        before = file.read_bytes()
        self.explicit(*(f"e{k}" for k in range(1500)))
        with self.assertRaises(RuntimeError):   # the only one: nothing could be written
            playlists.write(self.cfg, ctx, log=lines.append)
        self.assertIn("at most 100 KB", "\n".join(map(str, lines)))
        self.assertEqual(file.read_bytes(), before)

    def test_a_song_with_a_subtitle(self):
        """Navidrome lists it as “Dirty (Album Version)”, but compares “Dirty” in the rules."""
        songs = [song("e", title="Dirty (Album Version)"), song("e2", title="Other"), song("f", title="Fine (Remix 1999)")]
        self.explicit("e", "e2")
        self.playlist()
        self.jonas["child"] = True

        def titles(lib):
            return [r["isNot"]["title"] for r in self.nsp(lib)["all"] if "title" in r.get("isNot", {})]
        lib = self.library(songs, {}, {"e": "Dirty", "f": "Fine"})
        self.assertEqual(titles(lib), ["Dirty", "Dirty (Album Version)", "Other"])
        self.assertEqual(self.delivered(lib), {"f"})
        self.assertEqual(titles(self.library(songs, {})), ["Dirty (Album Version)", "Other"])   # part of the title itself
        songs[0]["title"] = "Dirty [Album Version]"   # a subtitle in brackets of its own
        self.assertEqual(titles(self.library(songs, {}, {"e": "Dirty"})), ["Dirty", "Dirty [Album Version]", "Other"])
        songs[0]["title"] = "Dirty (Album Version)"
        lib = Library(songs)
        lib.path_loader = mock.Mock(side_effect=RuntimeError("Navidrome is away"))   # not known: rather one too many
        self.assertEqual(titles(lib), ["Dirty", "Dirty (Album Version)", "Other"])
        self.assertEqual(titles(lib), ["Dirty", "Dirty (Album Version)", "Other"])
        self.assertEqual(lib.path_loader.call_count, 1)   # not asked for every playlist
        lib = Library(songs[1:2])
        lib.path_loader = mock.Mock(side_effect=AssertionError("not needed"))
        self.assertEqual(titles(lib), ["Other"])

    def test_a_subtitle_that_is_left_out_anyway(self):
        """“(Live” is left out everywhere – Navidrome does not see it in the subtitle and would play the song."""
        songs = [song("e", title="Dirty (Live)"), song("f", title="Fine")]
        self.explicit("e")
        self.playlist()
        self.jonas["child"] = True
        self.cfg["settings"]["excludeTitles"] = ["(Live"]
        nsp = self.nsp(self.library(songs, {}, {"e": "Dirty"}))
        as_navidrome = Library([{**songs[0], "title": "Dirty"}, songs[1]])
        self.assertEqual({as_navidrome.songs[i]["id"] for i in as_navidrome.match(nsp)}, {"f"})

    def test_the_title_alone_comes_from_navidrome(self):
        rows = [{"id": "e", "path": "a.mp3", "title": "Dirty", "tags": {"subtitle": ["Album Version"]}},
                {"id": "f", "path": "b.mp3", "title": "Fine", "tags": {"genre": ["Rock"]}}, {"id": "g", "path": "c.mp3", "title": "G"}]
        native = mock.Mock(_request=lambda *_: rows)
        with mock.patch("app.navidrome.native_session", lambda *a: native):
            self.assertEqual(library.real_paths({"NAV_URL": "http://127.0.0.1:1"}),
                             ({"e": "a.mp3", "f": "b.mp3", "g": "c.mp3"}, {}, {"e": "Dirty"}))

    def test_all_songs_are_looked_at_once(self):
        """Not for every playlist and suggestion (hundreds of them, 23,000 songs) – until others are explicit or allowed."""
        class Songs(list):
            passes = 0

            def __iter__(self):
                Songs.passes += 1
                return super().__iter__()
        songs = [song("e", title="Dirty"), song("m", title="Marked"), song("f", title="Fine"), song("g", title="Good")]
        songs[1]["explicitStatus"] = "explicit"
        self.explicit("e")
        lib = self.library(songs, {})
        titles = lambda lib=lib: [r["isNot"]["title"] for r in rules.clean_rules(self.cfg, [{"gt": {"duration": 1}}], BuildContext(lib))]   # noqa: E731
        self.assertEqual(titles(), ["Dirty", "Marked"])
        lib.songs = Songs(songs)
        for _k in range(20):
            self.assertEqual(titles(), ["Dirty", "Marked"])
        self.assertEqual(rules.blocked(self.cfg, lib), {"e", "m"})
        theirs = Library([dict(s) for s in songs], user="jonas")   # an account's list with the same songs
        theirs.share_with(lib)
        self.assertEqual(titles(theirs), ["Dirty", "Marked"])
        self.assertEqual(Songs.passes, 0)
        self.explicit("e", "g")                     # lyrics read in since
        self.assertEqual((titles(), Songs.passes), (["Dirty", "Good", "Marked"], 1))
        self.cfg["settings"]["kinderschutz"] = {"allow": ["m", "e"]}
        self.assertEqual((titles(), titles(theirs), Songs.passes), (["Good"], ["Good"], 2))

    def test_a_learned_title_with_a_subtitle(self):
        """Titles that belong to a hidden vibe (Christmas) are hidden the same way."""
        songs = [song(f"x{k}", title="Silent Night", artist="Choir", album=f"Weihnacht {k}") for k in range(2)]
        songs += [song("c", title="Silent Night (Celtic)", artist="Harp", album="Harps"), song("f", title="Fine", artist="Harp", album="Harps")]
        lib = self.library(songs, {}, {"c": "Silent Night"})
        self.playlist()
        rules_ = self.nsp(lib)["all"]
        for title in ("Silent Night", "Silent Night (Celtic)"):
            self.assertIn({"isNot": {"title": title}}, rules_)


class TakeoverTest(KidSafeCase):
    def setUp(self):
        super().setUp()
        self.lib = self.small()
        liedtext.update(self.lib, self.cfg)
        config.save_config(self.cfg)
        for target, name, new in ((web.CACHE, "get", lambda *a, **k: self.lib), (web.AUTO, "schedule", lambda *a, **k: True),
                                  (auth, "current", lambda: {"role": "admin", "own": None, "user": "root"})):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def take_over(self, nsp, person="jonas"):
        file = f"own{len(list(env.PLAYLISTS.iterdir()))}.nsp"
        (env.PLAYLISTS / file).write_text(json.dumps({"name": "Own", **nsp}))
        preview = web.api_takeover_preview({"file": file, "person": person})
        p = web.api_takeover({"file": file, "person": person})["playlist"]
        self.cfg = config.load_config()
        self.cfg["playlists"] = [p]
        return preview.get("kidSafe"), self.nsp(self.lib)

    def test_explicit_songs_stay_out(self):
        for own in ({"all": [{"gt": {"duration": 1}}]}, {"any": [{"gt": {"playCount": 5}}, {"contains": {"title": "Title"}}]}):
            with self.subTest(own):
                safe, nsp = self.take_over({**own, "sort": "title", "limit": 30, "order": "desc"})
                self.assertTrue(safe)   # the dialog says so
                self.assertEqual(nsp["all"], [own, {"isNot": {"title": "Title r0"}}, {"isNot": {"title": "Title r1"}}])
                self.assertEqual((nsp["sort"], nsp["limit"], nsp["order"], "any" in nsp), ("title", 30, "desc", False))
                self.assertEqual(self.delivered(self.lib), {"f0", "f1", "f2", "f3"})
                self.assertEqual(len(rules.summary(self.cfg, self.cfg["playlists"][0])), 2)

    def test_what_only_the_account_knows_does_not_let_one_through(self):
        """“played often” on the shared song list is somebody else's – and nothing at all here."""
        _safe, nsp = self.take_over({"all": [{"gt": {"playCount": 5}}]})
        self.assertIn({"isNot": {"title": "Title r0"}}, nsp["all"])

    def test_rules_only_navidrome_can_evaluate(self):
        for own in ([{"gt": {"bpm": 100}}], [{"is": {"year": "2015"}}]):   # a number written as text is one for Navidrome
            with self.subTest(own):
                _safe, nsp = self.take_over({"all": own})
                self.assertEqual(nsp["all"], [{"all": own}, {"isNot": {"title": "Title r0"}}, {"isNot": {"title": "Title r1"}}])

    def test_without_kid_safe_mode_nothing_changes(self):
        own = [{"gt": {"duration": 1}}]
        safe, nsp = self.take_over({"any": own}, person="niklas")
        self.assertEqual((safe, nsp["any"], "all" in nsp), (False, own, False))
        self.assertEqual(len(rules.summary(self.cfg, self.cfg["playlists"][0])), 1)


class RecapTest(KidSafeCase):
    def keep(self, songs, plays, **who):
        config.save_config(self.cfg)
        lib = Library(songs)
        with mock.patch.object(web.CACHE, "get", lambda **_: lib), mock.patch.object(web, "_own_person"), \
                mock.patch.object(auth, "current", lambda: {"role": "admin", "own": None, "user": "root"}), \
                mock.patch.object(rueckblick, "plays_between", lambda *a: (Counter(plays), {})), \
                mock.patch.object(playlists, "native_api", side_effect=web.NavidromeError("away")), \
                mock.patch.object(playlists, "save_fixed") as saved:
            web.api_rueckblick_keep({"person": "jonas", "kind": "monat"})
        return saved.call_args[0][3]

    def test_a_kept_recap_has_no_explicit_songs(self):
        songs = [{**song(f"s{k:02}"), **({"explicitStatus": "explicit"} if k % 2 else {})} for k in range(80)]
        plays = {s["id"]: 100 - k for k, s in enumerate(songs)}
        self.assertEqual(self.keep(songs, plays), [f"s{k:02}" for k in range(0, 80, 2)])   # the next ones fill it up
        with self.assertRaisesRegex(ValueError, "Kid-safe mode"):
            self.keep(songs, {"s01": 3})
        self.jonas["clean"] = False
        self.assertEqual(self.keep(songs, plays), [f"s{k:02}" for k in range(50)])


class AllowedTest(KidSafeCase):
    """Songs allowed by hand (settings.kinderschutz.allow) are kept by ID."""

    def follow(self, *songs):
        """What the server does after every change (web._warm_now()) and in the scan step -> the allowed IDs."""
        liedtext.follow_allowed(Library([{**s, "explicitStatus": "explicit"} for s in songs]))
        return config.load_config()["settings"]["kinderschutz"]["allow"]

    def setUp(self):
        super().setUp()
        self.cfg["settings"]["kinderschutz"] = {"allow": ["old"]}
        config.save_config(self.cfg)
        self.other = song("x", title="Something else")

    def test_a_new_id_of_the_same_song(self):
        self.assertEqual(self.follow(song("old", title="Rough"), self.other), ["old"])
        live = song("live", title="Rough (Live)")
        self.assertEqual(self.follow(live, song("cover", title="Rough", artist="Band B"), self.other), ["old"])   # not the same
        self.assertEqual(self.follow(live, song("new", title="Rough"), self.other), ["new"])
        lib = Library([{**song("new", title="Rough"), "explicitStatus": "explicit"}, {**live, "explicitStatus": "explicit"}])
        self.assertEqual(rules.blocked(config.load_config(), lib), {"live"})
        self.assertEqual(self.follow(song("newer", title="Rough")), ["newer"])   # and once more

    def test_another_album(self):
        single = song("old", title="Rough", album="Single")
        self.follow(single)
        self.assertEqual(self.follow(song("new", title="Rough", album="Best of")), ["old"])   # not known what was left out before
        liedtext.remember_blocked({"album"})
        self.assertEqual(self.follow(song("album", title="Rough", album="Record")), ["old"])   # was left out all the time
        self.assertEqual(self.follow(song("new", title="Rough", album="Best of")), ["new"])    # tags changed

    def test_never_seen_before(self):
        self.assertEqual(self.follow(song("new", title="Rough")), ["old"])


class RunTest(KidSafeCase):
    """The scan step: new explicit songs are left out right away (tasks.TaskRunner._lyrics_index())."""

    def setUp(self):
        super().setUp()
        self.lib = self.small()
        liedtext.update(self.lib, self.cfg)
        self.cfg["welten"][1]["artists"] = [s["artist"] for s in self.songs] + ["Band A"]
        self.cfg["welten"][0]["artists"] = []
        self.playlist(welt="metal")
        config.save_config(self.cfg)
        self.run_ = tasks.TaskRunner()
        self.nav = mock.Mock()
        for target, name, new in ((self.run_, "_build_ctx", lambda: BuildContext(self.lib)), (self.run_, "log", lambda *_: None),
                                  (playlists, "sync_navidrome", mock.Mock())):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.run_._step_playlists({"summary": {}})
        self.assertEqual(self.left_out(), ["Title r0", "Title r1"])

    def left_out(self):
        nsp = json.loads(next(env.PLAYLISTS.glob("*.nsp")).read_text())
        return [r["isNot"]["title"] for r in nsp["all"] if "title" in r.get("isNot", {})]

    def scan(self):
        """-> were the playlists written again?"""
        self.nav.reset_mock()
        self.run_._lyrics_index({}, {}, BuildContext(self.lib), self.nav)
        return self.nav.start_scan.called

    def test_marked_in_the_file(self):
        self.assertFalse(self.scan())
        self.lib = self.library([*self.songs, {**song("n", title="Brand new"), "explicitStatus": "explicit"}], self.paths)
        self.assertTrue(self.scan())
        self.assertEqual(self.left_out(), ["Brand new", "Title r0", "Title r1"])
        self.assertFalse(self.scan())
        self.lib = self.library(self.songs, self.paths)   # one less: nothing to protect from
        self.assertFalse(self.scan())

    def test_found_in_a_run_that_was_canceled(self):
        self.lyrics("f1", RUDE, "B", suffix="lrc")
        real = liedtext.update

        def canceled(*a, **kw):
            real(*a, **kw)
            self.run_.stop.set()
        with mock.patch.object(liedtext, "update", canceled):
            self.assertFalse(self.scan())
        self.run_.stop.clear()
        self.assertTrue(self.scan())
        self.assertEqual(self.left_out(), ["Title f1", "Title r0", "Title r1"])

    def test_a_dry_run_changes_nothing(self):
        self.lib = self.library([*self.songs, {**song("n", title="Brand new"), "explicitStatus": "explicit"}], self.paths)
        self.run_._step_playlists({"summary": {}}, dry_run=True)
        self.assertTrue(self.scan())


if __name__ == "__main__":
    unittest.main()

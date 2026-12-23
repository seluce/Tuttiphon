"""What Navidrome appends in the song list: “Song (Live in Paris)” is the title “Song” with a subtitle, “Album (Deluxe)” the
album “Album” with a version. Its smart playlists compare title and album name alone – so the rules name the tag as well."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import unittest
from unittest import mock

from app import fresh, library, mixer, navidrome, rules, taste
from app.rules import BuildContext, Library
from tests.python.factory import base_config, song

DAY = dt.date(2026, 12, 9)
TAGS = {"title": "subtitle", "album": "albumversion"}


def navidrome_songs(*rows):
    """rows: factory.song() plus subtitle/version. -> (song list as Subsonic delivers it, as Navidrome's database has them)"""
    shown, stored = [], []
    for row in rows:
        tags = {tag: row.pop(tag, None) for tag in TAGS.values()}
        stored.append({**row, "tags": tags})
        for field, tag in TAGS.items():   # model/mediafile.go, appendSuffix()
            x = tags[tag]
            if x:
                row = {**row, field: row[field] + " " + (x if x[0] + x[-1] in ("()", "[]", "{}", "<>") else f"({x})")}
        shown.append(row)
    lib = Library(shown)
    lib.added = {tag: frozenset(s["tags"][tag].lower() for s in stored if s["tags"][tag]) for tag in TAGS.values()}
    return lib, stored


def played(nsp, stored):
    """The songs Navidrome finds for an .nsp: title and album name alone, the tags on their own."""
    plain = Library(stored)

    def ids(rule):
        (op, arg), = rule.items()
        if op in ("all", "any"):
            parts = [ids(r) for r in arg]
            return set.intersection(*parts) if op == "all" else set().union(*parts)
        (field, value), = arg.items()
        if field not in TAGS.values():
            return set(plain.ids(rule))
        hit = {i for i, s in enumerate(stored) if s["tags"][field] == value}
        return {"is": hit, "isNot": set(range(len(stored))) - hit}[op]
    return {stored[i]["id"] for i in ids({"all": nsp["all"]})}


def tagged(sid, subtitle=None, version=None, **kw):
    return {**song(sid, **{"artist": "Else", **kw}), "subtitle": subtitle, "albumversion": version}


class AppendedTest(unittest.TestCase):
    def setUp(self):
        self.cfg = base_config()
        self.cfg["settings"]["allMinRating"] = 0

    def both(self, lib, stored, **playlist):
        """-> what the page shows and what Navidrome plays – the same songs"""
        nsp = rules.build_nsp(self.cfg, {"id": "p", "person": None, "welt": "*", "stil": "*", "minRating": 0, **playlist},
                              BuildContext(lib, DAY))
        shown = {lib.songs[i]["id"] for i in lib.match(nsp)}
        self.assertEqual(played(nsp, stored), shown)
        return shown, nsp

    def test_live_only_in_the_subtitle(self):
        self.cfg["settings"]["excludeTitles"] += ["[Live"]
        lib, stored = navidrome_songs(
            tagged("studio", title="Song"), tagged("paris", "Live in Paris", title="Song"), tagged("own", "[live]", title="Other"),
            tagged("title", title="Third (Live)"), tagged("alive", "Alive Mix", title="Song"))
        shown, nsp = self.both(lib, stored)
        self.assertEqual(shown, {"studio", "alive"})
        self.assertEqual([r["isNot"] for r in nsp["all"] if "subtitle" in r.get("isNot", {})],
                         [{"subtitle": "Live in Paris"}, {"subtitle": "[live]"}])

    def test_with_and_without_brackets_of_its_own(self):
        lib, stored = navidrome_songs(tagged("a", "Live", title="Song"), tagged("b", "(Live)", title="Other"), tagged("c", title="Third"))
        self.assertEqual(self.both(lib, stored)[0], {"c"})

    def test_keywords_in_the_version_of_an_album(self):
        self.cfg["welten"][1]["excludeAlbums"] = ["Demo"]
        self.cfg["welten"][2]["albums"] = ["Markt"]
        lib, stored = navidrome_songs(
            tagged("a", artist="Iron Test", album="Steel"), tagged("b", artist="Iron Test", album="Steel", version="Demo Tapes"),
            tagged("c", album="Fair", version="Markt 2019"), tagged("d", album="Fair"),
            tagged("e", "Tanz Version", album="Fair"))
        self.assertEqual(self.both(lib, stored, welt="metal")[0], {"a"})
        self.assertEqual(self.both(lib, stored, welt="mittelalter")[0], {"c"})
        self.assertEqual(self.both(lib, stored, stil="tanzen")[0], {"e"})
        self.cfg["welten"][2]["separate"] = True
        self.assertEqual(self.both(lib, stored)[0], {"a", "b", "d", "e"})

    def test_nothing_extra_without_such_tags(self):
        lib, stored = navidrome_songs(tagged("a", title="Song (Live)", album="Album (Deluxe)"), tagged("b", title="Song"))
        nsp = self.both(lib, stored)[1]
        lib.added = None   # Navidrome did not say
        self.assertEqual(self.both(Library(lib.songs), stored)[1], nsp)
        self.assertNotIn("subtitle", str(nsp))
        self.assertEqual(rules.is_album(lib, "Album (Deluxe)"), {"is": {"album": "Album (Deluxe)"}})

    def test_the_most_frequent_ones_when_there_are_very_many(self):
        rows = [tagged(f"s{k}", f"Live {k:03}", title=f"Song {k}") for k in range(rules.APPENDED_MAX + 50)]
        lib, _stored = navidrome_songs(*rows, tagged("again", "Live 240", title="Another"))
        nsp = rules.build_nsp(self.cfg, {"person": None, "welt": "*", "stil": "*"}, BuildContext(lib, DAY))
        out = [r["isNot"]["subtitle"] for r in nsp["all"] if "subtitle" in r.get("isNot", {})]
        self.assertEqual(len(out), rules.APPENDED_MAX)
        self.assertIn("Live 240", out)

    def test_rules_taken_over_stay_with_navidrome(self):
        lib, _stored = navidrome_songs(tagged("a", "Acoustic take", title="Song"))
        own = {"rules": [{"is": {"subtitle": "never seen"}}], "person": None}
        self.assertIsNone(rules.matches(lib, own, rules.build_nsp(self.cfg, own, BuildContext(lib))))


class WeeklyAlbumsTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.clean)
        self.clean()
        for target, name, value in ((mixer, "person_lib", lambda cfg, p, base: base), (taste, "profile", lambda *a, **k: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def clean(self):
        mixer.MIX_STATE.unlink(missing_ok=True)
        fresh._memo.clear()

    def test_an_album_with_a_version_joins(self):
        cfg = base_config()
        cfg["welten"].append({"id": "rock", "name": "Rock", "artists": ["Rock"], "minRating": 3})
        known = [tagged(f"k{k}", title=f"Known {k}", artist="Rock", album="Hits", rating=4, plays=2) for k in range(24)]
        new = [tagged(f"n{k}", title=f"New {k}", artist="Rock", album="Steel", version="deluxe edition", rating=2) for k in range(5)]
        other = [tagged(f"o{k}", title=f"Old {k}", album="Steel", rating=2) for k in range(5)]
        lib, stored = navidrome_songs(*known, *new, *other)
        lib.user = "niklas"
        nsp = rules.build_nsp(cfg, {"id": "s", "person": "niklas", "welt": "rock", "stil": "*"}, BuildContext(lib, DAY))
        want = {s["id"] for s in known + new}
        self.assertEqual({lib.songs[i]["id"] for i in lib.match(nsp)}, want)
        self.assertEqual(played(nsp, stored), want)

    def test_only_that_edition(self):
        lib, stored = navidrome_songs(tagged("a", album="Steel"), tagged("b", album="Steel", version="[Deluxe]"),
                                      tagged("c", album="Steel", version="Demo"))
        for name, want in (("Steel [Deluxe]", {"b"}), ("Steel", {"a"}), ("Steel (Demo)", {"c"})):
            with self.subTest(name):
                nsp = {"all": [rules.is_album(lib, name)]}
                self.assertEqual(played(nsp, stored), want)
                self.assertEqual({lib.songs[i]["id"] for i in lib.match(nsp)}, want)


class ReadTest(unittest.TestCase):
    ENV = {"NAV_URL": "http://nav.test", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x"}

    def test_the_texts_come_from_navidrome(self):
        rows = [{"tagName": "subtitle", "tagValue": "Live in Paris"}, {"tagName": "albumversion", "tagValue": "Deluxe"},
                {"tagName": "genre", "tagValue": "Rock"}]   # should Navidrome ever ignore the filter
        native = mock.Mock(_request=lambda *_: rows)
        with mock.patch.object(navidrome, "native_session", return_value=native):
            self.assertEqual(library.added_texts(self.ENV), {"subtitle": {"live in paris"}, "albumversion": {"deluxe"}})
        with mock.patch.object(navidrome, "native_session", side_effect=navidrome.NavidromeError("away")):
            self.assertIsNone(library.added_texts(self.ENV))

    def test_not_answered_once_changes_no_playlist(self):
        cache, first, second = library.LibraryCache(), Library([song("a")]), Library([song("a")])
        first.added = {"subtitle": frozenset({"live"}), "albumversion": frozenset()}
        cache._take(first, None)
        cache._take(second, None)
        self.assertEqual(second.added, first.added)


if __name__ == "__main__":
    unittest.main()

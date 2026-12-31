"""Searching lyrics (app/lyrics.py) without a network: going easy on the providers (pace, Retry-After, giving up), new files
of every format, only hits of the same song, in every script, a .lrc that appears during the search."""
from tests.python import env  # noqa: F401  (before app.*)

import io
import json
import os
import shutil
import subprocess
import threading
import time
import unittest
import urllib.error
from unittest import mock

from app import lyrics
from app.rules import Library
from tests.python.factory import base_config, song

SYNCED = "[00:01.00] Hallo"
FOUND = {"synced": SYNCED, "plain": None, "instrumental": False}


class Clock:
    """Stands in for the time module: waiting only moves the clock."""
    strftime = staticmethod(time.strftime)

    def __init__(self):
        self.now, self._lock = 1e9, threading.Lock()

    def time(self):
        return self.now

    def sleep(self, seconds):
        with self._lock:
            self.now += seconds


class Service:
    """Stands in for urlopen: answer(number of the request) -> JSON data or (HTTP status, headers)."""

    def __init__(self, clock, answer):
        self.clock, self.answer, self.at = clock, answer, []

    def __call__(self, req, timeout=None):
        self.at.append(self.clock.time())
        got = self.answer(len(self.at))
        if isinstance(got, tuple):
            raise urllib.error.HTTPError(req.full_url, got[0], "", got[1], io.BytesIO(b""))
        return io.BytesIO(json.dumps(got).encode())


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.root = env.MUSIC / "zz-search"
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root, True)
        lyrics.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(lyrics.STATE_FILE.unlink, missing_ok=True)
        self.lines = []

    def lib(self, n):
        for i in range(n):
            (self.root / f"{i}.opus").write_bytes(b"x")
        lib = Library([song(f"s{i:03}", title=f"Lied {i}", artist="Band A") for i in range(n)])
        lib.path_loader = lambda: ({f"s{i:03}": f"zz-search/{i}.opus" for i in range(n)}, {})
        return lib

    def fetch(self, n, answer, **kw):
        clock = Clock()
        service = Service(clock, answer)
        with mock.patch.object(lyrics, "time", clock), mock.patch.object(lyrics.urllib.request, "urlopen", service):
            return lyrics.fetch(base_config(), self.lib(n), log=self.lines.append, **kw), service.at

    def warnings(self):
        return [x for x in self.lines if x.startswith("⚠")]

    def state(self):
        return json.loads(lyrics.STATE_FILE.read_text())

    # ---- a music folder that is read-only (mounted that way, or without the permission)

    @unittest.skipIf(os.geteuid() == 0, "root writes everywhere")
    def test_nothing_is_searched_that_cannot_be_saved(self):
        found = [{"id": 1, "trackName": "Lied", "artistName": "Band A", "syncedLyrics": "[00:01.00] La"}]
        lib = self.lib(1)
        paths = {}
        for i in range(120):
            folder = self.root / f"album {i // 2}"
            folder.mkdir(exist_ok=True)
            (folder / f"{i}.opus").write_bytes(b"x")
            paths[f"s{i:03}"] = f"zz-search/album {i // 2}/{i}.opus"
        lib = Library([song(sid, title="Lied", artist="Band A") for sid in paths])
        lib.path_loader = lambda: (paths, {})
        locked = [f for f in self.root.iterdir() if f.is_dir()]

        def run(folders):
            for f in folders:
                f.chmod(0o555)
                self.addCleanup(f.chmod, 0o755)
            clock, self.lines = Clock(), []
            service = Service(clock, lambda n: found)
            with mock.patch.object(lyrics, "lookup", side_effect=lambda *a: service.at.append(1) or (
                    {"synced": "[00:01.00] La", "plain": None, "instrumental": False}, "LRCLIB")), \
                    mock.patch.object(lyrics, "time", clock):
                return lyrics.fetch(base_config(), lib, log=self.lines.append, budget=0), len(service.at)
        got, asked = run(locked)
        self.assertLess(asked, 3 * lyrics.LOCKED)                              # not all 120, in every run
        self.assertEqual((got["synced"], len(self.warnings())), (0, 1), self.lines)
        self.assertFalse(any("time limit" in x for x in self.lines))
        for f in locked[1:]:
            f.chmod(0o755)
        got, asked = run([])                                                   # one album only: all others are searched
        self.assertEqual((got["synced"], got["later"] + got["errors"] >= 2), (118, True), self.lines)
        self.assertIn("in 1 folder (", self.warnings()[0])

    # ---- going easy on the providers

    def test_pace_and_pause_hold_for_all_threads(self):
        told = {5, 6, 20}
        got, at = self.fetch(40, lambda n: (429, {"Retry-After": "10"}) if n in told else [], budget=0)
        self.assertEqual((got["errors"], got["notFound"]), (0, 40))
        self.assertEqual(len(at), 43)                       # repeats included
        for n in told:
            self.assertGreaterEqual(at[n] - at[n - 1], 10)  # at[n]: the request after the n-th
        self.assertTrue(all(b - a > 0.66 for a, b in zip(at, at[1:])))   # at most 90 a minute
        self.assertEqual(self.warnings(), [])

    def test_gives_up_when_nobody_answers(self):
        for answer in ((429, {"Retry-After": "10"}), (429, {}), (503, {}), (403, {})):
            with self.subTest(answer):
                self.lines = []
                got, at = self.fetch(60, lambda n: answer, budget=0)
                self.assertEqual((got["errors"], got["later"]), (lyrics.GIVE_UP, 60 - lyrics.GIVE_UP))
                self.assertLessEqual(len(at), 3 * lyrics.GIVE_UP)
                self.assertEqual(len(self.warnings()), 1, self.lines)
                state = self.state()
                self.assertEqual((state["songs"], state["backlog"]), ({}, 60 - lyrics.GIVE_UP))   # all stay due
                self.assertFalse(any("time limit" in x for x in self.lines))

    def test_a_long_pause_ends_the_search_at_once(self):
        got, at = self.fetch(30, lambda n: (429, {"Retry-After": "3600"}), budget=0)
        self.assertEqual((len(at), got["errors"], got["later"], len(self.warnings())), (1, 1, 29, 1))

    def test_a_pause_longer_than_the_time_limit(self):
        got, at = self.fetch(30, lambda n: (429, {"Retry-After": "90"}), budget=1)
        self.assertEqual((len(at), got["errors"], got["later"]), (1, 0, 30))

    def test_cancel_ends_the_pause(self):
        stop = threading.Event()

        def answer(n):
            stop.set()   # "Cancel" while the provider is being asked
            return 429, {"Retry-After": "90"}
        began = time.monotonic()
        got, at = self.fetch(30, answer, budget=0, stop=stop)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((len(at), got["stopped"], got["errors"]), (1, True, 0))
        self.assertEqual(self.state()["backlog"], 30)

    def test_the_other_provider_is_still_asked(self):
        class Other:
            def find(self, artist, title, album, duration, first=False):
                return FOUND if title in ("Lied 3", "Lied 20") else None
        with mock.patch.object(lyrics, "_clients", lambda *a, **k: [("lrclib", lyrics.Lrclib()), ("netease", Other())]):
            got, _ = self.fetch(30, lambda n: (500, {}), budget=0)
        self.assertEqual((got["synced"], got["errors"] + got["later"]), (2, 28))
        self.assertEqual(sorted(self.state()["songs"]), ["s003", "s020"])   # the others were not asked for everywhere
        self.assertEqual(len(self.warnings()), 1)

    # ---- files

    def test_a_lrc_saved_during_the_search_stays(self):
        own = self.root / "0.lrc"

        class Client:
            def find(self, artist, title, album, duration, first=False):
                own.write_text("[00:01.00] mine")
                return FOUND
        with mock.patch.object(lyrics, "_clients", lambda *a, **k: [("lrclib", Client())]):
            got, _ = self.fetch(2, None)
        self.assertEqual((own.read_text(), (self.root / "1.lrc").read_text()), ("[00:01.00] mine", SYNCED + "\n"))
        self.assertEqual((got["synced"], got["notFound"]), (1, 0))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is missing")
    def test_new_files_of_every_format(self):
        asked = []

        class Client:
            def find(self, artist, title, album, duration, first=False):
                asked.append((artist, title, album, round(duration)))
                return FOUND
        files = [self.root / f"new.{ext}" for ext in ("opus", "ogg", "flac", "mp3", "m4a")]
        for path in files:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2",
                            *(["-c:a", "libvorbis"] if path.suffix == ".ogg" else []), "-metadata", "title=Lied",
                            "-metadata", "artist=Band A", "-metadata", "album=Album", str(path)], check=True)
            with mock.patch.object(lyrics, "_clients", lambda *a, **k: [("lrclib", Client())]):
                out = lyrics.fetch_files(base_config(), [path], log=self.lines.append)
            self.assertEqual((out["synced"], asked), (1, [("Band A", "Lied", "Album", 2)]), path.name)
            path.with_suffix(".lrc").unlink()
            asked.clear()

    def test_new_files_without_an_answer(self):
        files = [self.root / f"{i}.flac" for i in range(8)]
        clock = Clock()
        service = Service(clock, lambda n: (503, {"Retry-After": "5"}))
        with mock.patch.object(lyrics, "time", clock), mock.patch.object(lyrics.urllib.request, "urlopen", service), \
                mock.patch.object(lyrics, "_tags", return_value=("Band A", "Lied", "", 200)):
            out = lyrics.fetch_files(base_config(), files, log=self.lines.append)
        self.assertEqual((out["errors"], len(self.warnings())), (8, 1))   # the step failed: tried again later
        self.assertLessEqual(len(service.at), 3 * lyrics.GIVE_UP)

    # ---- comparing

    def test_names_in_every_script(self):
        same = [("Beyoncé", "BEYONCE"), ("Song (Live)", "song"), ("Straße", "STRASSE"), ("Группа крови", "группа  крови"),
                ("月亮代表我的心", "月亮代表我的心"), ("÷ (Deluxe)", "÷")]
        for a, b in same:
            self.assertEqual(lyrics._norm(a), lyrics._norm(b))
        for a, b in (("÷", "+"), ("甜蜜蜜", "月亮代表我的心"), ("(Intro)", "(Outro)"), ("???", "")):
            self.assertNotEqual(lyrics._norm(a), lyrics._norm(b))
        self.assertEqual(lyrics._norm(None), "")

    def test_is_it_the_same_title(self):
        for want, got, fit in (
                ("I Can't Get No Satisfaction", "(I Can’t Get No) Satisfaction", 3), ("Rock & Roll", "Rock and Roll", 3),
                ("Группа крови", "ГРУППА КРОВИ", 3), ("Home", "Home (Remastered 2011)", 2), ("Home", "Home - Live", 2),
                ("Home feat. Band B", "Home", 2), ("÷", "÷ (Deluxe)", 2), ("Colour of Night", "Color of Night", 1),
                ("Home", "Home Sweet Home", 0), ("Love", "Love Story", 0), ("Folge 1", "Folge 100", 0),
                ("Long Road, Part I", "Long Road, Part V", 0), ("Rocky", "Rocky V", 0), ("Long Road II", "Long Road III", 0),
                ("(Intro)", "(Outro)", 0), ("÷", "+", 0), ("甜蜜蜜", "月亮代表我的心", 0), ("Home", None, 0), ("", "", 0)):
            self.assertEqual((lyrics._title_fit(want, got), lyrics._title_fit(got, want)), (fit, fit), (want, got))

    def lrclib(self, *hits, artist="Band A", title="Home", first=False):
        """hits: (title, artist, length, kind of lyrics) -> title of the one whose lyrics are taken"""
        found = [{"trackName": t, "artistName": a, "albumName": "Album", "duration": d, "instrumental": False,
                  "syncedLyrics": f"[00:01.00] {t}" if kind == "synced" else None,
                  "plainLyrics": t if kind else None} for t, a, d, kind in hits]
        client = lyrics.Lrclib()
        with mock.patch.object(client.http, "get", side_effect=lambda url: found if "/search?" in url else None):
            got = client.find(artist, title, "Album", 240, first=first)
        return got and (got["synced"] or got["plain"]).replace("[00:01.00] ", "")

    def test_lrclib_takes_only_the_right_song(self):
        longer = ("Home Sweet Home", "Band A", 239, "synced")
        self.assertEqual(self.lrclib(longer, ("Home", "Band A", 240, "plain")), "Home")
        self.assertIsNone(self.lrclib(longer))
        self.assertIsNone(self.lrclib(longer, ("Home", "Band A", 300, "synced")))
        self.assertEqual(self.lrclib(("Home", "Band A", 241, "plain"), ("Home (Remastered 2011)", "Band A", 239, "synced")),
                         "Home (Remastered 2011)")
        self.assertEqual(self.lrclib(("Angels", "Band A", 240, "synced"), ("Angel", "Band A", 241, "plain"), title="Angel"),
                         "Angel")   # one letter more: only if there is nothing with the same title
        self.assertEqual(self.lrclib(("Home", "Band A", 240, None), ("Home - Live", "Band A", 240, "plain")), "Home - Live")

    def test_only_the_first_name_is_asked_for(self):
        """"Sam & Dave": the search for "Sam" also finds other bands with this word in their name."""
        def found(artist, by):
            hit = {"id": 1, "name": "Home", "duration": 240000, "artists": [{"name": by}]}
            netease = lyrics.NetEase()
            with mock.patch.object(netease.http, "get", side_effect=lambda url: {"lrc": {"lyric": SYNCED}} if "/lyric" in url
                                   else {"result": {"songs": [hit]}}):
                other = netease.find(artist, "Home", "Album", 240, first=True)
            one = self.lrclib(("Home", by, 240, "synced"), artist=artist, first=True)
            self.assertEqual(bool(one), bool(other), by)
            return bool(one)
        for by in ("Sam", "SAM & Dave", "Dave feat. Sam", "Sam;Dave", "Dave (feat. Sam)"):
            self.assertTrue(found("Sam", by), by)
        for by in ("Sam Smith", "Samson", "I Am Sam"):
            self.assertFalse(found("Sam", by), by)
        # "Earth, Wind & Fire feat. Band B" is asked for as "Earth, Wind & Fire"
        self.assertTrue(found("Earth, Wind & Fire", "Earth, Wind & Fire"))
        self.assertTrue(found("AC/DC", "AC/DC"))
        self.assertFalse(found("+", "÷"))

    def test_netease_takes_only_the_right_song(self):
        wrong = {"id": 1, "name": "甜蜜蜜", "duration": 200500, "artists": [{"name": "陈百强"}]}
        right = {"id": 2, "name": "月亮代表我的心", "duration": 201000, "artists": [{"name": "邓丽君"}]}
        nameless = {**right, "id": 3, "artists": [{"name": ""}]}
        story = {"id": 4, "name": "Love Story", "duration": 200000, "artists": [{"name": "Band A"}]}
        live = {**story, "id": 5, "name": "Love (Live)"}

        def find(hits, artist="邓丽君", title="月亮代表我的心"):
            def get(url):
                return ({"lrc": {"lyric": f"[00:01.00]{url.split('id=')[1].split('&')[0]}"}} if "/lyric" in url
                        else {"result": {"songs": hits}})
            client = lyrics.NetEase()
            with mock.patch.object(client.http, "get", side_effect=get):
                return (client.find(artist, title, "", 200) or {}).get("synced")
        self.assertEqual(find([wrong, right]), "[00:01.00]2")
        self.assertIsNone(find([wrong, nameless]))
        self.assertIsNone(find([right], title=""))
        self.assertIsNone(find([right], artist=""))
        self.assertIsNone(find([{**right, "name": "Love"}], artist="Band A", title="Love"))
        self.assertIsNone(find([story], artist="Band A", title="Love"))
        self.assertEqual(find([story, live], artist="Band A", title="Love"), "[00:01.00]5")
        self.assertEqual(find([live, {**live, "id": 6, "name": "Love"}], artist="Band A", title="Love"), "[00:01.00]6")

    def test_several_artists_in_the_file(self):
        self.assertEqual(lyrics._clean_artist("Band A;Band B"), "Band A")


if __name__ == "__main__":
    unittest.main()

"""Deezer stars when something is in the way: a service hiccups or is gone for good, an account does not see every song,
the run is cancelled. Temp folders; Deezer, MusicBrainz and ListenBrainz answer by URL from a fake, Navidrome too."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import datetime as dt
import io
import json
import threading
import time
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from app import config, deezer, deezerapi, i18n, library, stats, watch
from app.navidrome import NavidromeError
from app.rules import Library
from app.tasks import TaskRunner
from tests.python.factory import base_config

QUOTA = {"error": {"type": "Exception", "message": "Quota limit exceeded", "code": 4}}
NO_DATA = {"error": {"type": "DataException", "message": "no data", "code": 800}}
OFFLINE = urllib.error.URLError("Name or service not known")


def track(sid):
    return {"id": sid, "title": sid, "artist": "Band", "artists": [{"name": "Band"}], "albumArtists": [{"name": "Band"}]}


def mbid(sid):
    return f"{ord(sid[-1]):08x}-0000-4000-8000-000000000000"


def busy(url="https://service.test/"):
    return urllib.error.HTTPError(url, 503, "Service Unavailable", {}, io.BytesIO(b""))


class Response(io.BytesIO):
    headers = {}


class Services:
    """urlopen(): what a service knows – or an exception, or a function that returns one of them."""

    def __init__(self):
        self.search, self.isrc, self.isrcs, self.listeners = {}, NO_DATA, [], []   # search: song -> rank
        self.control = {"data": [{"rank": 900000}]}   # the control question of deezerapi.py
        self.asked = []   # (service, what)

    def __call__(self, req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        parts = urllib.parse.urlsplit(url)
        what = ""
        if parts.netloc == "musicbrainz.org":
            service, got, what = "mb", self.isrcs, parts.path
        elif parts.netloc == "api.listenbrainz.org":
            service, got = "lb", self.listeners
        elif parts.path.startswith("/track/isrc:"):
            service, got = "isrc", self.isrc
        elif url == deezerapi.CONTROL:
            service, got = "control", self.search if isinstance(self.search, Exception) or callable(self.search) else self.control
        else:
            what = dict(urllib.parse.parse_qsl(parts.query))["q"].split('track:"')[-1].strip('"').removeprefix("Band ")
            service, got = "search", self.search
        self.asked.append((service, what))
        got = got() if callable(got) else got
        if isinstance(got, Exception):
            raise got
        if service == "mb":
            got = {"isrcs": got}
        elif service == "search":
            got = {"data": [{"artist": {"name": "Band"}, "title": what, "rank": got[what]}] if what in got else []}
        return Response(json.dumps(got).encode())

    def songs(self, service="search"):
        """What this service was asked about – every song once."""
        return list(dict.fromkeys(what for s, what in self.asked if s == service))


class StarsCase(unittest.TestCase):
    ACCOUNTS = ("anna",)
    SONGS = ("a",)

    def setUp(self):
        deezer.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(deezer.STATE_FILE.unlink, missing_ok=True)
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.services = Services()
        self.stars = {u: {} for u in self.ACCOUNTS}         # as Navidrome has them
        self.hidden = {}                                    # account -> songs in libraries it does not have
        self.navidrome_error = None
        self.native = mock.Mock(_request=lambda _m, path: {"mbzRecordingID": mbid(path.rsplit("/", 1)[-1])})
        self.lines = []
        self.cfg = base_config()
        self.cfg["settings"]["deezer"] = {"users": list(self.ACCOUNTS), "rate": 15, "topBoost": False}
        self.env = {"NAV_URL": "http://nav.test", "NAV_ADMIN_USER": "admin", "NAV_ADMIN_PASS": "x",
                    **{config.pass_key(u): "x" for u in self.ACCOUNTS}}
        case = self

        class Nav:
            def __init__(self, _url, user, _pw):
                self.user = user

            def set_rating(self, sid, stars):
                if case.navidrome_error:
                    raise case.navidrome_error
                if sid in case.hidden.get(self.user, ()):
                    raise NavidromeError("Navidrome error 70: data not found", code=70)
                case.stars[self.user][sid] = stars
        for p in (mock.patch.object(deezer, "Navidrome", Nav),
                  mock.patch.object(library.CACHE, "current", side_effect=lambda: Library([track(s) for s in self.SONGS])),
                  mock.patch.object(stats, "account_list", side_effect=lambda env_, user, pw, lib, now: Library(
                      [{**s, "userRating": self.stars[user].get(s["id"], 0)} for s in lib.songs
                       if s["id"] not in self.hidden.get(user, ())])),
                  mock.patch.object(stats, "rated"),
                  mock.patch("app.navidrome.native_session", side_effect=lambda *a: self.native),
                  mock.patch("urllib.request.urlopen", self.services),
                  mock.patch.object(deezer.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def rate(self, mode="new", **kw):
        return deezer.run(self.env, mode=mode, log=lambda x: self.lines.append(str(x)), cfg=self.cfg, **kw)

    def known(self, **songs):
        deezer.save_state({"version": 1, "songs": songs})

    def entries(self):
        return json.loads(deezer.STATE_FILE.read_text())["songs"]


class HiccupTest(StarsCase):
    """What a service could not be asked about is not “not found”."""
    FOUR = {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}}

    def test_the_isrc_request_fails(self):
        for answer in (QUOTA, busy, urllib.error.URLError("timed out")):
            with self.subTest(answer=answer):
                self.known(a={**self.FOUR, "i": "DEABC1234567"})
                self.stars["anna"] = {"a": 4}
                self.services.isrc = answer
                res = self.rate("refresh")
                self.assertEqual(self.stars["anna"], {"a": 4})
                self.assertEqual(self.entries()["a"], {**self.FOUR, "i": "DEABC1234567"})
                self.assertEqual((res["skipped"], res["cleared"], res["away"]), (1, 0, False))

    def test_the_song_is_really_gone(self):
        """Deezer says so – or answers this one address with an error of its own."""
        gone = urllib.error.HTTPError("https://api.deezer.com/track/isrc:x", 404, "Not Found", {}, io.BytesIO(b""))
        for answer in (NO_DATA, {"error": {"code": 500, "message": "Invalid parameter"}}, lambda: gone):
            with self.subTest(answer=answer):
                self.known(a={**self.FOUR, "i": "DEABC1234567"})
                self.stars["anna"] = {"a": 4}
                self.services.isrc = answer
                self.services.asked.clear()
                res = self.rate("refresh")
                self.assertEqual((self.stars["anna"], self.entries()["a"]["r"], res["cleared"]), ({"a": 0}, None, 1))
                self.assertEqual(len(self.services.songs("isrc")), 1)

    def test_the_quota_is_over_after_a_moment(self):
        answers = [QUOTA, {"rank": 710000}]
        self.known(a={**self.FOUR, "i": "DEABC1234567"})
        self.services.isrc = lambda: answers.pop(0)
        self.rate("refresh")
        self.assertEqual(self.entries()["a"]["r"], 710000)

    def test_a_new_song_while_musicbrainz_is_overloaded(self):
        self.services.isrcs = busy
        res = self.rate()
        self.assertEqual((self.entries(), res["skipped"], res["away"]), ({}, 1, True))
        self.services.isrcs, self.services.isrc = ["DEABC1234567"], {"rank": 700000}
        self.rate()
        self.assertEqual((self.entries()["a"]["i"], self.stars["anna"]), ("DEABC1234567", {"a": 4}))

    def test_listenbrainz_stands_in_for_it(self):
        self.services.isrcs = busy
        self.services.listeners = [{"recording_mbid": mbid("a"), "total_user_count": 500}]
        self.rate()
        self.assertEqual(self.entries()["a"]["src"], "lb")

    def test_navidrome_does_not_say_the_recording(self):
        """Without its ID nobody can be asked about a song ListenBrainz rated – its stars stay."""
        self.known(a={**self.FOUR, "src": "lb"})
        self.stars["anna"] = {"a": 4}
        self.native._request = mock.Mock(side_effect=NavidromeError("Navidrome not reachable", away=True))
        res = self.rate("refresh")
        self.assertEqual((self.stars["anna"], self.entries()["a"]["r"], res["skipped"]), ({"a": 4}, 700000, 1))

    def test_a_new_song_while_navidrome_does_not_say_the_recording(self):
        """Gone for a moment: the song comes again. No admin access: that will not change, it counts as not found."""
        for away, known in ((True, []), (False, ["a"])):
            with self.subTest(away=away):
                self.known()
                self.native._request = mock.Mock(side_effect=NavidromeError("Navidrome not reachable", away=away))
                res = self.rate()
                self.assertEqual((list(self.entries()), res["away"], res["notFound"]), (known, away, len(known)))


class GoneForGoodTest(StarsCase):
    SONGS = tuple("abcdefghijkl")

    def test_the_refresh_does_not_stay_at_the_same_songs(self):
        self.known(**{sid: {"r": None, "s": None, "t": k, "u": {}} for k, sid in enumerate(self.SONGS)})
        self.services.isrcs = busy
        self.rate("refresh", max_songs=2)
        self.assertEqual(set(self.services.songs()), {"a", "b"})
        self.services.asked.clear()
        self.rate("refresh", max_songs=2)
        self.assertEqual(set(self.services.songs()), {"c", "d"})

    def test_musicbrainz_is_left_out(self):
        self.services.isrcs = busy
        self.rate()
        self.assertLess(len(self.services.songs("mb")), deezer.MB_GIVE_UP + deezer.WORKERS)
        self.assertEqual(sum("MusicBrainz does not answer" in x for x in self.lines), 1)


class LibrariesTest(StarsCase):
    """An account may have only some of Navidrome's libraries: it cannot rate the songs of the others."""
    ACCOUNTS = ("anna", "kind", "oma")
    SONGS = ("a", "b", "c")

    def setUp(self):
        super().setUp()
        self.hidden = {"kind": {"a", "b"}}
        self.services.search = {sid: 700000 for sid in self.SONGS}

    def test_the_other_accounts_get_their_stars(self):
        self.rate()
        every = {"a": 4, "b": 4, "c": 4}
        self.assertEqual(self.stars, {"anna": every, "kind": {"c": 4}, "oma": every})
        self.assertEqual(self.entries()["a"]["u"], {"anna": 4, "oma": 4})
        self.services.asked.clear()
        self.rate()
        self.assertEqual(self.services.asked, [])            # nothing is left to be asked again

    def test_the_refresh_moves_on(self):
        self.known(**{sid: {"r": 400000, "s": 3, "t": k, "u": {}} for k, sid in enumerate(self.SONGS)})
        self.rate("refresh", max_songs=1)
        self.rate("refresh", max_songs=1)
        self.assertEqual(self.services.songs(), ["a", "b"])

    def test_an_account_added_later(self):
        self.known(**{sid: {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4, "oma": 4}} for sid in self.SONGS})
        self.rate()
        self.assertEqual(self.stars["kind"], {"c": 4})
        self.assertIn("kind", json.loads(deezer.STATE_FILE.read_text())["caughtUp"])

    def test_navidrome_is_gone(self):
        self.navidrome_error = NavidromeError("Navidrome not reachable", away=True)
        res = self.rate()
        self.assertEqual(self.entries(), {})                 # comes again in the next run – and that comes soon
        self.assertEqual((res["skipped"], res["away"]), (3, True))
        self.known(**{sid: {"r": 400000, "s": 3, "t": 5, "u": {}} for sid in self.SONGS})
        res = self.rate("full")
        self.assertEqual((res["skipped"], res["away"]), (3, False))
        self.assertIn("full", deezer.load_state())           # not finished


class FullCheckTest(StarsCase):
    def test_continuing_says_since_when_in_the_format_of_the_language(self):
        started = int(dt.datetime(2026, 4, 3, 2, 0).timestamp())
        for lang, date in (("en", "2026-04-03 02:00"), ("de", "03.04.2026 02:00"), ("fr", "03/04/2026 02:00"),
                           ("nl", "03-04-2026 02:00")):
            deezer.save_state({"version": 1, "songs": {}, "full": {"started": started, "total": 1}})
            self.lines.clear()
            with self.subTest(lang), mock.patch.object(i18n, "server_lang", lambda: lang):
                self.rate("full")
                self.assertEqual([x for x in self.lines if "2026" in x and date not in x], [])
                self.assertEqual(len([x for x in self.lines if date in x]), 1)


class CancelTest(StarsCase):
    def setUp(self):
        super().setUp()
        self.stop = threading.Event()

    def hangs(self):
        self.stop.set()                                      # cancelled while the request is running
        return TimeoutError("timed out")

    def test_no_further_attempt(self):
        self.services.search = self.hangs
        start = time.monotonic()
        self.assertRaises(deezer.Stopped, deezer.DeezerClient(stop=self.stop)._get, "x")
        self.assertEqual(len(self.services.asked), 1)
        self.assertLess(time.monotonic() - start, 1)

    def test_the_run_ends_as_stopped(self):
        self.services.search = self.hangs
        for on in (True, False):                             # without ListenBrainz a Deezer that is gone is an error
            with self.subTest(listenbrainz=on):
                self.cfg["settings"]["deezer"]["listenbrainz"] = on
                self.stop.clear()
                res = self.rate(stop=self.stop)
                self.assertEqual((res["stopped"], res["skipped"], self.entries()), (True, 0, {}))
                self.assertFalse(any("does not answer" in x for x in self.lines))

    def test_while_musicbrainz_is_asked(self):
        """The other songs wait for their turn there – they do not ask any more."""
        self.SONGS = tuple("abcdefgh")
        self.cfg["settings"]["deezer"]["rate"] = 10_000      # all of them get there at once
        self.services.isrcs = self.hangs
        self.assertTrue(self.rate(stop=self.stop)["stopped"])
        self.assertEqual(len(self.services.songs("mb")), 1)
        self.assertEqual((self.services.songs("lb"), self.entries()), ([], {}))

    def test_listenbrainz_wants_a_pause(self):
        """It comes before the next request, and only if there is one."""
        lb = deezer.ListenBrainz(stop=self.stop)
        answer = Response(b"[]")
        answer.headers = {"X-RateLimit-Remaining": "1", "X-RateLimit-Reset-In": "9"}
        with mock.patch("urllib.request.urlopen", return_value=answer) as asked, mock.patch.object(self.stop, "wait") as wait:
            wait.return_value = False
            self.assertEqual(lb.listeners([mbid("a")]), {})
            self.assertEqual([c.args[0] for c in wait.call_args_list], [0])
            wait.return_value = True
            self.assertRaises(deezer.Stopped, lb.listeners, [mbid("a")])
        self.assertEqual((wait.call_args.args[0], asked.call_count), (9, 1))

    def test_while_listenbrainz_is_asked(self):
        self.known(a={"r": 400000, "s": 3, "t": 5, "u": {"anna": 3}, "src": "lb"})
        self.stars["anna"] = {"a": 3}
        self.services.listeners = self.hangs
        res = self.rate("refresh", stop=self.stop)
        self.assertEqual((res["stopped"], self.services.songs("lb"), self.stars["anna"]), (True, [""], {"a": 3}))
        self.assertEqual(self.entries()["a"]["t"], 5)


class NewMusicTest(StarsCase):
    """The folder watch with the real Deezer step: new songs get their stars, also when the internet was gone."""

    def setUp(self):
        super().setUp()
        for f in (watch.STATE_FILE, watch.FILES_FILE, config.ENV_FILE):
            f.unlink(missing_ok=True)
            self.addCleanup(f.unlink, missing_ok=True)
        self.addCleanup(env.clear_dir, env.MUSIC)
        self.addCleanup(env.reset_caches)
        self.cfg["settings"].update(watch={"enabled": True, "interval": 15}, analysis={"enabled": False})
        config.save_config(self.cfg)
        config.save_env(self.env)
        env.reset_caches()
        self.now = time.time()
        p = mock.patch.object(watch.time, "time", side_effect=lambda: self.now)
        p.start()
        self.addCleanup(p.stop)
        watch._save({"last": self.now - 1000, "checked": 0})
        watch.FILES_FILE.write_text(json.dumps({"v": 2, "dirs": {}}))
        p = mock.patch.object(deezer, "_wait")               # the pauses between the attempts
        p.start()
        self.addCleanup(p.stop)
        self.runner = TaskRunner()
        self.runner._langzeit = lambda opts: None
        for step in ("flac", "lyrics", "scan"):
            setattr(self.runner, f"_step_{step}", lambda ctx, **_: True)

    def look(self, minutes):
        """One round of the schedule so many minutes later. -> how the Deezer step ended (None: nothing ran)"""
        self.runner.results = {}
        self.now += minutes * 60
        with contextlib.redirect_stdout(io.StringIO()):
            watch.check(self.runner)
            if self.runner.thread:
                self.runner.thread.join(10)
        return self.runner.results.get("deezer")

    def test_the_internet_was_gone(self):
        (env.MUSIC / "New").mkdir()
        (env.MUSIC / "New" / "a.opus").write_bytes(b"x")
        self.services.search = self.services.isrcs = self.services.listeners = OFFLINE
        self.assertEqual(self.look(5), "warnung")
        self.assertIn("todo", watch.state())
        self.services.search = {"a": 700000}
        self.assertEqual(self.look(16), "ok")
        self.assertEqual(self.stars["anna"], {"a": 4})
        self.assertNotIn("todo", watch.state())

    def test_navidrome_was_gone(self):
        (env.MUSIC / "New").mkdir()
        (env.MUSIC / "New" / "a.opus").write_bytes(b"x")
        self.services.search = {"a": 700000}
        self.navidrome_error = NavidromeError("Navidrome not reachable", away=True)
        self.assertEqual(self.look(5), "warnung")
        self.navidrome_error = None
        self.assertEqual((self.look(16), self.stars["anna"]), ("ok", {"a": 4}))

    def test_only_listenbrainz_is_gone(self):
        """For good perhaps (blocked): no reason to repeat the nightly refresh."""
        self.known(a={"r": 400000, "s": 3, "t": 5, "u": {"anna": 3}, "src": "lb"})
        self.services.listeners = OFFLINE
        ctx = {"summary": {}}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(self.runner._step_deezer(ctx, deezer_mode="refresh"))
        self.assertEqual(ctx["summary"]["deezer"]["skipped"], 1)


class NewSongsAtNightTest(StarsCase):
    """New songs nobody rated when they came: the night does it, if new songs get their stars by themselves."""
    SONGS = ("a", "b")

    def night(self, **watch):
        self.known(a={"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}})
        self.stars["anna"] = {"a": 4}
        self.services.search = {"a": 700000, "b": 350000}
        self.cfg["settings"]["watch"] = watch
        self.rate("refresh")
        return self.stars["anna"]

    def test_the_folder_watch_rates_new_songs(self):
        self.assertEqual(self.night(enabled=True, deezer=True), {"a": 4, "b": 3})
        self.assertEqual(self.services.songs(), ["b", "a"])   # the new one first

    def test_new_songs_are_not_to_be_rated(self):
        self.assertEqual(self.night(enabled=True, deezer=False), {"a": 4})
        self.assertEqual(self.night(enabled=False, deezer=True), {"a": 4})


if __name__ == "__main__":
    unittest.main()

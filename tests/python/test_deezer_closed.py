"""Deezer closes its public interface for good (app/deezerapi.py): stars, similar bands and covers keep what came from it, the
other sources go on, nothing fails or is repeated because of it – and everything is as before once it answers again.
Temp folders; Deezer, MusicBrainz, ListenBrainz and Navidrome are fakes (no network)."""
from tests.python import env

import contextlib
import io
import json
import time
import unittest
import urllib.error
from unittest import mock

from app import albumcover, bandinfo, deezer, deezerapi, i18n, rules, suggest, tasks
from app.config import load_config
from app.tasks import TaskRunner
from tests.python.test_deezer_away import OFFLINE, QUOTA, Response, StarsCase, busy, mbid

LOGIN = {"error": {"type": "OAuthException", "message": "An active access token must be used", "code": 200}}
NOTHING = {"data": [], "total": 0}
FOUND = {"data": [{"rank": 900000}]}
DAY = 86400


def refusal(code):
    return urllib.error.HTTPError(deezerapi.CONTROL, code, "closed", {}, io.BytesIO(b""))


class ControlCase(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.addCleanup(env.reset_caches)
        self.answer, self.asked, self.now, self.lines = FOUND, 0, time.time(), []

        def urlopen(url, timeout=None):
            self.assertEqual(url, deezerapi.CONTROL)
            self.asked += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return Response(self.answer if isinstance(self.answer, bytes) else json.dumps(self.answer).encode())
        for p in (mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(deezerapi.time, "time", lambda: self.now),
                  mock.patch.object(deezerapi.events, "say", lambda x: self.lines.append(str(x)))):
            p.start()
            self.addCleanup(p.stop)

    def closed(self, answer, days=0):
        self.answer = answer
        self.now += days * DAY
        return deezerapi.closed(fresh=0)


class ControlQuestionTest(ControlCase):
    def test_a_refusal_counts_at_once(self):
        for answer in (refusal(401), refusal(403), refusal(404), refusal(410), LOGIN, NOTHING, {"data": [{"title": "x"}]}, {}):
            with self.subTest(answer=answer):
                self.assertTrue(self.closed(answer))
                self.assertFalse(self.closed(FOUND))

    def test_busy_is_an_answer(self):
        for answer in (QUOTA, {"error": {"code": 700}}, refusal(429)):
            with self.subTest(answer=answer):
                self.assertFalse(self.closed(answer))
                self.assertFalse(deezerapi.STATE_FILE.exists())

    def test_silence_only_after_a_week(self):
        for answer in (OFFLINE, busy(), b"<html>Blocked</html>", b"[]", TimeoutError()):
            with self.subTest(answer=answer):
                self.assertFalse(self.closed(answer))
                self.assertIsNone(deezerapi.since())
                self.assertFalse(self.closed(answer, days=6))
                self.assertTrue(self.closed(answer, days=1))
                self.assertFalse(self.closed(FOUND))
        self.assertFalse(self.closed(OFFLINE, days=30))          # it answered in between: counted anew

    def test_two_outages_nobody_asked_between_are_not_one(self):
        deezerapi.STATE_FILE.write_text(json.dumps({"since": time.time() - 90 * 86400, "closed": False, "last": time.time() - 89 * 86400}))
        with mock.patch.object(deezerapi, "_ask", return_value="silent"):
            self.assertFalse(deezerapi.closed(0))
            state = json.loads(deezerapi.STATE_FILE.read_text())
            self.assertAlmostEqual(state["since"], time.time(), delta=60)
            deezerapi.STATE_FILE.write_text(json.dumps({"since": time.time() - 8 * 86400, "closed": False, "last": time.time() - 86400}))
            self.assertTrue(deezerapi.closed(0))                 # asked again and again for more than a week

    def test_an_outage_does_not_open_it_again(self):
        self.closed(refusal(403))
        first = deezerapi.since()
        self.assertTrue(self.closed(OFFLINE, days=1))
        self.assertEqual(deezerapi.since(), first)
        self.assertEqual(self.lines, ["Deezer has closed its interface – what came from it stays."])
        self.assertFalse(self.closed(FOUND))
        self.assertEqual((deezerapi.since(), self.lines[1:]), (None, ["Deezer answers again."]))

    def test_asked_only_when_there_is_a_reason(self):
        self.assertFalse(deezerapi.gone())
        self.assertEqual(self.asked, 0)                          # it has always answered
        self.answer = refusal(403)
        self.assertEqual([deezerapi.closed(), deezerapi.closed(), deezerapi.gone()], [True] * 3)
        self.assertEqual(self.asked, 1)

    def test_a_damaged_file_and_a_clock_that_was_wrong(self):
        for text in ("", "[]", '{"since": "x", "closed": true}'):
            deezerapi.STATE_FILE.write_text(text)
            self.assertEqual((deezerapi.gone(), deezerapi.since()), (False, None))
        deezerapi.STATE_FILE.write_text(json.dumps({"since": self.now + 900 * DAY, "closed": False}))
        self.assertFalse(self.closed(OFFLINE))
        self.assertTrue(self.closed(OFFLINE, days=7))


class NamesTest(ControlCase):
    """Runs, steps and notices do not name Deezer any more once it is closed."""

    def said(self):
        cfg = load_config()
        cfg["settings"]["watch"] = {"enabled": False}            # otherwise new songs get their stars without a note
        items = suggest.inbox(cfg, rules.Library([]), {}, {"new": 3}, [], {"anna": False})
        return [tasks.step_title("deezer"), *(x["text"] for x in items if x["key"] == "cred" or x["key"].startswith("deezer-"))]

    def test_they_change_and_come_back(self):
        had = self.said()
        self.assertEqual((had[0], len(had)), ("Deezer rating", 3))
        self.assertEqual(sum("Deezer" in x for x in had), len(had))
        self.assertTrue(self.closed(NOTHING))
        self.assertEqual(self.said()[0], "Star rating")
        self.assertFalse([x for x in self.said() if "Deezer" in x])
        self.assertFalse(self.closed(FOUND))
        self.assertEqual(self.said(), had)

    def test_every_text_has_one_without_deezer(self):
        for old, new in deezerapi.WITHOUT.items():
            self.assertIn("Deezer", old)
            self.assertNotIn("Deezer", new)
            for lang in ("de", "fr", "nl", "es", "it", "pt", "pl"):
                self.assertNotIn("Deezer", i18n.tr(new, lang, users="anna"))
                self.assertNotEqual(i18n.tr(new, lang, users="anna"), new.format(users="anna"), lang)
        self.assertEqual(deezerapi.named("Lyrics"), "Lyrics")


class StarsTest(StarsCase):
    SONGS = ("a", "b", "c")
    HAD = {"r": 700000, "s": 4, "t": 5, "u": {"anna": 4}}

    def setUp(self):
        super().setUp()
        p = mock.patch.object(deezer, "_wait")                   # the pauses between the attempts
        p.start()
        self.addCleanup(p.stop)
        self.stars["anna"] = {"a": 4}
        self.services.listeners = [{"recording_mbid": mbid("b"), "total_user_count": 5000}]

    def close(self, answer=NOTHING):
        """From now on Deezer has nothing for anything (or refuses everything)."""
        self.services.search, self.services.control = ({}, NOTHING) if answer is NOTHING else (answer, None)

    def step(self, mode):
        """-> does the step of a run count as done?"""
        ctx = {"summary": {}}
        with contextlib.redirect_stdout(io.StringIO()), mock.patch("app.tasks.load_config", return_value=self.cfg), \
                mock.patch("app.tasks.load_env", return_value=self.env):
            done = TaskRunner()._step_deezer(ctx, deezer_mode=mode)
        return done, ctx["summary"]["deezer"]

    def test_the_stars_stay(self):
        for answer in (NOTHING, refusal(403), refusal(404)):
            for mode in ("full", "refresh"):
                with self.subTest(answer=answer, mode=mode):
                    env.reset_caches()
                    self.known(a=self.HAD)
                    self.close(answer)
                    done, res = self.step(mode)
                    self.assertEqual((done, res["closed"], res["cleared"]), (True, True, 0))
                    self.assertEqual((self.entries()["a"], self.stars["anna"]["a"]), (self.HAD, 4))

    def test_new_songs(self):
        self.known(a=self.HAD)
        self.close()
        done, res = self.step("new")
        self.assertTrue(done)
        entries = self.entries()
        self.assertEqual((entries["b"]["src"], self.stars["anna"]["b"]), ("lb", entries["b"]["s"]))
        self.assertIsNone(entries["c"]["r"])                     # nobody knows it: not waiting for ever
        self.assertEqual(res["skipped"], 0)

    def test_the_next_runs_do_not_ask_any_more(self):
        self.known(a=self.HAD, b={"r": 400000, "s": 3, "t": 6, "u": {}, "src": "lb"}, c={"r": None, "s": None, "t": 7, "u": {}})
        self.close(refusal(403))
        self.assertTrue(deezerapi.closed())
        for k in range(2):
            self.services.asked.clear()
            deezerapi._last["at"] = None                         # the next night
            with mock.patch.object(deezer, "REFRESH_PER_RUN", 1):
                self.assertTrue(self.step("refresh")[0])
            self.assertEqual([s for s, _what in self.services.asked if s in ("control", "search", "isrc")], ["control"])
            self.assertGreater(self.entries()["bc"[k]]["t"], 7)  # the others get their turn
        self.assertEqual(self.entries()["a"], self.HAD)

    def test_a_full_check_is_not_left_open(self):
        self.known(a=self.HAD)
        self.close()
        self.assertTrue(deezerapi.closed())
        self.rate("full")
        state = json.loads(deezer.STATE_FILE.read_text())
        self.assertNotIn("full", state)
        self.assertNotIn("lastFull", state)
        self.assertEqual(sum("does not answer any more" in x for x in self.lines), 2)   # said once, and for the song nobody knows

    def test_listenbrainz_is_gone_too(self):
        self.known(a=self.HAD)
        self.close()
        self.services.listeners = OFFLINE
        done, res = self.step("new")
        self.assertEqual((done, res["skipped"], sorted(self.entries())), (False, 2, ["a"]))   # worth another try

    def test_navidrome_does_not_say_the_recording(self):
        from app.navidrome import NavidromeError
        self.known(a=self.HAD)
        self.close()
        self.native._request = mock.Mock(side_effect=NavidromeError("Navidrome not reachable", away=True))
        self.assertFalse(self.step("new")[0])
        self.assertEqual(sorted(self.entries()), ["a"])

    def test_without_listenbrainz(self):
        self.cfg["settings"]["deezer"]["listenbrainz"] = False
        lb = {"r": 400000, "s": 3, "t": 6, "u": {"anna": 3}, "src": "lb"}
        self.stars["anna"]["b"] = 3
        for mode in ("full", "refresh"):
            self.known(a=self.HAD, b=lb)
            self.close(refusal(403))
            self.assertTrue(self.step(mode)[0])
            self.assertEqual((self.entries()["a"], self.entries()["b"], self.stars["anna"]), (self.HAD, lb, {"a": 4, "b": 3}))
        self.assertTrue(self.step("new")[0])
        self.assertIsNone(self.entries()["c"]["r"])

    def test_an_outage_is_still_repeated(self):
        self.known(a=self.HAD)
        self.services.search = self.services.listeners = OFFLINE
        done, res = self.step("new")
        self.assertEqual((done, res["closed"], sorted(self.entries())), (False, False, ["a"]))

    def test_it_answers_again(self):
        self.known(a=self.HAD)
        self.close()
        self.step("new")
        self.assertIsNotNone(deezer.stats()["closed"])
        self.services.search, self.services.control = {"a": 950000, "b": 950000, "c": 400000}, FOUND
        deezerapi._last["at"] = None
        self.assertTrue(self.step("refresh")[0])
        self.assertEqual(self.stars["anna"], {"a": 5, "b": 5, "c": 3})
        self.assertNotIn("src", self.entries()["b"])
        self.assertIsNone(deezer.stats()["closed"])

    def test_a_song_only_deezer_lost(self):
        """Deezer answers everything else: this song really is gone there."""
        self.known(a=self.HAD)
        self.services.listeners = []
        self.services.search = {"b": 700000, "c": 700000}
        self.rate("full")
        self.assertIsNone(self.entries()["a"]["r"])
        self.assertEqual(self.stars["anna"]["a"], 0)
        self.assertIn("control", [s for s, _what in self.services.asked])

    def test_recalculating_needs_nobody(self):
        self.known(a=self.HAD)
        self.close()
        deezerapi.closed()
        self.services.asked.clear()
        self.cfg["settings"]["deezer"]["thresholds"] = [1, 2, 3, 4, 5]
        self.rate("recalc")
        self.assertEqual((self.stars["anna"]["a"], self.services.asked), (5, []))


class CoversTest(ControlCase):
    ALBUM = {"id": "x", "name": "Album", "artist": "Band"}

    def find(self, deezer_says, caa=None):
        with mock.patch.object(albumcover, "from_caa", side_effect=caa, return_value=None), \
                mock.patch.object(albumcover, "from_deezer", side_effect=deezer_says) as asked:
            try:
                return albumcover.find(self.ALBUM), asked.call_count
            except albumcover.NoAnswer:
                return "no answer", asked.call_count

    def test_the_other_albums_still_get_their_turn(self):
        no = albumcover.NoAnswer("token required")
        self.assertEqual(self.find(no), ("no answer", 1))        # an outage: the album stays due
        self.answer = LOGIN
        deezerapi._last["at"] = None
        self.assertEqual(self.find(no), (None, 1))               # closed: not found, the search goes on
        self.assertEqual(self.find(no), (None, 0))
        self.assertEqual(self.find(no, caa=albumcover.NoAnswer("HTTP 503")), ("no answer", 0))


class BandsTest(ControlCase):
    def setUp(self):
        super().setUp()
        bandinfo.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(bandinfo.STATE_FILE.unlink, missing_ok=True)
        self.urls, self.hits = [], {"data": []}

        def get(url, pace, attempts=3):
            self.urls.append(url)
            if "deezer" in url:
                return self.hits
            return [{"name": "Epica", "artist_mbid": "e", "score": 5}] if "similar" in url else []
        for p in (mock.patch.object(bandinfo, "_get", get),
                  mock.patch.object(bandinfo, "_mb_find", return_value="m")):
            p.start()
            self.addCleanup(p.stop)

    def refresh(self, bands, names=("Band",), use=("listenbrainz", "deezer")):
        bandinfo.save({"artists": bands})
        got = bandinfo.refresh(list(names), use, log=lambda x: self.lines.append(str(x)), ids={})
        return got, json.loads(bandinfo.STATE_FILE.read_text())["artists"]

    def test_what_deezer_delivered_stays(self):
        old = {"t": 5, "src": ["listenbrainz", "deezer"], "dz": 9, "deezer": [["Tarja", 1.0]]}
        for known in (False, True):                              # found out in this run, and in the next one
            self.answer = LOGIN
            got, arts = self.refresh({"Band": old})
            self.assertEqual((got["artists"], arts["Band"]["src"]), (1, ["listenbrainz"]))
            self.assertEqual((arts["Band"]["dz"], arts["Band"]["deezer"]), (9, [["Tarja", 1.0]]))
            self.assertEqual(any("deezer" in u for u in self.urls), not known)
            self.urls.clear()

    def test_the_bands_are_not_due_every_night(self):
        self.answer = LOGIN
        self.assertTrue(deezerapi.closed())
        fresh = {"t": int(self.now), "src": ["listenbrainz"], "listenbrainz": []}
        self.assertEqual(self.refresh({"Band": fresh})[0], {"artists": 0, "later": 0})
        self.assertEqual(self.refresh({}, use=("deezer",))[0], {"artists": 0, "later": 0})
        self.assertEqual(self.urls, [])
        self.answer = FOUND                                      # it answers again: asked for what is missing
        deezerapi._last["at"] = None
        self.hits = {"data": [{"id": 9, "name": "Band"}]}
        self.assertEqual(self.refresh({"Band": fresh})[1]["Band"]["src"], ["listenbrainz", "deezer"])

    def test_a_band_deezer_has_nothing_for(self):
        self.assertEqual(self.refresh({})[1]["Band"]["src"], ["listenbrainz", "deezer"])


if __name__ == "__main__":
    unittest.main()

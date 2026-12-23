"""What Tuttiphon keeps in state/ must survive a bad moment: a file that cannot be read just now (or is damaged) is never
replaced by a nearly empty one – devices for notifications, sessions, what was reported, the recap, band knowledge, results
of the analyses. And one account's problem stays that account's problem. Temp folders and fakes, no network."""
from tests.python import env  # noqa: F401  (before app.*)

import base64
import contextlib
import datetime as dt
import errno
import http.client
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from app import (audio, auth, bandinfo, config, fingerprint, lastfm, lautstaerke, listenclock, localadmin, lyrics, mixer, notify,
                 rueckblick, web, webpush)
from app.rules import Library
from tests.python.factory import base_config, song

NOW = dt.datetime(2026, 12, 20, 12, 0)


@contextlib.contextmanager
def unreadable(*paths):
    """Reading these files fails (EIO) – as on a share that is gone for a moment; everything else works."""
    names, real = {str(p) for p in paths}, Path.read_text

    def read(self, *a, **k):
        if str(self) in names:
            raise OSError(errno.EIO, "Input/output error", str(self))
        return real(self, *a, **k)
    with mock.patch.object(Path, "read_text", read), mock.patch("time.sleep"):
        yield


def content(path):
    return json.loads(path.read_text(encoding="utf-8"))


class StateCase(unittest.TestCase):
    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        self.addCleanup(path.unlink, missing_ok=True)
        self.addCleanup(self.tidy, path)
        env.reset_caches()

    @staticmethod
    def tidy(path):
        for f in path.parent.glob(path.stem + ".defekt-*"):
            f.unlink()

    def kept(self, path, before, action):
        """action() while `path` cannot be read: whatever it does, the file keeps what it had."""
        with unreadable(path):
            with contextlib.suppress(OSError):
                action()
        self.assertEqual(content(path), before)

    def set_aside(self, path, action):
        """action() with a damaged file: it is set aside, not overwritten."""
        path.write_text('{"half', encoding="utf-8")
        env.reset_caches()
        action()
        self.assertEqual([f.read_text() for f in path.parent.glob(path.stem + ".defekt-*")], ['{"half'])


def device(n=1):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()   # noqa: E731
    return {"endpoint": f"https://fcm.googleapis.com/fcm/send/{n}", "keys": {"p256dh": enc(pub), "auth": enc(b"a" * 16)}}


@unittest.skipUnless(webpush.available()[0], "cryptography not installed")
class PushTest(StateCase):
    def setUp(self):
        webpush.SUBS_FILE.unlink(missing_ok=True)
        self.addCleanup(webpush.SUBS_FILE.unlink, missing_ok=True)
        self.addCleanup(self.tidy, webpush.SUBS_FILE)

    def test_the_other_devices_stay(self):
        webpush.add("niklas", device(1), admin=True)
        before = content(webpush.SUBS_FILE)
        self.kept(webpush.SUBS_FILE, before, lambda: webpush.add("anna", device(2)))
        self.kept(webpush.SUBS_FILE, before, lambda: webpush.remove("https://fcm.googleapis.com/fcm/send/9"))
        self.set_aside(webpush.SUBS_FILE, lambda: webpush.add("anna", device(2)))

    def send(self, answer, accounts=("anna", "jonas"), **kw):
        """send_to() with answer(request) in place of the push services -> (result, addresses asked)"""
        asked = []

        def urlopen(req, timeout=None):
            asked.append(req.full_url)
            return answer(req)
        with mock.patch("urllib.request.urlopen", urlopen):
            return webpush.send_to("Title", "Text", accounts=accounts, **kw), asked

    @staticmethod
    def fine(_req):
        res = mock.MagicMock()
        res.__enter__.return_value.status = 201
        return res

    def test_a_broken_device_does_not_hold_up_the_others(self):
        webpush.add("anna", device(1))
        webpush.add("jonas", device(2))
        data = content(webpush.SUBS_FILE)
        data["anna"][0]["p256dh"] = base64.urlsafe_b64encode(b"\x04" + b"\x01" * 64).rstrip(b"=").decode()   # not on the curve
        self.write(webpush.SUBS_FILE, data)
        self.assertEqual(self.send(self.fine), (True, ["https://fcm.googleapis.com/fcm/send/2"]))

    def test_only_who_is_administrator_now(self):
        """Messages for administrators follow the role – not the one of the day the device was added."""
        webpush.add("anna", device(1), admin=True)
        webpush.add("jonas", device(2))
        webpush.add("gone", device(3), admin=True)
        users = [{"name": "Anna", "admin": False}, {"name": "Jonas", "admin": True}]
        with mock.patch.object(auth, "navidrome_users", return_value=users):
            self.assertEqual(self.send(self.fine, accounts=(), admins=True)[1], ["https://fcm.googleapis.com/fcm/send/2"])
            self.assertEqual(self.send(self.fine, accounts=("anna", "gone"))[1], ["https://fcm.googleapis.com/fcm/send/1"])
        with mock.patch.object(auth, "navidrome_users", return_value=[]):   # not known right now: as it was
            self.assertEqual(len(self.send(self.fine, accounts=(), admins=True)[1]), 2)

    def test_a_new_address_replaces_the_old_one(self):
        webpush.add("anna", device(1), lang="fr")
        webpush.add("anna", device(2), replaces=device(1)["endpoint"])
        self.assertEqual([x["endpoint"][-1] for x in content(webpush.SUBS_FILE)["anna"]], ["2"])
        self.assertEqual(webpush.lang_of("anna"), "fr")
        webpush.add("jonas", device(3), replaces=device(2)["endpoint"])   # someone else's device stays
        self.assertEqual(len(webpush.devices("anna")), 1)

    def test_keys_that_cannot_work_are_refused(self):
        sub = device(1)
        sub["keys"]["p256dh"] = base64.urlsafe_b64encode(b"\x04" + b"\x01" * 64).rstrip(b"=").decode()
        self.assertRaises(ValueError, webpush.add, "anna", sub)

    def test_half_an_answer(self):
        webpush.add("anna", device(1))
        webpush.add("jonas", device(2))

        def answer(req):
            if req.full_url.endswith("/1"):
                raise http.client.IncompleteRead(b"")
            return self.fine(req)
        self.assertEqual(self.send(answer)[0], True)

    def test_a_long_message_fits(self):
        """Push services take 4096 bytes – also of a text in another script."""
        webpush.add("anna", device(1))
        sizes = []

        def answer(req):
            sizes.append(len(req.data))
            return self.fine(req)
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: answer(req)):
            webpush.send_to("東京事変" * 40, "椎名林檎" * 200, accounts=["anna"])
        self.assertLessEqual(sizes[0], 4096)


class NotifyTest(StateCase):
    def test_what_was_reported_is_not_reported_again(self):
        before = {f"fav|anna|{n}": dt.date.today().isoformat() for n in range(3)}
        self.write(notify.SENT_FILE, before)
        sent = []
        self.kept(notify.SENT_FILE, before, lambda: notify.once("fav|anna|1", lambda: sent.append(1) or True))
        self.assertEqual(sent, [])
        self.set_aside(notify.SENT_FILE, lambda: notify.once("fav|anna|9"))

    def test_half_an_answer_of_the_ntfy_server(self):
        with mock.patch.object(notify.STRAIGHT, "open", side_effect=http.client.IncompleteRead(b"")):
            self.assertIs(notify.send("topic", "Title", "Text", cfg=base_config()), False)

    def test_one_person_does_not_hold_up_the_others(self):
        cfg = base_config()
        cfg["settings"]["notify"] = {"enabled": True}
        cfg["personen"] = [{"id": x, "name": x, "user": x, "push": f"topic-{x}", "likes": {}} for x in ("a", "b", "c")]
        asked = []

        def favorites(_cfg, _lib, _ctx, person, *_a):
            asked.append(person["id"])
            if person["id"] == "a":
                raise KeyError("broken")
            return 1
        with mock.patch.object(notify, "_favorites", favorites):
            self.assertEqual(notify.for_persons(cfg, Library([song("s1")]), today=dt.date(2026, 6, 17)), 2)
        self.assertEqual(asked, ["a", "b", "c"])


class SignInTest(StateCase):
    def test_everyone_stays_signed_in(self):
        anna = auth.make_token("anna")
        before = content(auth.SESSIONS_FILE)
        env.reset_caches()
        auth._sessions_cache.update(key=None, data={})
        self.kept(auth.SESSIONS_FILE, before, lambda: auth.make_token("niklas"))
        self.assertEqual(auth.read_token(anna), "anna")
        real = Path.stat

        def stat(path, **k):
            if path == auth.SESSIONS_FILE:
                raise OSError(errno.EIO, "Input/output error")
            return real(path, **k)
        with mock.patch.object(Path, "stat", stat):
            self.assertEqual(auth.read_token(anna), "anna")   # the last state applies
            with contextlib.suppress(OSError):
                auth.make_token("niklas")
        self.assertIn(anna, [anna] if auth.read_token(anna) else [])

    def test_the_secret_stays(self):
        auth._secret()
        path = config.STATE_DIR / "secret"
        before = path.read_text()
        with unreadable(path), mock.patch.object(Path, "exists", lambda self: False), contextlib.suppress(OSError):
            auth._secret()
        self.assertEqual(path.read_text(), before)

    def test_the_administrator_password_stays(self):
        localadmin.set_password("a good password")
        self.addCleanup(localadmin.HASH_FILE.unlink, missing_ok=True)
        self.assertTrue(localadmin.configured())
        real = Path.stat

        def stat(path, **k):
            if path == localadmin.HASH_FILE:
                raise OSError(errno.EIO, "Input/output error")
            return real(path, **k)
        with mock.patch.object(Path, "stat", stat):
            self.assertTrue(localadmin.configured())   # never "not set up yet"

    def test_passwords_and_tour(self):
        before = {"anna": {"ok": False, "at": int(time.time())}, "jonas": {"ok": True, "at": 1}}
        self.write(auth.PASSWORDS_FILE, before)
        auth._pw.update(key=None, data={})
        self.kept(auth.PASSWORDS_FILE, before, lambda: auth.note_password("niklas", True))
        seen = {"tour": ["niklas", "anna"], "welcome": ["anna"]}
        self.write(auth.SEEN_FILE, seen)
        auth._seen_cache.update(key=None, seen={})
        self.kept(auth.SEEN_FILE, seen, lambda: auth.mark_seen("jonas", "tour"))


class RecapTest(StateCase):
    USER = "recapper"

    def setUp(self):
        self.addCleanup(env.clear_dir, rueckblick._dir(self.USER))

    def snapshot(self, plays, day):
        songs = [song(f"r{k}", plays=n) for k, n in plays.items()]
        return rueckblick.snapshot(self.USER, songs, dt.datetime(2026, 12, day, 12))

    def test_songs_missing_for_a_day_are_not_all_played_anew(self):
        """The music folder was not mounted and Navidrome scanned: the songs are gone for a day, then they are back."""
        self.snapshot({1: 100, 2: 50, 3: 1}, 1)
        self.assertEqual(self.snapshot({3: 2}, 2), 1)
        self.assertEqual(self.snapshot({1: 101, 2: 50, 3: 2}, 3), 1)
        self.assertEqual(sum(rueckblick.plays_between(self.USER, dt.date(2026, 11, 1), dt.date(2026, 12, 31))[1].values()), 2)

    def test_a_counter_set_back_counts_on(self):
        self.snapshot({1: 100}, 1)
        self.snapshot({1: 0}, 2)
        self.assertEqual(self.snapshot({1: 2}, 3), 2)

    def failing(self, name):
        """The disk is full for this file of the account (its name starts with this)."""
        real = rueckblick.write_atomic

        def write(path, data):
            if path.name.startswith(name):
                raise OSError(errno.ENOSPC, "No space left on device")
            real(path, data)
        return mock.patch.object(rueckblick, "write_atomic", write)

    def counted(self):
        return dict(rueckblick.plays_between(self.USER, dt.date(2026, 11, 1), dt.date(2026, 12, 31))[0])

    def test_a_full_disk_does_not_count_plays_again(self):
        """Every attempt failed on the same file – the day file is small enough to fit, the counters are not."""
        for name in ("baseline", "2026-12-", "first"):
            with self.subTest(name):
                env.clear_dir(rueckblick._dir(self.USER))
                self.snapshot({1: 100, 2: 0}, 1)
                with self.failing(name):
                    for _ in range(3):
                        self.assertRaises(OSError, self.snapshot, {1: 103, 2: 2}, 2)
                    self.assertEqual(self.counted(), {})
                self.assertEqual(self.snapshot({1: 103, 2: 2}, 2), 5)
                self.assertEqual(self.counted(), {"r1": 3, "r2": 2})
                self.assertEqual(self.snapshot({1: 103, 2: 2}, 3), 0)
                self.assertEqual([p.name for p in rueckblick._dir(self.USER).glob("*next*")], [])

    def test_a_first_play_file_briefly_not_readable(self):
        self.snapshot({1: 100}, 1)
        path = rueckblick._dir(self.USER) / "first.json"
        self.write(path, {})
        with unreadable(path):
            self.assertRaises(OSError, self.snapshot, {1: 105}, 2)
        self.snapshot({1: 105}, 2)
        self.assertEqual(self.counted(), {"r1": 5})

    def test_the_recap_page_shows_what_is_stored_while_nothing_can_be_written(self):
        cfg = base_config()
        user = next(p for p in cfg["personen"] if p["id"] == "jonas")["user"]
        self.addCleanup(env.clear_dir, rueckblick._dir(user))
        lib = Library([song("r1", plays=5)])
        rueckblick.snapshot(user, [song("r1", plays=3)], dt.datetime(2026, 12, 1, 12))
        with mock.patch.object(web, "load_config", lambda: cfg), mock.patch.object(web.CACHE, "get", lambda **k: lib), \
                mock.patch.object(web.stats, "songs_for", lambda user, base, old_ok=False: lib), \
                mock.patch.object(web, "_own_person", lambda *a, **k: None), self.failing("baseline"):
            self.assertEqual(web.api_rueckblick({"person": "jonas"})["lastSnapshot"], config.with_offset("2026-12-01T12:00:00"))

    def test_the_times_of_day_stay(self):
        moments = {"v": 1, "moments": [["r1", "2026-12-19T10:00:00Z"]]}
        path = listenclock._file(self.USER)
        self.write(path, moments)
        new = [song("r2", plays=1, played="2026-12-20T09:00:00Z")]
        self.kept(path, moments, lambda: listenclock.record(self.USER, new, {"r2"}, NOW))
        hours = {"v": 1, "days": ["2026-03-01"], "hours": [3] * 24}
        path = listenclock._hours_file(self.USER, 2026)
        self.write(path, hours)
        self.kept(path, hours, lambda: listenclock.keep_hours(self.USER, [song("r1", plays=1, played="2026-12-19T10:00:00Z")], NOW))
        self.set_aside(path, lambda: listenclock.keep_hours(self.USER, [song("r1", plays=1, played="2026-12-19T10:00:00Z")], NOW))


class KnowledgeTest(StateCase):
    def test_band_knowledge(self):
        fetched = {"t": time.time(), "src": ["listenbrainz", "deezer"], "tags": [["rock", 100]]}
        for mod, action in ((bandinfo, lambda: bandinfo.refresh(["New"], ["deezer"], log=str, ids={})),
                            (lastfm, lambda: lastfm.refresh(["New"], log=str))):
            before = {"artists": {f"Band {n}": fetched for n in range(5)}}
            self.write(mod.STATE_FILE, before)
            with mock.patch.object(lastfm, "api_key", return_value="k"), mock.patch.object(bandinfo, "_dz_find", return_value=None), \
                    mock.patch.object(lastfm, "fetch_artist", return_value=fetched):
                self.kept(mod.STATE_FILE, before, action)
                mod._mem.update(stamp=None, data=None)
                with unreadable(mod.STATE_FILE):
                    with contextlib.suppress(OSError):
                        mod.load()
                self.assertEqual(len(mod.load()["artists"]), 5)   # readable again: not empty until the next change
                self.set_aside(mod.STATE_FILE, action)

    def test_strange_answer_about_one_band(self):
        lastfm.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(lastfm.STATE_FILE.unlink, missing_ok=True)

        def call(_self, method, **params):
            return {"toptags": {"tag": ["not a tag"]}} if params["artist"] == "A" else {}
        with mock.patch.object(lastfm, "api_key", return_value="k"), mock.patch.object(lastfm.Client, "call", call):
            self.assertEqual(lastfm.refresh(["A", "B", "C"], log=str)["artists"], 2)
        bandinfo.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(bandinfo.STATE_FILE.unlink, missing_ok=True)
        with mock.patch.object(bandinfo, "_dz", side_effect=lambda url: {"data": ["no band"]} if "=A" in url else {"data": []}):
            self.assertEqual(bandinfo.refresh(["A", "B", "C"], ["deezer"], log=str, ids={})["artists"], 2)

    def test_mixes_of_the_day(self):
        cfg = base_config()
        cfg["playlists"] = [{"id": x, "welt": "*", "stil": "*", "person": None, "type": "mix"} for x in ("m1", "m2")]
        before = {"m1": {"day": "2026-12-20", "key": "k", "ids": ["s1"]}}
        self.write(mixer.MIX_STATE, before)
        lib = Library([song("s1"), song("s2")])
        self.kept(mixer.MIX_STATE, before, lambda: mixer.remember(cfg, cfg["playlists"][1], lib, [1], dt.date(2026, 12, 20)))
        self.set_aside(mixer.MIX_STATE, lambda: mixer.remember(cfg, cfg["playlists"][1], lib, [1], dt.date(2026, 12, 20)))


class AnalysisTest(StateCase):
    """Results of many nights."""

    def setUp(self):
        self.lib = Library([song("n1", duration=200)])
        self.lib.path_loader = lambda: ({"n1": "Album/n1.opus"}, {})
        self.cfg = base_config()
        self.cfg["settings"]["loudness"] = {"enabled": True}

    def test_kept_and_set_aside(self):
        old = {f"s{n}": {"v": audio.VERSION, "bpm": 120, "l": -9.0, "t": 1} for n in range(5)}
        for mod, data, run in (
                (audio, {"songs": old}, lambda: audio.run(self.cfg, self.lib, log=str)),
                (lautstaerke, {"songs": old}, lambda: lautstaerke.run(self.cfg, self.lib, log=str)),
                (lyrics, {"songs": {"x": {"t": 1}}, "summary": {}}, lambda: lyrics.run(self.cfg, self.lib, log=str)),
                (fingerprint, {"v": fingerprint.VERSION, "songs": {"s1": [200, "AQAA"]}}, lambda: fingerprint.run(self.cfg, self.lib, log=str))):
            with self.subTest(mod.__name__), mock.patch("urllib.request.urlopen", side_effect=OSError("offline")), \
                    contextlib.ExitStack() as patches:
                if mod is fingerprint:
                    patches.enter_context(mock.patch.object(fingerprint, "available", return_value=(True, "")))
                self.write(mod.STATE_FILE, data)
                self.kept(mod.STATE_FILE, data, run)
                self.set_aside(mod.STATE_FILE, lambda: contextlib.suppress(OSError, RuntimeError).__enter__() or run())


if __name__ == "__main__":
    unittest.main()

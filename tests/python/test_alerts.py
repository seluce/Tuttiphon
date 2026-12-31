"""What stops working without anyone noticing (alerts.py): one message per problem and one when it works again, by day
only, nothing for short disturbances – and on Sundays what is new under “To review”. Temp folders, nothing is sent."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import datetime as dt
import json
import shutil
import unittest
from unittest import mock

from app import alerts, auth, i18n, listen, notify, rueckblick, sonic, suggest, web
from app.rules import Library
from tests.python.factory import base_config, song

NOON = dt.datetime(2026, 12, 29, 12, 0)   # a Tuesday
SUNDAY = dt.datetime(2027, 1, 3, 11, 0)
HOUR = dt.timedelta(hours=1)


class AlertCase(unittest.TestCase):
    def setUp(self):
        self.cfg = base_config()
        self.cfg["settings"]["notify"] = {"enabled": True, "events": {}, "topic": "admin-topic"}
        self.sent, self.arrives, self.env, self.rejected = [], True, {}, {}
        self.key = False
        self.asked = None
        self.clean()
        self.addCleanup(self.clean)
        for p in (mock.patch.object(notify, "deliver", self.deliver),
                  mock.patch.object(alerts, "load_env", lambda: self.env),
                  mock.patch.object(auth, "check_password_soon", lambda user, env=None: None),
                  mock.patch.object(auth, "noted_accounts", lambda: list(self.rejected)),
                  mock.patch.object(auth, "password_rejected", lambda user: self.rejected.get(user.lower(), False)),
                  mock.patch.object(sonic, "has_key", lambda: self.key),
                  mock.patch.object(sonic, "status", lambda: {"lastCall": self.asked})):
            p.start()
            self.addCleanup(p.stop)

    def clean(self):
        alerts.STATE_FILE.unlink(missing_ok=True)
        for p in base_config()["personen"]:
            shutil.rmtree(rueckblick._dir(p["user"]), ignore_errors=True)
        rueckblick._between.clear()

    def deliver(self, make, tags=(), path="", cfg=None, topic=None, accounts=(), admins=False, **_):
        self.assertTrue(admins)   # never to a person
        self.assertEqual((topic, tuple(accounts)), ("admin-topic", ()))
        if self.arrives:
            self.sent.append(tuple(map(str, make())))
        return self.arrives

    def titles(self):
        out, self.sent = [t for t, _text in self.sent], []
        return out

    def keys(self, now):
        return [x["key"].rsplit("|", 1)[0] for x in alerts.items(now)]


class BackupTest(AlertCase):
    def look(self, missing, now, error=None):
        alerts.check(self.cfg, (missing, error), now)

    def test_once_and_once_when_it_works_again(self):
        error = OSError(28, "No space left on device", "/secret/place")
        self.look(True, NOON, error)
        self.assertEqual(self.titles(), [])          # it may be over in an hour
        self.look(True, NOON + 2 * HOUR, error)
        self.assertEqual([t for t, _ in self.sent], ["Tuttiphon: The backup failed"])
        self.assertNotIn("secret", self.sent[0][1])   # an ntfy topic can be read along: no path
        self.titles()
        item, = alerts.items()
        self.assertIn("Reason: No space left on device", item["text"])   # “To review” names the reason
        self.assertEqual(item["actions"][0]["href"], "#/einstellungen/sicherung")
        for n in (3, 5, 26):
            self.look(True, NOON + n * HOUR, error)
        self.look(None, NOON + 42 * HOUR)            # before the next one is due: still the same problem
        self.assertEqual((self.titles(), len(alerts.items())), ([], 1))
        self.look(False, NOON + 48 * HOUR)
        self.assertEqual(self.titles(), ["Tuttiphon: Works again"])
        self.look(False, NOON + 49 * HOUR)
        self.assertEqual((self.titles(), alerts.items()), ([], []))

    def test_a_short_one_stays_silent(self):
        self.look(True, NOON)
        self.look(False, NOON + HOUR)
        self.look(False, NOON + 3 * HOUR)
        self.assertEqual(self.titles(), [])

    def test_nobody_is_woken_up(self):
        night = NOON.replace(hour=1)
        self.look(True, night)
        self.look(True, night + 3 * HOUR)
        self.assertEqual(self.titles(), [])
        self.look(None, night.replace(hour=8))       # dailyAt 23:59: by day none is due, the message comes anyway
        self.assertEqual(self.titles(), ["Tuttiphon: The backup failed"])

    def test_not_delivered_comes_again(self):
        self.arrives = False
        self.look(True, NOON)
        self.look(True, NOON + 2 * HOUR)
        self.arrives = True
        self.look(True, NOON + 3 * HOUR)
        self.assertEqual(self.titles(), ["Tuttiphon: The backup failed"])
        self.arrives = False
        self.look(False, NOON + 4 * HOUR)
        self.assertEqual(alerts.items(), [])         # it works: nothing to review, only the message is still due
        self.arrives = True
        self.look(False, NOON + 5 * HOUR)
        self.assertEqual(self.titles(), ["Tuttiphon: Works again"])

    def test_turned_off(self):
        self.look(True, NOON - 2 * HOUR)
        self.cfg["settings"]["notify"]["events"]["trouble"] = False
        self.look(True, NOON)
        self.assertEqual((self.titles(), self.keys(NOON)), ([], ["alert|backup"]))   # “To review” shows it all the same
        alerts.check(self.cfg, None, NOON + HOUR)    # no nightly backup any more: no problem either
        self.assertEqual((self.titles(), alerts.items()), ([], []))

    def test_hidden_only_for_this_time(self):
        self.look(True, NOON)
        first, = (x["key"] for x in alerts.items(NOON + 2 * HOUR))
        self.look(False, NOON + 3 * HOUR)
        self.look(True, NOON + 24 * HOUR)
        self.assertEqual(alerts.items(NOON + 25 * HOUR), [])   # not yet
        again, = (x["key"] for x in alerts.items(NOON + 26 * HOUR))
        self.assertNotEqual(again, first)

    def test_a_damaged_file_and_a_wrong_clock(self):
        alerts.STATE_FILE.write_text(json.dumps({"open": {"backup": 3}, "review": []}))
        self.look(True, NOON)
        self.look(True, NOON - 24 * HOUR)            # the clock was ahead
        self.look(True, NOON - 22 * HOUR)
        self.assertEqual(self.titles(), ["Tuttiphon: The backup failed"])

    def test_the_schedule_knows_whether_one_is_missing(self):
        with mock.patch.object(web.backup, "done_today", return_value=False), mock.patch.object(web.backup, "known") as known:
            known.return_value = []
            self.assertIs(web._backup_missing(self.cfg, NOON), True)
            self.assertIsNone(web._backup_missing(self.cfg, NOON.replace(hour=1)))   # a new installation: it waits for its time
            known.return_value = [{"name": "x"}]
            self.assertIs(web._backup_missing(self.cfg, NOON.replace(hour=1)), True)   # yesterday's failed until midnight
            late = {**self.cfg, "settings": {**self.cfg["settings"], "dailyAt": "23:30"}}
            self.assertIs(web._backup_missing(late, NOON), True)                       # … or at half past eleven
        with mock.patch.object(web.backup, "done_today", return_value=True):
            self.assertIs(web._backup_missing(self.cfg, NOON), False)

    def test_the_full_disk_that_stops_the_backup_stops_the_state_too(self):
        full = OSError(28, "No space left on device")
        with mock.patch.object(alerts, "write_atomic", side_effect=full):
            for n in range(5):
                with contextlib.suppress(OSError):   # the schedule says it in the server log
                    self.look(True, NOON + n * HOUR, full)
            self.assertEqual((self.titles(), len(alerts.items(NOON + 5 * HOUR))), (["Tuttiphon: The backup failed"], 1))   # once
            with contextlib.suppress(OSError):
                self.look(False, NOON + 6 * HOUR)
            self.assertEqual(self.titles(), ["Tuttiphon: Works again"])
        self.look(False, NOON + 7 * HOUR)
        self.assertEqual((self.titles(), alerts.items()), ([], []))
        self.assertIsNone(alerts._unsaved["data"])

    def test_backed_up_by_hand(self):
        """The note goes with the next look, not in an hour."""
        self.addCleanup(web._alerts.update, at=web._alerts["at"])
        web._alerts["at"] = 5.0
        with mock.patch.object(web.backup, "create", return_value={"name": "x"}):
            web.api_backup_now({})
        self.assertEqual(web._alerts["at"], 0.0)


class PasswordTest(AlertCase):
    def setUp(self):
        super().setUp()
        self.users = [p["user"] for p in self.cfg["personen"]][:2]
        self.env = {f"NAV_PASS_{u.upper()}": "x" for u in self.users}

    def look(self, hours):
        alerts.check(self.cfg, None, NOON + hours * HOUR)

    def test_several_at_once_are_one_message_without_names(self):
        self.rejected = {u.lower(): True for u in self.users}
        self.look(0)
        self.look(2)
        (title, text), = self.sent
        self.assertEqual(title, "Tuttiphon: A password no longer works")
        self.assertFalse([u for u in self.users if u.lower() in text.lower()])
        self.assertIn("2", text)
        items = alerts.items()
        self.assertEqual(len(items), 2)
        self.assertTrue(all(any(u in x["title"] for u in self.users) and x["actions"][0]["do"] == "settings" for x in items))
        self.titles()
        self.rejected[self.users[0].lower()] = False
        self.look(3)
        self.assertEqual((self.titles(), len(alerts.items())), (["Tuttiphon: Works again"], 1))

    def test_entered_anew_but_not_tried_yet(self):
        self.rejected = {self.users[0].lower(): True}
        self.look(0)
        self.look(2)
        self.titles()
        self.rejected = {}      # auth.note_password(user, None)
        self.assertEqual(alerts.items(), [])         # nothing left to do about it, also before the next look
        self.look(3)
        self.assertEqual(self.titles(), [])
        self.rejected = {self.users[0].lower(): False}
        self.look(4)
        self.assertEqual(self.titles(), ["Tuttiphon: Works again"])

    def test_the_account_is_gone_in_navidrome(self):
        """Deleted or renamed: then there is no new password to enter."""
        user = self.users[0]
        self.rejected = {user.lower(): True}
        self.look(0)
        self.look(2)
        for there, title, target in ((["root"], f"The Navidrome account “{user}” no longer exists", "#/personen"),
                                     ([user.upper()], f"Navidrome rejects the password of “{user}”", None), ([], "Navidrome rejects", None)):
            with mock.patch.object(auth, "navidrome_users", lambda **k: [{"name": n, "admin": False} for n in there]):
                item, = alerts.items()
            self.assertIn(title, item["title"])
            self.assertEqual(item["actions"][0].get("href"), target)

    def test_no_longer_stored(self):
        self.rejected = {self.users[0].lower(): True}
        self.look(0)
        self.env = {}
        self.look(2)
        self.assertEqual((self.titles(), alerts.items()), ([], []))


class PluginTest(AlertCase):
    def setUp(self):
        super().setUp()
        self.key = True
        self.user = self.cfg["personen"][0]["user"]

    def live(self, day):
        folder = rueckblick._dir(self.user)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"live-{day}.jsonl").write_text('{"t": 1, "k": "play", "id": "s1"}\n')

    def counted(self, day, n):
        folder = rueckblick._dir(self.user)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day}.json").write_text(json.dumps({f"s{k}": 1 for k in range(n)}))
        rueckblick._between.clear()   # kept by the time of the folder – too coarse for a test

    def look(self, hours=0):
        alerts.check(self.cfg, None, NOON + hours * HOUR)
        alerts.check(self.cfg, None, NOON + (hours + 2) * HOUR)
        return self.titles()

    def test_music_plays_but_the_plugin_says_nothing(self):
        self.live("2026-12-25")
        self.counted("2026-12-25", 20)               # the day of its last sign of life does not count
        self.counted("2026-12-26", 20)
        self.assertEqual(self.look(), [])             # one day may have been another player
        self.counted("2026-12-27", 3)
        self.assertEqual(self.look(3), ["Tuttiphon: The Navidrome plugin is silent"])
        self.assertIn("Dec 25", alerts.items()[0]["text"])
        self.live("2026-12-29")
        self.assertEqual(self.look(6), ["Tuttiphon: Works again"])

    def test_nobody_listens(self):
        self.live("2026-12-20")
        self.assertEqual(self.look(), [])
        for day in ("2026-12-26", "2026-12-27", "2026-12-28"):
            self.counted(day, 2)
        self.assertEqual(self.look(3), [])             # hardly anything: it may have been anything

    def test_a_question_is_a_sign_of_life_too(self):
        self.live("2026-12-20")
        self.asked = "2026-12-27T21:00:00+01:00"
        for day in ("2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"):
            self.counted(day, 20)
        self.assertEqual(self.look(), [])
        self.asked = None                             # restarted: remembered
        self.assertEqual(self.look(3), [])

    def test_only_some_listen_with_a_player_the_plugin_knows(self):
        """Another account plays over a player whose plays Navidrome counts without telling the plugin – every day, while the
        plugin is in touch: that it goes on doing so says nothing."""
        other = self.cfg["personen"][1]["user"]
        self.live("2026-12-24")
        self.user, first = other, self.user
        for day in ("2026-12-20", "2026-12-21", "2026-12-22", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"):
            self.counted(day, 20)
        self.live("2026-12-10")
        self.assertEqual(self.look(), [])
        self.user = first
        for day in ("2026-12-26", "2026-12-27"):
            self.counted(day, 20)
        self.assertEqual(self.look(3), ["Tuttiphon: The Navidrome plugin is silent"])

    def test_never_used_or_given_up(self):
        for day in ("2026-12-26", "2026-12-27", "2026-12-28"):
            self.counted(day, 20)
        self.assertEqual(self.look(), [])             # it never passed on a play
        self.live("2026-12-20")
        self.key = False
        self.assertEqual((self.look(3), alerts.items()), ([], []))

    def test_an_account_that_may_not_sign_in(self):
        self.live("2026-12-20")
        for day in ("2026-12-26", "2026-12-27", "2026-12-28"):
            self.counted(day, 20)
        self.cfg["accounts"] = {self.user.lower(): {"role": "none"}}   # its plays are not kept
        self.assertEqual(self.look(), [])


class ReviewTest(AlertCase):
    def setUp(self):
        super().setUp()
        self.list = ["new|Band A", "untagged-14", "low|p1|9", "offer|notify"]

    def look(self, now=SUNDAY, weeks=0):
        alerts.review(self.cfg, lambda: [{"key": k, "title": f"<{k}>"} for k in self.list], now + weeks * 7 * 24 * HOUR)
        out, self.sent = self.sent, []
        return out

    def test_only_what_is_new_and_once_a_week(self):
        self.assertEqual(self.look(), [])             # the first time: only remembered
        self.assertEqual(self.look(weeks=1), [])
        self.list = ["new|Band A", "untagged-15", "low|p1|8", "offer|opus", "auto|Band B", "deezer-3", "alert|backup|1"]
        self.assertEqual(self.look(weeks=2), [])      # other counts, offers, what has its own message
        self.list += ["new|Band C", "low|p2|3"]
        self.assertEqual(self.look(weeks=3), [("Tuttiphon: 2 new things to review", "<new|Band C> · 1 more under “To review”")])
        self.list += ["new|Band D"]
        self.assertEqual(self.look(SUNDAY + 3 * HOUR, weeks=3), [])
        self.assertEqual(self.look(weeks=4), [("Tuttiphon: 1 new thing to review", "<new|Band D>")])

    def test_it_names_bands_but_no_people(self):
        self.look()                                   # an ntfy topic can be read along
        self.list += ["child|jonas", "taste-world|jonas|kinder"]
        self.assertEqual(self.look(weeks=1), [("Tuttiphon: 2 new things to review", "Look under “To review” on the home page.")])

    def test_one_more_playlist_nobody_listens_to(self):
        self.list = ["unused|a+b+c+d"]
        self.look()
        self.list = ["unused|a+c+d"]
        self.assertEqual(self.look(weeks=1), [])
        self.list = ["unused|a+c+d+e"]
        self.assertEqual(len(self.look(weeks=2)), 1)

    def test_not_at_night_and_not_too_late(self):
        self.look()
        self.list.append("new|Band C")
        next_sunday = SUNDAY + 7 * 24 * HOUR
        self.assertEqual(self.look(next_sunday.replace(hour=9)), [])
        self.assertEqual(self.look(next_sunday.replace(hour=23)), [])
        self.assertEqual(self.look(next_sunday + 4 * 24 * HOUR), [])   # Tuttiphon was off until Thursday
        self.assertEqual(len(self.look(next_sunday + 7 * 24 * HOUR)), 1)   # then the Sunday after

    def test_not_delivered_comes_again(self):
        self.look()
        self.list.append("new|Band C")
        self.arrives = False
        self.assertEqual(self.look(weeks=1), [])
        self.arrives = True
        self.assertEqual(len(self.look(SUNDAY + HOUR, weeks=1)), 1)

    def test_turned_off(self):
        self.look()
        self.list.append("new|Band C")
        self.cfg["settings"]["notify"]["events"]["todo"] = False
        self.assertEqual(self.look(weeks=1), [])

    def test_in_the_language_of_the_reader(self):
        with i18n.speaking("de"):
            title, _text = alerts._works_again(["backup"])()
        self.assertEqual(title, "Tuttiphon: Läuft wieder")


class ShorterListTest(unittest.TestCase):
    """“To review” leaves out what needs nobody, and what was hidden stays hidden."""

    def setUp(self):
        self.cfg = base_config()
        self.lib = Library([song(f"s{k}", artist="Band A") for k in range(20)])

    def keys(self, stats=None):
        return [x["key"] for x in suggest.inbox(self.cfg, self.lib, {}, stats or {}, [], {})]

    def test_bands_that_are_gone(self):
        self.cfg["welten"][0].setdefault("artists", []).append("No Longer Here")
        self.assertFalse([k for k in self.keys() if k.startswith("gone")])

    def test_new_songs_that_get_their_stars_by_themselves(self):
        st = self.cfg["settings"]
        self.assertIn("deezer-5", self.keys({"new": 5}))
        st["watch"] = {"enabled": True, "deezer": True}
        self.assertNotIn("deezer-5", self.keys({"new": 5}))
        for part, off in (("watch", {"enabled": True, "deezer": False}), ("deezer", {"refresh": False}),
                          ("analysis", {"night": {"enabled": False}})):
            with mock.patch.dict(st, {part: {**(st.get(part) or {}), **off}}):
                self.assertIn("deezer-5", self.keys({"new": 5}), part)   # nobody else does it

    def test_hidden_stays_hidden(self):
        hidden = suggest.is_hidden
        self.assertTrue(hidden("untagged-9", {"untagged-14", "untagged-3"}))
        self.assertFalse(hidden("untagged-15", {"untagged-14"}))         # one more than then
        self.assertTrue(hidden("low|p1|3", {"low|p1|9"}))
        self.assertFalse(hidden("low|p2|3", {"low|p1|9"}))
        self.assertFalse(hidden("new|Band-3", {"new|Band-9"}))           # not a count
        self.assertTrue(hidden("cred", {"cred"}))


class HiddenTest(unittest.TestCase):
    """A note that was hidden comes back when there is more of it – not because there is less, or the same in another order."""

    def test_every_kind(self):
        for hidden, back, stays in (
                (["untagged-14"], ["untagged-15"], ["untagged-14", "untagged-3"]), (["stray|4"], ["stray|5"], ["stray|1"]),
                (["deezer-7"], ["deezer-8"], ["deezer-6"]), (["low|p1|9"], ["low|p2|9"], ["low|p1|3", "low|p1|12"]),
                (["unused|a+b"], ["unused|a+b+c"], ["unused|b+a", "unused|b"]), (["unused|a", "unused|b"], [], ["unused|a+b"]),
                (["autowelten|x+y"], ["autowelt|z"], ["autowelt|x"]), (["autowelt|x", "autowelt|y"], [], ["autowelten|x+y"]),
                (["dup|a+b", "dup|c+d"], ["dup|b+c", "dup|a+b+c"], ["dup|b+a"]), (["cred"], ["credx", "hand|cred"], ["cred"])):
            for key in back:
                self.assertFalse(suggest.is_hidden(key, set(hidden)), (hidden, key))
            for key in stays:
                self.assertTrue(suggest.is_hidden(key, set(hidden)), (hidden, key))


if __name__ == "__main__":
    unittest.main()

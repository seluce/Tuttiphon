"""The server log (stdout – docker logs) is always English, whatever the server language; the run log in the
interface keeps the server language."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from app import events, i18n, langzeit, tasks, web
from app.config import LOG_DIR
from app.i18n import _, _s, _sn, english, join, said
from app.navidrome import NavidromeError
from app.rules import Library


@env.german   # the run log in German, the server log in English
class ServerLogTest(unittest.TestCase):
    def printed(self, fn):
        out = io.StringIO()
        with redirect_stdout(out):
            fn()
        return [line.split("] ", 1)[1] for line in out.getvalue().splitlines()]

    def test_translated_text_knows_its_english_form(self):
        text = _s("Tuttiphon {version} is starting", version="1.0")
        self.assertEqual(text, "Tuttiphon 1.0 startet")
        self.assertEqual(english(text), "Tuttiphon 1.0 is starting")
        self.assertEqual(english(_sn(2, "{n} song in Navidrome.", "{n} songs in Navidrome.")), "2 songs in Navidrome.")
        self.assertEqual(english(_("Shut down.")), "Shut down.")
        nested = _s("Canceling the running task “{name}”, saving its progress …", name=_s("Update everything"))
        self.assertIn("Alles aktualisieren", nested)
        self.assertEqual(english(nested), "Canceling the running task “Update everything”, saving its progress …")

    def test_gluing_keeps_both_forms(self):
        line = "▶ " + _s("Update everything") + " – 18.10.2026"
        self.assertEqual((line, english(line)), ("▶ Alles aktualisieren – 18.10.2026", "▶ Update everything – 18.10.2026"))
        both = join(", ", [_s("{step}: ok", step=_s("Write playlists")), "x"])
        self.assertEqual(english(both), "Write playlists: ok, x")
        error = RuntimeError(_s("A task is already running."))
        self.assertEqual(english("❌ " + said(error)), "❌ A task is already running.")
        self.assertEqual(english(_s("(Startup overview not possible: {error})", error=error)),
                         "(Startup overview not possible: A task is already running.)")

    def test_stays_a_normal_string(self):
        text = _s("Shut down.")
        self.assertEqual(json.dumps({"a": text}, ensure_ascii=False), '{"a": "Beendet."}')
        self.assertEqual(english(copy.deepcopy({"a": text})["a"]), "Shut down.")
        self.assertEqual({text: 1}["Beendet."], 1)
        self.assertEqual(english("plain"), "plain")

    def test_events_print_english(self):
        lines = self.printed(lambda: events.say(_s("Backup failed: {error}", error=_s("Shut down."))))
        self.assertEqual(lines, ["Backup failed: Shut down."])

    def test_a_file_name_that_is_not_utf8(self):
        """E.g. from an old archive: the logs and the answers show it with a “?” instead of failing."""
        name = os.fsdecode(b"M\xe4rz.flac")
        runner = tasks.TaskRunner()
        self.addCleanup(LOG_DIR.joinpath("odd.log").unlink, missing_ok=True)
        for echo in (False, True):
            runner.echo = echo
            with LOG_DIR.joinpath("odd.log").open("w", encoding="utf-8") as runner.logfile, \
                    io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as out:   # strict, like a terminal in UTF-8
                with redirect_stdout(out):
                    runner.log(_s("Backup failed: {error}", error=name))
                    events.say(name)
                self.assertIn("Backup failed: M?rz.flac\n", out.buffer.getvalue().decode())
            self.assertIn("M?rz.flac\n", LOG_DIR.joinpath("odd.log").read_text(encoding="utf-8"))
        handler = web.Handler.__new__(web.Handler)
        handler._renewed = None
        with mock.patch.object(handler, "_send") as sent:
            handler._json({"files": [name, "Käfer.flac"], **runner.status()})
        self.assertEqual(json.loads(sent.call_args.args[0])["files"], ["M?rz.flac", "Käfer.flac"])

    def test_run_log_in_server_language_server_log_in_english(self):
        runner = tasks.TaskRunner()
        lines = self.printed(lambda: (runner.log("━━ " + _s("Write playlists") + " ━━"),
                                      runner.log(_s("  ✓ Original archived."))))
        self.assertEqual(lines, ["━━ Write playlists ━━"])   # indented lines stay in the run log only
        self.assertEqual([x[2] for x in runner.lines][-2:], ["━━ Playlists schreiben ━━", "  ✓ Original archiviert."])

    def test_an_error_of_a_step(self):
        def fail(_self, ctx, **_opts):
            raise NavidromeError(_("Credentials incomplete for user '{user}'", user="anna"))
        with mock.patch.object(tasks.TaskRunner, "_step_scan", fail), mock.patch("app.notify.after_run"), \
                mock.patch.object(tasks.TaskRunner, "_langzeit", lambda _s, opts: None):
            runner = tasks.TaskRunner()
            runner.name = "x"
            printed = self.printed(lambda: runner._run_locked(["scan"], {}))
        for lines, text in ((printed, "Credentials incomplete for user 'anna'"),
                            ([x[2] for x in runner.lines], "Zugangsdaten unvollständig für Benutzer 'anna'")):
            self.assertIn("❌ " + text, lines)
            self.assertIn("NavidromeError: " + text, lines)

    def test_the_long_term_maintenance(self):
        lines = []
        self.addCleanup(langzeit.STATE_FILE.unlink, missing_ok=True)
        with mock.patch.object(langzeit, "expire_trash", return_value=["Party"]), mock.patch.object(langzeit, "_age_marks", return_value=2), \
                mock.patch("app.liedtext.compact", return_value=(3 << 20, 1 << 20)):
            langzeit.run(Library([]), log=lines.append)
        self.assertIn("Liedtext-Index verdichtet", lines[-1])
        self.assertEqual(english(lines[-1]), "Long-term maintenance: 1 playlist removed from the trash (Party); 2 old skip marks "
                                             "removed; Lyrics index compacted (3 → 1 MB).")

    def test_first_line_of_a_run_has_the_date_format_of_its_language(self):
        entries = []
        for lang, name, form in (("de", "Alles aktualisieren", "%d.%m.%Y %H:%M"), ("en", "Update everything", "%Y-%m-%d %H:%M"),
                                 ("es", "Actualizar todo", "%d/%m/%Y %H:%M")):
            with self.subTest(lang), mock.patch.object(i18n, "server_lang", lambda: lang), \
                    mock.patch.object(tasks.TaskRunner, "_step_scan", lambda _s, ctx, **o: True), \
                    mock.patch.object(tasks.TaskRunner, "_langzeit", lambda _s, opts: None), \
                    mock.patch("app.notify.after_run", entries.append):
                runner = tasks.TaskRunner()
                runner.name = _s("Update everything")
                printed = self.printed(lambda: runner._run_locked(["scan"], {}))
                start = dt.datetime.fromisoformat(entries[-1]["start"])
                self.assertEqual(runner.lines[0][2], f"▶ {name} – {start.strftime(form)}")
                self.assertEqual(printed[0], f"▶ Update everything – {start:%Y-%m-%d %H:%M}")


if __name__ == "__main__":
    unittest.main()

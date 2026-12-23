"""“Update everything” converts first, and Navidrome only scans at the end: until then the song list names the files that
have just been converted by their originals. The steps in between – lyrics, sound analysis, the mixes – work with the new
files all the same (rules.Library.real_path(), opus.moved_to()). Real files created in the test; needs ffmpeg."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import io
import shutil
import unittest
from unittest import mock

from app import config, feedback, library, lyrics, mixer, opus
from app.rules import Library
from app.tasks import TaskRunner, new_song_ids
from tests.python.factory import base_config, song
from tests.python.test_convert_safety import HAVE, tone


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class ConvertedPathsTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.folder = env.MUSIC / "Umgewandelt" / "Album"
        self.addCleanup(shutil.rmtree, env.MUSIC / "Umgewandelt", True)
        self.addCleanup(shutil.rmtree, env.ARCHIVE / "Umgewandelt", True)
        self.addCleanup(opus.MOVED.clear)
        self.cfg = base_config()
        self.cfg["settings"]["opus"] = {"enabled": True, "formats": ["flac"], "minAgeMinutes": 0, "owner": None, "jobs": 2}
        tone(self.folder / "1.flac", 1)   # Song 1 and Song 2 are converted, Song 3 is an MP3
        tone(self.folder / "2.flac", 1)
        tone(self.folder / "3.mp3", 1, args=())
        self.paths = {f"s{n}": f"Umgewandelt/Album/{n}.{ext}" for n, ext in ((1, "flac"), (2, "flac"), (3, "mp3"))}
        self.lib = Library([song(sid, title=f"Song {sid}", artist=f"Band {ab}") for sid, ab in zip(self.paths, "ABA")])
        self.lib.path_loader = lambda: dict(self.paths)   # as Navidrome's last scan found them

    def convert(self, **op):
        res = opus.run({**self.cfg, "settings": {**self.cfg["settings"], "opus": {**self.cfg["settings"]["opus"], **op}}},
                       log=lambda *_: None)
        self.assertEqual((res["converted"], res["errors"]), (2, 0))

    def real(self):
        return [self.lib.real_path(i).rsplit("/", 1)[-1] for i in range(3)]

    def test_the_song_list_names_the_new_file(self):
        self.assertEqual(self.real(), ["1.flac", "2.flac", "3.mp3"])
        for mode, codec, new in (("archive", "opus", "opus"), ("delete", "aac", "m4a")):
            with self.subTest(mode=mode, codec=codec):
                self.convert(original=mode, codec=codec)
                self.assertEqual(self.real(), [f"1.{new}", f"2.{new}", "3.mp3"])
                entries = [x for x in mixer.m3u(self.lib, [0, 1, 2], "Mix").splitlines() if not x.startswith("#")]
                self.assertEqual([(env.PLAYLISTS / x).exists() for x in entries], [True] * 3)
                self.assertEqual(new_song_ids(self.cfg, self.lib, [self.folder / "2.flac"]), {"s2"})
            tone(self.folder / "1.flac", 1)   # the original put back: it is the one again
            tone(self.folder / "2.flac", 1)
            self.assertEqual(self.real(), ["1.flac", "2.flac", "3.mp3"])
            (self.folder / f"1.{new}").unlink()
            (self.folder / f"2.{new}").unlink()

    def test_every_other_path_stays_as_it_is(self):
        self.convert(original="keep")
        self.assertEqual(self.real(), ["1.flac", "2.flac", "3.mp3"])
        (self.folder / "1.flac").unlink()   # gone, but not converted by Tuttiphon
        self.assertEqual(self.real(), ["1.flac", "2.flac", "3.mp3"])

    def test_one_run_converts_searches_lyrics_and_writes_the_mix(self):
        self.cfg["playlists"] = [{"id": "m1", "person": "niklas", "welt": "kinder", "stil": "*", "type": "mix",
                                  "status": "aktiv", "mix": {"size": 5, "perArtist": 0, "perAlbum": 0}}]
        self.cfg["settings"]["analysis"] = {"enabled": False}
        config.save_config(self.cfg)
        self.addCleanup(env.clear_dir, env.PLAYLISTS)
        self.addCleanup(mixer.MIX_STATE.unlink, missing_ok=True)
        self.addCleanup(feedback.HISTORY.unlink, missing_ok=True)
        self.addCleanup(lyrics.STATE_FILE.unlink, missing_ok=True)

        class Client:
            def find(self, artist, title, album, duration, first=False):
                return {"synced": f"[00:01.00] {title}", "plain": None, "instrumental": False}
        runner = TaskRunner()
        runner._langzeit = lambda opts: None
        with mock.patch.object(library.CACHE, "get", return_value=self.lib), \
                mock.patch.object(lyrics, "_clients", lambda *a, **k: [("lrclib", Client())]), \
                contextlib.redirect_stdout(io.StringIO()):
            runner.start(["flac", "lyrics", "playlists"], background=False)
        said = [x["text"] for x in runner.status()["lines"]]
        self.assertEqual(runner.results, dict.fromkeys(("flac", "lyrics", "playlists"), "ok"), said)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         ["1.lrc", "1.opus", "2.lrc", "2.opus", "3.lrc", "3.mp3"], said)
        mix, = env.PLAYLISTS.glob("*.m3u")
        entries = [x for x in mix.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        self.assertEqual(sorted(x.rsplit("/", 1)[-1] for x in entries), ["1.opus", "2.opus", "3.mp3"])


if __name__ == "__main__":
    unittest.main()

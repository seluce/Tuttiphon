"""Loudness normalization (ReplayGain): reading measurements, album loudness, tag values – and with real files created
in the test: the values are in there afterwards, the audio is bit-identical, other tags stay, foreign values stay untouched.
The file tests need ffmpeg and mutagen (skipped otherwise)."""
from tests.python import env  # noqa: F401  (before app.*)

import errno
import os
import shutil
import subprocess
import time
import unittest
from unittest import mock

from app import config, lautstaerke
from app.rules import Library
from tests.python.factory import base_config, song

SUMMARY = """[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:          -9.8 LUFS
    Threshold: -20.0 LUFS

  True peak:
    Peak:        0.8 dBFS
"""
HAVE = bool(shutil.which("ffmpeg")) and lautstaerke.available()[0]


def make(path, freq=440, volume=0.5, fmt="opus", title="Testlied"):
    """Short audio file with a title tag."""
    path.parent.mkdir(parents=True, exist_ok=True)
    codec = {"opus": ["-c:a", "libopus", "-b:a", "64k"], "mp3": ["-c:a", "libmp3lame", "-b:a", "128k"],
             "flac": ["-c:a", "flac"], "m4a": ["-c:a", "aac"], "aac": ["-c:a", "aac", "-f", "adts"]}[fmt]
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=4",
                    "-af", f"volume={volume}", *codec, "-metadata", f"title={title}", "-metadata", "artist=Band A",
                    str(path)], check=True)
    return path


def audio_md5(path):
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "md5", "-"],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


class CalculationTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(lautstaerke.parse_ebur128(SUMMARY), (-9.8, 0.8))
        self.assertIsNone(lautstaerke.parse_ebur128("nichts"))
        self.assertIsNone(lautstaerke.parse_ebur128(SUMMARY.replace("-9.8 LUFS", "-70.0 LUFS")))   # nothing above the gate

    def test_album_and_values(self):
        self.assertAlmostEqual(lautstaerke.album_loudness([(-10, -1, 100), (-10, -3, 300)])[0], -10, places=6)
        loud, peak = lautstaerke.album_loudness([(-6, 0.5, 60), (-12, -2, 60)])
        self.assertTrue(-9 < loud < -7.9)                          # energy mean is closer to the loud song
        self.assertEqual(peak, 0.5)
        v = lautstaerke.tag_values((-9.8, 0.8), (-8.0, 1.2))
        self.assertEqual(v["REPLAYGAIN_TRACK_GAIN"], "-8.20 dB")    # −18 LUFS reference
        self.assertEqual(v["REPLAYGAIN_ALBUM_GAIN"], "-10.00 dB")
        self.assertEqual(v["REPLAYGAIN_TRACK_PEAK"], f"{10 ** (0.8 / 20):.6f}")
        self.assertEqual(lautstaerke.tag_values((-20, -3))["REPLAYGAIN_TRACK_GAIN"], "+2.00 dB")


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class FilesTest(unittest.TestCase):
    def setUp(self):
        self.dir = env.MUSIC / "Laut" / "Album"
        shutil.rmtree(self.dir, ignore_errors=True)
        lautstaerke.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(lautstaerke.STATE_FILE.unlink, missing_ok=True)

    def test_write_keeps_audio_and_other_tags(self):
        for fmt in ("opus", "mp3", "flac"):
            path = make(self.dir / f"a.{fmt}", fmt=fmt)
            before = audio_md5(path)
            values = lautstaerke.tag_values((-9.5, -1.0), (-9.0, -0.5))
            self.assertIs(lautstaerke.write_tags(path, values), True, fmt)
            self.assertEqual(audio_md5(path), before, fmt)          # audio unchanged
            got = lautstaerke.read_tags(path)
            self.assertEqual({k: got[k] for k in values}, values, fmt)
            import mutagen
            f = mutagen.File(str(path), easy=True)
            self.assertEqual(f["title"][0], "Testlied", fmt)          # other tags stay
            self.assertEqual(list(self.dir.glob(".*.tmp")), [])       # no temporary file left

    def test_the_copy_is_on_the_disk_before_it_replaces_the_original(self):
        path = make(self.dir / "a.opus")
        before, synced = path.read_bytes(), []
        with mock.patch("os.fsync", side_effect=lambda fd: synced.append(os.fstat(fd).st_ino)):
            self.assertIs(lautstaerke.write_tags(path, lautstaerke.tag_values((-9.0, -1.0))), True)
        self.assertEqual(synced, [path.stat().st_ino])
        path.write_bytes(before)
        with mock.patch("os.fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):   # NFS says it only here
            self.assertIn("No space left", lautstaerke.write_tags(path, lautstaerke.tag_values((-9.0, -1.0))))
        self.assertEqual((path.read_bytes(), [p.name for p in self.dir.iterdir()]), (before, ["a.opus"]))

    def test_run_measures_writes_and_leaves_foreign_values(self):
        loud = make(self.dir / "01.opus", volume=0.9)
        quiet = make(self.dir / "02.opus", volume=0.1)
        foreign = make(self.dir / "03.opus")
        lautstaerke.write_tags(foreign, {"REPLAYGAIN_TRACK_GAIN": "-3.00 dB", "REPLAYGAIN_TRACK_PEAK": "0.500000"})
        lib = Library([song(f"s{k}", album_id="al-x", duration=4) for k in (1, 2, 3)])
        lib.path_loader = lambda: ({"s1": "Laut/Album/01.opus", "s2": "Laut/Album/02.opus", "s3": "Laut/Album/03.opus"}, {})
        cfg = base_config()
        cfg["settings"]["loudness"] = {"enabled": True}
        with mock.patch("app.opus.music_dir", return_value=env.MUSIC):
            out = lautstaerke.run(cfg, lib, log=lambda *_: None, budget=0)
            self.assertEqual((out["measured"], out["written"], out["skipped"]), (3, 2, 1))
            a, b = lautstaerke.read_tags(loud), lautstaerke.read_tags(quiet)
            ga, gb = (float(x["REPLAYGAIN_TRACK_GAIN"].split()[0]) for x in (a, b))
            self.assertGreater(gb - ga, 15)                           # quiet song is raised clearly
            self.assertEqual(a["REPLAYGAIN_ALBUM_GAIN"], b["REPLAYGAIN_ALBUM_GAIN"])
            self.assertEqual(lautstaerke.read_tags(foreign)["REPLAYGAIN_TRACK_GAIN"], "-3.00 dB")
            again = lautstaerke.run(cfg, lib, log=lambda *_: None, budget=0)
        self.assertEqual((again["measured"], again["written"]), (0, 0))   # nothing twice
        self.assertEqual(lautstaerke.pending(cfg, lib), 0)

    def test_hard_linked_file_stays_as_it_is(self):
        path = make(self.dir / "01.opus")
        seed = env.ROOT / "downloads-01.opus"   # e.g. the torrent program still shares the file Lidarr imported
        os.link(path, seed)
        self.addCleanup(seed.unlink, missing_ok=True)
        before = path.read_bytes()
        res = lautstaerke.write_tags(path, lautstaerke.tag_values((-9.0, -1.0)))
        self.assertIsNot(res, True)
        self.assertEqual((path.read_bytes(), os.stat(path).st_ino), (before, os.stat(seed).st_ino))   # link intact
        lib = Library([song("s1", album_id="al-l", duration=4)])
        lib.path_loader = lambda: ({"s1": "Laut/Album/01.opus"}, {})
        cfg = base_config()
        cfg["settings"]["loudness"] = {"enabled": True}
        lines = []
        with mock.patch("app.opus.music_dir", return_value=env.MUSIC):
            out = lautstaerke.run(cfg, lib, log=lines.append, budget=0)
            self.assertEqual((out["measured"], out["written"], out["linked"], out["errors"]), (1, 0, 1, 0))
            self.assertTrue(any("hard link" in x for x in lines), lines)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(lautstaerke.pending(cfg, lib), 0)   # does not make every night analysis due
            seed.unlink()   # shared no longer: the values follow
            out = lautstaerke.run(cfg, lib, log=lambda *_: None, budget=0)
        self.assertEqual((out["written"], out["linked"]), (1, 0))
        self.assertIn("REPLAYGAIN_TRACK_GAIN", lautstaerke.read_tags(path))

    def test_keeps_owner_permissions_and_id3_version(self):
        from mutagen.id3 import ID3
        mp3 = self.dir / "a.mp3"
        mp3.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=3", "-c:a",
                        "libmp3lame", "-id3v2_version", "3", "-metadata", "title=Alt", str(mp3)], check=True)
        self.assertEqual(ID3(str(mp3)).version[:2], (2, 3))
        os.chmod(mp3, 0o640)
        st = os.stat(mp3)
        self.assertIs(lautstaerke.write_tags(mp3, lautstaerke.tag_values((-9.0, -1.0)), owner="4321:4321"), True)
        tags = ID3(str(mp3))
        self.assertEqual(tags.version[:2], (2, 3))   # some players read only ID3v2.3
        self.assertEqual(str(tags["TIT2"]), "Alt")
        after = os.stat(mp3)
        self.assertEqual((after.st_mode & 0o7777, after.st_uid, after.st_gid), (0o640, st.st_uid, st.st_gid))

    def test_measure_runs_with_low_priority_in_its_own_group(self):
        seen = {}

        class Proc:
            returncode = 0

            def __init__(self, cmd, **kw):
                seen.update(cmd=cmd, **kw)

            def communicate(self, timeout=None):
                return "", SUMMARY
        with mock.patch.object(lautstaerke.subprocess, "Popen", Proc):
            self.assertEqual(lautstaerke.measure("x.flac"), (-9.8, 0.8))
        self.assertTrue(seen["start_new_session"])   # "Cancel" ends the whole group
        if shutil.which("nice"):
            self.assertEqual(seen["cmd"][1:3], ["-n", "19"])

    def test_off_by_default(self):
        cfg = base_config()
        self.assertEqual(lautstaerke.run(cfg, Library([song("a")]), log=lambda *_: None)["measured"], 0)
        with self.assertRaises(ValueError):
            config.validate_config({**cfg, "settings": {**cfg["settings"], "loudness": {"enabled": "ja"}}})


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class OtherTagsTest(unittest.TestCase):
    """Whatever else is in the tags stays as it was, and values of other programs are recognized."""
    VALUES = lautstaerke.tag_values((-9.0, -1.0), (-8.0, -1.0))

    def setUp(self):
        self.dir = env.MUSIC / "Laut" / "Tags"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def content(self, path):
        import mutagen
        tags = type(mutagen.File(str(path)))(str(path), translate=False).tags
        return {k: getattr(v, "text", None) or getattr(v, "people", None) for k, v in tags.items()
                if "REPLAYGAIN" not in k}

    def old_tags(self):
        from mutagen.id3 import ID3, IPLS, TCON, TIT2, TMOO, TORY, TPE1, TXXX, TYER
        tags = ID3()
        for frame in (TIT2(encoding=1, text="Lied"), TPE1(encoding=1, text=["Band A", "Band B"]),
                      TCON(encoding=1, text=["Rock", "Pop"]), TXXX(encoding=1, desc="ARTISTS", text=["Band A", "Band B"]),
                      TYER(encoding=0, text="2001"), TORY(encoding=0, text="1999"), TMOO(encoding=1, text="Calm"),
                      IPLS(encoding=0, people=[["producer", "P"]])):
            tags.add(frame)
        return tags

    def test_id3v23_keeps_its_frames(self):
        from mutagen.id3 import ID3
        path = make(self.dir / "a.mp3", fmt="mp3")
        self.old_tags().save(str(path), v2_version=3, v23_sep=None)
        old = b"TAG" + b"Lied".ljust(94, b"\0") + b"a comment".ljust(30, b"\0") + b"\x11"
        path.write_bytes(path.read_bytes() + old)
        before = self.content(path)
        self.assertEqual((before["TPE1"], before["TYER"]), (["Band A", "Band B"], ["2001"]))
        self.assertIs(lautstaerke.write_tags(path, self.VALUES), True)
        self.assertEqual(self.content(path), before)
        self.assertEqual(ID3(str(path)).version[:2], (2, 3))
        self.assertTrue(path.read_bytes().endswith(old))   # the ID3v1 tag as well
        self.assertEqual(lautstaerke.read_tags(path), self.VALUES)

    def test_id3_in_wav(self):
        from mutagen.wave import WAVE
        path = self.dir / "a.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(path)], check=True)
        f = WAVE(str(path))
        f.add_tags()
        for frame in self.old_tags().values():
            f.tags.add(frame)
        f.save(v2_version=3, v23_sep=None)
        before = self.content(path)
        self.assertIs(lautstaerke.write_tags(path, self.VALUES), True)
        self.assertEqual((self.content(path), WAVE(str(path)).tags.version[:2]), (before, (2, 3)))

    def test_refuses_when_another_tag_would_change(self):
        path = make(self.dir / "a.mp3", fmt="mp3")
        # ID3v2.2 with a frame mutagen does not know: it would not be saved
        frames = b"TT2\0\0\5\0Lied" + b"ZZX\0\0\x14" + b"x" * 20 + b"\0" * 40
        path.write_bytes(b"ID3\2\0\0\0\0\0" + bytes([len(frames)]) + frames + path.read_bytes())
        before = path.read_bytes()
        self.assertIn("other tags", lautstaerke.write_tags(path, self.VALUES))
        self.assertEqual((path.read_bytes(), os.listdir(self.dir)), (before, ["a.mp3"]))

    def test_formats_recognized_only_by_name(self):
        from mutagen.id3 import ID3, TIT2
        bare = make(self.dir / "a.mp3", fmt="mp3")
        ID3(str(bare)).delete()
        both = make(self.dir / "b.flac", fmt="flac")   # an ID3 tag in front of the FLAC
        tags = ID3()
        tags.add(TIT2(encoding=3, text="Lied"))
        tags.save(str(both))
        locked = make(self.dir / "c.flac", fmt="flac")
        locked.chmod(0o444)
        for path in (bare, both, locked):
            self.assertIs(lautstaerke.write_tags(path, self.VALUES), True, path.name)
            self.assertEqual(lautstaerke.read_tags(path), self.VALUES)
        self.assertEqual(locked.stat().st_mode & 0o777, 0o444)

    def test_file_replaced_while_writing_wins(self):
        path = make(self.dir / "a.flac", fmt="flac")

        def upgrade(tmp, *_):
            new = self.dir / "new.part"
            new.write_bytes(b"better file")
            os.replace(new, path)
        with mock.patch.object(lautstaerke, "_keep_owner", side_effect=upgrade):
            self.assertIsNot(lautstaerke.write_tags(path, self.VALUES), True)
        self.assertEqual((path.read_bytes(), os.listdir(self.dir)), (b"better file", ["a.flac"]))

    def test_readable_for_others_even_if_the_permissions_cannot_be_set(self):
        path = make(self.dir / "a.flac", fmt="flac")
        path.chmod(0o444)
        with mock.patch.object(lautstaerke, "_keep_owner"):   # allowed to change the owner, but then not the permissions
            self.assertIs(lautstaerke.write_tags(path, self.VALUES), True)
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class RunAgainTest(unittest.TestCase):
    """What a later run does with files that were renamed, replaced, converted or have values already."""

    def setUp(self):
        self.dir = env.MUSIC / "Laut" / "Wieder"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        lautstaerke.STATE_FILE.unlink(missing_ok=True)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(lautstaerke.STATE_FILE.unlink, missing_ok=True)
        self.cfg = base_config()
        self.cfg["settings"]["loudness"] = {"enabled": True}

    def lib(self, songs):
        """songs: {id: file name} – all in one album"""
        lib = Library([song(i, album_id="al-w", duration=4) for i in songs])
        lib.path_loader = lambda: ({i: f"Laut/Wieder/{name}" for i, name in songs.items()}, {})
        return lib

    def run_with(self, songs):
        lib = self.lib(songs)
        with mock.patch("app.opus.music_dir", return_value=env.MUSIC):
            out = lautstaerke.run(self.cfg, lib, log=lambda *_: None, budget=0)
            return {k: out[k] for k in ("measured", "written", "skipped", "errors")}, lautstaerke.pending(self.cfg, lib)

    def tags(self, name):
        return lautstaerke.read_tags(self.dir / name)

    def album_gains(self, *names):
        return {self.tags(name)["REPLAYGAIN_ALBUM_GAIN"] for name in names}

    def test_own_values_are_known_after_a_rename(self):
        make(self.dir / "1.opus", volume=0.2)
        make(self.dir / "2.opus", volume=0.1)
        self.run_with({"s1": "1.opus", "s2": "2.opus"})
        before = self.album_gains("1.opus", "2.opus")
        os.rename(self.dir / "1.opus", self.dir / "01 Lied.opus")
        os.rename(self.dir / "2.opus", self.dir / "02 Lied.opus")
        lautstaerke.write_tags(self.dir / "02 Lied.opus", {"REPLAYGAIN_TRACK_GAIN": "-3.00 dB"})   # someone else since then
        songs = {"s1": "01 Lied.opus", "s2": "02 Lied.opus"}
        self.assertEqual(self.run_with(songs), ({"measured": 2, "written": 0, "skipped": 1, "errors": 0}, 0))
        make(self.dir / "3.opus", volume=0.9)
        self.assertEqual(self.run_with({**songs, "s3": "3.opus"})[0]["written"], 2)
        self.assertEqual(len(self.album_gains("01 Lied.opus", "3.opus")), 1)
        self.assertEqual(self.album_gains("02 Lied.opus"), before)
        self.assertEqual(self.tags("02 Lied.opus")["REPLAYGAIN_TRACK_GAIN"], "-3.00 dB")

    def test_own_values_are_known_after_a_conversion_and_without_the_state(self):
        make(self.dir / "1.flac", volume=0.2, fmt="flac")
        self.run_with({"s1": "1.flac"})
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.dir / "1.flac"), "-c:a", "libopus",
                        str(self.dir / "1.opus")], check=True)
        (self.dir / "1.flac").unlink()
        self.assertIn("REPLAYGAIN_TRACK_GAIN", self.tags("1.opus"))   # they came along
        make(self.dir / "2.opus", volume=0.9)
        songs = {"n1": "1.opus", "n2": "2.opus"}   # a new id
        self.assertEqual(self.run_with(songs)[0], {"measured": 2, "written": 2, "skipped": 0, "errors": 0})
        self.assertEqual(len(self.album_gains("1.opus", "2.opus")), 1)
        lautstaerke.STATE_FILE.unlink()
        self.assertEqual(self.run_with(songs), ({"measured": 2, "written": 0, "skipped": 0, "errors": 0}, 0))
        self.assertTrue(all(e.get("w") for e in lautstaerke.load()["songs"].values()))

    def test_replaced_file_gets_values_again(self):
        path = make(self.dir / "1.mp3", volume=0.1, fmt="mp3")
        songs = {"s1": "1.mp3"}
        self.run_with(songs)
        quiet = self.tags("1.mp3")
        self.assertEqual(self.run_with(songs), ({"measured": 0, "written": 0, "skipped": 0, "errors": 0}, 0))
        make(self.dir / "new.mp3", volume=0.9, fmt="mp3")
        os.replace(self.dir / "new.mp3", path)
        with mock.patch("app.opus.music_dir", return_value=env.MUSIC):
            self.assertEqual(lautstaerke.pending(self.cfg, self.lib(songs)), 1)   # makes the night analysis due
        self.assertEqual(self.run_with(songs), ({"measured": 1, "written": 1, "skipped": 0, "errors": 0}, 0))
        self.assertNotEqual(self.tags("1.mp3"), quiet)
        # only another tag was edited: nothing to measure
        import mutagen
        f = mutagen.File(str(path), easy=True)
        f["title"] = "A much longer title than the one before"
        f.save()
        os.utime(path, (1, 1))
        self.assertEqual(self.run_with(songs), ({"measured": 0, "written": 0, "skipped": 0, "errors": 0}, 0))
        # replaced while a version up to 2.6.0 was running, which did not remember size and time
        for mark in ({}, {"x": 1}):
            state = lautstaerke.load()
            entry = state["songs"]["s1"]
            entry.pop("s")
            if mark:
                entry.pop("w")
            entry.update(mark)
            lautstaerke.save(state)
            make(path, volume=0.4 if mark else 0.2, fmt="mp3")
            self.assertEqual(self.run_with(songs), ({"measured": 1, "written": 1, "skipped": 0, "errors": 0}, 0))

    def test_tag_edited_while_writing(self):
        import mutagen
        path = make(self.dir / "1.flac", fmt="flac", volume=0.2)
        self.run_with({"s1": "1.flac"})
        make(self.dir / "2.flac", fmt="flac", volume=0.9)   # the album gets another value

        def edit(tmp, *_):
            if not tmp.name.startswith(".1.flac"):
                return
            f = mutagen.File(str(path))
            f["title"] = "Another title, saved by someone else at this moment"
            f.save()
            os.utime(path, (1, 1))
        songs = {"s1": "1.flac", "s2": "2.flac"}
        with mock.patch.object(lautstaerke, "_keep_owner", side_effect=edit):
            self.assertEqual(self.run_with(songs)[0], {"measured": 1, "written": 1, "skipped": 0, "errors": 1})
        self.assertEqual(self.run_with(songs), ({"measured": 0, "written": 1, "skipped": 0, "errors": 0}, 0))
        self.assertEqual(len(self.album_gains("1.flac", "2.flac")), 1)
        self.assertIn("Another title", mutagen.File(str(path))["title"][0])

    def test_album_values_go_when_turned_off(self):
        names = ["1.mp3", "2.m4a", "3.opus"]
        for name in names:
            make(self.dir / name, fmt=name[2:])
        songs = {name: name for name in names}
        self.run_with(songs)
        before = {name: self.tags(name) for name in names}
        self.cfg["settings"]["loudness"]["album"] = False
        self.assertEqual(self.run_with(songs)[0]["written"], 3)
        for name in names:
            self.assertEqual(self.tags(name), {k: v for k, v in before[name].items() if "TRACK" in k}, name)
        self.assertEqual(self.run_with(songs)[0]["written"], 0)
        self.cfg["settings"]["loudness"]["album"] = True
        self.assertEqual(self.run_with(songs)[0]["written"], 3)
        self.assertEqual({name: self.tags(name) for name in names}, before)

    def test_values_of_other_programs_under_other_names(self):
        from mutagen.apev2 import APEv2
        from mutagen.mp4 import MP4, MP4FreeForm
        m4a, mp3 = make(self.dir / "1.m4a", fmt="m4a"), make(self.dir / "2.mp3", fmt="mp3")
        f = MP4(str(m4a))
        f.tags["----:com.apple.iTunes:replaygain_track_gain"] = [MP4FreeForm(b"-3.21 dB")]
        f.save()
        ape = APEv2()
        ape["REPLAYGAIN_TRACK_GAIN"] = "-3.21 dB"
        ape.save(str(mp3))
        before = [m4a.read_bytes(), mp3.read_bytes()]
        self.assertEqual(self.run_with({"s1": "1.m4a", "s2": "2.mp3"}),
                         ({"measured": 2, "written": 0, "skipped": 2, "errors": 0}, 0))
        self.assertEqual([m4a.read_bytes(), mp3.read_bytes()], before)

    def test_symlink_stays_a_link(self):
        make(self.dir / "real.opus")
        os.symlink("real.opus", self.dir / "1.opus")
        songs = {"s1": "1.opus", "s2": "real.opus"}   # the link first
        self.assertEqual(self.run_with(songs), ({"measured": 2, "written": 1, "skipped": 1, "errors": 0}, 0))
        self.assertTrue((self.dir / "1.opus").is_symlink())
        self.assertIn("REPLAYGAIN_TRACK_GAIN", self.tags("real.opus"))
        self.assertEqual(self.run_with(songs)[0]["measured"], 0)

    def test_file_without_place_for_tags_waits(self):
        make(self.dir / "1.aac", fmt="aac")
        self.assertEqual(self.run_with({"s1": "1.aac"}), ({"measured": 1, "written": 0, "skipped": 0, "errors": 1}, 0))
        self.assertEqual(self.run_with({"s1": "1.aac"})[0]["errors"], 0)
        with mock.patch.object(lautstaerke.time, "time", return_value=time.time() + 31 * 86400):
            self.assertEqual(self.run_with({"s1": "1.aac"})[0]["errors"], 1)

    def test_no_space_is_tried_again_in_the_next_run(self):
        make(self.dir / "1.opus")
        with mock.patch.object(lautstaerke, "temp_copy", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.run_with({"s1": "1.opus"})[0]["errors"], 1)
        self.assertEqual(self.run_with({"s1": "1.opus"})[0], {"measured": 0, "written": 1, "skipped": 0, "errors": 0})

    def test_silence_gets_no_values(self):
        make(self.dir / "1.opus", volume=0.2)
        make(self.dir / "2.opus", volume=0)
        songs = {"s1": "1.opus", "s2": "2.opus"}
        self.assertEqual(self.run_with(songs), ({"measured": 1, "written": 1, "skipped": 0, "errors": 1}, 0))
        own = self.tags("1.opus")
        self.assertEqual((own["REPLAYGAIN_ALBUM_GAIN"], self.tags("2.opus")), (own["REPLAYGAIN_TRACK_GAIN"], {}))
        # up to 2.6.0 it was +52 dB, in the album as well – after a rename even taken for the value of another program
        wrong = lautstaerke.tag_values((-70.0, -60.0), (-25.0, -10.0))
        for mark in ({"w": f'{wrong["REPLAYGAIN_TRACK_GAIN"]}|{wrong["REPLAYGAIN_ALBUM_GAIN"]}'}, {"x": 1}):
            state = lautstaerke.load()
            lautstaerke.write_tags(self.dir / "2.opus", wrong)
            state["songs"]["s2"] = {"path": "Laut/Wieder/2.opus", "l": -70.0, "p": -60.0, "d": 4, **mark}
            lautstaerke.save(state)
            if "w" in mark:   # makes the night analysis due
                with mock.patch("app.opus.music_dir", return_value=env.MUSIC):
                    self.assertEqual(lautstaerke.pending(self.cfg, self.lib(songs)), 1)
            self.assertEqual(self.run_with(songs)[1], 0)
            self.assertEqual((self.tags("1.opus"), self.tags("2.opus")), (own, {}))

    def test_album_values_left_behind_by_an_earlier_version(self):
        make(self.dir / "1.opus")
        songs = {"s1": "1.opus"}
        self.run_with(songs)
        state = lautstaerke.load()
        entry = state["songs"]["s1"]
        entry.pop("s")
        entry["w"] = entry["w"].split("|")[0] + "|"   # turned off up to 2.6.0
        lautstaerke.save(state)
        self.cfg["settings"]["loudness"]["album"] = False
        self.assertEqual(self.run_with(songs), ({"measured": 0, "written": 1, "skipped": 0, "errors": 0}, 0))
        self.assertEqual(sorted(self.tags("1.opus")), ["REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK"])

    def test_own_values_taken_for_foreign_ones_by_an_earlier_version(self):
        make(self.dir / "1.opus")
        songs = {"s1": "1.opus"}
        self.run_with(songs)
        state = lautstaerke.load()
        entry = state["songs"]["s1"]
        w = entry.pop("w")
        entry.pop("s")
        entry["x"] = 1
        lautstaerke.save(state)
        self.assertEqual(self.run_with(songs)[0], {"measured": 0, "written": 0, "skipped": 0, "errors": 0})
        entry = lautstaerke.load()["songs"]["s1"]
        self.assertEqual((entry["w"], "x" in entry), (w, False))


if __name__ == "__main__":
    unittest.main()

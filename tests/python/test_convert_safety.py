"""Converting keeps the original whenever the new file might not hold the whole song – with real files created in the
test: a FLAC with zeros in the middle, a cut-off WAV, a FLAC with decoding errors; a missing or read-only archive
converts nothing; ALAC → AAC never loses the song; an interrupted move to the archive is finished in the next run; the
archive must lie outside the music folder; tags from WAV/AIFF arrive in AAC; the front cover is embedded into Opus and
cover.jpg is only written for a folder with one album; two originals with the same name are left alone; existing
archive folders keep their permissions; no room in the archive converts nothing; before an original is deleted its copy
is on the disk; canceling, a failed rename, links and long names leave nothing behind and nobody without the song; an
ffmpeg that hangs is ended; an .m4a with ReplayGain is still told apart as ALAC or AAC.
Tags and covers: test_convert_tags.py. Needs ffmpeg and mutagen."""
from tests.python import env  # noqa: F401  (before app.*)

import base64
import contextlib
import errno
import fcntl
import os
import shutil
import signal
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from app import config, lautstaerke, opus
from tests.python.factory import base_config

HAVE = bool(shutil.which("ffmpeg")) and opus.mp4_available()


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def tone(path, seconds=3, args=("-c:a", "flac"), meta=None, cover=None, source=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["-f", "lavfi", "-i", source or f"sine=frequency=440:duration={seconds}"]
    if cover:
        cmd += ["-i", cover, "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    for k, v in (meta or {}).items():
        cmd += ["-metadata", f"{k}={v}"]
    ffmpeg(*cmd, *args, path)
    return path


def image(path, color):
    ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=64x64", "-frames:v", "1", path)
    return path


def codec(path):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name",
                           "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip()


def tree(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file())


class ConvertCase(unittest.TestCase):
    """A music folder and an archive of its own for every test."""
    def setUp(self):
        self.music = env.MUSIC / "Sicher"
        self.archive = env.ROOT / "archiv-sicher"
        for d in (self.music, self.archive):
            shutil.rmtree(d, ignore_errors=True)
            self.addCleanup(shutil.rmtree, d, True)
        self.archive.mkdir()
        self.dir = self.music / "Band" / "Album"
        for p in (mock.patch("app.opus.music_dir", return_value=self.music),
                  mock.patch("app.opus.archive_dir", side_effect=lambda *a, **k: self.archive)):
            p.start()
            self.addCleanup(p.stop)
        self.log = []

    def run_opus(self, stop=None, track=None, files=None, **op):
        cfg = base_config()
        cfg["settings"]["opus"] = {"enabled": True, "formats": ["flac", "wav", "aiff", "alac"], "minAgeMinutes": 0,
                                   "owner": None, **op}
        self.log.clear()
        res = opus.run(cfg, log=self.log.append, stop=stop, track=track, files=files)
        return {"converted": res["converted"], "errors": res["errors"]}

    def text(self):
        return "\n".join(self.log)


GAIN = {"REPLAYGAIN_TRACK_GAIN": "-6.00 dB", "REPLAYGAIN_TRACK_PEAK": "0.900000"}
OK, FAILED = {"converted": 1, "errors": 0}, {"converted": 0, "errors": 1}


def other_volume():
    """As if the archive were on another volume (in Docker: a mount of its own): neither renaming nor a second name."""
    def refused(a, b):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    return mock.patch.multiple("app.opus.os", rename=refused, link=refused)


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class SafetyTest(ConvertCase):
    # ------------------------------------------------------------ incomplete or damaged originals (H1)

    def test_flac_with_zeros_in_the_middle_keeps_the_original(self):
        src = tone(self.dir / "01 Lied.flac", source="anoisesrc=d=30:c=pink:a=0.3")
        data = bytearray(src.read_bytes())
        mid = len(data) // 2
        data[mid:mid + 200_000] = bytes(200_000)   # like a download that was never finished (preallocated)
        src.write_bytes(bytes(data))
        res = self.run_opus(original="delete")
        self.assertEqual((res["converted"], res["errors"]), (0, 1), self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01 Lied.flac"])   # no Opus, no .part, the original stays
        # which check catches it depends on ffmpeg: older versions such as 6.1 skip the zeros quietly (the new file is
        # too short), newer ones report decoding errors of the FLAC decoder
        self.assertRegex(self.text(), r"length does not match|\[flac @", self.log)

    def test_cut_off_wav_keeps_the_original(self):
        src = tone(self.dir / "02 Lied.wav", seconds=10, args=("-c:a", "pcm_s16le"))
        self.assertAlmostEqual(opus.declared_length(src), 10, places=2)
        with open(src, "r+b") as f:   # a copy that stopped halfway: the header still says 10 s
            f.truncate(src.stat().st_size // 2)
        self.assertAlmostEqual(opus.declared_length(src), 10, places=2)
        res = self.run_opus(original="archive")
        self.assertEqual((res["converted"], res["errors"]), (0, 1), self.log)
        self.assertEqual(tree(self.music), ["Band/Album/02 Lied.wav"])
        self.assertEqual(tree(self.archive), [])

    def test_decoding_errors_keep_the_original(self):
        src = tone(self.dir / "03 Lied.flac", source="anoisesrc=d=20:c=pink:a=0.3")
        with open(src, "r+b") as f:   # cut off in the middle of a frame: ffmpeg reports errors, but ends with 0
            f.truncate(int(src.stat().st_size * 0.6))
        res = self.run_opus(original="delete")
        self.assertEqual(res["converted"], 0, self.log)
        self.assertTrue(src.exists())
        self.assertFalse(src.with_suffix(".opus").exists())

    def test_complete_files_still_convert(self):
        for name, args in (("a.flac", ("-c:a", "flac")), ("b.wav", ("-c:a", "pcm_s24le")), ("c.aiff", ())):
            tone(self.dir / name, seconds=4.4, args=args)
        res = self.run_opus(original="archive")
        self.assertEqual((res["converted"], res["errors"]), (3, 0), self.log)
        self.assertEqual(tree(self.music), ["Band/Album/a.opus", "Band/Album/b.opus", "Band/Album/c.opus"])
        self.assertEqual(tree(self.archive), ["Band/Album/a.flac", "Band/Album/b.wav", "Band/Album/c.aiff"])
        res = self.run_opus(codec="aac", original="keep", formats=["alac"])   # nothing left
        self.assertEqual(res["converted"], 0)

    def test_declared_length_from_the_header(self):
        for name, args in (("x.flac", ("-c:a", "flac")), ("x.wav", ("-c:a", "pcm_s16le")), ("x.aiff", ()),
                           ("x.wv", ("-c:a", "wavpack"))):
            p = tone(self.dir / name, seconds=2.5, args=args)
            self.assertAlmostEqual(opus.declared_length(p), 2.5, places=2, msg=name)
        self.assertIsNone(opus.declared_length(self.dir / "fehlt.flac"))

    # ------------------------------------------------------------ the archive (H3, L6, M3, L2)

    def test_missing_archive_converts_nothing_and_is_not_created(self):
        tone(self.dir / "01.flac")
        shutil.rmtree(self.archive)
        with self.assertRaises(RuntimeError) as ctx:
            self.run_opus(original="archive")
        self.assertIn("does not exist", str(ctx.exception))
        self.assertFalse(self.archive.exists())   # never the archive folder itself (in the container: not mounted)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])
        self.assertEqual(self.run_opus(original="delete")["converted"], 1)   # without the archive it is not needed

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root may write everywhere")
    def test_read_only_archive_converts_nothing(self):
        tone(self.dir / "01.flac")
        os.chmod(self.archive, 0o555)
        self.addCleanup(os.chmod, self.archive, 0o755)
        with self.assertRaises(RuntimeError) as ctx:
            self.run_opus(original="archive")
        self.assertIn("not writable", str(ctx.exception))
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])   # no Opus twin next to the FLAC

    def test_archive_inside_the_music_folder_is_refused(self):
        tone(self.dir / "01.flac")
        inside = self.music / "Archiv"
        inside.mkdir()
        with mock.patch("app.opus.archive_dir", return_value=inside), self.assertRaises(RuntimeError) as ctx:
            self.run_opus(original="archive")
        self.assertIn("inside", str(ctx.exception))
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])
        cfg = base_config()
        for paths in ({"archive": "Music/Archiv"}, {"archive": "Music"}, {"music": "Platten", "archive": "Platten/Alt"},
                      {"archive": str(env.MUSIC / "x")}):
            cfg["settings"]["paths"] = paths
            with self.assertRaises(ValueError, msg=paths):
                config.validate_config(cfg)
            self.assertTrue(config.archive_in_music(cfg), paths)
        cfg["settings"]["paths"] = {"archive": "Archiv"}
        config.validate_config(cfg)
        cfg["settings"]["paths"] = {"archive": "Music/Archiv"}   # next to the music folder's parent: inside it
        with self.assertRaises(ValueError):
            config.validate_config(cfg)
        # saved like this before the check existed: other saves keep working (the conversion refuses to run)
        with mock.patch.dict(config._cfg_cache, {"cfg": cfg}):
            config.validate_config(cfg)

    def test_paths_check_reports_an_archive_inside_the_music_folder(self):
        from app import web
        with self.assertRaises(ValueError):
            web.api_paths_check({"archive": "Music/Archiv"})
        info = web.api_paths_check({"archive": "Archiv"})
        self.assertFalse(info["archive"]["insideMusic"])

    def test_existing_archive_folders_keep_their_permissions(self):
        old = self.archive / "Band"
        old.mkdir()
        os.chmod(old, 0o2775)
        tone(self.dir / "01.flac")
        tone(self.music / "Band" / "Neu" / "02.flac")
        self.assertEqual(self.run_opus(original="archive")["converted"], 2, self.log)
        self.assertEqual(os.stat(old).st_mode & 0o7777, 0o2775)   # existing: untouched (setgid, group write)
        self.assertEqual(os.stat(old / "Album").st_mode & 0o777, 0o755)   # created now
        self.assertEqual(tree(self.archive), ["Band/Album/01.flac", "Band/Neu/02.flac"])

    def test_no_room_in_the_archive_converts_nothing(self):
        src = tone(self.dir / "01.flac", 1)
        size = src.stat().st_size
        usage = shutil.disk_usage(self.archive)
        for free in (0, size, size + opus._Room.RESERVE - 1):
            with mock.patch("app.opus.shutil.disk_usage", return_value=usage._replace(free=free)):
                self.assertEqual(self.run_opus(original="archive"), FAILED, self.log)
            self.assertEqual(tree(self.music), ["Band/Album/01.flac"])   # no Opus twin next to the FLAC
            self.assertEqual(sum("Not enough space in the archive" in line for line in self.log), 1, self.log)
        with mock.patch("app.opus.shutil.disk_usage", return_value=usage._replace(free=0)):
            self.assertEqual(self.run_opus(original="delete"), OK)   # without the archive it needs no room there

    def test_room_counts_the_songs_on_their_way(self):
        room = opus._Room(self.archive)
        usage = shutil.disk_usage(self.archive)
        with mock.patch("app.opus.shutil.disk_usage", return_value=usage._replace(free=room.RESERVE + 100)):
            self.assertTrue(room.take(60))
            self.assertFalse(room.take(60))   # the first one is still being copied
            self.assertTrue(room.take(40))
            room.give(60)
            self.assertTrue(room.take(60))
        with mock.patch("app.opus.shutil.disk_usage", return_value=usage._replace(total=0, free=0)):
            self.assertTrue(room.take(60))   # a share that does not say how much is free

    def test_a_full_archive_is_tried_once(self):   # a quota does not show in the free space
        for n in (1, 2, 3):
            tone(self.dir / f"{n}.flac", 1)

        def full(src, near, tag):
            raise OSError(errno.ENOSPC, "No space left on device")
        with other_volume(), mock.patch("app.opus.temp_copy", side_effect=full):
            self.assertEqual(self.run_opus(original="archive"), {"converted": 0, "errors": 3})
        self.assertEqual(tree(self.music), [f"Band/Album/{n}.flac" for n in (1, 2, 3)])   # no song twice
        self.assertEqual(self.run_opus(original="archive"), {"converted": 3, "errors": 0}, self.log)

    # ------------------------------------------------------------ on the disk before the original goes

    def test_copies_are_on_the_disk_before_the_original_is_deleted(self):
        archived = self.archive / "Band" / "Album" / "01.flac"
        for mode, codec_name in (("archive", "opus"), ("delete", "opus"), ("archive", "aac"), ("delete", "aac")):
            for d in (self.music, self.archive):
                env.clear_dir(d) if d.exists() else None
            src = tone(self.dir / "01.flac", 1)
            new = src.with_suffix(".opus" if codec_name == "opus" else ".m4a")
            synced, missing = set(), []
            real_fsync, real_unlink = os.fsync, Path.unlink

            def fsync(fd):
                synced.add(os.fstat(fd).st_ino)
                return real_fsync(fd)

            def unlink(path, missing_ok=False):
                if path == src:
                    missing.append([p.name for p in (new, archived)[:2 if mode == "archive" else 1]
                                    if p.stat().st_ino not in synced])
                return real_unlink(path, missing_ok=missing_ok)
            with self.subTest(mode=mode, codec=codec_name), other_volume(), \
                    mock.patch("os.fsync", fsync), mock.patch.object(Path, "unlink", unlink):
                self.assertEqual(self.run_opus(original=mode, codec=codec_name), OK, self.log)
                self.assertEqual(missing, [[]])   # the original deleted once, nothing only in memory then

    def test_a_share_that_only_flushes_files_opened_for_writing(self):   # SMB: with an older Linux an error, else no effect
        tone(self.dir / "01.flac", 1)
        real, flushed = os.fsync, []

        def fsync(fd):
            if fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
                raise PermissionError(errno.EACCES, "Permission denied")
            flushed.append(fd)
            return real(fd)
        with other_volume(), mock.patch("os.fsync", fsync):
            self.assertEqual(self.run_opus(original="archive"), OK, self.log)
        self.assertEqual(len(flushed), 2)   # the new file and the copy in the archive

    def test_a_second_name_in_the_archive_is_on_the_disk_before_the_original_is_replaced(self):
        src = tone(self.dir / "01.m4a", 1, args=("-c:a", "alac"))
        steps, real_fsync, real_replace = [], os.fsync, os.replace

        def fsync(fd):
            steps.append(os.fstat(fd).st_ino)
            return real_fsync(fd)

        def replace(a, b):
            steps.append(str(b))
            return real_replace(a, b)
        with mock.patch("os.fsync", fsync), mock.patch("app.opus.os.replace", replace):
            self.assertEqual(self.run_opus(codec="aac", original="archive"), OK, self.log)
        folder = (self.archive / "Band" / "Album").stat().st_ino
        self.assertIn(folder, steps[:steps.index(str(src))])

    def test_a_copy_that_does_not_reach_the_disk_keeps_the_original(self):
        src = tone(self.dir / "01.flac", 1)
        real = os.fsync

        def fsync(fd):   # as NFS reports a full disk: only when the data is really written
            if os.fstat(fd).st_size == src.stat().st_size:
                raise OSError(errno.EIO, "Input/output error")
            return real(fd)
        with other_volume(), mock.patch("os.fsync", fsync):
            self.assertEqual(self.run_opus(original="archive"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])
        self.assertEqual(tree(self.archive), [])
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "Input/output error")):   # the new file itself
            self.assertEqual(self.run_opus(original="delete"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])
        with mock.patch("os.fsync", side_effect=OSError(errno.EINVAL, "Invalid argument")):   # a share that cannot do it
            self.assertEqual(self.run_opus(original="delete"), OK, self.log)

    # ------------------------------------------------------------ interrupted or failing moves (M1, M2)

    def test_a_failed_rename_leaves_no_temporary_file(self):
        tone(self.dir / "01.flac", 1)
        with mock.patch("app.opus.os.replace", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            self.assertEqual(self.run_opus(original="archive"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])

    def test_the_new_file_can_be_read_by_everyone(self):
        """Navidrome may run as another user: also when the permissions cannot be set after renaming (NAS share), or
        the run was interrupted right there."""
        new = tone(self.dir / "01.flac", 1).with_suffix(".opus")
        real = os.chmod

        def refused(path, mode, **more):
            if Path(path) == new:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return real(path, mode, **more)
        with mock.patch("app.opus.os.chmod", refused):
            self.assertEqual(self.run_opus(original="keep"), OK, self.log)
        self.assertEqual(new.stat().st_mode & 0o777, 0o644)
        for before, after in ((0o600, 0o644), (0o664, 0o664)):   # left by an interrupted run; set by someone
            tone(self.dir / "01.flac", 1)
            os.chmod(new, before)
            self.assertEqual(self.run_opus(original="delete"), OK, self.log)
            self.assertEqual(new.stat().st_mode & 0o777, after)

    def test_a_link_to_another_song_is_converted_before_it(self):
        for mode, jobs in (("archive", 1), ("delete", 3)):
            with self.subTest(mode=mode):
                shutil.rmtree(self.music, ignore_errors=True)
                tone(self.dir / "01.flac", 1)
                (self.music / "Best").mkdir()
                (self.music / "Best" / "01.flac").symlink_to("../Band/Album/01.flac")   # comes after Band/ in the list
                self.assertEqual(self.run_opus(original=mode, jobs=jobs), {"converted": 2, "errors": 0}, self.log)
                self.assertEqual(sorted(str(p.relative_to(self.music)) for p in self.music.rglob("*.*")),
                                 ["Band/Album/01.opus", "Best/01.opus"])   # no link that leads nowhere
                for p in self.music.rglob("*.opus"):
                    self.assertEqual(codec(p), "opus")

    def test_canceling_says_nothing_about_the_file(self):
        src = tone(self.dir / "01.flac", 1)
        self.assertEqual(self.run_opus(original="keep"), OK, self.log)
        for running, existing in ((1, True), (1, False), (2, False)):   # checking the existing file; converting; checking
            if not existing:
                src.with_suffix(".opus").unlink(missing_ok=True)
            before, stop, seen = tree(self.music), threading.Event(), []

            def track(proc, start):   # like TaskRunner.cancel() while the n-th program is running
                seen.append(proc) if start else None
                if start and len(seen) == running:
                    stop.set()
                    os.killpg(proc.pid, signal.SIGTERM)
            with self.subTest(running=running, existing=existing):
                self.assertEqual(self.run_opus(original="delete", stop=stop, track=track), {"converted": 0, "errors": 0})
                self.assertEqual(len(seen), running)
                self.assertNotIn("✕", self.text())
                self.assertEqual(tree(self.music), before)
        self.assertEqual(self.run_opus(original="delete"), OK, self.log)

    def test_a_check_ended_from_outside_does_not_blame_the_file(self):
        tone(self.dir / "01.flac", 1)
        self.assertEqual(self.run_opus(original="keep"), OK, self.log)
        res = self.run_opus(original="delete", track=lambda proc, start: os.killpg(proc.pid, signal.SIGKILL) if start else None)
        self.assertEqual(res, FAILED)
        self.assertIn("ended from outside", self.text())
        self.assertNotIn("delete it", self.text())
        self.assertEqual(tree(self.music), ["Band/Album/01.flac", "Band/Album/01.opus"])

    def test_an_ffmpeg_that_hangs_is_ended(self):
        tone(self.dir / "01.flac", 0.2)
        programs = env.ROOT / "ffmpeg-hangs"
        programs.mkdir()
        self.addCleanup(shutil.rmtree, programs, True)
        (programs / "ffmpeg").write_text("#!/bin/sh\nsleep 8\n")   # the shell and its child: the whole group has to go
        (programs / "ffmpeg").chmod(0o755)
        seen = []
        with mock.patch.dict(os.environ, PATH=f"{programs}:{os.environ['PATH']}"), mock.patch("app.opus.ENCODE_LIMIT", 0):
            res = self.run_opus(original="delete", track=lambda proc, start: seen.append((proc, start)))
        self.assertEqual(res, FAILED, self.log)
        self.assertIn("the conversion took too long – the original stays", self.text())
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])   # no .part
        self.assertEqual([start for _p, start in seen], [True, False])
        self.assertEqual(seen[0][0].returncode, -signal.SIGKILL)
        self.assertEqual(self.run_opus(original="delete"), OK, self.log)   # the next run tries it again

    def test_a_long_recording_may_take_as_long_as_it_plays(self):
        tone(self.dir / "01.flac", 20)
        with mock.patch("app.opus.ENCODE_LIMIT", 0):
            self.assertEqual(self.run_opus(original="delete"), OK, self.log)

    def test_a_damaged_length_does_not_become_the_limit(self):
        src = tone(self.dir / "01.flac", 1, args=("-ar", "8000", "-c:a", "flac"))
        data = bytearray(src.read_bytes())
        data[21] |= 0x0F   # STREAMINFO: the number of samples (36 bits) – all set: 99 days
        data[22:26] = b"\xff" * 4
        src.write_bytes(bytes(data))
        self.assertGreater(opus.declared_length(src), 99 * 86400)
        seen = []
        res = self.run_opus(original="delete", track=lambda proc, start: seen.append(proc))
        self.assertEqual(res, FAILED, self.log)
        self.assertIn("length does not match", self.text())
        self.assertTrue(all(proc.returncode is not None for proc in seen))   # no ffmpeg keeps running on its own
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])

    def test_long_names(self):
        """A name of up to 255 bytes is allowed – the temporary files must not be longer than that."""
        name = "ü" * 123 + "a"   # 247 bytes
        self.assertEqual(self.run_opus(original="archive", files=[tone(self.dir / f"{name}.flac", 1)]), OK, self.log)
        self.assertEqual(tree(self.music), [f"Band/Album/{name}.opus"])
        self.assertEqual(tree(self.archive), [f"Band/Album/{name}.flac"])

    # ------------------------------------------------------------ more than two channels

    def test_surround_arrangements(self):
        for layout, channels in (("5.1(side)", 6), ("5.0(side)", 5), ("2.1", 6), ("4.0", 6), ("5.1", 6), ("quad", 4)):
            tone(self.dir / f"{layout}.wav", args=("-c:a", "pcm_s16le"),
                 source=f"anoisesrc=d=0.5:r=48000,aformat=channel_layouts={layout}")
            with self.subTest(layout=layout):
                self.assertEqual(self.run_opus(original="delete"), OK, self.log)
                out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=channels", "-of", "csv=p=0",
                                      str(self.dir / f"{layout}.opus")], capture_output=True, text=True).stdout
                self.assertEqual(int(out), channels)
        for source in ("sine=d=0.5", "sine=d=0.5,aformat=channel_layouts=stereo"):
            self.assertEqual(opus._opus_layout(tone(self.dir / "x.flac", source=source)), [])   # as before

    def test_original_and_new_file_never_lie_there_together_while_copying(self):
        """Navidrome may scan at any time: it would take the new file for another song, without plays and stars."""
        src = tone(self.dir / "01.flac", 1)
        real, seen = opus.temp_copy, []

        def slow(*args):
            seen.append(tree(self.music))
            return real(*args)
        with other_volume(), mock.patch("app.opus.temp_copy", slow):
            self.assertEqual(self.run_opus(original="archive"), OK, self.log)
        self.assertEqual([[p for p in t if not p.endswith(".part")] for t in seen], [["Band/Album/01.flac"]])
        self.assertEqual((tree(self.music), tree(self.archive)), (["Band/Album/01.opus"], ["Band/Album/01.flac"]))
        # the new file does not get its place: the original stays, and the archive has no copy of it
        src.with_suffix(".opus").unlink()
        shutil.rmtree(self.archive / "Band")
        tone(src, 1)
        for volume in (other_volume, contextlib.nullcontext):
            with volume(), mock.patch("app.opus._place", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                self.assertEqual(self.run_opus(original="archive"), FAILED, self.log)
            self.assertEqual((tree(self.music), tree(self.archive)), (["Band/Album/01.flac"], []))
            self.assertNotIn("created", self.text())

    def test_alac_to_aac_never_loses_the_song(self):
        src = tone(self.dir / "05 Lied.m4a", args=("-c:a", "alac"), meta={"title": "Lied", "artist": "Band"})
        real = os.replace

        def failing(a, b):
            if ".m4a.encode." in str(a):   # the new file into the place of the original
                raise PermissionError(errno.EACCES, "Permission denied")
            return real(a, b)
        with mock.patch("app.opus.os.replace", side_effect=failing):
            res = self.run_opus(codec="aac", original="archive")
        self.assertEqual((res["converted"], res["errors"]), (0, 1), self.log)
        self.assertEqual(codec(src), "alac")   # the original is still where it was …
        self.assertEqual(tree(self.archive), [])   # … and the copy made for the archive was taken back
        self.assertEqual(tree(self.music), ["Band/Album/05 Lied.m4a"])
        res = self.run_opus(codec="aac", original="archive")
        self.assertEqual(res["converted"], 1, self.log)
        self.assertEqual(codec(src), "aac")
        self.assertEqual(codec(self.archive / "Band" / "Album" / "05 Lied.m4a"), "alac")

    def test_interrupted_move_to_another_volume_is_finished_next_time(self):
        src = tone(self.dir / "06 Lied.flac")
        original = src.read_bytes()
        real_unlink = Path.unlink

        def locked(path, missing_ok=False):
            if path == src:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_unlink(path, missing_ok=missing_ok)
        with other_volume(), mock.patch.object(Path, "unlink", locked), \
                mock.patch("app.opus.time.sleep"):
            res = self.run_opus(original="archive")
        self.assertEqual(res["errors"], 1, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/06 Lied.flac", "Band/Album/06 Lied.opus"])
        self.assertEqual(tree(self.archive), ["Band/Album/06 Lied.flac"])   # copied, but the original stayed
        res = self.run_opus(original="archive")   # next run: the copy in the archive is identical – only remove here
        self.assertEqual((res["converted"], res["errors"]), (1, 0), self.log)
        self.assertEqual(tree(self.music), ["Band/Album/06 Lied.opus"])
        self.assertEqual(tree(self.archive), ["Band/Album/06 Lied.flac"])
        self.assertEqual((self.archive / "Band" / "Album" / "06 Lied.flac").read_bytes(), original)
        self.assertIn("identical", self.text())

    def test_different_file_of_the_same_name_in_the_archive_stays(self):
        tone(self.dir / "07 Lied.flac")
        other = tone(self.archive / "Band" / "Album" / "07 Lied.flac", seconds=5)   # e.g. an earlier edition
        before = other.read_bytes()
        res = self.run_opus(original="archive")
        self.assertEqual(res["converted"], 1, self.log)
        self.assertEqual(other.read_bytes(), before)   # never overwritten
        self.assertEqual(tree(self.archive), ["Band/Album/07 Lied (2).flac", "Band/Album/07 Lied.flac"])

    # ------------------------------------------------------------ tags and covers (M4, M5)

    def test_wav_and_aiff_tags_arrive_in_aac(self):
        tone(self.dir / "wav.wav", args=("-c:a", "pcm_s16le"), meta={"title": "Wav Titel", "artist": "Wav Band",
                                                                     "album": "Wav Album", "track": "3"})
        tone(self.dir / "aiff.aiff", args=(), meta={"title": "Aiff Titel"})   # NAME chunk – mutagen does not read it
        res = self.run_opus(codec="aac", original="keep")
        self.assertEqual(res["converted"], 2, self.log)
        from mutagen.mp4 import MP4
        t = MP4(str(self.dir / "wav.m4a")).tags
        self.assertEqual((t["©nam"], t["©ART"], t["©alb"], t["trkn"]), (["Wav Titel"], ["Wav Band"], ["Wav Album"], [(3, 0)]))
        self.assertEqual(MP4(str(self.dir / "aiff.m4a")).tags["©nam"], ["Aiff Titel"])

    def test_lost_tags_count_as_failure(self):
        tone(self.dir / "wav.wav", args=("-c:a", "pcm_s16le"), meta={"title": "Titel", "artist": "Band"})
        with mock.patch("app.opus.mp4_items", return_value={}):   # as if nothing could be carried over
            res = self.run_opus(codec="aac", original="delete")
        self.assertEqual(res["converted"], 0, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/wav.wav"])

    def test_opus_embeds_the_front_cover(self):
        from mutagen.flac import FLAC, Picture
        from mutagen.oggopus import OggOpus
        red, blue = image(env.ROOT / "rot.jpg", "red"), image(env.ROOT / "blau.jpg", "blue")
        self.addCleanup(red.unlink)
        self.addCleanup(blue.unlink)
        singles = self.music / "Band" / "Singles"   # every song its own album and cover
        tone(singles / "a.flac", cover=red, meta={"album": "Single A"})
        tone(singles / "b.flac", cover=blue, meta={"album": "Single B"})
        for n in (1, 2):   # an album: back cover first, front cover second
            f = FLAC(str(tone(self.dir / f"0{n}.flac", meta={"album": "Album"})))
            for path, kind in ((blue, 4), (red, 3)):
                pic = Picture()
                pic.type, pic.mime, pic.data = kind, "image/jpeg", path.read_bytes()
                f.add_picture(pic)
            f.save()
        res = self.run_opus(original="delete")
        self.assertEqual(res["converted"], 4, self.log)

        def embedded(path):
            pic = Picture(base64.b64decode(OggOpus(str(path))["METADATA_BLOCK_PICTURE"][0]))
            return pic.type, pic.data
        self.assertEqual(embedded(singles / "a.opus"), (3, red.read_bytes()))
        self.assertEqual(embedded(singles / "b.opus"), (3, blue.read_bytes()))
        self.assertEqual(embedded(self.dir / "01.opus"), (3, red.read_bytes()))   # the front cover, not the back
        self.assertFalse(any(singles.glob("cover.*")))   # a folder of singles gets no common cover
        self.assertEqual((self.dir / "cover.jpg").read_bytes(), red.read_bytes())

    # ------------------------------------------------------------ two originals with the same name (L1)

    def test_two_originals_with_the_same_name_are_left_alone(self):
        tone(self.dir / "Song.flac", seconds=3)
        tone(self.dir / "Song.wav", seconds=4, args=("-c:a", "pcm_s16le"))
        res = self.run_opus(original="archive", jobs=2)
        self.assertEqual((res["converted"], res["errors"]), (0, 2), self.log)
        self.assertEqual(tree(self.music), ["Band/Album/Song.flac", "Band/Album/Song.wav"])
        self.assertIn("rename one of the two", self.text())
        # earlier version: Song.flac already converted and archived – the Opus file is not offered for deleting
        (self.dir / "Song.flac").rename(self.archive / "Song.flac")
        (self.archive / "Band" / "Album").mkdir(parents=True)
        (self.archive / "Song.flac").rename(self.archive / "Band" / "Album" / "Song.flac")
        tone(self.dir / "Song.opus", seconds=3, args=("-c:a", "libopus"))
        res = self.run_opus(original="archive")
        self.assertEqual(res["errors"], 1, self.log)
        self.assertIn("belongs to another original (Song.flac in the archive)", self.text())
        self.assertEqual(tree(self.music), ["Band/Album/Song.opus", "Band/Album/Song.wav"])

    def test_an_existing_file_of_another_format_is_not_taken(self):
        tone(self.dir / "Song.flac")
        tone(self.dir / "Song.opus", args=("-c:a", "libvorbis", "-f", "ogg"))   # Vorbis under the name .opus
        res = self.run_opus(original="delete")
        self.assertEqual(res["errors"], 1, self.log)
        self.assertTrue((self.dir / "Song.flac").exists())

    # ------------------------------------------------------------ .m4a with ReplayGain (the loudness step writes them)

    def test_alac_with_loudness_values_is_converted(self):
        for target in ("opus", "aac"):
            with self.subTest(target):
                src = tone(self.dir / f"{target}.m4a", args=("-c:a", "alac"))
                lautstaerke.write_tags(src, GAIN)
                self.assertEqual(self.run_opus(codec=target, files=[src]), OK, self.log)   # folder watch
                src = tone(self.dir / f"{target} 2.m4a", args=("-c:a", "alac"))
                lautstaerke.write_tags(src, GAIN)
                self.assertEqual(self.run_opus(codec=target), OK, self.log)
                self.assertEqual(self.run_opus(codec=target), {"converted": 0, "errors": 0}, self.log)   # AAC: not again
        self.assertEqual(tree(self.music), [f"Band/Album/{n}" for n in ("aac 2.m4a", "aac.m4a", "opus 2.opus", "opus.opus")])

    def test_finished_aac_with_loudness_values_is_recognized(self):
        src = tone(self.dir / "Song.flac")
        self.assertEqual(self.run_opus(codec="aac", original="keep"), OK, self.log)
        lautstaerke.write_tags(self.dir / "Song.m4a", GAIN)
        self.assertTrue(src.exists())   # as if deleting it had failed
        self.assertEqual(self.run_opus(codec="aac", original="delete"), OK, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/Song.m4a"])


if __name__ == "__main__":
    unittest.main()

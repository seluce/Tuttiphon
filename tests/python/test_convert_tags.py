"""Converting takes tags and cover over completely – with real files created in the test: several artists stay several,
MusicBrainz ids keep the names Navidrome reads (FLAC, WAV/AIFF with ID3, WavPack, ALAC); tags only ffmpeg reads stay; a
cover counts by what it is, not by the type noted next to it; a cover that cannot be read right now is not "no cover". The
dates stay what Navidrome takes them for – the release date is part of the song's id in libraries older than 0.65.
Needs ffmpeg and mutagen."""
from tests.python import env  # noqa: F401  (before app.*)

import base64
import errno
import subprocess
import unittest
from unittest import mock

from app import opus
from tests.python.test_convert_safety import FAILED, HAVE, OK, ConvertCase, ffmpeg, image, tone, tree

IDS = ["0f3c3bd4-2c1b-4a5e-9d0e-1a2b3c4d5e6f", "1f3c3bd4-2c1b-4a5e-9d0e-1a2b3c4d5e6f"]


def comments(path):
    """Tags of an Opus file -> {name: [values]}, without the encoder"""
    from mutagen.oggopus import OggOpus
    out = {}
    for k, v in OggOpus(str(path)).tags:
        out.setdefault(k.upper(), []).append(v)
    out.pop("ENCODER", None)
    return out


def cover(path):
    """Embedded cover of an Opus or AAC file -> (type, bytes) or None"""
    from mutagen.flac import Picture
    from mutagen.mp4 import MP4
    if path.suffix == ".m4a":
        pics = MP4(str(path)).tags.get("covr")
        return (int(pics[0].imageformat), bytes(pics[0])) if pics else None
    pics = comments(path).get("METADATA_BLOCK_PICTURE")
    if not pics:
        return None
    pic = Picture(base64.b64decode(pics[0]))
    return pic.mime, pic.data


def dates(path):
    """The date fields of a file (Opus, AAC) -> {name: [values]}; ©day is what it is called in MP4"""
    from mutagen.mp4 import MP4
    if path.suffix == ".m4a":
        tags = {k.removeprefix("----:com.apple.iTunes:"): [v if isinstance(v, str) else bytes(v).decode() for v in values]
                for k, values in MP4(str(path)).tags.items() if k.startswith(("----:", "©"))}
    else:
        tags = comments(path)
    return {k: v for k, v in tags.items() if k in ("DATE", "YEAR", "RELEASEDATE", "ORIGINALDATE", "©day")}


def with_picture(path, data, mime):
    from mutagen.flac import FLAC, Picture
    f = FLAC(str(path))
    pic = Picture()
    pic.type, pic.mime, pic.data = 3, mime, data
    f.add_picture(pic)
    f.save()
    return path


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class TagsTest(ConvertCase):
    def test_flac_comments_arrive_one_to_one(self):
        from mutagen.flac import FLAC
        f = FLAC(str(tone(self.dir / "01.flac", 1)))
        tags = {"TITLE": ["Duett"], "ARTIST": ["Anna & Niklas"], "ARTISTS": ["Anna", "Niklas"], "MUSICBRAINZ_ARTISTID": IDS,
                "COMPOSER": ["Anna", "Niklas"], "COMMENT": ["Eins; zwei"], "TRACKNUMBER": ["3"], "TRACKTOTAL": ["12"],
                "LYRICS": ["Zeile 1\nZeile 2"]}
        f.delete()
        for k, v in tags.items():
            f[k] = v
        f["WAVEFORMATEXTENSIBLE_CHANNEL_MASK"] = "0x3"
        f.save()
        self.assertEqual(self.run_opus(original="delete"), OK, self.log)
        self.assertEqual(comments(self.dir / "01.opus"), tags)   # nothing joined, nothing twice under another name

    def test_id3_in_wav_and_aiff(self):
        from mutagen import File, id3
        for ext, args in (("wav", ("-c:a", "pcm_s16le")), ("aiff", ())):
            f = File(str(tone(self.dir / f"{ext}.{ext}", 1, args=args)))
            f.add_tags() if f.tags is None else None
            for frame in (id3.TIT2(3, ["Duett"]), id3.TPE1(3, ["Anna", "Niklas"]), id3.TCON(3, ["(17)", "Pop"]),
                          id3.TRCK(3, ["3/12"]), id3.TSRC(3, ["DEA000000001"]), id3.TSOP(3, ["Anna, N."]),
                          id3.UFID("http://musicbrainz.org", IDS[0].encode()), id3.TXXX(3, "ARTISTS", ["Anna", "Niklas"]),
                          id3.TXXX(3, "MusicBrainz Artist Id", IDS), id3.TXXX(3, "MusicBrainz Release Track Id", [IDS[1]]),
                          id3.USLT(3, "deu", "", "Zeile"), id3.TXXX(3, "Überschrift", ["x"]), id3.TKEY(3, ["Am"]),
                          id3.TPE2(3, ["Anna"]), id3.TXXX(3, "ALBUMARTIST", ["Anna"])):
                f.tags.add(frame)
            f.save()
            self.assertEqual(self.run_opus(original="delete"), OK, self.log)
            got = comments(self.dir / f"{ext}.opus")
            want = {"TITLE": ["Duett"], "ARTIST": ["Anna", "Niklas"], "ARTISTS": ["Anna", "Niklas"], "GENRE": ["Rock", "Pop"],
                    "TRACKNUMBER": ["3/12"], "ISRC": ["DEA000000001"], "ARTISTSORT": ["Anna, N."], "LYRICS": ["Zeile"],
                    "MUSICBRAINZ_TRACKID": [IDS[0]], "MUSICBRAINZ_ARTISTID": IDS, "MUSICBRAINZ_RELEASETRACKID": [IDS[1]],
                    "ALBUMARTIST": ["Anna"],   # noted under two names, but one person
                    "TKEY": ["Am"]}   # what only ffmpeg takes over stays
            with self.subTest(ext=ext):
                self.assertEqual({k: v for k, v in got.items() if k in want}, want)
                self.assertFalse([k for k in got if k.startswith(("MUSICBRAINZ ", "LYRICS-", "TSRC", "ARTIST-"))], got)

    def test_wavpack_and_alac(self):
        from mutagen.mp4 import MP4, MP4FreeForm
        from mutagen.wavpack import WavPack
        w = WavPack(str(tone(self.dir / "w.wv", 1, args=("-c:a", "wavpack"))))
        w.add_tags() if w.tags is None else None
        w["Title"], w["Artist"], w["Artists"], w["Album Artist"], w["Year"] = "Duett", ["Anna", "Niklas"], ["Anna", "Niklas"], "Anna", "2001"
        w["MUSICBRAINZ_ARTISTID"] = IDS
        w.save()
        m = MP4(str(tone(self.dir / "m.m4a", 1, args=("-c:a", "alac"))))
        m.add_tags() if m.tags is None else None
        free = "----:com.apple.iTunes:"
        m["©nam"], m["©ART"], m["aART"], m["©day"], m["trkn"] = ["Duett"], ["Anna", "Niklas"], ["Anna"], ["2001"], [(3, 12)]
        m[free + "ARTISTS"] = [MP4FreeForm(b"Anna"), MP4FreeForm(b"Niklas")]
        m[free + "MusicBrainz Artist Id"] = [MP4FreeForm(i.encode()) for i in IDS]
        m.save()
        self.assertEqual(self.run_opus(original="delete", formats=["wv", "alac"]), {"converted": 2, "errors": 0}, self.log)
        for name in ("w", "m"):
            got = comments(self.dir / f"{name}.opus")
            with self.subTest(name=name):
                for k, v in {"TITLE": ["Duett"], "ARTIST": ["Anna", "Niklas"], "ARTISTS": ["Anna", "Niklas"], "DATE": ["2001"],
                             "ALBUMARTIST": ["Anna"], "MUSICBRAINZ_ARTISTID": IDS}.items():
                    self.assertEqual(got.get(k), v, k)
        self.assertEqual(comments(self.dir / "m.opus")["TRACKNUMBER"], ["3/12"])

    def test_every_value_stays_exactly_as_it_is(self):
        """For Navidrome "Lied " and "Lied" are two songs: without the space it would lose plays, stars and favorites."""
        from mutagen import id3
        from mutagen.flac import FLAC
        from mutagen.mp4 import MP4
        from mutagen.wave import WAVE
        from mutagen.wavpack import WavPack
        for codec, new in (("opus", ".opus"), ("aac", ".m4a")):
            f = FLAC(str(tone(self.dir / "f.flac", 1)))
            f["TITLE"], f["ALBUM"], f["ALBUMARTIST"], f["COMPILATION"], f["BPM"] = " Lied ", "Album ", "Anna ", "true", " 120.5"
            f.save()
            w = WAVE(str(tone(self.dir / "i.wav", 1, args=("-c:a", "pcm_s16le"))))
            w.add_tags() if w.tags is None else None
            for frame in (id3.TIT2(3, [" Lied "]), id3.TALB(3, ["Album "]), id3.TPE2(3, ["Anna "]), id3.TXXX(3, "ALBUMARTIST", ["Anna"])):
                w.tags.add(frame)
            w.save()
            p = WavPack(str(tone(self.dir / "p.wv", 1, args=("-c:a", "wavpack"))))
            p.add_tags() if p.tags is None else None
            p["Title"], p["Album"], p["Album Artist"] = " Lied ", "Album ", "Anna "
            p.save()
            m = MP4(str(tone(self.dir / "m.m4a", 1, args=("-c:a", "alac"))))
            m["©nam"], m["©alb"], m["aART"] = " Lied ", "Album ", "Anna "
            m.save()
            tone(self.dir / "r.wav", 1, args=("-c:a", "pcm_s16le"), meta={"title": " Lied ", "album": "Album ", "artist": "Anna "})   # RIFF INFO
            res = self.run_opus(original="delete", codec=codec, formats=["flac", "wav", "wv", "alac"])
            self.assertEqual(res, {"converted": 5, "errors": 0}, self.log)
            for name in "fipmr":
                got = comments(self.dir / f"{name}.opus") if codec == "opus" else MP4(str(self.dir / f"{name}.m4a")).tags
                keys = ("TITLE", "ALBUM", "ALBUMARTIST") if codec == "opus" else ("©nam", "©alb", "aART")
                with self.subTest(codec=codec, name=name):
                    self.assertEqual([got.get(k) for k in keys], [[" Lied "], ["Album "], None if name == "r" else ["Anna "]])
        self.assertEqual((MP4(str(self.dir / "f.m4a")).tags["cpil"], MP4(str(self.dir / "f.m4a")).tags["tmpo"]), (True, [120]))

    def test_tags_only_ffmpeg_reads_stay(self):
        tone(self.dir / "w.wav", 1, args=("-c:a", "pcm_s16le"), meta={"title": "Titel", "artist": "Band", "album": "Album"})   # RIFF INFO
        tone(self.dir / "a.aiff", 1, args=(), meta={"title": "Titel"})   # NAME chunk
        self.assertEqual(self.run_opus(original="delete"), {"converted": 2, "errors": 0}, self.log)
        got = comments(self.dir / "w.opus")
        self.assertEqual((got["TITLE"], got["ARTIST"], got["ALBUM"]), (["Titel"], ["Band"], ["Album"]))
        self.assertEqual(comments(self.dir / "a.opus")["TITLE"], ["Titel"])

    def test_a_value_that_does_not_arrive_counts_as_failure(self):
        from mutagen.flac import FLAC
        f = FLAC(str(tone(self.dir / "01.flac", 1)))
        f["TITLE"], f["ARTISTS"] = "Duett", ["Anna", "Niklas"]
        f.save()
        with mock.patch("mutagen.oggopus.OggOpus.save"):   # as if writing had no effect
            self.assertEqual(self.run_opus(original="delete"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class DatesTest(ConvertCase):
    """Navidrome reads the date from DATE (Vorbis, freeform MP4 field), TDRC and Year (APEv2), the release date from
    RELEASEDATE, YEAR (Vorbis), TDRL and ©day (MP4)."""
    def flac(self, name, **tags):
        from mutagen.flac import FLAC
        f = FLAC(str(tone(self.dir / name, 1)))
        for k, v in {"TITLE": name, "ALBUM": "Album", **tags}.items():
            f[k] = v
        f.save()
        return self.dir / name

    def test_flac_to_aac(self):
        cases = (({"DATE": "2004"}, {"DATE": ["2004"]}),
                 ({"YEAR": "2004"}, {"RELEASEDATE": ["2004"]}),
                 ({"DATE": "1999", "YEAR": "2010"}, {"DATE": ["1999"], "RELEASEDATE": ["2010"]}),
                 ({"DATE": "1999", "RELEASEDATE": "2010-01-02"}, {"DATE": ["1999"], "RELEASEDATE": ["2010-01-02"]}),
                 ({"YEAR": "2010", "RELEASEDATE": "2011"}, {"RELEASEDATE": ["2011", "2010"]}),
                 ({"ORIGINALDATE": "1970"}, {"ORIGINALDATE": ["1970"]}))
        for n, (tags, _want) in enumerate(cases):
            self.flac(f"{n}.flac", **tags)
        self.assertEqual(self.run_opus(original="delete", codec="aac"), {"converted": len(cases), "errors": 0}, self.log)
        for n, (tags, want) in enumerate(cases):
            with self.subTest(tags=tags):
                self.assertEqual(dates(self.dir / f"{n}.m4a"), want)

    def test_alac_wavpack_and_wav(self):
        from mutagen.id3 import TDRC, TIT2
        from mutagen.mp4 import MP4
        from mutagen.wave import WAVE
        from mutagen.wavpack import WavPack
        for codec, new in (("opus", ".opus"), ("aac", ".m4a")):
            m = MP4(str(tone(self.dir / "m.m4a", 1, args=("-c:a", "alac"))))
            m["©nam"], m["©day"] = "Lied", "2004-05-06"
            m.save()
            w = WavPack(str(tone(self.dir / "w.wv", 1, args=("-c:a", "wavpack"))))
            w.add_tags() if w.tags is None else None
            w["Title"], w["Year"] = "Lied", "2004"
            w.save()
            i = WAVE(str(tone(self.dir / "i.wav", 1, args=("-c:a", "pcm_s16le"))))
            i.add_tags() if i.tags is None else None
            i.tags.add(TIT2(3, ["Lied"]))
            i.tags.add(TDRC(3, ["2004"]))
            i.save()
            res = self.run_opus(original="delete", codec=codec, formats=["alac", "wv", "wav"])
            self.assertEqual(res, {"converted": 3, "errors": 0}, self.log)
            with self.subTest(codec=codec):
                self.assertEqual(dates(self.dir / f"m{new}"), {"©day": ["2004-05-06"]} if codec == "aac" else
                                 {"DATE": ["2004-05-06"], "RELEASEDATE": ["2004-05-06"]})
                self.assertEqual(dates(self.dir / f"w{new}"), {"DATE": ["2004"]})
                self.assertEqual(dates(self.dir / f"i{new}"), {"DATE": ["2004"]})

    def test_new_music_joins_an_album_converted_earlier(self):
        from mutagen.mp4 import MP4
        for name in ("1", "2"):   # as 2.6.0 and earlier wrote them
            m = MP4(str(tone(self.dir / f"{name}.m4a", 1, args=("-c:a", "aac"))))
            m["©nam"], m["©alb"], m["©day"] = name, "Album" if name == "2" else "Other", "2004"
            m.save()
        new = self.flac("3.flac", DATE="2004")
        self.assertEqual(self.run_opus(original="delete", codec="aac", files=[new]), OK, self.log)   # folder watch
        self.assertEqual(dates(self.dir / "3.m4a"), {"©day": ["2004"]})
        other = self.flac("4.flac", DATE="2004", ALBUM="Third")
        self.assertEqual(self.run_opus(original="delete", codec="aac", files=[other]), OK, self.log)
        self.assertEqual(dates(self.dir / "4.m4a"), {"DATE": ["2004"]})
        self.flac("5.flac", DATE="2004")   # may have been there for long: it keeps its id, plays and stars
        self.assertEqual(self.run_opus(original="delete", codec="aac"), OK, self.log)
        self.assertEqual(dates(self.dir / "5.m4a"), {"DATE": ["2004"]})


@unittest.skipUnless(HAVE, "ffmpeg and mutagen are missing")
class CoverTest(ConvertCase):
    def picture(self, ext):
        path = image(env.ROOT / f"bild.{ext}", "red")
        self.addCleanup(path.unlink)
        return path.read_bytes()

    def test_what_is_noted_next_to_a_cover_does_not_matter(self):
        jpg = self.picture("jpg")
        for mime in ("image/png", "JPG", "", "image/webp"):
            for codec, kind in (("opus", "image/jpeg"), ("aac", 13)):   # 13: JPEG in MP4
                with self.subTest(mime=mime, codec=codec):
                    env.clear_dir(self.music) if self.music.exists() else None
                    with_picture(tone(self.dir / "01.flac", 1, meta={"title": "Lied"}), jpg, mime)
                    self.assertEqual(self.run_opus(original="delete", codec=codec), OK, self.log)
                    self.assertEqual(cover(self.dir / ("01.opus" if codec == "opus" else "01.m4a")), (kind, jpg))
                    self.assertEqual((self.dir / "cover.jpg").read_bytes(), jpg)
                    self.assertFalse((self.dir / "cover.png").exists())

    def test_unusual_images(self):
        for ext in ("webp", "gif", "bmp"):
            data = self.picture(ext)
            for codec in ("opus", "aac"):
                src = with_picture(tone(self.dir / "01.flac", 1, meta={"title": "Lied"}), data, f"image/{ext}")
                with self.subTest(ext=ext, codec=codec):
                    self.assertEqual(self.run_opus(original="delete", codec=codec), OK, self.log)
                    kind, got = cover(src.with_suffix(".opus" if codec == "opus" else ".m4a"))
                    if codec == "opus":
                        self.assertEqual((kind, got), (f"image/{ext}", data))
                    else:   # MP4 only knows JPEG and PNG
                        self.assertEqual((kind, got[:4]), (14, b"\x89PNG"))
                    self.assertNotIn("⚠", self.text())
                for p in self.dir.iterdir():
                    p.unlink()

    def test_something_that_is_no_image_is_said_and_does_not_block(self):
        for codec in ("opus", "aac"):
            with_picture(tone(self.dir / "01.flac", 1, meta={"title": "Lied"}), b"https://example.org/x.jpg", "-->")
            with self.subTest(codec=codec):
                self.assertEqual(self.run_opus(original="delete", codec=codec), OK, self.log)
                self.assertIn("the new file has no cover", self.text())

    def test_a_cover_that_cannot_be_read_right_now_keeps_the_original(self):
        from mutagen import File, MutagenError
        jpg = self.picture("jpg")
        with_picture(tone(self.dir / "01.flac", 1, meta={"title": "Lied"}), jpg, "image/jpeg")
        calls = []

        def hiccup(path):   # as mutagen reports it – the second look is the one for the cover
            calls.append(path)
            if len(calls) == 2:
                raise MutagenError(PermissionError(errno.EACCES, "Permission denied"))
            return File(path)
        with mock.patch("mutagen.File", hiccup):
            self.assertEqual(self.run_opus(original="delete"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])
        self.assertEqual(self.run_opus(original="delete"), OK, self.log)
        self.assertEqual(cover(self.dir / "01.opus"), ("image/jpeg", jpg))

    @env.german
    def test_the_reason_is_english_in_the_server_log(self):
        from app.i18n import english
        src = tone(self.dir / "01.flac", 1, meta={"title": "Lied"})
        with mock.patch("app.opus.front_cover", side_effect=OSError(opus._s("the original cannot be read right now"))):
            self.assertEqual(self.run_opus(original="delete"), FAILED)
        line = next(x for x in self.log if "✕" in x)
        self.assertIn("Original ist gerade nicht lesbar", line)
        self.assertIn("the original cannot be read right now", english(line))
        self.assertTrue(src.exists())

    def test_ffprobe_that_fails_is_not_no_cover(self):
        src = tone(self.dir / "01.flac", 1, meta={"title": "Lied"})
        self.assertIsNone(opus.front_cover(src))
        real = subprocess.run

        def run(cmd, **more):
            if cmd[0] == "ffprobe":
                return subprocess.CompletedProcess(cmd, 1, "{}", "Permission denied")
            return real(cmd, **more)
        with mock.patch("app.opus.subprocess.run", run):
            with self.assertRaises(OSError):
                opus.front_cover(src)
            self.assertIn("cannot be read", opus.tags_lost(src, src))
            self.assertFalse(opus.single_album(self.dir))   # when in doubt no cover image for the folder

    def test_damaged_audio_still_counts_with_a_wrong_cover(self):
        src = with_picture(tone(self.dir / "01.flac", source="anoisesrc=d=5:c=pink:a=0.3"), self.picture("jpg"), "image/png")
        with open(src, "r+b") as f:
            f.truncate(int(src.stat().st_size * 0.6))
        self.assertEqual(self.run_opus(original="delete"), FAILED, self.log)
        self.assertEqual(tree(self.music), ["Band/Album/01.flac"])   # and no cover image of a file that does not count


class MessagesTest(unittest.TestCase):
    def test_only_messages_about_the_picture_are_left_out(self):
        about = ("[png @ 0x5581] Invalid PNG signature 0xFFD8FFE000104A46.", "    Last message repeated 2 times",
                 "[flac @ 0x5581] Unknown attached picture mimetype: .", "[flac @ 0x5581] Invalid picture type: 99.",
                 "[vist#0:1/mjpeg @ 0x5581] No JPEG data found in image")
        audio = ("[flac @ 0x5581] invalid sync code", "    Last message repeated 3 times",
                 "[aist#0:0/flac @ 0x5581] Error submitting packet to decoder: Invalid data found when processing input")
        self.assertEqual(opus.audio_errors("\n".join(about)), "")
        self.assertEqual(opus.audio_errors("\n".join(about + audio)), "\n".join(audio).strip())
        self.assertEqual(opus.audio_errors("\n".join(audio + about)), "\n".join(audio).strip())


if __name__ == "__main__":
    unittest.main()

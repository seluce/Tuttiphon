"""The text on designed covers (covers.py): the whole name, smaller where it is long, and only characters the font has."""
from tests.python import env  # noqa: F401  (before app.*)

import os
import unittest
from unittest import mock

from app import covers
from app.rules import Library
from tests.python.factory import base_config, song

DEJAVU = next((f for f in covers.FONTS if os.path.exists(f)), None)
WIDTH = covers.SIZE - 72


@unittest.skipUnless(covers.HAVE_PIL and DEJAVU, "needs Pillow and DejaVu")
class CoverTextTest(unittest.TestCase):
    def setUp(self):
        self.drawn = []   # [(text, font)] in the order they are drawn
        for target, name, new in ((covers, "OTHER_FONTS", []),
                                  (covers.ImageDraw.ImageDraw, "text", lambda draw, xy, text, font=None, **k: self.drawn.append((text, font)))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def title(self, title, subtitle=""):
        """-> (subtitle, lines of the title, their size) as drawn"""
        self.drawn.clear()
        covers._title(covers.Image.new("RGB", (covers.SIZE, covers.SIZE)), title, subtitle)
        for text, font in self.drawn:
            self.assertLessEqual(font.getlength(text), WIDTH, text)
        rows = [(text, font.size) for text, font in self.drawn if font.size != 24]   # 24: the line above
        return "".join(t for t, font in self.drawn if font.size == 24), [t for t, _s in rows], rows[0][1] if rows else None

    def test_a_long_name_gets_smaller_instead_of_losing_words(self):
        for name in ("Songs für die lange Autofahrt in den Urlaub", "Weihnachtslieder zum Mitsingen für die ganze Familie am Heiligabend",
                     "Songs you have not heard in a while from the last ten years of Rock and Metal"):
            _sub, lines, size = self.title(name, "Band A")
            self.assertEqual(" ".join(lines), name)
            self.assertLess(size, 64)
        self.assertEqual(self.title("Good Morning")[1:], (["Good Morning"], 64))

    def test_a_name_too_long_for_every_size(self):
        _sub, lines, _size = self.title("Lieblingskinderhörspielgeschichtensammlung")
        self.assertEqual("".join(lines), "Lieblingskinderhörspielgeschichtensammlung")   # goes on in the next line
        _sub, lines, _size = self.title("word " * 60)
        self.assertEqual((len(lines), lines[-1][-6:]), (3, "word …"))
        _sub, lines, _size = self.title("x" * 300)
        self.assertEqual((len(lines), lines[-1][-3:]), (3, "x …"))

    def test_the_covers_of_the_formats(self):
        cfg = base_config()
        lib = Library([song(f"s{k}", artist="Gruppe A", album="Platte", rating=4) for k in range(10)])
        p = {"id": "s", "person": "jonas", "welt": "*", "stil": "*", "type": "mix", "mix": {"every": "week", "flavor": "geschmack"}}
        for name, whole in (("Was wir auf der langen Autofahrt ans Meer hören", True), ("🎸🔥", False),
                            ("Weihnachtslieder zum Mitsingen für die ganze Familie am Heiligabend", True)):
            self.drawn.clear()
            with mock.patch.object(covers.images, "get_image", lambda *a, **k: None):
                covers.render(cfg, lib, {**p, "name": name}, "format")
            big = [t for t, font in self.drawn if font.size >= 30]
            self.assertEqual(" ".join(big), name if whole else "Weekly Mix")
            self.assertTrue(all(font.getlength(t) <= WIDTH for t, font in self.drawn if font.size >= 30))

    def test_no_empty_boxes(self):
        self.assertTrue(all(covers._has(DEJAVU, ch) for ch in "Кино Σωκράτης فيروز Ärger – “…”"))
        self.assertFalse(any(covers._has(DEJAVU, ch) for ch in "夜に駆ける방탄คาราบาว"))
        self.assertEqual(self.title("Кино & 夜に", "宇多田ヒカル · Band A"), ("BAND A", ["Кино &"], 64))
        # nothing left of the name: the bands name it
        self.assertEqual(self.title("🎸🔥", "Weekly Mix · Band A"), ("", ["Weekly Mix ·", "Band A"], 64))
        self.assertEqual(self.title("夜に", "周杰伦"), ("", [], None))

    def test_another_font_for_another_script(self):
        with mock.patch.object(covers, "OTHER_FONTS", ["/cjk.ttc", "/thai.ttf"]), \
                mock.patch.object(covers.os.path, "exists", lambda f: f in (DEJAVU, "/cjk.ttc", "/thai.ttf")), \
                mock.patch.object(covers, "_has", lambda path, ch: ch.isspace() or (
                    ch < "\u0400" if path != "/thai.ttf" else ch < "\u0080" or "\u0e00" <= ch < "\u0e80") or path == "/cjk.ttc" and ch > "\u3000"):
            for text, file in (("Abc é", DEJAVU), ("", DEJAVU), ("夜に é", "/cjk.ttc"), ("คา a", "/thai.ttf"), ("夜に คา", "/cjk.ttc")):
                self.assertEqual(covers._font_file(text), file, text)
            self.assertEqual(covers._readable("夜に駆ける · คา · A"), "夜に駆ける · A")   # one font for the whole line

    def test_every_font_is_as_high(self):
        """A font with more room above its letters would run into the line below."""
        draw = mock.Mock()
        with mock.patch.object(covers, "OTHER_FONTS", ["/cjk.ttc"]):
            covers._write(draw, 100, "夜に", mock.Mock(path="/cjk.ttc", size=84, getmetrics=lambda: (98, 25)), "white")
            covers._write(draw, 100, "Abc", covers._font(84), "white")
        self.assertEqual([c[0][0] for c in draw.text.call_args_list], [(36, 80), (36, 100)])


if __name__ == "__main__":
    unittest.main()

"""The search by mood: what the help, the guide and the tour tell people to type finds what they promise in every
interface language – with the delivered vibes and the music worlds of the catalog under their names in that language –,
single moods, and band names that are no moods."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import functools
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from app import audio, config, i18n, liedtext, ml, rules, scenes, web
from app.rules import Library
from tests.python.factory import song

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "frontend" / "src"
KIDS, ROCK, XMAS, PIANO, SLEEP, NO_VOICE = "kids", "rock", "xmas", "piano", "sleep", "no voice"
# the English texts with examples in “…” -> what each example should find, in the order of the text
TEXTS = {
    "<b>“calm kids’ songs”</b> or <b>“rock party”</b> – if something matches, <b>Create as mix</b> appears at the top.":
        (KIDS, ROCK),
    "<b>“to fall asleep”</b>, <b>“no vocals”</b> or <b>“calm piano music”</b> – finds songs by their sound.":
        (SLEEP, NO_VOICE, PIANO),
    "<b>Combined:</b> “calm kids’ songs” or “party rock” – <b>Create as mix</b> appears at the top.": (KIDS, ROCK),
    "<b>By sound:</b> “for falling asleep”, “without vocals” or “calm piano music”.": (SLEEP, NO_VOICE, PIANO),
    "<b>AI sound analysis:</b> also recognizes music style, vocals, instruments, key and themes such as Christmas or "
    "film music. The search then finds, for example, “calm piano music”. Only in the Docker image.": (PIANO,),
    "For example “calm children’s songs”": (KIDS,),
    "A band, a song or a mood, such as “calm children’s songs”, “Christmas kids” or “for falling asleep”.":
        (KIDS, XMAS, SLEEP),
    "Find bands, songs, playlists and moods – “calm children’s songs” turns right into a mix. On the PC also with the "
    "/ key.": (KIDS,),
}
QUOTED = re.compile(r"[“„«]\s*(.+?)\s*[”“»]")
READ = """
import fs from 'node:fs'
import { pathToFileURL } from 'node:url'
const out = {}
for (const lang of fs.readdirSync(process.argv[1])) {
  const dir = process.argv[1] + '/' + lang + '/'
  if (!fs.statSync(dir).isDirectory()) continue
  out[lang] = {}
  for (const f of fs.readdirSync(dir)) if (f.endsWith('.js') && f !== 'index.js')
    Object.assign(out[lang], (await import(pathToFileURL(dir + f))).default)
}
process.stdout.write(JSON.stringify(out))
"""


@functools.lru_cache(maxsize=1)
def dictionaries():
    """Language -> {English text: translation} of the interface – read by node, which the build needs anyway."""
    out = subprocess.run(["node", "--input-type=module", "-e", READ, "--", str(SRC / "locales")],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class SearchCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.use, None)
        self.lib = Library([song("s1", title="Lied")])
        for obj, name, value in ((web.CACHE, "get", self.lib), (rules, "count", 50), (liedtext, "ready", True),
                                 (liedtext, "search", []), (web, "_default_person", "a"),
                                 (web, "_child_filter", lambda s: False)):
            p = mock.patch.object(obj, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def language(self, lang, worlds=None):
        """An installation in this language: the delivered vibes and worlds of the catalog (ids; None: all of them)."""
        i18n.use(lang)
        cfg = config.localize_defaults(copy.deepcopy(config.default_config()), lang)
        cfg["settings"]["language"] = lang
        cfg["personen"] = [{"id": "a", "name": "A", "user": "a"}]
        cfg["welten"] = [{"id": s["id"], "name": s["name"], "scene": s["id"], "artists": []} for s in scenes.catalog()
                         if worlds is None or s["id"] in worlds]
        self.cfg = cfg

    def search(self, q):
        with mock.patch.object(web, "load_config", return_value=self.cfg):
            return web.api_search({"q": q})

    def moods(self, q):
        return [m["id"] for m in self.search(q)["moods"]]

    def combos(self, q):
        """[(world, vibe, sound filter)] of the suggested mixes"""
        return [(c["playlist"]["welt"], c["playlist"]["stil"], c["playlist"].get("sound") or {})
                for c in self.search(q)["combos"]]


@unittest.skipUnless(shutil.which("node"), "needs node")
class ExamplesTest(SearchCase):
    def examples(self):
        """-> (language, example, what it should find)"""
        source = "".join(f.read_text(encoding="utf-8") for f in [*SRC.rglob("*.svelte"), *(SRC / "lib").glob("*.js")])
        for text, kinds in TEXTS.items():
            self.assertIn(text, source)   # the text changed: adapt TEXTS
            for lang, words in {"en": {text: text}, **dictionaries()}.items():
                found = QUOTED.findall(words[text].replace("\u00a0", " ").replace("\u202f", " "))
                self.assertEqual(len(found), len(kinds), (lang, words[text]))
                yield from ((lang, q, kind) for q, kind in zip(found, kinds))

    def test_every_example_finds_what_it_promises(self):
        seen = sorted(set(self.examples()))
        self.assertEqual({lang for lang, _q, _k in seen}, set(i18n.LANGS))
        for worlds in (None, ("kinder", "rock")):
            for lang, example, kind in seen:
                self.language(lang, worlds)
                for q in {example, example.replace("’", "'")}:   # a phone types ’, a PC '
                    with self.subTest(lang=lang, q=q, worlds=worlds):
                        self.check(q, kind)

    def check(self, q, kind):
        if kind in (SLEEP, NO_VOICE):
            self.assertIn({SLEEP: "schlaf", NO_VOICE: "instrumental"}[kind], self.moods(q))
            return
        combos = self.combos(q)
        self.assertTrue(combos)
        if kind == KIDS:
            self.assertIn(("kinder", "*", {"moods": ["ruhig"]}), combos)
            self.assertNotIn("lieblinge", [vibe for _w, vibe, _s in combos])
        elif kind == XMAS:
            self.assertEqual(combos, [("kinder", "weihnachten", {})])
        elif kind == PIANO:
            self.assertEqual(combos, [("*", "*", {"moods": ["ruhig"], "instruments": ["piano"]})])
        else:
            self.assertTrue(all(s == {"moods": ["tanzbar"]} for _w, _v, s in combos))
            self.assertTrue(all("rock" in c["title"].lower() for c in self.search(q)["combos"]))


class WordsTest(SearchCase):
    def test_words_for_music_and_songs_are_no_world(self):
        self.language("en")
        self.assertEqual(self.combos("calm music"), [])             # not “Kids' music” …
        self.assertEqual(self.moods("calm music"), ["ruhig"])       # … but the mood
        self.assertEqual(self.combos("calm songs for the kids"), [("kinder", "*", {"moods": ["ruhig"]})])   # not “The 80s”
        self.language("de")
        self.assertEqual(self.combos("ruhige musik"), [])           # not „Brasilianische & portugiesische Musik“
        self.assertEqual(self.combos("ruhige lieder für die kinder"), [("kinder", "*", {"moods": ["ruhig"]})])
        self.assertEqual([w for w, _v, _s in self.combos("ruhige chansons")], ["fr-chanson"])   # part of a world's name

    def test_words_for_children_in_any_language(self):
        self.language("de")                                         # the world is called „Kindermusik“
        for q in ("calm children’s songs", "navidad niños", "natal crianças", "chansons calmes pour enfants",
                  "canzoni tranquille per bambini", "spokojne dziecięce piosenki"):
            self.assertIn("kinder", [w for w, _v, _s in self.combos(q)], q)
        for q in ("kid rock", "destiny's child party", "kind of blue jazz"):
            self.assertNotIn("kinder", [w for w, _v, _s in self.combos(q)], q)

    def test_the_kids_world_of_ones_own(self):
        self.language("de", ())
        self.cfg["welten"] = [{"id": "w1", "name": "Für unsere Kinder", "artists": []}, {"id": "w2", "name": "Rock", "artists": []}]
        self.assertEqual(self.combos("calm children’s songs"), [("w1", "*", {"moods": ["ruhig"]})])   # not from the catalog

    def test_a_single_world_with_a_word_for_music(self):
        """The interface only finds a world whose name contains the whole input."""
        for lang, q, world in (("en", "kids songs", "kinder"), ("en", "songs from the 80s", "achtziger"),
                               ("de", "kinderlieder", "kinder"), ("de", "80er musik", "achtziger"),
                               ("fr", "chansons pour enfants", "kinder"), ("pl", "piosenki dla dzieci", "kinder")):
            self.language(lang)
            self.assertEqual(self.combos(q), [(world, "*", {})], q)
        self.language("en")
        for q in ("kids", "the 80s", "kid rock", "metallica songs", "rock", "rock am ring songs", "music"):
            self.assertEqual(self.combos(q), [], q)

    def test_every_mood_with_a_word_for_music(self):
        """The names of the moods in the interface, and other words for them, together with “music” or “songs”"""
        words = {"en": "music", "de": "musik", "fr": "musique", "nl": "muziek", "es": "música", "it": "musica",
                 "pt": "música", "pl": "muzyka"}
        self.assertEqual(set(words), set(i18n.LANGS))
        for lang, music in words.items():
            self.language(lang)
            for mood, english in audio.MOODS.items():
                q = f"{music} {i18n._(english)}".lower()
                self.assertEqual(self.moods(q), [mood], q)
        for q, mood in (("relaxing music", "ruhig"), ("music for sleeping", "schlaf"), ("schlaflieder", "schlaf"),
                        ("tanzmusik", "tanzbar"), ("gute-laune-musik", "froh"), ("musique relaxante", "ruhig"),
                        ("música relajante", "ruhig"), ("canzoni tristi", "melancholisch"), ("dansbare muziek", "tanzbar"),
                        ("muziek om te slapen", "schlaf"), ("muzyka do snu", "schlaf"), ("muzyka do tańca", "tanzbar")):
            self.assertEqual(self.moods(q), [mood], q)

    def test_an_instrument_with_a_word_for_music(self):
        self.language("fr")
        with mock.patch.object(ml, "_refresh"), mock.patch.dict(ml._cache, {"instr": {"s1": {"piano": 0.9, "guitar": 0.9, "voice": 0.9}}}):
            for q, first in (("musique de piano", "piano"), ("guitar songs", "guitar"), ("muzyka fortepianowa", "piano")):
                self.assertEqual([x["id"] for x in self.search(q)["instruments"]][:1], [first], q)
            self.assertEqual(self.search("ice mc")["instruments"], [])   # a band, not “voice”

    def test_a_single_mood(self):
        self.language("de")
        for q, mood in (("gute laune", "froh"), ("entspannt", "ruhig"), ("ruhige musik", "ruhig"), ("ruhige lieder", "ruhig"),
                        ("traurig", "melancholisch"), ("tanzbare musik", "tanzbar"), ("party", "tanzbar"),
                        ("chansons calmes", "ruhig"), ("fall asleep", "schlaf"), ("without vocals", "instrumental")):
            self.assertEqual(self.moods(q), [mood], q)

    def test_bands_and_mixed_moods_are_no_single_mood(self):
        self.language("en")
        self.lib.songs[0].update(artists=[{"id": "ar1", "name": "Powerwolf"}])
        self.assertEqual(self.moods("power"), ["energie"])
        for q in ("sade", "sade songs", "powerwolf", "tanzwut", "soft cell", "quiet riot", "party calm", "music", "to", "90",
                  "acoustic guitar"):
            self.assertEqual(self.moods(q), [], q)

    def test_an_instrument_of_two_words_is_no_vibe(self):
        self.language("en")
        for q, first in (("calm acoustic guitar", "acousticguitar"), ("calm electric guitar", "electricguitar")):
            (world, vibe, sound), = self.combos(q)                  # not the mood or vibe “Acoustic”, “Dance & Electronic”
            self.assertEqual((world, vibe, sound["moods"], sound["instruments"][0]), ("*", "*", ["ruhig"], first))

    def test_instruments_in_other_languages(self):
        for q, ids in (("pianomuziek", ["piano"]), ("pianoforte", ["piano"]), ("fortepianowa", ["piano"]),
                       ("saxofón", ["saxophone"]), ("saxofoon", ["saxophone"]), ("contrabas", ["doublebass"]),
                       ("teclado", ["keyboard"]), ("hautbois", ["oboe"]), ("puzon", ["trombone"])):
            self.assertEqual(ml.instrument_word(q), ids, q)
        for q in ("forte", "trompete", "trombone"):                 # not „fortepian“, « trompa »
            self.assertNotIn(ml.instrument_word(q), (["piano"], ["horn"]), q)
        self.assertEqual(ml.theme_word("filmmuziek"), ["film"])
        self.assertEqual(ml.theme_word("filmowa"), ["film"])


if __name__ == "__main__":
    unittest.main()

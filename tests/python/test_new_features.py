"""Version 0.5: lyrics search and child protection, new from favourite bands, family mix, good-night mix with a fixed
length, recap playlist, library check, notifications. No network, no real data."""
from tests.python import env  # noqa: F401  (before app.*)

import contextlib
import copy
import datetime as dt
import json
import unicodedata
import unittest
from collections import Counter
from unittest import mock

from app import auth, classify, config, liedtext, mixer, notify, pflege, rueckblick, rules, suggest, taste
from app.rules import Library, BuildContext
from tests.python.factory import base_config, iso_days_ago, song

ADMIN = {"user": "niklas", "role": "admin", "own": None, "local": False}
JONAS = {"user": "Jonas", "role": "user", "own": "jonas", "local": False}


class LyricsTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        liedtext.DB_FILE.unlink(missing_ok=True)
        liedtext._derb_cache.update(stamp=None, ids=frozenset())
        self.addCleanup(liedtext.DB_FILE.unlink, missing_ok=True)
        folder = env.MUSIC / "Band A" / "Album"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "s1.lrc").write_text("[ar: Band A]\n[00:01.00]Wir fahren mit dem Bus nach Hause\n[00:05.20]la la la\n",
                                       encoding="utf-8")
        (folder / "s2.txt").write_text("Das ist doch alles Scheiße\nund nochmal Scheiße\n", encoding="utf-8")
        (folder / "s3.txt").write_text("Ganz brav und leise\n", encoding="utf-8")
        songs = [song("s1", "Busfahrt"), song("s2", "Wut"), song("s3", "Leise"), song("s4", "Ohne Text")]
        self.lib = Library(songs)
        self.lib.path_loader = lambda: ({s["id"]: f"Band A/Album/{s['id']}.opus" for s in songs},
                                        {"s4": "Eingebettet: Sterne über der Stadt"})

    def test_plain_and_embedded(self):
        self.assertEqual(liedtext.plain("[ti: X]\n[00:01.00]Hallo <00:01.50>Welt\n\n"), "Hallo Welt")
        raw = json.dumps([{"lang": "deu", "line": [{"start": 0, "value": "Erste Zeile"}, {"value": "Zweite"}], "synced": True}])
        self.assertEqual(liedtext.embedded_text(raw), "Erste Zeile\nZweite")

    def test_rude_needs_strong_word_or_two_mild(self):
        self.assertFalse(liedtext.rude("So ein Mist, Scheiße"))
        self.assertTrue(liedtext.rude("Scheiße, nochmal Scheiße"))
        self.assertTrue(liedtext.rude("what the fuck"))
        self.assertFalse(liedtext.rude("Wir marschieren im Marsch"))   # only at the start of a word

    def test_rude_in_every_language(self):
        for text in ("Putain, ferme-la", "¡Joder, qué día!", "Che cazzo vuoi", "Vai tomar no caralho", "Kut, alweer",
                     "O kurwa", "merde et encore merde", "mierda, pura mierda", "dupa i dupa"):
            self.assertTrue(liedtext.rude(text), text)
        self.assertEqual(liedtext.rude_words("Putain de merde, putain"), [["putain", 2], ["merde", 1]])

    # enough text for its language, before a line
    LINES = {"de": "Ich bin nicht der, der du denkst, und wir sind noch hier. ", "en": "I love you and the night is just for me and you. ",
             "fr": "Je suis toujours avec toi, c'est la vie, pour nous deux dans la nuit. ",
             "es": "Te quiero, eres mi vida, siempre contigo cuando estoy, yo soy tuyo. ",
             "it": "Io voglio stare con te, perché sei il mio amore, non ho niente. ",
             "pt": "Eu não sei, você é meu coração, estou aqui pra ver tudo. ",
             "nl": "Ik weet het niet, jij bent mijn liefde, altijd voor jou, maar nu. ",
             "pl": "Nie wiem, czy ty jesteś moja, tylko ciebie, kiedy jest noc. ", "": ""}

    def rude_lines(self, wanted, lines):
        for lang, group in lines.items():
            for line in group.split(" | "):
                for text in (line, unicodedata.normalize("NFD", line), line.upper()):   # accents apart, capitals
                    with self.subTest(text):
                        self.assertEqual(liedtext.rude(self.LINES[lang] + text), wanted)
                        if wanted:   # the settings name what was found
                            self.assertTrue(liedtext.rude_words(self.LINES[lang] + text))

    def test_rude_words_with_endings_and_prefixes(self):
        self.rude_lines(True, {
            "de": "sie fickt | abgefuckt | verfickte Welt | Mutterficker | durchgefickt | die Huren | Schlampen | "
                  "leck mich am Arsch | Arsch und nochmal Arsch | lutsch meinen Schwanz | zerfickt | Kinderficker | "
                  "Hirnfick | Arschloch, Arschlöcher",
            "en": "suck my dick | suckin' his big dick | eat my pussy | pussycat, pussycat, that pussy | blowjob | cocksucker | "
                  "muthafucka | mothafuckin | muhfucka | clusterfuck | motherfucker",
            "fr": "t'es qu'une pute | la pute du quartier | nique ta mère | suce ma bite | enfoiré, bâtard | mes couilles, tes couilles",
            "es": "que te jodan | no me jodas | jódete | eres un puto | hijueputa | chupa mi verga | te quiero follar | coño | cabrón | maricón",
            "it": "vai a fare in culo | sei una troia | pompino | zoccola | sono incazzato | vai a farti fottere | affanculo",
            "pt": "viado | viados | viadinho | vai tomar no cu | tomar no cú | fode-me | senta na piroca | xereca | vai se foder | que se foda",
            "nl": "kankerhoer | teringhoer | sletten | wat een lul, wat een lul | neuken | hij neukt",
            "pl": "wkurwiony | przejebane | napierdalać | spierdalaj | pierdolę | wpierdol | najebany | zjebany | "
                  "przyjebać | odjeb się | kutas, ty kutasie"})

    def test_rude_words_with_asterisks(self):
        self.rude_lines(True, {"": "what the f**k | f*ck you | f***ing hell | f*** | motherf***er | my n***a | b*tch | b***h | c**t | "
                                   "d**k | p***y | sh*t, sh*t | s**t, a**hole | f#ck | b@tch | du H*rensohn | fi**en | Sch**ße, Schei**e | "
                                   "p*tain | m*rde, m*rde | c*brón | c***o | st***zo, m*rda | o k***a | ch*j | k*t"})
        self.rude_lines(False, {"": "one s**t only | d**n, h*ll, G*d | F# C# F#m D#m7 A#sus4 | **Chorus** la la **Bridge** | la*la*la fa*la*la | "
                                    "a little bit* | 2*x | *** | hello@bitburger.example"})
        self.assertEqual(liedtext.rude_words("F**k, f**k, sh*t"), [["f**k", 2], ["sh*t", 1]])

    def test_no_false_alarm_from_other_languages(self):
        for text in ("Die Kutsche fährt zum Fischkutter", "Die Pute im Stall", "Hoera, hoera, hoera", "Alles zal vergaan",
                     "Jebediah sings", "Il pleut sur la ville", "Una canzone d'amore", "Na żywo i na zawsze"):
            self.assertFalse(liedtext.rude(text), text)

    def test_ordinary_words_that_look_like_rude_ones(self):
        self.rude_lines(False, {
            "de": "Der Hund wedelt mit dem Schwanz, die Katze hat auch einen Schwanz | Der Elefant ist dick, dick und rund | "
                  "Die Pute, die Pute im Stall | Ich komm aus Neukölln | So eine Schlamperei | Kannst du mich hoeren | Arschbombe | "
                  "Opa trinkt am Morgen Muckefuck",
            "en": "my fickle heart | he's a nutter | putative | another one bites the dust, bite the dust | "
                  "Tom, Dick and Harry, Moby Dick | Pussy cat, pussy cat, where have you been | "
                  "Ding dong bell, pussy's in the well | The Owl and the Pussy-cat went to sea, O lovely Pussy, O Pussy my love | "
                  "I love little pussy, her coat is so warm | trafficking, magnifick | niggardly | 5 * 3, n * a, wow ** ok",
            "fr": "Dominique, nique, nique s'en allait tout simplement | un pique-nique | un pique nique | sa salopette bleue | ce tissu est niquelé",
            "it": "il muschio verde, i muschi | sotto il viadotto | la spada nel fodero | un cazzotto | il cavallo di Troia, la guerra di Troia",
            "es": "si tienes miedo, pierdalo | piérdalo todo",
            "pt": "os putos jogam à bola, o puto corre na rua", "nl": "we gaan een huisje huren aan zee, een fiets huren",
            "": "Foderunt manus meas et pedes meos | Et es fott, un dann wor se fott | "
                "Jag fick ett brev och nu är det slut, som när du log mot mig | Jeg er slet ikke træt og det er slut på festen til i morgen"})

    def test_language_of_every_interface_language(self):
        texts = {"de": "Ich bin nicht der, der du denkst, und wir sind noch hier",
                 "en": "I love you and the night is just for me and you",
                 "fr": "Je suis toujours avec toi, c'est la vie, pour nous deux dans la nuit",
                 "es": "Te quiero, eres mi vida, siempre contigo cuando estoy, yo soy tuyo",
                 "it": "Io voglio stare con te, perché sei il mio amore, non ho niente",
                 "pt": "Eu não sei, você é meu coração, estou aqui pra ver tudo",
                 "nl": "Ik weet het niet, jij bent mijn liefde, altijd voor jou",
                 "pl": "Nie wiem, czy ty jesteś moja, tylko ciebie, kiedy jest noc"}
        self.assertEqual({k: liedtext.lang_of(v) for k, v in texts.items()}, {k: k for k in texts})
        self.assertIsNone(liedtext.lang_of("la la la"))                                  # too little
        self.assertIsNone(liedtext.lang_of("Ich bin nicht hier und du bist da, I love you and the night"))   # mixed

    def test_words_of_two_languages_count_for_none(self):
        langs = list(liedtext.LANG_WORDS)
        for i, a in enumerate(langs):
            for b in langs[i + 1:]:
                self.assertFalse(liedtext.LANG_WORDS[a] & liedtext.LANG_WORDS[b], (a, b))
        # "die", "in", "is", "was", "de", "want" … are frequent in Dutch as well as in German, English or French
        self.assertEqual(liedtext.lang_of("Ik loop door de nacht, ik heb het koud, maar jij bent er niet, want ik "
                                          "ben alleen"), "nl")
        self.assertEqual(liedtext.lang_of("Come on, come on, I don’t know, I can’t stay, you’re the one, tonight"),
                         "en")                                                            # ’ counts like '
        self.assertIsNone(liedtext.lang_of("Oh baby, oh baby, yeah yeah, oh oh oh"))       # sung in every language
        self.assertEqual(liedtext.lang_of("Ich will nie wieder ohne dich sein, nie mehr allein, nicht mit mir"), "de")
        self.assertNotIn("pl", liedtext.lang_counts("Nie wieder"))                       # German "nie", not Polish
        self.assertNotIn("de", liedtext.lang_counts("War of the Worlds"))                # English "war"
        self.assertIsNone(liedtext.lang_of("Kyrie eleison, Christe eleison, Agnus Dei qui tollis peccata mundi, "
                                           "miserere nobis, et in terra pax, gloria in excelsis Deo"))   # Latin
        self.assertEqual(liedtext.lang_counts("Schreib mir an hallo@post.com oder www.example.com"), {"de": 2})

    def test_new_word_lists_mark_the_index_again(self):
        folder = env.MUSIC / "Band A" / "Album"
        (folder / "s3.txt").write_text("Je suis avec toi, putain, toujours avec toi dans la nuit\n", encoding="utf-8")
        liedtext.update(self.lib, base_config())
        self.assertIn("s3", liedtext.derb())
        con = liedtext._connect()   # as an index from before: other marks, older version
        con.execute("UPDATE files SET rude = 0, lang = NULL WHERE song = 's3'")
        con.execute("PRAGMA user_version = 1")
        con.commit()
        con.close()
        self.assertNotIn("s3", liedtext.derb())
        liedtext.update(self.lib, base_config())
        self.assertIn("s3", liedtext.derb())
        self.assertEqual(liedtext.languages()["s3"], "fr")

    def test_update_search_and_rude(self):
        changed, gone = liedtext.update(self.lib, base_config())
        self.assertEqual((changed, gone), (4, 0))
        hits = liedtext.search("mit dem bus")
        self.assertEqual(hits[0]["song"], "s1")
        self.assertIn("Bus", hits[0]["line"])
        self.assertEqual(liedtext.search("sterne über")[0]["song"], "s4")   # embedded lyrics count too
        self.assertEqual(liedtext.search("la"), [])                          # too short: matches almost everywhere
        self.assertEqual(liedtext.derb(), frozenset({"s2"}))
        self.assertEqual(liedtext.derb(["s2"]), frozenset())                  # allowed by the administrator
        self.assertEqual(liedtext.update(self.lib, base_config()), (0, 0))  # nothing changed: nothing read again

    def test_clean_person_excludes_rude_titles(self):
        liedtext.update(self.lib, base_config())
        cfg = base_config()
        cfg["welten"][0]["artists"] = ["Band A"]
        p = {"id": "k", "person": "jonas", "welt": "kinder", "stil": "*"}
        ctx = BuildContext(self.lib)
        self.assertNotIn({"isNot": {"title": "Wut"}}, rules.build_nsp(cfg, p, ctx)["all"])
        cfg["personen"][1]["clean"] = True
        nsp = rules.build_nsp(cfg, p, ctx)
        self.assertIn({"isNot": {"title": "Wut"}}, nsp["all"])
        self.assertNotIn(self.lib.index_of()["s2"], self.lib.match(nsp))
        cfg["settings"]["kinderschutz"] = {"allow": ["s2"]}
        self.assertNotIn({"isNot": {"title": "Wut"}}, rules.build_nsp(cfg, p, ctx)["all"])


@env.german   # checks the German output of existing installations
class PlaylistKindsTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        taste._memo.clear()
        self.cfg = base_config()
        songs = [song(f"n{k}", f"Neu {k}", artist="Band A", album="Frisch", created=iso_days_ago(5), duration=200)
                 for k in range(6)]
        songs += [song(f"o{k}", f"Alt {k}", artist="Band A", album="Alt", created=iso_days_ago(300)) for k in range(6)]
        songs += [song(f"b{k}", f"Andere {k}", artist="Band B", created=iso_days_ago(5)) for k in range(6)]
        self.lib = Library(songs)
        patches = [mock.patch.object(taste, "profile", return_value=None),
                   mock.patch.object(classify, "song_features", return_value={})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_fav_takes_new_songs_of_favorite_bands(self):
        self.cfg["personen"][1]["likes"]["artists"] = ["Band A"]
        p = {"id": "f", "person": "jonas", "welt": "*", "stil": "*", "fav": {"days": 60}, "minRating": 0, "sort": "neu"}
        config.validate_config({**self.cfg, "playlists": [p]})
        ids = self.lib.match(rules.build_nsp(self.cfg, p, BuildContext(self.lib)))
        self.assertEqual({self.lib.songs[i]["id"] for i in ids}, {f"n{k}" for k in range(6)})
        self.assertIn("Lieblingsbands", rules.summary(self.cfg, p, BuildContext(self.lib))[0])

    def test_fav_without_favorites_stays_empty(self):
        p = {"id": "f", "person": "niklas", "welt": "*", "stil": "*", "fav": {"days": 60}, "minRating": 0}
        self.assertEqual(self.lib.match(rules.build_nsp(self.cfg, p, BuildContext(self.lib))), frozenset())

    def test_together_uses_nogos_of_all(self):
        p = {"id": "t", "person": "familie", "welt": ["kinder"], "stil": "*", "type": "mix", "together": ["jonas", "oma"]}
        config.validate_config({**self.cfg, "playlists": [p]})
        nsp = rules.build_nsp(self.cfg, p, BuildContext(self.lib))
        for band in ("Band X", "Nordwind", "Iron Test"):   # family, Jonas and grandma
            self.assertIn({"isNot": {"artist": band}}, nsp["all"])
        with self.assertRaises(ValueError):
            config.validate_config({**self.cfg, "playlists": [{**p, "together": ["jonas"]}]})

    def test_minutes_fill_the_time(self):
        p = {"id": "g", "person": "familie", "welt": ["kinder"], "stil": "*", "type": "mix",
             "mix": {"minutes": 10, "perArtist": 0, "perAlbum": 0}}
        config.validate_config({**self.cfg, "playlists": [p]})
        order = mixer.select(self.lib, frozenset(range(len(self.lib.songs))), p, dt.date(2026, 10, 13))
        total = sum(self.lib.songs[i]["duration"] for i in order)
        self.assertGreaterEqual(total, 600)
        self.assertLess(total - self.lib.songs[order[-1]]["duration"], 600)   # no more than needed

    def test_calm_down_ends_without_vocals(self):
        lib = Library([song(f"s{k}", artist=f"Band {k}") for k in range(6)])
        feats = {k: {"arousal": 0.9 - k * 0.1, "inst": 0.9 if k in (0, 1) else 0.1} for k in range(6)}
        order = mixer.calm_down(lib, list(range(6)), feats, quiet_end=2)
        self.assertEqual(order[-2:], [0, 1])
        self.assertEqual(order[:4], [2, 3, 4, 5])

    def test_review_takes_top_songs_of_last_month(self):
        p = {"id": "r", "person": "jonas", "welt": "*", "stil": "*", "type": "mix", "review": {"period": "month"},
             "mix": {"size": 5, "every": "month"}}
        config.validate_config({**self.cfg, "playlists": [p]})
        plays = Counter({"o1": 9, "o2": 4, "b3": 7, "weg": 20})
        with mock.patch.object(rueckblick, "plays_between", return_value=(plays, {})) as pb:
            order, n = mixer.pick(self.cfg, self.lib, p, {}, dt.date(2026, 11, 2))
        self.assertEqual(pb.call_args[0][1:], (dt.date(2026, 10, 1), dt.date(2026, 10, 31)))
        self.assertEqual([self.lib.songs[i]["id"] for i in order], ["o1", "b3", "o2"])
        self.assertEqual(rules.review_name(self.cfg, p, dt.date(2026, 11, 2)), "Jonas · Dein Oktober 2026")
        self.assertEqual(rules.review_name(self.cfg, {**p, "person": "familie", "review": {"period": "year"}},
                                           dt.date(2027, 1, 5)), "Unser Jahr 2026")

    def test_suggestions_offer_new_kinds(self):
        self.cfg["personen"][1]["likes"]["artists"] = ["Band A"]
        plays = Counter({f"o{k}": 3 for k in range(6)} | {f"n{k}": 2 for k in range(6)} | {f"b{k}": 1 for k in range(6)}
                        | {f"x{k}": 1 for k in range(10)})
        lib = Library(self.lib.songs + [song(f"x{k}", artist="Band B") for k in range(10)])
        with mock.patch.object(rueckblick, "plays_between", return_value=(plays, {})):
            out = suggest.suggestions(self.cfg, lib, only_person="jonas")
        keys = {s["key"] for s in out}
        self.assertIn("jonas|*|*||fav", keys)
        self.assertIn("jonas|*|*||mix|review:month", keys)

    def test_no_suggestion_with_the_name_of_an_existing_playlist(self):
        """An older form of a format (another key, same name) is not suggested a second time – the trash does not count."""
        self.cfg["personen"][1]["likes"]["artists"] = ["Band A"]
        fav = next(s for s in suggest.suggestions(self.cfg, self.lib, only_person="jonas") if s["playlist"].get("fav"))
        old = {"id": "alt", "person": "jonas", "welt": "kinder", "stil": "*", "name": fav["name"].upper()}
        for status, shown in (("papierkorb", True), ("aktiv", False)):
            self.cfg["playlists"] = [{**old, "status": status}]
            names = [s["name"] for s in suggest.suggestions(self.cfg, self.lib, only_person="jonas")]
            self.assertEqual(fav["name"] in names, shown, status)


class PermissionsTest(unittest.TestCase):
    def test_what_everyone_likes_is_the_family_s(self):
        cfg = base_config()
        cfg["playlists"] = [{"id": "t", "person": "familie", "welt": ["kinder"], "stil": "*", "type": "mix",
                             "together": ["niklas", "oma", "familie", "gibtsnicht"]}]
        incoming = copy.deepcopy(cfg)
        incoming["playlists"][0]["together"] = ["jonas", "niklas", "oma"]
        incoming["playlists"].append({"id": "u", "person": "jonas", "welt": ["kinder"], "stil": "*", "type": "mix",
                                      "together": ["jonas", "oma"]})
        out = {p["id"]: p for p in auth.merge_user_changes(cfg, incoming, JONAS)["playlists"]}
        self.assertEqual(out["t"]["together"], ["niklas", "oma", "jonas"])   # people – not the family, nobody unknown
        self.assertNotIn("together", out["u"])                              # a person's own playlist: no family mix

    def test_person_fields_clean_and_push(self):
        cfg = base_config()
        cfg["personen"][1].update(clean=True, push="jonas-musik_1")
        config.validate_config(cfg)
        cfg["personen"][1]["push"] = "mit leerzeichen"
        with self.assertRaises(ValueError):
            config.validate_config(cfg)


@env.german   # checks the German output of existing installations
class LibraryCheckTest(unittest.TestCase):
    def test_report(self):
        songs = [song("a1", "Lied", album="X"), song("a2", "Lied", album="X"), song("a3", "Lied (Playback)", album="X"),
                 song("b1", "Kurz", album="Y", duration=5), song("c1", "Hit (Remastered 2011)", album="Single"),
                 song("c2", "Hit", album="Album 2")]
        songs[0]["suffix"], songs[1]["suffix"] = "flac", "opus"
        for k, t in enumerate((1, 2, 4)):
            songs.append(song(f"t{k}", f"Track {k}", album="Lücke"))
            songs[-1]["track"] = t
        songs.append({**song("m1", "Alt", album="Z"), "suffix": "mp3", "bitRate": 96})
        report = {c["id"]: c for c in pflege.report(base_config(), Library(songs))["checks"]}
        self.assertEqual(report["doppelt"]["count"], 1)
        self.assertIn("FLAC und OPUS", report["doppelt"]["items"][0]["detail"])
        self.assertEqual(report["mehrfach"]["count"], 1)
        self.assertEqual(report["luecken"]["items"][0]["detail"], "es fehlt 3")
        self.assertEqual(report["kurz"]["count"], 1)
        self.assertEqual(report["qualitaet"]["count"], 1)
        self.assertEqual(report["genre"]["count"], len(songs))

    def test_titles_in_every_script(self):
        decomposed = "E\u0301te\u0301"   # "Été" as macOS writes it
        for title, same, other in (("Группа крови", "ГРУППА КРОВИ!", "Группа"), ("夜に駆ける", "夜に駆ける", "夜"), ("Été", decomposed, "T"),
                                   ("Żółć", "żółć", "Où"), ("किताब", "किताब", "कौतुब"), ("???", "???", "!!!"),
                                   ("Straße", "straße", "Stra e")):
            songs = [song("a", title, album="X"), song("b", same, album="X"), song("c", other, album="X"),
                     song("d", f"{title} (Remastered 2011)", album="Best of"), song("e", f"{title} (Playback)", album="X")]
            report = {c["id"]: c for c in pflege.report(base_config(), Library(songs))["checks"]}
            with self.subTest(title=title):
                self.assertEqual([i["detail"][-2:] for i in report["doppelt"]["items"]], ["2×"])
                self.assertEqual([i["title"] for i in report["mehrfach"]["items"]], [title])


@env.german   # checks the German output of existing installations
class NotifyTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        notify.SENT_FILE.unlink(missing_ok=True)
        self.addCleanup(notify.SENT_FILE.unlink, missing_ok=True)
        self.cfg = base_config()
        self.cfg["settings"]["notify"] = {"enabled": True, "server": "https://ntfy.example", "topic": "admin-x",
                                          "url": "https://tuttiphon.example", "events": {"newMusic": False}}

    def test_send_posts_json(self):
        sent = []

        def fake(req, timeout=0):
            sent.append((req.full_url, json.loads(req.data)))
            return contextlib.nullcontext()
        with mock.patch.object(notify.STRAIGHT, "open", fake):
            self.assertTrue(notify.send("thema", "Titel – mit Umlaut ä", "Text", ("cd",), "#/verlauf", self.cfg))
        url, body = sent[0]
        self.assertEqual(url, "https://ntfy.example")
        self.assertEqual(body["click"], "https://tuttiphon.example/#/verlauf")
        self.assertEqual(body["topic"], "thema")

    def test_once(self):
        self.assertTrue(notify.once("x"))
        self.assertFalse(notify.once("x"))

    def test_after_run_respects_events(self):
        with mock.patch.object(notify, "send", return_value=True) as send:
            notify.after_run({"name": "Process new music (2 files)", "results": {"scan": "ok"},
                              "summary": {"analyse": {"assignedBands": [["Band A", "kinder"]]}}}, self.cfg)
        titles = [c.args[1] for c in send.call_args_list]
        self.assertEqual(len(titles), 1)                       # new music is switched off
        self.assertIn("eingeordnet", titles[0])
        self.assertIn("Band A → Kinder", send.call_args_list[0].args[2])
        with mock.patch.object(notify, "send", return_value=True) as send:
            notify.after_run({"name": "Alles aktualisieren", "results": {"scan": "fehler"}, "summary": {}}, self.cfg)
        self.assertIn("fehlgeschlagen", send.call_args.args[1])

    def test_favorites_once_per_album(self):
        self.cfg["personen"][1].update(push="jonas-x")
        self.cfg["personen"][1]["likes"]["artists"] = ["Band A"]
        lib = Library([song("n1", album="Neues Album", artist="Band A", created=iso_days_ago(1)),
                       song("o1", album="Altes", artist="Band A", created=iso_days_ago(100))])
        with mock.patch.object(taste, "profile", return_value=None), \
                mock.patch.object(notify, "send", return_value=True) as send:
            self.assertEqual(notify.for_persons(self.cfg, lib), 1)
            self.assertEqual(notify.for_persons(self.cfg, lib), 0)
        self.assertEqual(send.call_args.args[0], "jonas-x")


if __name__ == "__main__":
    unittest.main()


class ListenerTest(unittest.TestCase):
    """The local administrator has no person of their own: the statistics start with whoever listens the most – the
    family's account usually plays nothing."""

    def test_the_person_who_listens_most(self):
        from app import web
        days = {"Jonas": {"2026-12-01": 3}, "niklas": {"2026-12-02": 1, "2026-12-03": 1}, "familie": {}}
        with mock.patch.object(rueckblick, "plays_between", side_effect=lambda user, a, b: (Counter(), days.get(user, {}))):
            self.assertEqual(web._listener(base_config()), "jonas")
            days.clear()
            self.assertIsNone(web._listener(base_config()))   # nobody played: the page keeps its usual choice


class OffersTest(unittest.TestCase):
    """“To review” offers what is off but would help now – the most important one, one at a time; hidden stays hidden."""

    def setUp(self):
        env.reset_caches()
        self.cfg = base_config()
        songs = [song(f"a{k}", album="Neu A", created=iso_days_ago(3)) for k in range(3)]
        songs += [song(f"b{k}", album="Neu B", created=iso_days_ago(5)) for k in range(3)]
        songs += [{**song(f"f{k}", album="Alt", created=iso_days_ago(400)), "suffix": "flac"} for k in range(suggest.OFFER_LOSSLESS)]
        self.lib = Library(songs)
        p = mock.patch("app.webpush.any_device", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def keys(self):
        return [o[0] for o in suggest.offers(self.cfg, self.lib)]

    def test_what_is_off_and_would_help(self):
        self.assertEqual(self.keys(), ["offer|watch", "offer|notify", "offer|loudness", "offer|opus"])
        st = self.cfg["settings"]
        st["backup"]["enabled"] = False
        self.assertEqual(self.keys()[0], "offer|backup")   # first: without a backup everything is at stake
        st["watch"]["enabled"] = st["loudness"]["enabled"] = st["opus"]["enabled"] = st["backup"]["enabled"] = True
        st["notify"]["enabled"] = True
        self.assertEqual(self.keys(), [])

    def test_only_when_it_fits(self):
        old = Library([{**s, "created": iso_days_ago(60)} for s in self.lib.songs if s["id"].startswith(("a", "b"))])
        self.assertNotIn("offer|watch", [o[0] for o in suggest.offers(self.cfg, old)])   # no new albums lately
        self.assertNotIn("offer|opus", [o[0] for o in suggest.offers(self.cfg, old)])    # nothing lossless
        with mock.patch("app.webpush.any_device", return_value=True):                     # a phone already gets pushes
            self.assertNotIn("offer|notify", self.keys())

    def test_one_at_a_time_in_to_review(self):
        def shown(cfg):
            return [x for x in suggest.inbox(cfg, self.lib, {}, {}, [], {}) if x["key"].startswith("offer|")]
        first = shown(self.cfg)
        self.assertEqual([x["key"] for x in first], ["offer|watch"])
        self.assertEqual(first[0]["actions"], [{"label": "Turn on", "do": "switchOn", "setting": "watch.enabled"}])
        self.assertIn("watch.enabled", suggest.SWITCH_ON)
        self.cfg["ignored"] = ["offer|watch"]   # hidden: the next one comes up
        self.assertEqual([x["key"] for x in shown(self.cfg)], ["offer|notify"])

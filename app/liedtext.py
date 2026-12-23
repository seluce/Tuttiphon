"""Make lyrics searchable – for the search ("the song with …") and the kid-safe mode.

All lyrics of the library are in a full-text index (SQLite FTS5, state/liedtexte.db):

* sources: .lrc/.txt next to the music file (without timestamps and header lines) and lyrics embedded in the file
* update(lib): reads only what is new or has changed (modification time) and forgets what no longer exists –
  after every lyrics run, at the daily refresh and at the first search (then in the background)
* search(q): songs whose text contains all words, with the matching line
* derb(): songs with rude lyrics (kid-safe mode) – detected by a word list; what the administrator allows does not count
* follow_allowed(lib): what the administrator allowed stays allowed when a song gets a new ID (state/kidsafe.json)
* languages(): language per song (the eight of the interface) – for the automatic music worlds (autowelten.py)
"""
import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
import time
import unicodedata
from functools import lru_cache

from .config import STATE_DIR, load_config, load_to_write, read_bytes, update_config, write_atomic
from .i18n import _s
from .scenes import searchable

DB_FILE = STATE_DIR / "liedtexte.db"
KIDSAFE_FILE = STATE_DIR / "kidsafe.json"   # what kid-safe mode knew before (follow_allowed(), blocked_before())
MARKS = 4                 # version of the word lists and the language detection – a new one marks every song again
MAX_BYTES = 512 * 1024    # larger files are not lyrics
RETRY_SECONDS = 6 * 3600  # start reading in on its own at most every 6 hours
_lock = threading.Lock()
_soon_lock = threading.Lock()
_kidsafe_lock = threading.Lock()
_state = {"running": False, "error": None, "soon": 0, "gen": 0, "damaged": 0}
_derb_cache = {"stamp": None, "ids": frozenset()}   # all rude songs, the allowed ones too
_kept = {"ids": None}   # rude songs known before the index was lost – they count until it is complete (None: not looked yet)

# Rude words: one from STRONG is enough, from MILD only two hits or more. Searched in lower case at the start of a word –
# "Scheißegal" counts, "Marsch" does not. The entries are regular expressions, in which "!" means the end of the word
# ("kut!" – not "Kutsche"). These lists are checked on every text, so no entry may match an ordinary word of another
# language – such words are in STRONG_IN and MILD_IN. Word lists and patterns are data.
# i18n-ignore-start
STRONG = (
    # inside a word, too: "motherfucker", "wkurwiony" – not "Muckefuck" (malt coffee) or Spanish "pierdalo" (lose it)
    r"\w*(?<!mucke)fuck", r"\w*kurw(?!en)", r"\w*pierdol", r"\w+pierdal",
    # German
    "fick(?!l)", r"\w+(?<![fi])fick(?:[eits]|!)", "fotze", "hure", "nutte!", "nutten", "schlampe(?!r)", "wichs",
    "schwuchtel", "mi(?:ss|ß)geburt", "titten", "muschi(?!o|at)", "porno", r"(?:lutsch|blas)\w*(?: \w+){0,2} schwanz", "schwanzlutsch",
    r"leck\w*(?: \w+){0,2} arsch!", "(?:am|im|dein|mein) arsch!",
    # English
    "cunt(?![aiouà])", "bitch", "whore", "slut", "nigga(?!rd)", "nigger", "faggot", "pussy!", "pussies!", "titties!",
    "(?:blow|hand)[ -]?jobs?!", "cock[ -]?suck", r"suck\w*['’]?(?: \w+){0,3} (?:dick|cock)s?!",
    "(?:my|your|his|this|big) dick!", "wank(?:ers?|ing)!",
    # French
    "putain", "putes!", "(?:fils de|sale|une|petite|grosse) pute!", "(?:une|ma|ta|sa|les|des|grosse) bites?!",
    "salope(?!tt)", "encul(?!t)", "(?<!pique[ -])niqu(?!el)", "pédé", "enfoiré",
    # Spanish
    "puta(?!ti|re|ca)", "(?:hijue|jue)put", "joder", "jodid[oa]", "j[oó]d(?:as|an|es?|ete)!", "coño", "cabrón", "cabron",
    "maricón", "maricon", "chinga(?!ch)", "chingón!", "follar(?!e)", "foll[aá]ndo", "(?:mi|tu|su) verga!",
    # Italian
    "cazz(?!ott|uol|ar)", "incazz", "fott[aeiouò]", "v?af+ancul", "fancul", "(?:in|nel) culo!", "rottincul", "puttan",
    "minchi(?!n)", "froci", "pompin[io]!", "zoccol[ae]!",
    # Portuguese
    "caralh", "fod(?:er?|eu|eram|endo|as?)!", "fodid", "buceta", "viad(?:os?!|inh)", "arrombad", "tomar no c[uú]!",
    "piroca", "xereca",
    # Dutch
    "kut!", "kutwijf", "kutzooi", "neuk!", "neuken", "neukt", "geneukt", "hoer!", "hoeren", "slet!", "sletje", "sletten",
    "(?:kanker|tering|tyfus)(?:hoer|lijer)", "flikker!", "kutje",
    # Polish
    "(?:w|wy|za|od|roz|na|prze|przy|pod|do|po|u|ob|s|z)jeb", "jeb(?:[inł]|a(?!d))", "chuj", "pizd", "dziwk",
)
MILD = (
    "scheiß", "scheiss", "arsch!", "ärsche", "arschl[oö]ch", "verpiss", "pisser", "wixer",             # German
    "shit", "bullshit", "asshole", "bastard", "dickhead",                                              # English
    "merde", "connard", "connasse", "foutre!", "salaud", "salopard", "bordel", "bâtard", "couille",     # French
    "mierda", "gilipoll", "pendej", "cojon", "cojón", "carajo",              # Spanish ("hostia" is in hymns too)
    "merda", "stronz", "coglion",                                            # Italian
    "porra", "bosta",                                                        # Portuguese
    "klootzak", "godverdomme", "verdomme", "tyfus", "kolere",                # Dutch
    "gówno", "gowno", "dupa", "dupek", "dupy", "sukinsyn", "kutas",          # Polish
)
# Rude in one language, ordinary words elsewhere (German “Pute”, English “bite”, the city of Troy …): only where the text
# is in this language, at least in part. “Schwanz” and “dick” alone are in no list: children's songs have them too.
STRONG_IN = {"fr": ("pute!", "la bite!"), "es": ("putos?!",), "it": (r"(?<!\bdi )(?<!\bda )(?<!\ba )troi[ae]!",),
             "pt": ("(?:no|teu|seu|meu) c[uú]!",)}
MILD_IN = {"fr": ("bites?!",), "es": ("vergas?!",), "nl": ("lul!", "lullen!")}
# The other way round: words of these lists that are ordinary ones where the text says so (_setting()) – Dutch “huren”
# (to rent), “hoeren” for “hören”, Italian “muschi” (mosses), Portuguese “puto” (boy), Swedish “fick” (got) and “slut”
# (end), the cat of the nursery rhymes, the song “Dominique, nique, nique”
NORTH, CAT, DOMINIQUE = "north", "cat", "dominique"
NOT_IN = {"nl": ("huren!",), "de": ("hoer",), "it": ("muschi!",), "pt": ("putos?!",), NORTH: (r"\w*fick", "slut", "slet"),
          CAT: (r"(?<!\bmy )(?<!\byour )(?<!\bthis )(?<!\bthat )(?<!\bwet )(?<!\beat )pussy!",),
          DOMINIQUE: ("nique!(?! (?:ta|sa|la|les|tes|ton) )",)}
_NORTH_WORDS = frozenset("jag inte är att på som när för mig dig jeg og til være hvor hva hvad ikke".split())
_CAT_RE = re.compile(r"pussy[ -]?(?:cat|willow)|i (?:love|like) little pussy|pussy(?:['’]?s)? in the well")
_DOMINIQUE_RE = re.compile(r"dominique\W+nique")
# Written with asterisks and the like – “f**k”, “n***a”, “sh#t”: the signs stand for about as many letters of one of
# these words, endings may follow (_starred())
STARRED = """fuck fuk fucker fucking fuckin motherfucker motherfucking mothafucka muthafucka bitch cunt cock dick pussy
    pussies nigga nigger whore slut faggot fick ficken fotze hure nutte schlampe wichser pute putain enculé salope niquer
    puta puto cabrón coño joder verga cazzo vaffanculo puttana troia caralho foder buceta viado kut hoer kurwa kurwy chuj
    pizda jebać jebany pierdolić""".split()
STARRED_MILD = """shit shitty bullshit ass asshole arsch arschloch scheiße scheisse bastard merde connard mierda pendejo merda
    stronzo coglione dupa""".split()


def _any(words):
    return re.sub(r"(?<!\(\?)(?<!\(\?<)!", lambda m: r"(?![^\W\d_])", "|".join(words))


_START = r"(?<![^\W\d_])"   # not right after a letter (of any language)
_DEPENDS_RE = re.compile(_START + "(?:" + _any([w for group in (STRONG_IN, MILD_IN, NOT_IN) for words in group.values()
                                               for w in words]) + ")")


@lru_cache(maxsize=None)
def _rude_re(setting=frozenset()):
    """Pattern for the rude words of a text with this _setting(): the match is the whole word, the group that matched says
    "strong" or "mild"."""
    def of(group):
        return tuple(w for x in sorted(setting) for w in group.get(x, ()))
    but = f"(?!{_any(of(NOT_IN))})" if of(NOT_IN) else ""
    return re.compile(f"{_START}{but}(?:(?P<strong>{_any(of(STRONG_IN) + STRONG)})|(?P<mild>{_any(of(MILD_IN) + MILD)}))"
                      r"[^\W\d_]*")


_STARRED_RE = re.compile(_START + r"[^\W\d_]{1,20}[*#@](?:[^\W\d_]|[*#@]){0,20}")


def _starred(word):
    """Is a word with asterisks a rude one? -> "strong", "mild" or None. A single # or @ inside is a vowel – not the
    sharp of a chord –, at the end only asterisks count."""
    parts = re.findall(r"[^\W\d_]|[*#@]+", word.rstrip("#@"))
    pattern, hidden = "", next((k for k, x in enumerate(parts) if not x.isalpha()), None)
    if hidden is None:
        return None
    for k in range(len(parts) - 1, -1, -1):   # from the end: what follows the hidden letters may be the word's ending
        x = parts[k]
        if x.isalpha():
            pattern = x + (f"(?:{pattern})?" if pattern and k > hidden else pattern)
        elif k == len(parts) - 1:
            pattern = rf"[^\W\d_]{{{len(x)}}}"
        else:
            pattern = ("[aeiou]" if x in ("#", "@") else rf"[^\W\d_]{{{len(x)},{len(x) + 1}}}") + pattern
    fits = re.compile(pattern).fullmatch
    return "mild" if any(map(fits, STARRED_MILD)) else "strong" if any(map(fits, STARRED)) else None


_LRC_TIME = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]|<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>")
_LRC_TAG = re.compile(r"^\s*\[[a-z]{2,8}:[^\]]*\]\s*$", re.I)
# Frequent short words per language. A word that is frequent in two of them ("die", "in", "a", "no", "je", "come",
# "want" …) tells nothing and is left out of both (LANG_WORDS); the language whose words clearly outweigh the others is
# the text's. Interjections ("oh", "baby", "yeah") are sung in every language and are not counted.
_FREQ = {
    "de": "und der die das ich du er sie es wir ihr nicht ist bin bist sind war hab habe hat haben ein eine einen einem "
          "einer mit auf für im in am als dem den des zu zum zur von vom sich mein meine dein deine wie was wenn noch "
          "nur auch schon mal kein keine ja nein über unter aus bei nach so doch dich mich mir dir uns euch immer "
          "wieder alles nichts hier da wo warum weil oder aber dann jetzt heute nacht herz liebe mehr sehr will kann "
          "muss nie",
    "en": "the and you i i'm i've i'll is it's not a to of in my your you're me we it on for be with that this love all "
          "no do don't can't won't ain't can will just are what so know never ever feel heart night want like when "
          "now go get got there they he she was were been have has am but if out up down tonight come as war",
    "fr": "je j'ai tu il elle on nous vous ils le la les un une des du de et est suis es sont pas ne plus que qui quoi "
          "dans pour avec sur sans mon ma mes ton ta tes son sa ses moi toi lui c'est quand comme tout tous rien jamais "
          "toujours être très mais ou où si y en au aux ce cette amour cœur coeur nuit vie veux peux fait me te se mal",
    "es": "el la los las un una unos y o que de en con por para sin mi mis tu tus su yo tú él ella me te se le lo no sí "
          "es son eres soy estoy está estás pero muy más cuando como siempre nunca nada todo ahora aquí contigo tengo "
          "quiero corazón vida amor noche porque qué también mal hay mucho puedo nosotros hoy eso esto tiempo donde "
          "dónde hasta nadie tienes voy dime mujer",
    "it": "il lo la i gli le un una uno e a che di da in con per su non sono sei è siamo io tu lui lei noi voi mi ti si "
          "ci mio mia tuo tua ma più come quando perché questo questa cosa niente ancora così sempre mai tutto amore "
          "cuore notte vita voglio sto stai fare della nel nella anche dove oggi hai c'è ogni senza vuoi dei degli "
          "sulla alla",
    "pt": "o a os as um uma e que de do da dos das em no na com por para sem eu tu você ele ela nós me te se não sim é "
          "sou estou está são mas mais quando como sempre nunca nada tudo agora aqui contigo tenho quero coração vida "
          "amor noite porque também então isso pra meu minha seu sua vou tão muito hoje onde até ninguém nosso nossa "
          "saudade deixa",
    "nl": "de het een en van ik je jij hij zij wij we ze niet is ben bent zijn was in op met voor maar mijn jouw jou dat "
          "die dit wat als nog ook naar er om te zo dan heb hebt kan wil weet niks nooit altijd alles hier daar waar "
          "waarom liefde hart nacht ja want nu geen mij hem wordt kom gaan ga gaat eens alleen mee toch zou moet "
          "jullie hoe goed uit bij heel elke",
    "pl": "i w na z do nie się że to jest jak ja ty on ona my wy mnie cię ciebie mi tak ale już mój moja twój twoja "
          "tylko kiedy będzie gdy czy dla jestem jesteś mam masz bo co tu tam o po od za przez wszystko nic zawsze "
          "nigdy teraz serce miłość noc życie chcę",
}
_FREQ = {lang: frozenset(words.split()) for lang, words in _FREQ.items()}
LANG_WORDS = {lang: frozenset(w for w in words if not any(w in other for o, other in _FREQ.items() if o != lang))
              for lang, words in _FREQ.items()}
# Latin (masses, medieval and classical titles) shares "et", "est", "non", "qui" with French and Italian. It is counted
# as well, only to take those votes away: a Latin text has no language of the interface.
LATIN = "la"
_LATIN_WORDS = frozenset("et est non cum ad sum sunt qui quod quae nobis tibi mihi mea meus tua tuus deus dei deo "
                         "domine dominus domini sanctus sancta gloria ave pater noster agnus kyrie christe miserere irae "
                         "requiem aeternam lux tempus mundi excelsis spiritus caeli coeli virgo mater filius benedictus "
                         "hosanna magnificat alleluia ecce".split())
# words of every language ("c'est" stays one) – not the end of a web or mail address ("….com")
_TOKEN = re.compile(r"(?<![\w.@])[^\W\d_]+(?:'[^\W\d_]+)*")
# i18n-ignore-end
_lang_cache = {"stamp": None, "langs": {}}
_schema_lock = threading.Lock()
_after_index = []   # functions(new rude song IDs) – called when indexing in the background found new rude songs


def on_indexed(fn):
    """Call fn(new rude song IDs) after indexing in the background (update_soon) found songs with rude lyrics that
    were not known before – e.g. after the first indexing, so the playlists of kid-safe people are written again."""
    if fn not in _after_index:
        _after_index.append(fn)


def _corrupt(e):
    """Is the index file damaged (not a database, “malformed”)? Locked or busy is not damaged."""
    return isinstance(e, sqlite3.DatabaseError) and not isinstance(
        e, (sqlite3.OperationalError, sqlite3.IntegrityError, sqlite3.ProgrammingError, sqlite3.InterfaceError))


def _set_aside(e):
    """A damaged index would leave the kid-safe mode without its list of rude songs for good: set it aside
    (liedtexte.defekt-<time>.db) – the next indexing builds it anew, right away instead of after hours (damaged()).
    Until it is through, the rude songs known so far count (derb())."""
    with _schema_lock:
        if not DB_FILE.exists():
            return
        broken = DB_FILE.with_name(f"liedtexte.defekt-{time.strftime('%Y%m%d-%H%M%S')}.db")   # file name: data
        try:
            os.replace(DB_FILE, broken)
            for suffix in ("-wal", "-shm"):
                side = DB_FILE.with_name(DB_FILE.name + suffix)
                if side.exists():
                    os.replace(side, broken.with_name(broken.name + suffix))
        except OSError:
            return
        _state["soon"] = 0
        _state["damaged"] += 1
        _keep()
    from . import events
    events.say(_s("⚠ Lyrics index damaged ({error}) – set aside as {name}, it is built anew.", error=e, name=broken.name))


def _keep():
    """The index is gone or not complete: the rude songs known so far go on counting – from memory, after a restart from
    what the playlists left out last."""
    try:
        before = blocked_before() or ()
    except OSError:
        before = ()
    _kept["ids"] = _derb_cache["ids"].union(_kept["ids"] or (), before)
    _derb_cache["stamp"] = None


def lang_counts(text):
    """Language -> how many of its frequent words the text has (LATIN as well – it only takes votes away)."""
    from collections import Counter
    out = Counter()
    for w in _TOKEN.findall((text or "").lower().replace("\u2019", "'")):
        for lang, words in LANG_WORDS.items():
            if w in words:
                out[lang] += 1
        if w in _LATIN_WORDS:
            out[LATIN] += 1
    return out


def lang_of(text):
    """'de', 'en', 'fr', 'es', 'it', 'pt', 'nl', 'pl' or None (too little text or mixed) – by the most frequent short
    words."""
    return pick_lang(lang_counts(text), 6)


def pick_lang(counts, least, top_least=1):
    """The language that clearly leads (one and a half times the next one) – with at least `least` words in all and
    `top_least` of its own."""
    if sum(counts.values()) < least:
        return None
    (top, n), (_, m) = (counts.most_common(2) + [(None, 0), (None, 0)])[:2]
    return top if top != LATIN and n >= max(1, top_least) and n > 1.5 * m else None


def plain(raw):
    """Lyrics without timestamps, header lines ([ar: …]) and empty lines – one line per line of text."""
    lines = []
    for line in raw.splitlines():
        if _LRC_TAG.match(line):
            continue
        text = _LRC_TIME.sub("", line).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def embedded_text(value):
    """Lyrics embedded in the file, as Navidrome delivers them (JSON list with lines) -> text."""
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return plain(str(value or ""))
    out = []
    for block in data if isinstance(data, list) else []:
        for line in (block or {}).get("line") or []:
            v = (line or {}).get("value")
            if v and v.strip():
                out.append(v.strip())
        if out:   # several languages: the first one with text is enough
            break
    return "\n".join(out)


def _setting(text):
    """What decides about words that are rude in some texts only: the languages a good part of the text is in (songs mix
    them), NORTH for a Scandinavian one, CAT where “pussy” is a cat, DOMINIQUE for that song."""
    counts = lang_counts(text)
    least = max(3, sum(counts.values()) / 4)
    out = {lang for lang, n in counts.items() if n >= least}
    if len(_NORTH_WORDS.intersection(_TOKEN.findall(text))) >= 3:
        out.add(NORTH)
    if _CAT_RE.search(text):
        out.add(CAT)
    if _DOMINIQUE_RE.search(text):
        out.add(DOMINIQUE)
    return frozenset(out)


def _rude_hits(text):
    """[(rude word, is it a strong one?), …]"""
    text = unicodedata.normalize("NFC", text or "").lower()
    pattern = _rude_re(_setting(text) if _DEPENDS_RE.search(text) else frozenset())
    found = [(m[0], m.lastgroup) for m in pattern.finditer(text)] + [(w, _starred(w)) for w in _STARRED_RE.findall(text)]
    return [(w, kind == "strong") for w, kind in found if kind]


def rude(text):
    """Rude text? One strong word or at least two mild ones."""
    hits = _rude_hits(text)
    return len(hits) >= 2 or any(strong for _word, strong in hits)


def _connect():
    try:
        return _open()
    except sqlite3.DatabaseError as e:
        if not _corrupt(e):
            raise
        _set_aside(e)
        return _open()


def _open():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_FILE, timeout=30)
    with _schema_lock:   # create the tables – never two at the same time
        try:
            con.execute("PRAGMA journal_mode=WAL")   # searches keep reading while reading in
        except sqlite3.Error:
            pass
        con.execute("CREATE TABLE IF NOT EXISTS files(song TEXT PRIMARY KEY, src TEXT, stamp TEXT, rude INTEGER DEFAULT 0, lang TEXT)")
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5(song UNINDEXED, text, "
                    "tokenize='unicode61 remove_diacritics 2')")
        con.commit()
    return con


def _stamp():
    """State of the index – with WAL, changes land in liedtexte.db-wal first, so that file counts as well."""
    st = DB_FILE.stat()
    try:
        wal = DB_FILE.with_name(DB_FILE.name + "-wal").stat()
        return st.st_mtime_ns, wal.st_mtime_ns, wal.st_size
    except OSError:
        return st.st_mtime_ns, 0, 0


def status():
    """For the interface: how many lyrics are in the index, whether reading in is going on."""
    count = None
    if DB_FILE.exists():
        try:
            with _connect() as con:
                count = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        except sqlite3.Error:
            count = None
    return {"songs": count, "running": _state["running"], "error": _state["error"]}


def compact():
    """Compact the index (once a month, langzeit.py): merge FTS segments, give back free space.
    Not while reading in. -> (size before, after) in bytes or None."""
    if not DB_FILE.exists() or not _lock.acquire(blocking=False):
        return None
    try:
        before = _size()
        con = _connect()
        try:
            con.execute("INSERT INTO texts(texts) VALUES('optimize')")
            con.commit()
            con.execute("VACUUM")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            con.close()
        return before, _size()
    except sqlite3.Error:
        return None
    finally:
        _lock.release()


def _size():
    total = 0
    for suffix in ("", "-wal"):
        try:
            total += DB_FILE.with_name(DB_FILE.name + suffix).stat().st_size
        except OSError:
            pass
    return total


def damaged():
    """Counts the damaged indexes that were set aside – the watcher (web._warm_check()) then has a new one built soon."""
    return _state["damaged"]


def generation():
    """Counts finished runs with changes – for caches that should only see finished states."""
    return _state["gen"]


def ready():
    return DB_FILE.exists() and (status()["songs"] or 0) > 0


def complete():
    """ready(), and the last indexing with these word lists got to its end – Tuttiphon stopped in the middle of the very
    first one, the index only knows some of the songs."""
    if not ready():
        return False
    try:
        con = _connect()
        try:
            return con.execute("PRAGMA user_version").fetchone()[0] >= MARKS
        finally:
            con.close()
    except sqlite3.Error:   # busy: not now
        return True


def update(lib, cfg=None, log=lambda *_: None, stop=None):
    """Bring the index up to date with the library. -> (new/changed, removed)."""
    from .opus import music_dir
    cfg = cfg or load_config()
    root = music_dir(cfg=cfg)
    with _lock:
        _state.update(running=True, error=None)
        try:
            return _update(lib, root, log, stop)
        except (OSError, sqlite3.Error) as e:
            _state["error"] = str(e)
            if _corrupt(e):
                _set_aside(e)
            raise
        finally:
            _state["running"] = False


def _remark(con):
    """Word lists or language detection changed (MARKS): mark every song of the index again, from the text kept there.
    -> number of songs."""
    n, last = 0, 0
    while True:
        rows = con.execute("SELECT rowid, song, text FROM texts WHERE rowid > ? ORDER BY rowid LIMIT 500", (last,)).fetchall()
        if not rows:
            break
        for last, sid, text in rows:
            con.execute("UPDATE files SET rude = ?, lang = ? WHERE song = ?",
                        (int(bool(text) and rude(text)), lang_of(text[:800]) if text else None, sid))
        n += len(rows)
        con.commit()
    return n


def _decoded(raw):
    """Lyrics files are not always UTF-8: older programs save them in the Windows code page or as UTF-16."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def _update(lib, root, log, stop):
    if not lib.songs:   # Navidrome is just starting, or its music folder is not mounted: nothing is known to be gone
        return 0, 0
    embedded = getattr(lib, "embedded_lyrics", lambda: {})()
    listing = {}
    base = root.resolve()

    def names_in(folder):   # one directory listing per folder instead of one query per song – only in the music folder
        if folder not in listing:   # None: outside the music folder; False: not there or not readable right now
            try:
                real = folder.resolve()
                listing[folder] = set(os.listdir(folder)) if real == base or base in real.parents else None
                if real == base and not listing[folder]:   # the music folder itself is empty: not mounted
                    listing[folder] = False
            except OSError:   # not there although Navidrome lists songs in it: not mounted, too
                listing[folder] = False
        return listing[folder]

    con = _connect()
    try:
        marked = con.execute("PRAGMA user_version").fetchone()[0] >= MARKS
        if not marked and _remark(con):
            _state["gen"] += 1
        known = {song: (src, stamp) for song, src, stamp in con.execute("SELECT song, src, stamp FROM files")}
        seen, changed, t0 = set(), 0, time.time()
        for i, s in enumerate(lib.songs):
            if stop and stop():
                break
            sid = s["id"]
            text, src, stamp = None, None, None
            emb = embedded.get(sid) if isinstance(embedded, dict) else None
            if emb:
                src, stamp = "embedded", hashlib.sha1(emb.encode()).hexdigest()[:12]
                text = emb
            else:
                rel = lib.real_path(i)
                names = names_in((audio := root / rel).parent) if rel else False   # no path: Navidrome misses the file
                if names is False:   # keep the existing entry instead of forgetting it
                    seen.add(sid)
                    continue
                if not names:
                    continue
                stem = audio.name.rsplit(".", 1)[0]
                name = next((n for n in (f"{stem}.lrc", f"{stem}.txt") if n in names), None)
                if not name:
                    continue
                path = audio.parent / name
                try:   # only real files, no links – and no huge ones
                    st = os.lstat(path)
                except FileNotFoundError:
                    continue
                except OSError:
                    seen.add(sid)
                    continue
                if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
                    continue
                stamp = str(int(st.st_mtime))
                src = name
                if known.get(sid) == (src, stamp):
                    seen.add(sid)
                    continue
                try:
                    text = plain(_decoded(read_bytes(path)))
                except OSError:   # briefly not readable: again next time
                    seen.add(sid)
                    continue
            seen.add(sid)
            if known.get(sid) == (src, stamp):
                continue
            if sid in known:   # (looks through all texts – for every new song a first reading would take ages)
                con.execute("DELETE FROM texts WHERE song = ?", (sid,))
            if text:
                con.execute("INSERT INTO texts(song, text) VALUES (?, ?)", (sid, text))
            con.execute("INSERT OR REPLACE INTO files(song, src, stamp, rude, lang) VALUES (?, ?, ?, ?, ?)",
                        (sid, src, stamp, int(bool(text) and rude(text)), lang_of(text[:800]) if text else None))
            changed += 1
            if changed % 500 == 0:
                con.commit()
                log(_s("Lyrics index: {n} read in …", n=changed))
        stopped = stop and stop()
        gone = [] if stopped else [sid for sid in known if sid not in seen]
        for start in range(0, len(gone), 500):   # 500 at once: every DELETE looks through all texts
            part = gone[start:start + 500]
            for table in ("texts", "files"):
                con.execute(f"DELETE FROM {table} WHERE song IN ({','.join('?' * len(part))})", part)
        if not marked and not stopped:   # only now: complete()
            con.execute(f"PRAGMA user_version = {MARKS}")
        con.commit()
        if _kept["ids"] and not stopped:   # built again after a damaged one – what could not be read just now still counts
            _kept["ids"] = (_kept["ids"] & seen).difference(sid for sid, in con.execute("SELECT song FROM files"))
            _derb_cache["stamp"] = None
        if changed or gone:
            try:   # do not let the side file (WAL) grow
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            _state["gen"] += 1
            log(_s("Lyrics index: {changed} new or changed, {removed} removed ({seconds:.0f} s).", changed=changed,
                   removed=len(gone), seconds=time.time() - t0))
        return changed, len(gone)
    finally:
        con.close()


def update_soon(lib, force=False):
    """Update in the background (at the first search), if no run is going on already and the last one started on its
    own was at least 6 hours ago – otherwise every search would start a whole run."""
    with _soon_lock:
        if _state["running"] or (not force and time.time() - _state.get("soon", 0) < RETRY_SECONDS):
            return
        _state.update(soon=time.time(), running=True)   # take it right away: two searches at once start no second run

    def go():
        _state["running"] = False   # update() sets it again itself
        before = derb() if ready() else frozenset()   # built anew: the playlists are written again in any case
        _quiet(update, lib)
        new = derb() - before - (frozenset() if complete() else _kept["ids"] or frozenset())   # failed: not found, only known
        if new:
            for fn in list(_after_index):
                _quiet(fn, new)
    threading.Thread(target=go, daemon=True, name="liedtexte").start()


def _quiet(fn, *args):
    try:
        fn(*args)
    except Exception:   # noqa: BLE001 – background: the error is in status()
        pass


def text_of(song_id):
    """Lyrics of a song from the index (without timestamps) or None."""
    if not DB_FILE.exists():
        return None
    try:
        con = _connect()
        try:
            row = con.execute("SELECT text FROM texts WHERE song = ?", (song_id,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return row[0] if row and row[0] else None


def _words(q):   # letters of every language; phones type ’
    return [w for w in re.findall(r"[^\W_']+(?:'[^\W_']+)*", q.lower().replace("’", "'")) if len(w) >= 2][:12]


def search(q, limit=6):
    """Songs whose text contains all words (the last one also just begun) -> [{"song", "line"}].
    Only from two words or one long word on – otherwise almost every text matches."""
    words = _words(q)
    if not words or (len(words) < 2 and len(words[0]) < 5) or not DB_FILE.exists():
        return []
    match = " ".join(f'"{w}"' for w in words[:-1]) + f' "{words[-1]}"*'
    try:
        con = _connect()
        try:
            rows = con.execute("SELECT song, text FROM texts WHERE texts MATCH ? ORDER BY bm25(texts) LIMIT ?",
                               (match, limit * 4)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    words = [_fold(w) for w in words]   # the index finds words without their accents, too
    phrase = " ".join(words)
    out = []
    for song, text in rows:
        lines = text.splitlines() or [text]
        low = [_fold(x) for x in lines]
        # the line with the most words; if the input is there in one piece, that line wins
        best = max(range(len(lines)), key=lambda k: (phrase in low[k], sum(w in low[k] for w in words)))
        out.append({"song": song, "line": lines[best][:140], "exact": phrase in _fold(text)})
    out.sort(key=lambda x: not x["exact"])   # literal hits first, otherwise as found
    return out[:limit]


def _fold(text):
    return " ".join(re.findall(r"[^\W_']+(?:'[^\W_']+)*", searchable(text)))   # letters of every language


def _rude_ids():
    """All songs with rude lyrics. Cached until the index changes. As long as it is not complete – damaged, not there
    (restored backup), stopped in the middle –, the ones known before count as well."""
    try:
        stamp = _stamp()
    except OSError:
        stamp = "none"
    if _derb_cache["stamp"] == stamp:
        return _derb_cache["ids"]
    found = ()
    if stamp == "none" or _kept["ids"] is None and not complete():
        _keep()
    if stamp != "none":
        try:
            con = _connect()
            try:
                found = [row[0] for row in con.execute("SELECT song FROM files WHERE rude = 1")]
            finally:
                con.close()
        except sqlite3.Error as e:   # locked or the like: the last result stays valid, try again next time
            if _corrupt(e):
                _set_aside(e)
            return _derb_cache["ids"].union(_kept["ids"] or ())
    _kept["ids"] = _kept["ids"] or frozenset()
    _derb_cache.update(stamp=stamp, ids=_kept["ids"].union(found))
    return _derb_cache["ids"]


def derb(allow=()):
    """Song IDs with rude lyrics (without those the administrator allowed)."""
    return _rude_ids().difference(allow)


# --------------------------------------------------------------------------- kid-safe mode: what it knew before

def _remembered(key, kind):
    """A part of kidsafe.json: "names" – {ID of an allowed song: [title, band, album]} –, "blocked" – the IDs of the songs
    kid-safe mode left out when the playlists were written last. None: not there."""
    value = load_to_write(KIDSAFE_FILE, {}).get(key)
    return value if isinstance(value, kind) else None


def _remember(key, value):
    if _remembered(key, type(value)) != value:
        write_atomic(KIDSAFE_FILE, json.dumps({**load_to_write(KIDSAFE_FILE, {}), key: value}, ensure_ascii=False))


def blocked_before():
    """IDs of the songs kid-safe mode left out when the playlists were written last, or None (not known)."""
    with _kidsafe_lock:
        ids = _remembered("blocked", list)
    return None if ids is None else {x for x in ids if isinstance(x, str)}


def remember_blocked(ids):
    with _kidsafe_lock:
        _remember("blocked", sorted(ids))


def follow_allowed(lib):
    """The songs allowed in kid-safe mode (settings.kinderschutz.allow) are kept by their ID. When one gets a new ID
    (converted, renamed with new tags), the permission moves on to the song with exactly the same title and band: on the same
    album, otherwise only if it is the only one and new – not one that was left out before next to the allowed one."""
    def allowed(cfg):
        return (cfg["settings"].get("kinderschutz") or {}).get("allow") or []

    allow = allowed(load_config())
    if not allow or not lib.songs:
        return
    index = lib.index_of()
    who = lambda s: [s.get("title"), lib._main_artist(s), s.get("album")]   # noqa: E731
    moved = {}
    with _kidsafe_lock:
        names, blocked = _remembered("names", dict) or {}, _remembered("blocked", list)
        names.update((sid, who(lib.songs[index[sid]])) for sid in allow if sid in index)
        lost = {sid: names[sid] for sid in allow if sid not in index and isinstance(names.get(sid), list) and len(names[sid]) == 3}
        found = {}   # (title, band) -> the songs there are now
        for s in lib.songs if lost else ():
            found.setdefault(tuple(who(s)[:2]), []).append(s)
        for sid, (title, band, album) in lost.items():
            songs = [s for s in found.get((title, band), ()) if s["id"] not in allow]
            same = [s for s in songs if s.get("album") == album]
            if not same and len(songs) == 1 and blocked is not None and songs[0]["id"] not in blocked:
                same = songs
            if same:
                moved[sid] = [s["id"] for s in same]
                names.update((s["id"], who(s)) for s in same)
        _remember("names", {sid: names[sid] for sid in sum(moved.values(), list(allow)) if sid in names})
    if moved:
        def change(cfg):
            ids = [new for sid in allowed(cfg) for new in moved.get(sid, [sid])]
            if ids:
                cfg["settings"]["kinderschutz"]["allow"] = list(dict.fromkeys(ids))
        update_config(change)


# --------------------------------------------------------------------------- language and words per song

def languages():
    """Song ID -> language code for all songs with a recognizable language. Cached until the index changes."""
    if not DB_FILE.exists():
        return {}
    try:
        stamp = _stamp()
    except OSError:
        return {}
    if _lang_cache["stamp"] != stamp:
        try:
            con = _connect()
            try:
                langs = dict(con.execute("SELECT song, lang FROM files WHERE lang IS NOT NULL"))
            finally:
                con.close()
        except sqlite3.Error:
            return _lang_cache["langs"]
        _lang_cache.update(stamp=stamp, langs=langs)
    return _lang_cache["langs"]


def rude_words(text, n=3):
    """Rude words found in a text, most frequent first -> [[word, count], …] (for the settings)."""
    from collections import Counter
    found = Counter(word for word, _strong in _rude_hits(text))
    return [[w, k] for w, k in found.most_common(n)]


def derb_details():
    """Song ID -> words found, for all songs detected as rude (also allowed ones)."""
    if not DB_FILE.exists():
        return {}
    try:
        con = _connect()
        try:
            # all texts once: a full-text table has no index on the song ID, a join would look through all of them per song
            rows = con.execute("SELECT song, text FROM texts WHERE song IN (SELECT song FROM files WHERE rude = 1)").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {song: rude_words(text) for song, text in rows}


def derb_list():
    """For the settings: all songs detected as rude (also the allowed ones) -> [song ID]."""
    if not DB_FILE.exists():
        return []
    try:
        con = _connect()
        try:
            return [row[0] for row in con.execute("SELECT song FROM files WHERE rude = 1")]
        finally:
            con.close()
    except sqlite3.Error:
        return []

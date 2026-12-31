"""What Navidrome calls by another name from now on – so that what Tuttiphon knows about it is not lost:

* New song IDs: Navidrome started over with an empty database, or the settings moved to another Navidrome with the same music.
  Every song has a new ID then, and nothing Tuttiphon noted fits any more – years of popularity ranks (which Deezer may no
  longer give by then), sound analysis, what the mixes learned, the recap. A file in the same place is the same song: its
  entries go to the new ID. Which file belongs to which ID is noted once a week (langzeit.py) in state/song_paths.json:
  {"songs": {song ID: path}, "moving": the day many IDs vanished at once}. Songs changed one by one are not touched: another
  song may have taken the place of the file.
* An account with a new name: the plays and what the mixes learned are filed under the name (plays/<account>/,
  feedback/<account>.json).
"""
import datetime as dt
import json
import os

from .config import STATE_DIR, load_to_write, slug, write_atomic
from .i18n import _s, _sn

PATHS_FILE = STATE_DIR / "song_paths.json"
MANY = 0.5         # this share of the songs known a week ago has vanished: not deleted, but numbered anew
MOVING_DAYS = 14   # the first scan of a large library can take days: until then songs that come later follow, too


# ---------------------------------------------------------------------------- songs

def _paths(lib):
    return {s["id"]: path for i, s in enumerate(lib.songs) if (path := lib.real_path(i))}


def _load():
    data = load_to_write(PATHS_FILE, {})
    return data if isinstance(data.get("songs"), dict) else {"songs": {}}


def remember(lib, keep=()):
    """Note which file belongs to which song ID. keep: IDs that vanished, but with entries that are still kept."""
    data = _load()
    songs = {sid: data["songs"][sid] for sid in keep if sid in data["songs"]}
    songs.update(_paths(lib))
    write_atomic(PATHS_FILE, json.dumps({**data, "songs": songs}, separators=(",", ":")))


def follow_songs(lib, log=print, today=None):
    """At the start of a run: did the songs get new IDs? -> number of songs whose entries went along"""
    data, today = _load(), today or dt.date.today()
    known, there = data["songs"], {s["id"] for s in lib.songs}
    gone = {sid: path for sid, path in known.items() if sid not in there}
    try:
        moving = 0 <= (today - dt.date.fromisoformat(data.get("moving") or "")).days < MOVING_DAYS
    except (TypeError, ValueError):
        moving = False
    if not there or not gone or not (moving or len(gone) > MANY * len(known)):
        return 0
    paths = _paths(lib)
    exact, stems = {}, {}
    for sid, path in paths.items():
        if sid not in known:
            exact[path] = sid
            stems.setdefault(os.path.splitext(path)[0], []).append(sid)

    def now(path):   # converted since then: the same place under another ending
        alike = stems.get(os.path.splitext(path)[0], [])
        return exact.get(path) or (alike[0] if len(alike) == 1 else None)
    moved, used = {}, set()
    for sid, path in gone.items():
        new = now(path)
        if new and new not in used:
            moved[sid] = new
            used.add(new)
    if not moved:
        return 0
    log(_sn(len(moved), "Navidrome has given {n} song a new ID – what Tuttiphon knows about it goes along.",
            "Navidrome has given {n} songs a new ID – what Tuttiphon knows about them goes along."))
    _move_entries(moved)
    left = {sid: path for sid, path in known.items() if sid not in moved}
    write_atomic(PATHS_FILE, json.dumps({"songs": {**left, **paths}, "moving": data["moving"] if moving else today.isoformat()},
                                        separators=(",", ":")))
    return len(moved)


def _nothing(entry):
    """An entry under the new ID that says nothing: a failed measurement, a song Deezer did not find."""
    return isinstance(entry, dict) and bool(entry.get("error") or entry.get("err") or ("r" in entry and not entry["r"]))


def _rekey(entries, moved, join=None):
    """Move the entries of a dict to the new IDs. What is already there stays, unless join(old, new) says otherwise."""
    hit = [sid for sid in moved if sid in entries]
    for sid in hit:
        old, new = entries.pop(sid), moved[sid]
        if new not in entries or _nothing(entries[new]):
            entries[new] = old
        elif join:
            entries[new] = join(old, entries[new])
    return bool(hit)


def _move_entries(moved):
    """In every file with entries per song. A file that cannot be read right now stops the run's move (OSError): it is tried
    again with the next one, and moving twice does no harm."""
    from . import audio, deezer, feedback, fingerprint, lautstaerke, lyrics, ml, rueckblick, similar

    def compact(path):
        return lambda data: write_atomic(path, json.dumps(data, separators=(",", ":")))
    for path, save in ((audio.STATE_FILE, audio.save), (ml.STATE_FILE, ml.save), (lyrics.STATE_FILE, lyrics.save_state),
                       (similar.STATE_FILE, compact(similar.STATE_FILE)), (lautstaerke.STATE_FILE, lautstaerke.save),
                       (fingerprint.STATE_FILE, compact(fingerprint.STATE_FILE)), (deezer.STATE_FILE, deezer.save_state)):
        data = load_to_write(path, {}) if path.exists() else {}
        songs = data.get("songs")
        if not isinstance(songs, dict):
            continue
        if path == deezer.STATE_FILE:   # the new database has no stars: they are given again, from the ranks
            for sid in moved:
                if isinstance(songs.get(sid), dict):
                    songs[sid].pop("u", None)
            data["caughtUp"] = []
        if _rekey(songs, moved) and isinstance(error := save(data), OSError):
            raise error

    def flat(paths, lock, join=None):
        for path in paths:
            with lock:
                data = load_to_write(path, {})
                if _rekey(data, moved, join):
                    write_atomic(path, json.dumps(data))
    whole = lambda paths: [p for p in sorted(paths) if ".defekt-" not in p.name]   # noqa: E731 – not what was set aside
    flat(whole(feedback.FEEDBACK_DIR.glob("*.json")), feedback._lock)
    flat(whole(rueckblick.PLAYS_DIR.glob("*/first.json")), rueckblick._lock, min)   # the earlier day
    flat(whole(rueckblick.PLAYS_DIR.glob("*/????-??-??.json")), rueckblick._lock, lambda old, new: old + new)


# ---------------------------------------------------------------------------- accounts

def follow_accounts(before, cfg):
    """A person has another account: was the old one only renamed in Navidrome? Then their plays and what the mixes learned
    come along – if there is nothing under the new name yet. -> [(old, new)]"""
    from . import auth, events, feedback, rueckblick
    accounts = {p["id"]: p.get("user") or "" for p in before["personen"]}
    changed = [(old, p["user"]) for p in cfg["personen"]
               if (old := accounts.get(p["id"])) and p.get("user") and slug(old) != slug(p["user"])]
    if not changed:
        return []
    there = {u["name"].lower() for u in auth.navidrome_users(force=True)}
    used = {slug(p.get("user") or "") for p in cfg["personen"]}
    out = []
    for old, new in changed:
        if old.lower() in there or new.lower() not in there or slug(old) in used:
            continue   # it still exists: another account, not another name
        folder, target = rueckblick.PLAYS_DIR / slug(old), rueckblick.PLAYS_DIR / slug(new)
        learned, learned_new = feedback.FEEDBACK_DIR / f"{slug(old)}.json", feedback.FEEDBACK_DIR / f"{slug(new)}.json"
        with rueckblick._lock, feedback._lock:
            if (target / "baseline.json").exists() or not (folder.is_dir() or learned.exists()):
                continue
            if folder.is_dir():
                target.mkdir(parents=True, exist_ok=True)   # a play may already have come in under the new name
                for file in folder.iterdir():
                    if not (target / file.name).exists():
                        file.rename(target / file.name)
                if not any(folder.iterdir()):
                    folder.rmdir()
            if learned.exists() and not learned_new.exists():
                learned.rename(learned_new)
        events.say(_s("Navidrome account “{old}” is now called “{new}” – plays and learned preferences came along.", old=old, new=new))
        out.append((old, new))
    return out

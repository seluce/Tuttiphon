"""Life cycle of the playlists: write .nsp, sync with Navidrome, take over, back up.

Principles
  * Every playlist keeps its file (field "file"). Navidrome recognizes playlists by their file path – so the
    playlist stays the same in Navidrome/Symfonium, even when its name or rules change.
  * Navidrome reads name, comment, visibility and owner from the file only on the first import.
    After that the tool sets them through the Navidrome API (sync_navidrome).
  * Nothing simply disappears: pausing/deleting removes the playlist from Navidrome, the definition
    stays in the tool. Handmade files that are taken over are copied to backup/ first.
"""
import datetime as dt
import json
import os
import random
import re
import shutil
import threading

from . import fresh, mixer, progress, rules
from .config import (BACKUP_DIR, DEFAULT_PLAYLIST_DIR, MARKER, STATE_DIR, is_inside, load_config, paths, plain_playlist_file, read_text,
                     sandbox, slug, write_atomic)
from .i18n import N_, _, _s, join, said
from .navidrome import PATIENT, QUICK, Navidrome, NavidromeError, native_session, note_silence, silent
from .stats import NotRead

MANAGED_FILE = STATE_DIR / "managed_playlists.json"
# Month abbreviations for names of saved mixes (translated where used)
MONTHS = [N_("Jan"), N_("Feb"), N_("Mar"), N_("Apr"), N_("May"), N_("Jun"), N_("Jul"), N_("Aug"), N_("Sep"),
          N_("Oct"), N_("Nov"), N_("Dec")]



def playlist_dir(cfg):
    """Playlist folder – always inside the music folder (Navidrome only reads playlists there; a bent value must not
    write anywhere else). On a test server a folder of the same name in its sandbox instead (config.sandbox())."""
    real = real_playlist_dir(cfg)
    box = sandbox()
    return box / real.name if box else real


def real_playlist_dir(cfg):
    """The playlist folder Navidrome reads – on a test server too (relative paths in .m3u)."""
    p = paths(cfg)
    music, path = p["music"].resolve(), p["playlists"].resolve()
    if path == music or music in path.parents:
        return path
    return p["music"] / DEFAULT_PLAYLIST_DIR


def _folder_rel(cfg):
    """The playlist folder as seen from the music folder – the same when only the place where that is mounted changes."""
    return os.path.relpath(real_playlist_dir(cfg).resolve(), paths(cfg)["music"].resolve()).replace(os.sep, "/")


def _same_folder(a, b):
    """The same folder under two names, e.g. “Playlists” and “playlists” on a drive that does not tell them apart?"""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _seen_from(music, managed):
    """load_managed() notes folders as seen from the music folder. If that is another one by now (setting, MUSIC_DIR), a folder
    that still lies where it did is no other one – it is only seen from elsewhere. -> (folder, old) as seen from `music`"""
    before = managed["music"]
    if before in (None, str(music)):
        return managed["folder"], managed["old"]

    def rel(folder):
        path = os.path.realpath(os.path.join(before, folder))
        return os.path.relpath(path, music).replace(os.sep, "/") if os.path.isdir(path) and is_inside(path, music) else folder
    old = {}
    for folder, files in managed["old"].items():
        old.setdefault(rel(folder), {}).update(files)
    return managed["folder"] and rel(managed["folder"]), old


def _folder_of(cfg, path, folders):
    """In which of these folders (_folder_rel()) the file of a Navidrome playlist lies: the longest one that fits –
    Navidrome may see the music folder elsewhere. None: in none of them."""
    end = "/" + os.path.dirname(path).strip("/")
    root = paths(cfg)["music"].resolve().name
    return max((f for f in folders if end.endswith("/" + (root if f == "." else f))), key=len, default=None)


def _safe_filename(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', "-", name).strip().lstrip(".")
    while len(name.encode("utf-8")) > 180:   # file names may have at most 255 bytes (including additions)
        name = name[:-1]
    return name.rstrip(" .") or "Playlist"


_COMMENT = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.S)   # or a string – it may contain “//”


def read_nsp(path):
    """A smart playlist file. As in Navidrome it may contain comments: // up to the end of the line and /* … */."""
    return json.loads(_COMMENT.sub(lambda m: m[0] if m[0][0] == '"' else "", read_text(path)))


def load_managed():
    """The files Tuttiphon wrote: {"current": {file: playlist id}, "ever": [file, …], "folder": the playlist folder they are in
    (_folder_rel(); None: not noted yet), "music": the music folder it is seen from, "old": {folder
    before: {file: playlist id}} – copies there that are not removed yet}. Briefly not readable (NAS): the OSError stops the run –
    an empty list would make the own files look foreign. A damaged one is set aside (managed_playlists.defekt-<time>.json)."""
    try:
        data = json.loads(read_text(MANAGED_FILE))
    except FileNotFoundError:
        data = {}
    except ValueError:
        from . import events
        broken = MANAGED_FILE.with_name(f"managed_playlists.defekt-{dt.datetime.now():%Y%m%d-%H%M%S}.json")   # file name: data
        os.replace(MANAGED_FILE, broken)
        events.say(_s("⚠ {file} was damaged – set aside as {name}.", file=MANAGED_FILE.name, name=broken.name))
        data = {}
    data = data if isinstance(data, dict) else {}
    current = data.get("current") if isinstance(data.get("current"), dict) else {}
    ever = data.get("ever") if isinstance(data.get("ever"), list) else []
    old = data.get("old") if isinstance(data.get("old"), dict) else {}
    return {"current": {f: v for f, v in current.items() if isinstance(f, str)},
            "ever": [f for f in ever if isinstance(f, str)],
            "folder": data.get("folder") if isinstance(data.get("folder"), str) else None,
            "music": data.get("music") if isinstance(data.get("music"), str) else None,
            "old": {folder: {f: v for f, v in files.items() if plain_playlist_file(f)} for folder, files in old.items()
                    if isinstance(files, dict) and not folder.startswith("/") and ".." not in folder.split("/")}}


def managed_stamp():
    """Changes with the list of the own files (load_managed())."""
    try:
        return MANAGED_FILE.stat().st_mtime_ns
    except OSError:
        return 0


def save_managed(data):
    write_atomic(MANAGED_FILE, json.dumps(data, ensure_ascii=False, indent=2))


def owned_files(cfg):
    managed = load_managed()
    files = set(managed["current"]) | set(managed["ever"])
    files |= {p["file"] for p in cfg["playlists"] if p.get("file")}
    return files


# --------------------------------------------------------------------------- handmade playlists

def handmade(cfg):
    """.nsp files in the playlist folder that Tuttiphon does not manage (yet)."""
    folder = playlist_dir(cfg)
    if not folder.exists():
        return []
    taken = owned_files(cfg)
    out = []
    for path in sorted(folder.glob("*.nsp")):
        if path.name in taken:
            continue
        try:
            data = read_nsp(path)
        except Exception:   # broken or unreadable: show it anyway, but derive nothing from it
            data = {}
        if not isinstance(data, dict):
            data = {}
        if str(data.get("comment", "")).startswith(MARKER):
            continue
        out.append({"file": path.name, "name": str(data.get("name") or path.stem), "nsp": data})
    return out


def _rule_values(node, op, field):
    """What the rules compare this field with, as far as it can be used: numbers for the stars, otherwise text (a number
    written without quotes as text). Handmade rules may hold anything there – null, a list, another object."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("all", "any"):
                for child in v if isinstance(v, list) else ():
                    out += _rule_values(child, op, field)
            elif k == op and isinstance(v, dict) and field in v:
                for x in v[field] if isinstance(v[field], list) else [v[field]]:
                    number = isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e9   # not NaN or Infinity
                    if field == "rating":
                        out += [x] if number else []
                    elif number or isinstance(x, str):
                        out.append(str(x))
    return out


def guess_mapping(cfg, nsp):
    """Map handmade rules to a music world × vibe (for "switch to the builder")."""
    artists = set(_rule_values(nsp, "is", "artist"))
    genres = {g.lower() for g in _rule_values(nsp, "is", "genre") + _rule_values(nsp, "contains", "genre")}
    albums = " ".join(_rule_values(nsp, "contains", "album")).lower()
    name = str(nsp.get("name", "")).lower()
    welt, best = "*", 0.0
    if artists:
        for w in cfg["welten"]:
            mine = set(w.get("artists", []))
            score = len(artists & mine) / max(1, len(artists))
            if score > best:
                welt, best = w["id"], score
        if best < 0.5:
            return None
    stil = "*"
    for s in cfg["stile"]:
        if s.get("kind") == "season" or s.get("sound"):   # sound vibes only exist as mixes
            continue
        if s["name"].lower() in name or (s.get("albums") and any(k.lower() in albums for k in s["albums"])
                                         and s.get("excludeElsewhere", {}).get("albums")):
            stil = s["id"]
            break
    if genres and stil == "*":
        best = 0
        for s in cfg["stile"]:
            if s.get("sound"):
                continue
            sg = {g.lower() for g in s.get("genres", [])}
            score = len(genres & sg) / max(1, len(genres))
            if score > best:
                stil, best = s["id"], score
        if best < 0.5:
            stil = "*"
    if welt == "*" and stil == "*":
        return None
    gt = _rule_values(nsp, "gt", "rating")
    mapping = {"welt": welt, "stil": stil}
    if gt:
        mapping["minRating"] = max(0, min(5, int(max(gt)) + 1))
    return mapping


def _to_take_over(cfg, file):
    """-> (entry of handmade(), "all" or "any", its rules). As in Navidrome the first of the two that is not empty counts.
    Without rules – the file is damaged or cannot be read right now – nothing is taken over: it would be emptied."""
    hm = next((h for h in handmade(cfg) if h["file"] == file), None)
    if not hm:
        raise ValueError(_("{file} is not a handmade playlist (any more)", file=file))
    op = "all" if hm["nsp"].get("all") else "any"
    own = hm["nsp"].get(op)
    if not own or not isinstance(own, list):
        raise ValueError(_("The rules of {file} cannot be read – the playlist was not taken over", file=file))
    return hm, op, own


def takeover_preview(cfg, file, lib, person=None):
    """What taking the file over (takeover()) for this person would give."""
    hm, op, own = _to_take_over(cfg, file)
    nsp = hm["nsp"]
    ids = rules.owner_matches(cfg, lib, {"rules": own}, {op: own})
    original = None if ids is None else len(ids)   # None: rules the tool cannot recompute
    mapping = guess_mapping(cfg, nsp)
    out = {"file": file, "name": hm["name"], "originalCount": original, "limit": nsp.get("limit"), "mapping": None,
           "kidSafe": rules.kid_safe(cfg, {"person": person})}
    if mapping:
        p = {"person": None, "name": hm["name"], **mapping}   # neutral: nobody's dislikes
        out["mapping"] = {**mapping, "count": rules.count(cfg, lib, p, rules.BuildContext(lib)),
                          "describe": rules.describe(cfg, p)}
    return out


def takeover(cfg, file, mode, lib=None, person=None):
    """Take a handmade .nsp over into the tool for `person` (an id). File & Navidrome playlist stay the same."""
    hm, op, own = _to_take_over(cfg, file)
    if not any(x["id"] == person for x in cfg["personen"]):
        raise ValueError(_("Please add a person first – every playlist belongs to one."))
    nsp = hm["nsp"]
    base = slug(hm["name"])
    pid, n = base, 2
    while any(p["id"] == pid for p in cfg["playlists"]):
        pid, n = f"{base}-{n}", n + 1
    p = {"id": pid, "name": hm["name"], "person": person, "status": "aktiv",
         "file": file, "created": dt.date.today().isoformat(), "source": "handgemacht",
         "takeover": {"original": file, "date": dt.date.today().isoformat(), "backup": None}}
    mapping = guess_mapping(cfg, nsp) if mode == "baukasten" else None
    if mode == "baukasten" and mapping:
        p.update(mapping)
        if nsp.get("limit"):
            p["limit"] = nsp["limit"]
    else:
        # (without a sort order Navidrome sorts by title)
        p.update({"welt": "*", "stil": "*", "rules": own, "rulesOp": op,
                  "sortRaw": nsp.get("sort") or "title", "limit": nsp.get("limit"), "originalName": hm["name"]})
        extra = {k: v for k, v in nsp.items() if k not in ("name", "comment", "public", "all", "any", "sort", "limit")}
        if extra:   # e.g. "order": "desc" – otherwise "unchanged" would not be unchanged
            p["rulesExtra"] = extra
    cfg["playlists"].append(p)
    return p


# --------------------------------------------------------------------------- writing

def _own_name(path):
    """The playlist's name in a file with the Tuttiphon marker (.nsp: the comment starts with it, .m3u: header line) –
    None for any other file."""
    try:
        if path.suffix == ".m3u":
            head = read_text(path)[:400]
            name = re.search(r"^#PLAYLIST:(.+)$", head, re.M)
            return (name[1].strip() if name else "") or path.stem if f"# {MARKER}" in head else None
        data = read_nsp(path)
        if isinstance(data, dict) and str(data.get("comment", "")).startswith(MARKER):
            return str(data.get("name") or path.stem)
    except Exception:   # noqa: BLE001 – broken or unreadable: not known to be ours
        pass
    return None


def _has_marker(path):
    """Does the file carry the Tuttiphon marker?"""
    return _own_name(path) is not None


def strays(cfg):
    """Own files in the playlist folder that belong to no playlist here: made after the backup that was restored since –
    or by another Tuttiphon with the same folder. write() leaves them alone. -> [{"file", "name"}]"""
    folder = playlist_dir(cfg)
    known = set(load_managed()["current"]) | {p["file"] for p in cfg["playlists"] if p.get("file")}
    return [{"file": path.name, "name": name} for path in sorted([*folder.glob("*.nsp"), *folder.glob("*.m3u")])
            if path.name not in known and plain_playlist_file(path.name) and (name := _own_name(path)) is not None]


def drop_strays(cfg, files):
    """Enter these strays() as own files without a playlist: the next run removes them, and the sync takes them out of
    Navidrome. -> how many"""
    found = [x["file"] for x in strays(cfg) if x["file"] in files]
    if found:
        managed = load_managed()
        save_managed({**managed, "current": {**managed["current"], **dict.fromkeys(found)}, "ever": sorted({*managed["ever"], *found})})
    return len(found)


def _is_ours(cfg, filename, managed, path):
    """May the tool change or delete this file? Only its own files or takeovers that were backed up."""
    if filename in managed["current"] or _has_marker(path):
        return True
    owner = next((p for p in cfg["playlists"] if p.get("file") == filename), None)
    return bool(owner and (owner.get("takeover") or {}).get("backup"))


def _backup(path, log, dry_run):
    backup = BACKUP_DIR / f"{dt.datetime.now():%Y-%m-%d_%H%M%S}_{path.name}"
    if dry_run:
        log(_s("  💾 Original would be backed up: backup/{name} (dry run)", name=backup.name))
        return None
    BACKUP_DIR.mkdir(exist_ok=True)
    shutil.copy2(path, backup)
    os.chmod(backup, 0o640)   # in the data folder: not for other users of the NAS
    log(_s("  💾 Original backed up: backup/{name}", name=backup.name))
    return backup.name


BROKEN = (KeyError, ValueError, TypeError, OverflowError, AttributeError, IndexError, RuntimeError)   # a broken playlist


def plan(cfg, ctx, log=None, failed=None, unread=None):
    """Active playlists -> (playlist, file name, nsp). Assigns missing file names on the way (stable).
    A playlist whose rules cannot be built (say, a value an older version let through) is left out – one broken
    playlist must not stop writing the others. failed: list that gets (playlist, error) of those; log: says so.
    unread: {playlist id: error} of those that cannot be chosen now (mixer.unread()) – left out the same way."""
    folder = playlist_dir(cfg)
    taken = {p["file"] for p in cfg["playlists"] if p.get("file")}
    hand = {h["file"] for h in handmade(cfg)}
    current = load_managed()["current"]
    known = {pid: f for f, pid in current.items() if pid}
    keeps = {}   # file -> the playlist it belongs to: if two name the same one, that written last, otherwise the first
    for p in cfg["playlists"]:
        if p.get("file") and (p["file"] not in keeps or current.get(p["file"]) == p["id"]):
            keeps[p["file"]] = p["id"]
    out = []
    for p in cfg["playlists"]:
        try:
            if p.get("status", "aktiv") != "aktiv" or rules.resting(cfg, p, ctx.today):
                continue   # paused, deleted – or a seasonal playlist whose time is not now
            if unread and p["id"] in unread:
                raise unread[p["id"]]
            nsp = rules.build_nsp(cfg, p, ctx)
        except BROKEN as e:
            if failed is not None:
                failed.append((p, e))
            if log and isinstance(e, NotRead):
                log(_s("  ⚠ {name}: stays as it is – the account “{user}” cannot be read right now ({error})",
                       name=rules.playlist_name(cfg, p), user=e.user, error=e))
            elif log:
                log(_s("  ⚠ {name}: cannot be built ({error}) – left out", name=p.get("name") or p.get("id"),
                       error=f"{type(e).__name__}: {e}"))
            continue
        ext = ".m3u" if rules.is_mix(p) else ".nsp"
        if p.get("file") and not plain_playlist_file(p["file"]):
            p.pop("file")   # not a plain file name in the playlist folder: never use it, assign a new one
        if p.get("file") and keeps[p["file"]] != p["id"]:
            p.pop("file")   # they would overwrite each other: a file of its own
        if p.get("file") and not p["file"].endswith(ext):
            p.pop("file")   # kind changed (smart <-> mix): new file, the old one is tidied up
        if not p.get("file") and known.get(p["id"]) and known[p["id"]] not in taken and known[p["id"]].endswith(ext):
            p["file"] = known[p["id"]]   # written before -> keep using the same file
            taken.add(p["file"])
        if not p.get("file"):
            stem = cfg["settings"].get("filePrefix", "") + _safe_filename(nsp["name"])
            name, n = f"{stem}{ext}", 2
            here = {f.casefold() for f in taken}   # a shared folder may not tell “Rock” from “rock”
            # Reuse an own file that belongs to nobody (e.g. after a canceled run) instead of "(2)"
            while name.casefold() in here or name in hand or ((folder / name).exists() and not
                                                    (name not in known.values() and _has_marker(folder / name))):
                name, n = f"{stem} ({n}){ext}", n + 1
            p["file"] = name
            taken.add(name)
        out.append((p, p["file"], nsp))
    return out


def music_root_rel(cfg):
    """Path from the playlist folder to the music root (for relative paths in .m3u)."""
    # both resolved – real_playlist_dir() already is; through a symlink the path would otherwise lead out of the
    # library. The real folder also on a test server: its .m3u stay the same as in Navidrome's folder.
    return os.path.relpath(paths(cfg)["music"].resolve(), real_playlist_dir(cfg)).replace(os.sep, "/")


NSP_MAX = 100 * 1024   # bytes: Navidrome reads no more of an .nsp and keeps the previous rules of a longer one
NSP_INDENTED = 90_000  # up to here with indentation, as handmade files usually are


def render(cfg, ctx, p, nsp, keep=False, order=None):
    """File content: .nsp (JSON rules) or, for mixes, .m3u with today's selection (keep: remember the selection;
    order: a selection already chosen)."""
    if rules.is_mix(p):
        if ctx.lib is None:
            raise RuntimeError(_("Mixes need the library"))
        if order is None:
            order, _unused = mixer.pick(cfg, ctx.lib, p, nsp, ctx.today, keep=keep)
        return mixer.m3u(ctx.lib, order, nsp["name"], music_root_rel(cfg), kind=mixer.label(p))
    text = json.dumps(nsp, ensure_ascii=False, indent=2) + "\n"
    if len(text.encode("utf-8")) > NSP_INDENTED:
        text = json.dumps(nsp, ensure_ascii=False, separators=(",", ":")) + "\n"
        if len(text.encode("utf-8")) > NSP_MAX:
            raise ValueError(_("too many rules – Navidrome reads at most {n} KB per smart playlist. Please choose fewer "
                               "music worlds or turn it into a mix.", n=NSP_MAX // 1024))
    if keep:
        fresh.remember(cfg, p, ctx)
    return text


def file_state(cfg, p, nsp, ctx=None, order=None):
    """-> "neu", "aktuell" or "geändert" (state values for the interface – data)."""
    # i18n-ignore-start
    path = playlist_dir(cfg) / p["file"] if plain_playlist_file(p.get("file")) else None
    if not path or not path.exists():
        return "neu"
    if rules.is_mix(p):
        try:
            return "aktuell" if read_text(path) == render(cfg, ctx, p, nsp, order=order) else "geändert"
        except (OSError, RuntimeError):
            return "geändert"
    try:
        current = read_nsp(path)
    except ValueError:
        return "geändert"
    if p.get("takeover") and not p["takeover"].get("backup"):
        return "geändert"
    if not isinstance(current, dict):
        return "geändert"
    strip = lambda d: {k: v for k, v in d.items() if k not in ("name", "comment", "public")}  # noqa: E731
    return "aktuell" if strip(current) == strip(nsp) else "geändert"
    # i18n-ignore-end


def _clear_old_folders(cfg, old, not_written, log):
    """The playlist folder was changed: remove the own files from the one before – without them sync_navidrome() deletes their
    playlists. A playlist that could not be written keeps its copy there until it is, and nothing is removed from a folder
    where another Tuttiphon is running (say, on a copy of this one's data)."""
    from .instances import others
    for folder, files in old.items():
        path = paths(cfg)["music"] / folder
        if others(folder=path / ".tuttiphon"):
            continue
        for name, pid in files.items():
            if pid not in not_written and _has_marker(path / name):
                try:
                    (path / name).unlink()
                except OSError as e:
                    log(f"  ⚠ {folder}/{name}: {e}")
                    continue
                log(_s("  ⏸ removed from Navidrome: {name}", name=f"{folder}/{name}"))


def _nothing_there(music, folder, files):
    """Playlists were written before, but none of them is there, and neither is anything else: an empty mount point. What is
    written into it would lie under the music folder once that is mounted again."""
    try:
        own = folder.resolve().relative_to(music.resolve()).parts[:1]
    except ValueError:   # the playlists lie elsewhere
        own = ()
    try:
        there = os.listdir(music)
    except OSError:
        return False
    return not any(not name.startswith(".") and name not in own for name in there) and not any((folder / f).exists() for f in files)


def write(cfg, ctx, log=print, dry_run=False):
    folder = playlist_dir(cfg)
    if not folder.exists():
        if not paths(cfg)["music"].is_dir():
            raise FileNotFoundError(_("Music folder missing: {path} (Settings → Storage locations)", path=paths(cfg)["music"]))
        if not dry_run:
            folder.mkdir(parents=True, exist_ok=True)   # e.g. fresh in the container: create 00_SmartPlaylists
    managed = load_managed()
    if not ctx.lib.songs and managed["current"]:   # Navidrome just started, or its music folder is not mounted
        raise RuntimeError(_("Navidrome does not report a single song right now – the playlists stay as they are."))
    if managed["current"] and not sandbox() and _nothing_there(paths(cfg)["music"], folder, managed["current"]):
        raise RuntimeError(_("The music folder is empty – it is probably not mounted right now."))
    here, old, seen_from = managed["folder"], managed["old"], managed["music"]
    if not sandbox():   # a test server never touches the real folders
        here, music = _folder_rel(cfg), paths(cfg)["music"].resolve()
        before, old = _seen_from(music, managed)
        if managed["folder"] not in (None, here) and before != here and not _same_folder(music / before, folder):
            # another playlist folder: the files so far are in the one before
            old[before] = {**old.get(before, {}), **managed["current"]}
            managed["current"] = {}
        managed["current"] = {**old.pop(here, {}), **managed["current"]}   # back in a folder used before
        seen_from = str(music)
    broken = []
    progress.part("playlists")
    unread = {} if dry_run else mixer.unread(cfg, ctx.lib, ctx.today)
    plans = plan(cfg, ctx, log=log, failed=broken, unread=unread)
    progress.at(0, len(plans))
    written, unchanged, removed, failed = [], [], [], []
    unsaved = 0   # so many of the failed ones the folder (or the disk) refused: another try can make up for them
    keep_current = {}   # file -> playlist id: everything the tool manages after this run
    not_written = {p["id"] for p, _e in broken}
    for p, _e in broken:   # cannot be built right now: its file stays as it is (nothing is removed from Navidrome)
        failed.append(p.get("name") or p["id"])
        f = p.get("file")
        if plain_playlist_file(f) and (folder / f).exists() and (f in managed["current"] or _has_marker(folder / f)):
            keep_current[f] = p["id"]
    try:
        for k, (p, filename, nsp) in enumerate(plans):
            progress.at(k)
            path = folder / filename
            try:   # an error in one playlist must not hold up the others
                content = render(cfg, ctx, p, nsp, keep=not dry_run)
                if path.exists() and read_text(path) == content:
                    unchanged.append(nsp["name"])
                    keep_current[filename] = p["id"]
                    continue
                if path.exists():
                    if p.get("takeover") and not p["takeover"].get("backup"):
                        name = _backup(path, log, dry_run)   # first takeover: back up the original
                        if not dry_run:
                            p["takeover"]["backup"] = name
                    elif not _is_ours(cfg, filename, managed, path):
                        _backup(path, log, dry_run)   # someone else's file with the same name (e.g. newly created): never overwrite without a backup
                if not dry_run:
                    write_atomic(path, content)   # rename -> folder mtime changes, Navidrome's quick scan sees it
                written.append(nsp["name"])
                log(_s("  ✎ {name} (dry run)", name=nsp["name"]) if dry_run else f"  ✎ {nsp['name']}")
                keep_current[filename] = p["id"]
            except Exception as e:
                failed.append(nsp["name"])
                unsaved += isinstance(e, OSError)
                not_written.add(p["id"])
                log(f"  ⚠ {nsp['name']}: " + said(e))
                if path.exists() and (filename in managed["current"] or _has_marker(path)):
                    keep_current[filename] = p["id"]

        active = {f for _, f, _ in plans} | {p.get("file") for p, _e in broken if p.get("file")}
        # taken over, but changed to a mix before the tool ever wrote it: the playlist has another file now
        originals = {p["takeover"]["original"]: p for p in cfg["playlists"] if isinstance(p.get("takeover"), dict)
                     and p["takeover"].get("original") and not p["takeover"].get("backup")}
        for filename in sorted(set(managed["current"]) | {p["file"] for p in cfg["playlists"] if p.get("file")}
                               | set(originals)):
            if filename in active or not plain_playlist_file(filename):
                continue
            path = folder / filename
            if not path.exists():
                continue
            owner = next((p for p in cfg["playlists"] if p.get("file") == filename), None) or originals.get(filename)
            now = owner["id"] if owner else managed["current"].get(filename)
            if now in not_written:   # its new file could not be written: the previous one stays until then
                if filename in managed["current"]:
                    keep_current[filename] = now
                continue
            if owner and isinstance(owner.get("takeover"), dict) and not owner["takeover"].get("backup"):
                # taken over, but paused/deleted before the tool ever wrote it: back up the original first
                name = _backup(path, log, dry_run)
                if not dry_run:
                    owner["takeover"]["backup"] = name
            elif not _is_ours(cfg, filename, managed, path) and not (owner and (owner.get("takeover") or {}).get("backup")):
                continue
            label = rules.playlist_name(cfg, owner) if owner else filename
            try:
                if not dry_run:
                    path.unlink(missing_ok=True)
                removed.append(label)
                log(_s("  ⏸ removed from Navidrome: {name} (dry run)", name=label) if dry_run
                    else _s("  ⏸ removed from Navidrome: {name}", name=label))
            except OSError as e:
                failed.append(label)
                unsaved += 1
                log(f"  ⚠ {label}: " + said(e))
                keep_current[filename] = managed["current"].get(filename)   # try again next time
    finally:
        if not dry_run:   # record what was written even after an error – otherwise duplicates would appear
            save_managed({"current": keep_current, "ever": sorted(set(managed["ever"]) | set(keep_current)), "folder": here,
                          "music": seen_from, "old": old})
    if old and not dry_run and not sandbox():
        _clear_old_folders(cfg, old, not_written, log)
    counts = {"written": len(written), "unchanged": len(unchanged), "removed": len(removed), "failed": len(failed)}
    if failed:
        log(_s("Playlists: {written} written, {unchanged} unchanged, {removed} removed from Navidrome, {failed} with errors.",
               **counts))
    else:
        log(_s("Playlists: {written} written, {unchanged} unchanged, {removed} removed from Navidrome.", **counts))
    if failed and not written and not unchanged and not unsaved:
        raise RuntimeError(_("No playlist could be written."))
    return {"written": written, "unchanged": unchanged, "removed": removed, "failed": failed, "unread": len(unread),
            "unsaved": unsaved}


# --------------------------------------------------------------------------- sync with Navidrome

def native_api(env, timeout=None):
    return native_session(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"), timeout)


def navidrome_index(native, cfg=None, timeout=PATIENT):
    """File name -> Navidrome playlist – only playlists from our own folder (namesakes elsewhere do not count, nor what is
    left in a folder used before, even one of the same name)."""
    cfg = cfg or load_config()
    folder = playlist_dir(cfg).name
    old = load_managed()["old"]
    out = {}
    for p in native.playlists(timeout=timeout):
        path = (p.get("path") or "").replace("\\", "/")
        if path and os.path.basename(os.path.dirname(path)) == folder \
                and not (old and _folder_of(cfg, path, [_folder_rel(cfg), *old]) in old):
            out[os.path.basename(path)] = p
    return out


def _drop_old_playlists(cfg, native, log):
    """Delete the Navidrome playlists whose files write() has removed from a playlist folder used before, and forget these
    files; what is still there or could not be deleted stays noted for the next run. -> how many"""
    managed = load_managed()
    old = managed["old"]
    if not old or sandbox():
        return 0
    music, deleted = paths(cfg)["music"], 0
    left = {folder: {f: pid for f, pid in files.items() if (music / folder / f).exists()} for folder, files in old.items()}
    for p in native.playlists():
        path = (p.get("path") or "").replace("\\", "/")
        name, folder = os.path.basename(path), _folder_of(cfg, path, {_folder_rel(cfg), managed["folder"], *old} - {None})
        if folder not in old or name not in old[folder] or name in left[folder]:
            continue
        try:
            native.delete_playlist(p["id"])
        except NavidromeError as e:
            log(_s("  ⚠ {name}: not removed from Navidrome ({error})", name=f"{folder}/{name}", error=e))
            left[folder][name] = old[folder][name]
            continue
        deleted += 1
        log(_s("  ⏸ deleted in Navidrome: {name}", name=f"{folder}/{name}"))
    save_managed({**managed, "old": {folder: files for folder, files in left.items() if files}})
    return deleted


def sync_navidrome(cfg, env, ctx, log=print):
    """After the scan: set name/comment/visibility/owner, remove orphans."""
    native = native_api(env)
    users = {u["userName"].lower(): u["id"] for u in native.users()}
    by_file = navidrome_index(native, cfg)
    plans = plan(cfg, ctx)
    active = {f for _, f, _ in plans}
    changed = missing = 0
    for p, filename, nsp in plans:
        np = by_file.get(filename)
        if not np:
            missing += 1
            path = playlist_dir(cfg) / filename
            owner = (rules.person_of(cfg, p) or {}).get("user")
            if owner and owner.lower() not in users:   # deleted together with the account: read in again, it would be the
                # administrator's
                log(_s("  ⚠ User '{user}' does not exist in Navidrome ({name})", user=owner, name=nsp["name"]))
                continue
            if path.exists():   # e.g. deleted by hand in Navidrome: "touch" the file so the next scan reads it in again
                try:
                    os.utime(path)
                except OSError:
                    pass
            log(_s("  ⚠ not in Navidrome yet: {name}", name=nsp["name"]))
            continue
        person = rules.person_of(cfg, p)
        want = {"name": nsp["name"], "comment": nsp["comment"], "public": nsp["public"]}
        owner = (person or {}).get("user")
        if owner and owner.lower() in users:
            want["ownerId"] = users[owner.lower()]
        elif owner:
            log(_s("  ⚠ User '{user}' does not exist in Navidrome ({name})", user=owner, name=nsp["name"]))
        diff = {k: v for k, v in want.items() if np.get(k) != v}
        if diff:
            try:
                native.update_playlist(np["id"], diff)
            except NavidromeError as e:   # one playlist must not hold up the sync of the others
                log(_s("  ⚠ {name}: not updated in Navidrome ({error})", name=nsp["name"], error=e))
                continue
            changed += 1
            what = join(", ", ({"name": _s("name"), "comment": _s("description"), "public": _s("visibility"),
                                "ownerId": _s("owner")}[k] for k in diff))
            log(_s("  ↻ {name}: {fields} updated", name=nsp["name"], fields=what))
    ever = owned_files(cfg)
    deleted = _drop_old_playlists(cfg, native, log)
    for filename, np in by_file.items():
        if filename in active:
            continue
        ours = filename in ever or str(np.get("comment", "")).startswith(MARKER)
        if ours and not (playlist_dir(cfg) / filename).exists():
            try:
                native.delete_playlist(np["id"])
            except NavidromeError as e:
                log(_s("  ⚠ {name}: not removed from Navidrome ({error})", name=np.get("name"), error=e))
                continue
            deleted += 1
            log(_s("  ⏸ deleted in Navidrome: {name}", name=np.get("name")))
    log(_s("Navidrome: {present} playlists present, {changed} updated, {deleted} removed.",
           present=len(plans) - missing, changed=changed, deleted=deleted))
    return {"changed": changed, "deleted": deleted, "missing": missing}


_broken_said = set()


def _say_broken(p, e):
    """Server log: a playlist that cannot be built – once per playlist and error (the list is computed often)."""
    key = (p.get("id"), type(e).__name__, str(e)[:200])
    if key in _broken_said:
        return
    if len(_broken_said) > 500:
        _broken_said.clear()
    _broken_said.add(key)
    from . import events
    events.say(_s("⚠ Playlist “{name}” cannot be built: {error}", name=p.get("name") or p.get("id"),
                  error=f"{type(e).__name__}: {e}"))


def quick_api(env):
    """native_api() for the pages: at most QUICK seconds for the sign-in, and none while Navidrome does not answer anyway
    (NavidromeError.away)."""
    if error := silent(QUICK):
        raise error
    try:
        return native_api(env, QUICK)
    except NavidromeError as e:
        note_silence(QUICK, e)
        raise


def quick_users(env):
    """The Navidrome accounts for a page (quick_api())."""
    native = quick_api(env)
    try:
        return native.users(timeout=QUICK)
    except NavidromeError as e:
        note_silence(QUICK, e)
        raise


def status(cfg, ctx, native=None, nav_error=None):
    """State of every playlist for the interface (status and state values are data). nav_error: why there is no `native`."""
    by_file, users = {}, None
    if native is not None:
        try:
            by_file = navidrome_index(native, cfg, QUICK)
            users = {u["userName"].lower() for u in native.users(timeout=QUICK)}
        except Exception as e:   # Navidrome briefly gone: show local information anyway
            note_silence(QUICK, e)
            nav_error = str(e)
    lib = ctx.lib
    managed = load_managed()

    def row(p):
        st = p.get("status", "aktiv")
        order = None
        nsp = rules.build_nsp(cfg, p, ctx)
        if rules.is_mix(p) and lib and st == "aktiv" and not rules.resting(cfg, p, ctx.today):   # only what is really written
            order = mixer.pick(cfg, lib, p, nsp, ctx.today)[0]
            ids = frozenset(order)
        else:   # a mix paused, in the trash or season over: pool instead of mix – saves the picking
            ids = rules.owner_matches(cfg, lib, p, nsp) if lib else frozenset()
            if ids and rules.is_mix(p):
                ids = frozenset(sorted(ids)[:int(mixer.options(p)["size"])])
        count = None if ids is None else len(ids)   # None: only Navidrome can evaluate the rules – the file state counts
        ids = ids or frozenset()
        np = by_file.get(p.get("file") or "")
        state = st
        path = playlist_dir(cfg) / p["file"] if plain_playlist_file(p.get("file")) else None
        if st != "aktiv" and (np or (path and path.exists() and _is_ours(cfg, p["file"], managed, path))):
            state = "entfernen"   # paused/deleted, but still in Navidrome (the tool does not touch other people's files)
        back = rules.resting(cfg, p, ctx.today) if st == "aktiv" else None
        if back:   # season over: not in Navidrome until next time
            state = "entfernen" if (np or (path and path.exists() and _is_ours(cfg, p["file"], managed, path))) else "ruht"
        elif st == "aktiv":
            state = file_state(cfg, p, nsp, ctx, order=order)
            if state == "aktuell" and native is not None and not nav_error:
                if not np:
                    state = "scan"
                else:
                    owner = ((rules.person_of(cfg, p) or {}).get("user") or "").lower()
                    owner_wrong = owner and users is not None and owner in users and owner != (np.get("ownerName") or "").lower()
                    if np.get("name") != nsp["name"] or np.get("public") != nsp["public"] or owner_wrong:
                        state = "geändert"   # i18n-ignore
        return {
            "id": p["id"], "name": nsp["name"], "status": st, "state": state, "count": count,
            "limit": len(ids) if rules.is_mix(p) else nsp.get("limit"), "describe": rules.describe(cfg, p),
            "mix": rules.is_mix(p), "back": back.isoformat() if back else None,
            "topArtists": lib.artist_rows(ids, 6) if lib else [], "covers": lib.covers(ids) if lib else [],
            "navidrome": {"id": np["id"], "owner": np.get("ownerName"), "public": np.get("public"),
                          "songCount": np.get("songCount")} if np else None,
            "cover": {"style": p["cover"]["style"], "v": f'{p["cover"].get("rev", "")}{p["cover"].get("sig") or p["cover"].get("at") or ""}' or "1"}
            if np and isinstance(p.get("cover"), dict) and p["cover"].get("style") not in (None, "none") else None,
        }

    out = []
    for p in cfg["playlists"]:
        try:
            out.append(row(p))
        except BROKEN as e:   # one broken playlist must not break the list (for everyone)
            _say_broken(p, e)
            out.append({"id": p["id"], "name": p.get("name") or p["id"], "status": p.get("status", "aktiv"),
                        "state": "fehler", "error": str(e), "count": None, "topArtists": [], "covers": [],
                        "navidrome": None, "cover": None, "mix": rules.is_mix(p)})
    active = {p.get("file") for p in cfg["playlists"] if p.get("status", "aktiv") == "aktiv"}
    orphans = [f for f in load_managed()["current"] if f not in active and (playlist_dir(cfg) / f).exists()]
    return {"playlists": out, "navidromeError": nav_error, "orphans": orphans}


# --------------------------------------------------------------------------- keep a mix

def snapshot(cfg, env, ctx, playlist_id):
    """Save the current mix as a normal (fixed) playlist in Navidrome – a smart playlist as its owner gets it: with their
    stars, favorites and plays."""
    p = next(x for x in cfg["playlists"] if x["id"] == playlist_id)
    nsp = rules.build_nsp(cfg, p, ctx)
    lib = ctx.lib
    if rules.is_mix(p):
        picks = mixer.pick(cfg, lib, p, nsp, ctx.today)[0]
    else:
        lib = mixer.owner_lib(cfg, p, ctx.lib)
        if lib is None:
            if rules.needs_account(nsp):   # on the shared list it would be other songs
                raise ValueError(_("The plays and favorites of “{user}” cannot be read, and this playlist depends on them. "
                                   "Please check the password of this account.", user=rules.person_of(cfg, p)["user"]))
            lib = ctx.lib   # only the average stars: about the same songs
        ids = sorted(lib.match(nsp))
        n = min(nsp.get("limit") or len(ids), len(ids))
        sort = str(nsp.get("sort") or "random")
        field = sort.lstrip("+-").lower()
        stars = lib.field_values("rating")   # the owner's – the average only on the shared list
        keyf = {"dateadded": lambda i: lib.songs[i].get("created") or "",
                "rating": lambda i: stars[i] or 0,
                "lastplayed": lambda i: lib.songs[i].get("played") or ""}.get(field)
        if keyf:   # save "newest/most popular first" that way too
            desc = sort.startswith("-") or str(nsp.get("order", "")).lower() == "desc"
            picks = sorted(ids, key=keyf, reverse=desc)[:n]
        else:
            picks = random.sample(ids, n)
    if not picks:
        raise ValueError(_("The playlist is empty right now – nothing to save."))
    today = dt.date.today()
    name = f"{nsp['name']} – {_s(MONTHS[today.month - 1])} {today.year}"   # i18n-ignore
    comment = _s("Saved mix from {month}/{day}/{year} (from “{name}”, Tuttiphon)", day=f"{today:%d}", month=f"{today:%m}",
                 year=today.year, name=nsp["name"])
    save_fixed(env, rules.person_of(cfg, p), name, [lib.songs[i]["id"] for i in picks], comment, nsp["public"])
    return {"name": name, "count": len(picks)}


_saving = threading.Lock()   # one fixed playlist at a time: two devices at once must not create the same one


def save_fixed(env, person, name, song_ids, comment, public, once=False):
    """Create a fixed playlist in Navidrome that never changes again – in the person's account, if there is one, otherwise in
    the administrator's. once: ValueError if that account already has a playlist of this name."""
    with _saving:
        native = native_api(env)
        fields = {"comment": comment, "public": bool(public)}
        users = {u["userName"].lower(): u["id"] for u in native.users()}
        owner = ((person or {}).get("user") or "").lower()
        if owner in users:
            fields["ownerId"] = users[owner]
        else:
            owner = (env.get("NAV_ADMIN_USER") or "").lower()
        if once and any(p.get("name") == name and (p.get("ownerName") or "").lower() == owner for p in native.playlists()):
            raise ValueError(_("“{name}” already exists in Navidrome.", name=name))
        admin = Navidrome(env["NAV_URL"], env.get("NAV_ADMIN_USER"), env.get("NAV_ADMIN_PASS"))
        created = admin.call("createPlaylist", post=True, name=name, songId=list(song_ids)).get("playlist", {})
        try:
            native.update_playlist(created["id"], fields)
        except NavidromeError:   # half done it would lie in the administrator's account
            try:
                native.delete_playlist(created["id"])
            except NavidromeError:
                pass
            raise
        return created["id"]

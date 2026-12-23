"""Even out loudness (ReplayGain 2.0) – so that a quiet children's song and loudly mastered metal sound equally loud
in a mix. Symfonium does the leveling (turn on "ReplayGain" there).

* Measure: integrated loudness (LUFS) and true peak of every song with ffmpeg (filter ebur128) – during the night
  analysis, several songs at a time, until the time window ends. Progress in state/lautstaerke.json.
* Album: once every song of an album is measured, the album loudness follows (mean of the energy weighted by length)
  – for albums that are listened to in one go.
* Write: REPLAYGAIN_TRACK_GAIN/_PEAK and REPLAYGAIN_ALBUM_GAIN/_PEAK (reference −18 LUFS) as tags into the file – with
  mutagen, never re-encoded. Always into a copy next to the file first, check the copy (values there, same length,
  no other tag changed), then replace the original in one step (permissions and owner as before; ID3 stays in its version,
  e.g. v2.3). So a cancellation never damages a file.
* Files with a second name (hard link – e.g. Lidarr imported a download the torrent program still shares) stay
  untouched: a copy would take the space twice, writing into the file would change the shared download. Their values
  follow once the link is gone. A symlink stays a link, too: the values belong into the file it points to.
* Silent songs (nothing above -70 LUFS, also songs shorter than 0.4 seconds) have no loudness: no values, and the album is
  computed without them.
* Files that already have ReplayGain values that do not come from Tuttiphon stay untouched.
* Only with settings.loudness.enabled (Settings → FLAC → Opus) and when mutagen is installed (in the Docker image).
"""
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path

from . import outage, progress
from .config import STATE_DIR, flush, load_to_write, read_text, temp_copy, write_atomic
from .i18n import _, _s, _sn, said

STATE_FILE = STATE_DIR / "lautstaerke.json"
RETRY_DAYS = 30          # a file that could not be measured: try again after that many days
LINK_RETRY = 7 * 86400   # a hard-linked file or one that cannot be written right now (tried again in every run) only
#                          makes the night analysis due again after a week
SILENT = -70.0      # LUFS – what ebur128 says when nothing is above its gate: no measurement
REFERENCE = -18.0   # LUFS – reference level of ReplayGain 2.0
TAGS = ("REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK")
_lock = threading.Lock()
_RE_I = re.compile(r"^\s*I:\s*(-?[\d.]+|-inf)\s*LUFS", re.M)
_RE_PEAK = re.compile(r"^\s*Peak:\s*(-?[\d.]+|-inf)\s*dBFS", re.M)


def settings(cfg):
    return {"enabled": False, "album": True, **(cfg["settings"].get("loudness") or {})}


def available():
    """-> (ok, reason) – needs ffmpeg and mutagen."""
    if not shutil.which("ffmpeg"):
        return False, _("ffmpeg missing")
    try:
        import mutagen  # noqa: F401
    except ImportError:
        return False, _("not installed")
    return True, ""


def load():
    try:
        data = json.loads(read_text(STATE_FILE))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data):
    """-> None or the error (e.g. disk full)."""
    try:
        write_atomic(STATE_FILE, json.dumps(data, separators=(",", ":")))
    except OSError as e:
        return e
    return None


# ---------------------------------------------------------------------------- Measuring and computing

def parse_ebur128(text):
    """Summary of ffmpeg ebur128 -> (loudness LUFS, peak dBFS) or None."""
    i, p = _RE_I.findall(text or ""), _RE_PEAK.findall(text or "")
    if not i or i[-1] == "-inf" or float(i[-1]) <= SILENT:
        return None
    return float(i[-1]), (float(p[-1]) if p and p[-1] != "-inf" else -60.0)


def measure(path, track=None, timeout=600):
    """Loudness and true peak of a file -> (LUFS, dBFS) or None."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "info", "-i", str(path), "-map", "0:a:0",
           "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]
    nice = shutil.which("nice")
    if nice:   # low priority like the other analyses – the NAS stays responsive
        cmd = [nice, "-n", "19", *cmd]
    # own process group: "Cancel" ends ffmpeg right away (TaskRunner.cancel)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                            errors="replace", start_new_session=True)
    if track:
        track(proc, True)
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return None
    finally:
        if track:
            track(proc, False)
    outage.check_program(proc.returncode, path, err)
    return parse_ebur128(err) if proc.returncode == 0 else None


def album_loudness(items):
    """[(LUFS, peak dBFS, seconds)] -> (album LUFS, album peak): energy averaged, weighted by length."""
    total = sum(max(d, 1) for _, _, d in items)
    energy = sum(max(d, 1) * 10 ** (lufs / 10) for lufs, _, d in items) / total
    return 10 * math.log10(energy), max(p for _, p, _ in items)


def tag_values(track, album=None):
    """(LUFS, peak dBFS) of the song and possibly the album -> tag values as other programs write them."""
    def gain(lufs):
        return f"{REFERENCE - lufs:+.2f} dB"

    def peak(db):
        return f"{10 ** (db / 20):.6f}"
    out = {"REPLAYGAIN_TRACK_GAIN": gain(track[0]), "REPLAYGAIN_TRACK_PEAK": peak(track[1])}
    if album:
        out.update(REPLAYGAIN_ALBUM_GAIN=gain(album[0]), REPLAYGAIN_ALBUM_PEAK=peak(album[1]))
    return out


# ---------------------------------------------------------------------------- Reading and writing tags

def _read(f):
    """ReplayGain values of a file opened with mutagen, under the names Tuttiphon writes -> {tag: value}."""
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4
    out = {}
    tags = f.tags
    if tags is None:
        return out
    if isinstance(tags, ID3):
        for frame in tags.getall("TXXX"):
            if frame.desc.upper() in TAGS and frame.text:
                out[frame.desc.upper()] = str(frame.text[0])
    elif isinstance(f, MP4):
        for k in TAGS:
            v = tags.get(f"----:com.apple.iTunes:{k}")
            if v:
                out[k] = bytes(v[0]).decode("utf-8", "replace")
    else:   # Ogg (Opus, Vorbis), FLAC: Vorbis comments
        for k in TAGS:
            v = tags.get(k) or tags.get(k.lower())
            if v:
                out[k] = str(v[0])
    for k in ("R128_TRACK_GAIN", "R128_ALBUM_GAIN"):   # the Opus-specific value also counts as "already present"
        try:
            if tags.get(k):
                out[k] = str(tags.get(k)[0])
        except (TypeError, ValueError, KeyError):
            pass
    return out


def read_tags(path):
    """All ReplayGain values in the file – also those of other programs under names Tuttiphon does not write: lower case
    in M4A (beets, foobar2000), an APEv2 tag in MP3 (mp3gain)."""
    import mutagen
    from mutagen.apev2 import APEv2, error as ApeError
    from mutagen.id3 import ID3FileType
    from mutagen.mp4 import MP4
    f = mutagen.File(str(path))
    if f is None:
        return {}
    other = {}
    if isinstance(f, MP4):
        for name, v in (f.tags or {}).items():
            if name.rpartition(":")[2].upper() in TAGS and v:
                other[name.rpartition(":")[2].upper()] = bytes(v[0]).decode("utf-8", "replace")
    elif isinstance(f, ID3FileType):
        try:
            ape = APEv2(str(path))
            other = {k: str(ape[k]) for k in TAGS if k in ape}
        except ApeError:
            pass   # none there
    return {**other, **_read(f)}


def _as_it_is(f):
    """How a file has to be opened so that saving it leaves the other ID3 tags as they are: mutagen otherwise turns the
    frames into those of v2.4 and adds what only the old ID3v1 tag holds."""
    from mutagen.id3 import ID3
    if not isinstance(f.tags, ID3):
        return {}
    return {"translate": False, "v2_version": 3, "load_v1": f.tags.version < (2,)}   # only ID3v1: taken over into the new tag


def _others(tags):
    """The content of all tags except the values written here – to compare before and after."""
    from mutagen.id3 import ID3Tags, TextFrame
    if tags is None:
        return {}
    if not isinstance(tags, ID3Tags):
        return {k: tags[k] for k in tags.keys() if k.rpartition(":")[2].upper() not in TAGS}
    unknown = [x for x in tags.unknown_frames if len(x) > 10]   # up to 10 bytes: only a header, is not saved
    out = {"": unknown} if unknown else {}
    for k, frame in tags.items():
        if k.upper().removeprefix("TXXX:") in TAGS or isinstance(frame, TextFrame) and not str(frame):
            continue   # an empty text is not saved
        out[k] = {n: _others(v) if isinstance(v, ID3Tags) else v for n, v in vars(frame).items()
                  if n not in ("encoding", "peak")}   # saved as UTF-16 in v2.3 (it does not know UTF-8); as 16 bits
    return out


def _set(f, values):
    """values: None = remove the tag."""
    from mutagen.id3 import ID3, TXXX
    from mutagen.mp4 import MP4, MP4FreeForm
    if f.tags is None:
        f.add_tags()
    if isinstance(f.tags, ID3):
        for k, v in values.items():
            f.tags.delall(f"TXXX:{k}")
            if v is not None:
                f.tags.add(TXXX(encoding=3, desc=k, text=[v]))
        # keep the version of the file: some players (and Windows) read only ID3v2.3. There, too, several values stay
        # several (v23_sep) instead of becoming one text with "/"
        f.save(v2_version=3 if f.tags.version[:2] <= (2, 3) else 4, v23_sep=None)
        return
    for k, v in values.items():
        name = f"----:com.apple.iTunes:{k}" if isinstance(f, MP4) else k
        if v is not None:
            f.tags[name] = [MP4FreeForm(v.encode("utf-8")) if isinstance(f, MP4) else v]
        elif name in f.tags:
            del f.tags[name]
    f.save()


def _id3v1(path):
    """The ID3v1 tag at the end of the file (empty if there is none)."""
    with open(path, "rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - 128))
        end = f.read()
    return end if len(end) == 128 and end.startswith(b"TAG") else b""


def linked(path):
    """Has the file a second name (hard link)? Then it is left as it is (see above)."""
    return os.stat(path).st_nlink > 1


def _keep_owner(tmp, st, owner):
    """Owner and permissions of the original for the new file. If the owner cannot be set (not allowed without root),
    the owner from the settings like for new files."""
    try:
        os.chown(tmp, st.st_uid, st.st_gid)
    except OSError:
        from .opus import _own
        _own(tmp, owner, st.st_mode & 0o7777)
    try:
        os.chmod(tmp, st.st_mode & 0o7777)   # after chown: that may clear special bits
    except OSError:
        pass


def _replace(path, values, owner):
    """Write the values into a copy, check it, then replace the original. Raises what went wrong or why it was refused –
    the original stays."""
    import mutagen
    path = Path(path)
    tmp = None
    try:
        st = os.stat(path)
        if st.st_nlink > 1:
            raise ValueError(_s("the file has a second name (hard link) – left unchanged"))
        before = mutagen.File(str(path))
        if before is None:
            raise ValueError(_s("unknown format"))
        tmp = temp_copy(path, path, "tuttiphon-rg")   # a new file under a unique name – never through a link
        os.chmod(tmp, st.st_mode & 0o777 | 0o600)   # writable for us, even if the original is write-protected

        def reopen():   # as the same format: the name of the copy does not show it
            return type(before)(str(tmp), **_as_it_is(before))
        f = reopen()
        others, v1 = _others(f.tags), _id3v1(tmp)
        _set(f, values)
        if v1 and _id3v1(tmp):   # mutagen fills it anew from the other tag
            with open(tmp, "r+b") as raw:
                raw.seek(-128, os.SEEK_END)
                raw.write(v1)
        check = reopen()
        got = _read(check)
        if any(got.get(k) != v for k, v in values.items()):
            raise ValueError(_s("values not readable after writing"))
        if _others(check.tags) != others:
            raise ValueError(_s("other tags would change"))
        if abs(check.info.length - before.info.length) > 0.5:
            raise ValueError(_s("length has changed"))
        _keep_owner(tmp, st, owner)
        flush(tmp)   # the copy replaces the only original: on the disk itself first (power cut)
        now = os.stat(path)
        if (now.st_ino, now.st_size, now.st_mtime_ns) != (st.st_ino, st.st_size, st.st_mtime_ns):
            raise OSError(_s("the file was replaced meanwhile"))   # nothing about the file: tried again in the next run
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_tags(path, values, owner=None):
    """Write ReplayGain values into a file (None removes one). -> True or an error text; then the file is unchanged."""
    try:
        _replace(path, values, owner)
        return True
    except Exception as e:   # noqa: BLE001 – one file must not stop the run
        return said(e) or type(e).__name__


# ---------------------------------------------------------------------------- Run

def _again(entry):
    """Could not be measured, but the last try was long ago (the file may have been replaced by then)."""
    return bool(entry.get("err")) and time.time() - (entry.get("t") or 0) > RETRY_DAYS * 86400


def _refused(entry):
    """Values cannot be put into this file (its format, damaged tags): only tried again after RETRY_DAYS."""
    return time.time() - (entry.get("f") or 0) < RETRY_DAYS * 86400


def _storage(error):
    """Does it say something about the storage (permissions, no space) and not about the file? mutagen wraps the OSError."""
    return isinstance(error, OSError) or (bool(error.args) and isinstance(error.args[0], OSError))


def _level(entry):
    """Does the entry hold a loudness? (Up to 2.6.0 silence was stored as -70 LUFS.)"""
    return entry.get("l") is not None and entry["l"] > SILENT


def _stamp(path):
    """Size and time of the file (of a symlink itself) – shows whether it was replaced or changed. None: not there."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_size, int(st.st_mtime)]


def _changed(path, entry):
    """Is it another file than the one measured or written last? (Entries up to 2.6.0 do not know.)"""
    return bool(entry.get("s")) and (_stamp(path) or entry["s"]) != entry["s"]


def _signature(tags):
    """What was written: gain of the song and of the album."""
    return (tags.get("REPLAYGAIN_TRACK_GAIN") or "") + "|" + (tags.get("REPLAYGAIN_ALBUM_GAIN") or "")


def _own(present, old, values):
    """Do the values in the file come from Tuttiphon? As it wrote them last (old), or exactly what it measures itself."""
    return not set(present) - set(TAGS) and (_signature(present) == old
                                             or all(present.get(k) == values[k] for k in TAGS[:2]))


def _look_again(path, entry):
    """A known song: does it have to be measured again because its file has changed? Not if only other tags were edited –
    Tuttiphon's values (or those of another program) are still in it then."""
    now = _stamp(path)
    if now is None or now == entry.get("s"):
        return False
    if entry.get("s") or entry.get("w") or entry.get("x"):   # without a stamp (up to 2.6.0): look into the file once
        try:
            present = read_tags(path)
        except Exception:   # noqa: BLE001 – the measurement finds out what it is
            return True
        if entry.get("w") and _own(present, entry["w"], tag_values((entry["l"], entry["p"]))):
            entry["w"] = _signature(present)   # what is really in it: up to 2.6.0 the album values stayed when turned off
        elif not (present and entry.get("x")):
            return True
        if not entry.get("s"):   # up to 2.6.0 its own values counted as foreign after a rename: _write_all() decides anew
            entry.pop("x", None)
    entry["s"] = now
    return False


def pending(cfg, lib):
    """How many songs are still to be measured or written (0 if turned off or not possible)."""
    if not settings(cfg)["enabled"] or not available()[0]:
        return 0
    songs = load().get("songs") or {}
    n = 0
    for i, s in enumerate(lib.songs):
        e = songs.get(s["id"])
        if e is None or _again(e):
            n += bool(lib.real_path(i))   # without a file path nothing can be measured
        elif (e.get("l") is not None and not e.get("x") and not (e.get("w") and _level(e)) and not _refused(e)
              and time.time() - e.get("h", 0) > LINK_RETRY):
            n += 1
    if not n:   # only then look at every file
        from .opus import music_dir
        root = music_dir(cfg=cfg)
        n = sum(1 for s in lib.songs if (e := songs.get(s["id"])) and e.get("path") and _changed(root / e["path"], e))
    return n


def run(cfg, lib, log=print, stop=None, budget=None, until=None, track=None, dry_run=False):
    """Measure what is missing, then write tags where something changed. -> {"measured", "written", "skipped", "errors"}"""
    st = settings(cfg)
    out = {"measured": 0, "written": 0, "skipped": 0, "errors": 0, "linked": 0}
    if not st["enabled"]:
        return out
    ok, why = available()
    if not ok:
        log(_s("Even out loudness: {reason} – skipped.", reason=why))
        return out
    from .opus import music_dir
    root = music_dir(cfg=cfg)
    an = cfg["settings"].get("analysis") or {}
    minutes = an.get("budgetMinutes", 10) if budget is None else budget
    deadline = time.time() + minutes * 60 if minutes else None
    if until:
        deadline = min(deadline or until, until)
    workers = max(1, int(an.get("workers") or max(1, (os.cpu_count() or 2) // 2)))
    with _lock:
        data = load_to_write(STATE_FILE, {})   # not readable just now: the step fails and is repeated
        songs = data.setdefault("songs", {})
        index = {}
        for i, s in enumerate(lib.songs):
            rel = lib.real_path(i)
            if rel:
                index[s["id"]] = (i, rel)
        # what was written into files Navidrome now knows under another id: converted (01.flac -> 01.opus)
        former = {os.path.splitext(e.get("path") or "")[0]: e["w"] for sid, e in songs.items()
                  if e.get("w") and sid not in index}

        def over():
            return bool((stop and stop()) or (deadline and time.time() > deadline))

        def due(sid, rel):
            e = songs.get(sid) or {}
            return e.get("path") != rel or _again(e) or (not over() and _look_again(root / rel, e))
        todo = [sid for sid, (_, rel) in index.items() if due(sid, rel)]
        gone = outage.Outage(root, lib)
        if deadline and todo:
            log(_s("Loudness: {done} songs measured, {open} pending (until {time}).", done=len(index) - len(todo),
                   open=len(todo), time=time.strftime("%H:%M", time.localtime(deadline))))
        else:
            log(_s("Loudness: {done} songs measured, {open} pending.", done=len(index) - len(todo), open=len(todo)))
        last_save = time.time()

        def keep():   # once a minute: a power cut costs no more than that, and without a place for the results it ends
            nonlocal last_save
            if time.time() - last_save > 60 and not dry_run:
                gone.saved(save(data))
                last_save = time.time()
        progress.part("loudness", len(todo), until=deadline)
        stamps = {}

        def one(sid):
            if gone.over() or over():
                return sid, "later"
            path = root / index[sid][1]
            stamps[sid] = _stamp(path)
            try:
                res = error = None
                res = measure(path, track=track)
            except OSError as e:   # ended from outside, or it does not even start
                error = e
            if res is not None:
                gone.fine()
            elif gone.fault((sid, None), path, error):
                return sid, "later"   # not the song's fault: it stays due
            return sid, res

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for k, (sid, res) in enumerate(chain(pool.map(one, todo), gone.settle(stop)), 1):
                progress.at(min(k, len(todo)))
                if res == "later":
                    continue
                i, rel = index[sid]
                old = songs.get(sid) or {}
                old = old.get("w") or old.get("o") or former.get(os.path.splitext(rel)[0])
                if res is None:
                    out["errors"] += 1
                    songs[sid] = {"path": rel, "err": 1, "t": int(time.time())}
                else:
                    out["measured"] += 1
                    songs[sid] = {"path": rel, "l": round(res[0], 2), "p": round(res[1], 2),
                                  "d": int(lib.songs[i].get("duration") or 0)}
                songs[sid].update({k: v for k, v in (("s", stamps.get(sid)), ("o", old)) if v})
                keep()
        if out["measured"] or out["errors"]:
            if out["errors"]:
                log(_s("  {measured} measured, {errors} not measurable.", measured=out["measured"], errors=out["errors"]))
            else:
                log(_s("  {measured} measured.", measured=out["measured"]))
        if not (stop and stop()) and not gone.over():
            _write_all(lib, root, songs, index, st, cfg, out, log, lambda: gone.over() or bool(stop and stop()), deadline,
                       dry_run, keep)
        if not dry_run:
            gone.saved(save(data))
    if gone.problem:
        out["problem"] = gone.problem
        log(_s("⚠ Loudness: {error}", error=gone.problem))
    if out["written"]:
        log(_s("Loudness: ReplayGain values added to {n} songs – Navidrome reads them at the next scan.", n=out["written"]))
    if out["linked"]:
        log(_sn(out["linked"], "Loudness: {n} song has a second name (hard link, e.g. a download that is still being "
                               "shared) – it gets its values once the link is gone.",
                "Loudness: {n} songs have a second name (hard link, e.g. a download that is still being shared) – they "
                "get their values once the link is gone."))
    return out


def _write_all(lib, root, songs, index, st, cfg, out, log, stop, deadline, dry_run, keep):
    """Write the tags for every fully measured album (or every song when album values are off). keep(): called after every
    file written – saves what is known so far from time to time."""
    owner = (cfg["settings"].get("opus") or {}).get("owner")
    shown = 0

    def failed(sid, error):
        nonlocal shown
        # not allowed or no space: may be over in the next run; otherwise it is the file
        songs[sid]["h" if _storage(error) else "f"] = int(time.time())
        out["errors"] += 1
        if shown < 10:
            shown += 1
            log(_s("  ⚠ {path}: {error} – file unchanged.", path=index[sid][1], error=said(error) or type(error).__name__))

    def write(sid, values):
        """-> True if the file has these values now."""
        e, path = songs[sid], root / index[sid][1]
        try:
            if linked(path):   # e.g. a download still being shared: later, once the link is gone
                e["h"] = int(time.time())
                out["linked"] += 1
                return False
        except OSError:
            return False
        try:
            if not dry_run:
                _replace(path, values, owner)
        except Exception as error:   # noqa: BLE001 – one file must not stop the run
            failed(sid, error)
            return False
        out["written"] += 1
        if not dry_run:
            e.update(w=_signature(values), s=_stamp(path))
            for k in ("h", "f", "o"):
                e.pop(k, None)
            keep()
        return True

    for sid in index:   # up to 2.6.0 silence got +52 dB: take that out again
        e = songs.get(sid) or {}
        if e.get("l") is None or _level(e) or e.get("x") or _refused(e):
            continue
        if stop() or (deadline and time.time() > deadline):
            break
        old = e.get("w") or e.get("o")
        try:
            mine = _own(read_tags(root / index[sid][1]), old, tag_values((e["l"], e["p"])))
        except Exception:   # noqa: BLE001 – file not readable right now: next time
            continue
        if (not mine or write(sid, dict.fromkeys(TAGS))) and not dry_run:
            songs[sid] = {"path": e["path"], "err": 1, "t": int(time.time()), **({"s": e["s"]} if e.get("s") else {})}
    albums = {}
    for sid, (i, _) in index.items():
        albums.setdefault(lib.songs[i].get("albumId") or sid, []).append(sid)
    for ids in albums.values():
        if stop() or (deadline and time.time() > deadline):
            break
        measured = [songs[sid] for sid in ids if _level(songs.get(sid) or {})]
        if not measured or any(not songs.get(sid) for sid in ids):
            continue   # album not fully measured yet
        album = album_loudness([(e["l"], e["p"], e.get("d") or 0) for e in measured]) if st.get("album", True) else None
        for sid in ids:
            e = songs[sid]
            if not _level(e) or e.get("x") or _refused(e):
                continue
            # without album values: take out those written before
            values = {**dict.fromkeys(TAGS), **tag_values((e["l"], e["p"]), album)}
            if e.get("w") == _signature(values):
                continue
            path = root / index[sid][1]
            if path.is_symlink():   # stays a link; the values are written into the file it points to
                e["x"] = 1
                out["skipped"] += 1
                continue
            if _changed(path, e):   # replaced since it was measured: measured again in the next run
                continue
            try:
                present = read_tags(path)
            except Exception as error:   # noqa: BLE001 – not readable right now: next time; otherwise its tags are damaged
                if not _storage(error):
                    failed(sid, error)
                continue
            if present and not e.get("w"):
                if not _own(present, e.get("o"), values):   # from another source (e.g. set on import) – do not touch
                    e["x"] = 1
                    e.pop("o", None)
                    out["skipped"] += 1
                    continue
                e["w"] = _signature(present)
                e.pop("o", None)
                if e["w"] == _signature(values):
                    continue
            write(sid, values)

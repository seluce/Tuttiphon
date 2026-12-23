"""A measurement that fails is not always the song's fault: the music folder is not mounted for a moment, memory runs out
and the system ends ffmpeg, the disk is full. Such a failure must not mark the song as not readable (it would be left out
for weeks) – and after a few of them in a row the rest of the run is not even tried.

One Outage per run of a measurement (sound analysis, AI, loudness, fingerprints):
    if out.fault(key, path, error):   this failure says nothing about the song – it stays due; otherwise it is broken
    out.over()                        stop here, the next run carries on (out.problem says why)
    out.settle()                      at the end: the files that really cannot be read (wrong permissions, gone) while
                                      all the others can – they count as broken, or they would be tried night after night
"""
import errno
import os
import random
import signal
import threading

from .i18n import _s, said

LIMIT = 20   # so many songs in a row that cannot be read: is it the folder, not the songs?
PROBE = 12   # so many others are tried to find out
# what ffmpeg says when the storage fails in the middle of a song – sometimes also about a broken file
_STORAGE = tuple(os.strerror(n) for n in (errno.EIO, errno.ESTALE, errno.ENOTCONN))


class Ended(OSError):
    """The program was ended from outside or its storage failed – what it delivered so far is no result."""


def _why(error):
    """The reason in short, without the path of the file."""
    return getattr(error, "strerror", None) or said(error) or type(error).__name__


def unsaved(error):
    """What to say when results could not be saved (e.g. disk full)."""
    return _s("the results could not be saved ({error}) – the next run carries on", error=_why(error))


def check_program(returncode, path, stderr=""):
    """After ffmpeg/fpcalc: raises Ended if the result says nothing about the song."""
    if returncode in (-signal.SIGKILL, -signal.SIGTERM):
        raise Ended(_s("the program was ended from outside (not enough memory?)"))
    if any(text in (stderr or "") for text in _STORAGE):
        reason = unreadable(path, whole=True)
        if reason:
            raise Ended(_why(reason))


def unreadable(path, whole=False):
    """Why the file cannot be read right now (beginning and end, or all of it) – None if it can."""
    try:
        with open(path, "rb") as f:
            while f.read(1 << 20 if whole else 4096) and whole:
                pass
            f.seek(max(0, os.fstat(f.fileno()).st_size - 4096))
            f.read(4096)
    except OSError as e:
        return e
    return None


class Outage:
    def __init__(self, root, lib):
        self.problem = None   # why the run ends early (for the log)
        self.settled = 0      # so many files settle() named
        self._root, self._lib = root, lib
        self._unread = []     # [(key, path)] – files that could not be opened
        self._row = 0
        self._lock = threading.Lock()

    def over(self):
        return self.problem is not None

    def fault(self, key, path, error=None):
        closed = unreadable(path)
        reason = closed or (error if isinstance(error, (OSError, MemoryError)) else None)
        with self._lock:
            if reason is None:
                self._row = 0
                return False
            if closed:
                self._unread.append((key, path))
            self._row += 1
            if self._row >= LIMIT and not self.problem:
                if closed and self._others():   # e.g. a whole album with wrong permissions
                    self._row = 0
                else:
                    self.problem = _s("{n} songs in a row could not be read ({error}) – the next run carries on",
                                      n=self._row, error=_why(reason))
        return True

    def fine(self):
        with self._lock:
            self._row = 0

    def _others(self):
        """Can other songs of the collection be read right now?"""
        n = len(self._lib.songs)
        rels = (self._lib.real_path(i) for i in random.sample(range(n), min(PROBE, n)))
        return any(unreadable(self._root / rel) is None for rel in rels if rel)

    def settle(self, stop=None):
        """-> keys of the files that still cannot be opened although others can."""
        if self.problem or not self._unread or (stop and stop()) or not self._others():
            return
        for key, path in self._unread:
            if unreadable(path):
                self.settled += 1
                yield key

    def saved(self, error):
        """After saving the results: error = None or why it did not work. Without a place for them it makes no sense to
        go on for hours."""
        if error is not None:
            with self._lock:
                self.problem = unsaved(error)

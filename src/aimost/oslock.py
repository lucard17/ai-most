"""Whole-file advisory locks on POSIX and on Windows, with the shape of ``fcntl.flock``.

POSIX: ``fcntl.flock`` itself. Windows has no ``fcntl``; its locks (``msvcrt.locking``) are mandatory byte ranges, so the
lock is taken on one byte far past any data the file will hold — readers and writers of the file's real bytes are never
blocked, only another ``flock`` of the same file. The file position is left where it was. A blocking lock retries until it
is granted; a non-blocking one raises ``BlockingIOError`` as ``fcntl`` does. Closing the descriptor drops the lock on both.
"""
from __future__ import annotations

import os
import time
from typing import IO, Union

try:
    import fcntl as _fcntl
except ImportError:            # Windows
    _fcntl = None
    import msvcrt

if _fcntl is not None:
    LOCK_EX, LOCK_NB, LOCK_UN, LOCK_SH = _fcntl.LOCK_EX, _fcntl.LOCK_NB, _fcntl.LOCK_UN, _fcntl.LOCK_SH
else:
    LOCK_EX, LOCK_NB, LOCK_UN = 2, 4, 8
    LOCK_SH = LOCK_EX          # msvcrt has no shared lock: a shared probe takes the exclusive one

_OFFSET = 0x7FFFFFF0           # within the 32-bit range msvcrt.locking takes; past any file the bridge writes
_POLL_S = 0.05


def _fd(f: Union[int, IO]) -> int:
    return f if isinstance(f, int) else f.fileno()


def flock(f: Union[int, IO], op: int) -> None:
    if _fcntl is not None:
        _fcntl.flock(f, op)
        return
    fd = _fd(f)
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    try:
        if op & LOCK_UN:
            os.lseek(fd, _OFFSET, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass               # not held: unlocking is idempotent, as with flock
            return
        nap = 0.001
        while True:
            os.lseek(fd, _OFFSET, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if op & LOCK_NB:
                    raise BlockingIOError("the file is locked by another process")
                time.sleep(nap)            # most holders keep a lock for a moment: look again soon, then less often
                nap = min(nap * 2, _POLL_S)
    finally:
        os.lseek(fd, pos, os.SEEK_SET)

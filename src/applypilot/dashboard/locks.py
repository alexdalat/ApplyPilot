"""Advisory file locks: the kernel releases them when the holding process dies, however it dies."""

from __future__ import annotations

import errno
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from applypilot.dashboard.paths import LOCK_FILE


class Busy(Exception):
    """Another process holds the lock."""


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                return
            except OSError as error:
                # LK_LOCK gives up after about ten seconds; a refresh can hold the lock for minutes.
                if error.errno != errno.EDEADLOCK:
                    raise

    def _try_lock(fd: int) -> bool:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EDEADLOCK):
                return False
            raise
        return True

    def _unlock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def snapshot_lock(out_dir: Path) -> Iterator[None]:
    """Hold the one-writer lock on the snapshot in `out_dir`: a sweep must not delete what another export wrote."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / LOCK_FILE, "wb") as handle:
        _lock(handle.fileno())
        try:
            yield
        finally:
            _unlock(handle.fileno())


@contextmanager
def try_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on `path` without waiting; raises Busy when another open file holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        if not _try_lock(handle.fileno()):
            raise Busy(str(path))
        try:
            yield
        finally:
            _unlock(handle.fileno())

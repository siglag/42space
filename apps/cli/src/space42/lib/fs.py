"""Crash-safe filesystem helpers: atomic writes and symlink swaps, locking, hashing and sizes."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any


class LockBusy(RuntimeError):
    pass


def move_file(source: Path, destination: Path) -> None:
    """Move a file, also across filesystems (goinfre and HOME are different ones).

    ``os.replace`` refuses to move across filesystems, so the file is copied to a
    temporary name next to the destination, put in place atomically, and then the
    source is removed. Mode bits are kept by the copy.
    """
    source, destination = Path(source), Path(destination)
    try:
        os.replace(source, destination)
        return
    except OSError as caught:
        if caught.errno != errno.EXDEV:
            raise
    temporary = destination.with_name(f".{destination.name}.moving")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
    os.unlink(source)


def read_json_quarantine(
    path: Path, kind: type = dict, check: Callable[[Any], bool] | None = None
) -> tuple[Any, Path | None]:
    """Read a JSON file of type ``kind``, and optionally one that passes ``check``.

    Returns ``(None, None)`` when the file is missing. A file that is unreadable,
    is not valid JSON or has the wrong shape is moved aside to
    ``<name>.corrupt.<timestamp>`` so the evidence survives, and the function
    returns ``(None, moved_to)``. Callers fall back to their defaults and can
    point the user at the moved file.
    """
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, None  # other OSErrors propagate: never guess at unreadable state
    try:
        data = json.loads(raw)  # bytes: invalid UTF-8 raises UnicodeDecodeError, a ValueError
    except ValueError:
        data = None
    if isinstance(data, kind) and (check is None or check(data)):
        return data, None
    moved = path.with_name(f"{path.name}.corrupt.{int(time.time())}")
    os.replace(path, moved)
    return None, moved


def atomic_write(path: Path, data: str | bytes, mode: int | None = None) -> None:
    """Write via temp file + rename. Symlinked targets are written in place
    of their destination so dotfile managers keep working."""
    path = Path(path)
    if path.is_symlink():
        path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data.encode() if isinstance(data, str) else data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def atomic_symlink(target: str | Path, link: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    tmp = link.parent / f".{link.name}.{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    os.symlink(str(target), tmp)
    os.replace(tmp, link)


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


@contextlib.contextmanager
def file_lock(path: Path, blocking: bool = True) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as handle:
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(handle.fileno(), flags)
        except BlockingIOError as caught:
            raise LockBusy(str(path)) from caught
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def dir_size(path: Path) -> int:
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def human_bytes(size: float) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if abs(size) < 1024 or unit == "T":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size}T"

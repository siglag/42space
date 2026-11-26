"""Crash-safe filesystem helpers: atomic writes, symlink swaps, locking,
resumable checksummed downloads and safe archive extraction."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import os
import shutil
import socket
import stat
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path

USER_AGENT = "42space"


class OfflineError(RuntimeError):
    """The network is unavailable; the action can be retried later."""


class ChecksumError(RuntimeError):
    pass


class LockBusy(RuntimeError):
    pass


# ---------------------------------------------------------------- writing --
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


# ---------------------------------------------------------------- hashing --
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# -------------------------------------------------------------- downloads --
def offline_forced() -> bool:
    return os.environ.get("SPACE42_OFFLINE", "") not in ("", "0")


def _check_url(url: str) -> None:
    scheme = urllib.parse.urlparse(url).scheme
    if scheme == "https":
        return
    if scheme == "http" and os.environ.get("SPACE42_ALLOW_HTTP") == "1":
        return
    raise RuntimeError(f"refusing non-HTTPS url: {url}")


def _is_offline(error: BaseException) -> bool:
    reason = getattr(error, "reason", error)
    if isinstance(reason, socket.gaierror):
        return True
    return isinstance(reason, OSError) and reason.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH)


def _fetch(url: str, part: Path, timeout: float) -> None:
    start = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if start:
        request.add_header("Range", f"bytes={start}-")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if start and response.status != 206:
            start = 0  # server ignored the range request: restart
        with open(part, "ab" if start else "wb") as handle:
            shutil.copyfileobj(response, handle, 1 << 20)


def fetch_text(url: str, timeout: float = 30) -> str:
    _check_url(url)
    if offline_forced():
        raise OfflineError(f"offline: cannot fetch {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode()
    except urllib.error.URLError as caught:
        if _is_offline(caught):
            raise OfflineError(f"offline: cannot fetch {url}") from caught
        raise RuntimeError(f"fetch failed: {url}: {caught}") from caught


def download(
    url: str,
    downloads: Path,
    expected_sha256: str | None = None,
    retries: int = 3,
    timeout: float = 30,
) -> Path:
    """Download into the content-addressed cache; resumes partial files and
    verifies the checksum. Returns the path of the verified file."""
    _check_url(url)
    downloads.mkdir(parents=True, exist_ok=True)
    if expected_sha256:
        cached = downloads / expected_sha256
        if cached.exists() and sha256_file(cached) == expected_sha256:
            return cached
    if offline_forced():
        raise OfflineError(f"offline: cannot fetch {url}")

    part = downloads / (sha256_text(url)[:24] + ".part")
    last_error: BaseException | None = None
    for attempt in range(retries):
        try:
            _fetch(url, part, timeout)
            break
        except urllib.error.HTTPError as caught:
            if caught.code == 416:
                part.unlink(missing_ok=True)
            elif 400 <= caught.code < 500:
                raise RuntimeError(f"download failed ({caught.code}): {url}") from caught
            last_error = caught
        except (urllib.error.URLError, OSError, TimeoutError) as caught:
            if _is_offline(caught):
                raise OfflineError(f"offline: cannot fetch {url}") from caught
            last_error = caught
        time.sleep(min(2**attempt, 5) if attempt + 1 < retries else 0)
    else:
        raise RuntimeError(f"download failed: {url}: {last_error}")

    digest = sha256_file(part)
    if expected_sha256 and digest != expected_sha256:
        quarantine = downloads / "quarantine"
        quarantine.mkdir(exist_ok=True)
        os.replace(part, quarantine / f"{digest}.bad")
        raise ChecksumError(
            f"checksum mismatch for {url}\n  expected {expected_sha256}\n  got      {digest}"
        )
    final = downloads / digest
    os.replace(part, final)
    return final


# ------------------------------------------------------------- extraction --
def _stripped(name: str, strip: int) -> str | None:
    parts = Path(name).parts[strip:]
    if not parts:
        return None
    candidate = "/".join(parts)
    if candidate.startswith("/") or ".." in parts:
        raise RuntimeError(f"unsafe path in archive: {name}")
    return candidate


def extract(archive: Path, dest: Path, strip: int = 0) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tar:
            members = []
            for member in tar.getmembers():
                if member.isdev():
                    continue
                name = _stripped(member.name, strip)
                if name is None:
                    continue
                if member.islnk():
                    link = _stripped(member.linkname, strip)
                    if link is None:
                        continue
                    member.linkname = link
                if member.issym() and member.linkname.startswith("/"):
                    raise RuntimeError(f"absolute symlink in archive: {member.name}")
                member.name = name
                members.append(member)
            try:
                tar.extractall(dest, members=members, filter="data")
            except TypeError:  # Python without extraction filters
                tar.extractall(dest, members=members)
        return
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zipped:
            for info in zipped.infolist():
                name = _stripped(info.filename, strip)
                if name is None:
                    continue
                target = dest / name
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(info) as source, open(target, "wb") as sink:
                    shutil.copyfileobj(source, sink)
                mode = (info.external_attr >> 16) & 0o777
                if mode:
                    os.chmod(target, mode & ~0o022)
        return
    raise RuntimeError(f"unsupported archive format: {archive}")


# ------------------------------------------------------------------- misc --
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

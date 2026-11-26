"""Safe extraction of tar and zip archives (no paths outside the destination)."""

from __future__ import annotations

import os
import shutil
import tarfile
import zipfile
from pathlib import Path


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

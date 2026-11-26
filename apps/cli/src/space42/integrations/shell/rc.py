"""Shell rc files: the marked 42space block, inserted or removed with backups."""

from __future__ import annotations

import difflib
import re
import shutil
import time
from pathlib import Path

from space42.core.paths import Paths
from space42.lib.fs import atomic_write

BLOCK_START = "# >>> 42space >>>"


BLOCK_END = "# <<< 42space <<<"


MAX_BACKUPS = 5


def quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def render_block(paths: Paths) -> str:
    return (
        f"{BLOCK_START}  (managed by `42space shell`; do not edit)\n"
        '[ -r "$HOME/.local/share/42space/shell/init.sh" ] && . "$HOME/.local/share/42space/shell/init.sh"\n'
        f"{BLOCK_END}\n"
    )


def _split_block(text: str) -> tuple[str, str | None, str]:
    """Return (before, block, after); block is None if absent."""
    start = text.find(BLOCK_START)
    if start == -1:
        return text, None, ""
    end = text.find(BLOCK_END, start)
    if end == -1:
        raise ValueError("found a 42space start marker without an end marker")
    end = text.find("\n", end)
    end = len(text) if end == -1 else end + 1
    return text[:start], text[start:end], text[end:]


def _insert_point(text: str, before: re.Pattern[str] | None) -> int:
    if before is not None:
        match = before.search(text)
        if match:
            return match.start()
    return len(text)


def with_block(text: str, block: str, before: re.Pattern[str] | None = None) -> str:
    head, existing, tail = _split_block(text)
    if existing is not None:
        return head + block + tail
    position = _insert_point(text, before)
    head, tail = text[:position], text[position:]
    if head and not head.endswith("\n"):
        head += "\n"
    if head and not tail and not head.endswith("\n\n"):
        head += "\n"  # appended at the end: separate with a blank line
    return head + block + tail


def without_block(text: str) -> str:
    head, existing, tail = _split_block(text)
    if existing is None:
        return text
    if not tail and head.endswith("\n\n"):
        head = head[:-1]
    return head + tail


EXEC_ZSH = re.compile(r"^[^#\n]*\bexec\s+zsh\b.*$", re.MULTILINE)


def backup(paths: Paths, file: Path) -> Path | None:
    if not file.exists():
        return None
    paths.backups.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = paths.backups / f"{file.name}.{stamp}"
    shutil.copy2(file.resolve(), target)
    olds = sorted(paths.backups.glob(f"{file.name}.*"))
    for old in olds[:-MAX_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def diff(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), name, name + " (new)"))


def update_rc(paths: Paths, file: Path, new_text: str) -> bool:
    old = file.read_text() if file.exists() else ""
    if old == new_text:
        return False
    backup(paths, file)
    atomic_write(file, new_text)
    return True


def install_blocks(paths: Paths, dry_run: bool = False) -> list[tuple[Path, str]]:
    changes = []
    block = render_block(paths)
    for file in paths.rc_files:
        if not file.exists() and file.name != ".zshrc":
            continue
        old = file.read_text() if file.exists() else ""
        before = EXEC_ZSH if file.name == ".bashrc" else None
        new = with_block(old, block, before)
        if new != old:
            changes.append((file, diff(old, new, str(file))))
            if not dry_run:
                update_rc(paths, file, new)
    return changes


def remove_blocks(paths: Paths) -> list[Path]:
    changed = []
    for file in paths.rc_files:
        if file.exists():
            old = file.read_text()
            new = without_block(old)
            if new != old and update_rc(paths, file, new):
                changed.append(file)
    return changed


def blocks_installed(paths: Paths) -> dict[Path, bool]:
    return {f: f.exists() and BLOCK_START in f.read_text() for f in paths.rc_files if f.exists()}

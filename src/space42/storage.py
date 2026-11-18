"""HOME quota accounting and cache relocation.

Rule of thumb: caches are safe to move to goinfre (they regenerate), anything
reinstallable is better described by a recipe, and data must stay in HOME
because goinfre content does not follow you to the next machine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .fsutil import dir_size
from .paths import Paths

CACHE, REINSTALLABLE, UNKNOWN = "cache", "reinstallable", "unknown"

RULES: list[tuple[str, str, str]] = [
    (".cache", CACHE, "42space relocate ~/.cache --class cache"),
    (".local/share/Trash", CACHE, "empty the trash"),
    (".var/app/*/cache", CACHE, "flatpak app cache: relocate it"),
    (".config/*/Cache", CACHE, "app cache: relocate it"),
    (".config/*/CachedData", CACHE, "app cache: relocate it"),
    (".config/*/Code Cache", CACHE, "app cache: relocate it"),
    (".config/*/GPUCache", CACHE, "app cache: relocate it"),
    (".npm/_cacache", CACHE, "npm cache: 42space already points npm at goinfre; safe to delete"),
    (".vscode/extensions", REINSTALLABLE, "reinstall from `code --list-extensions` instead of storing"),
    (".local/share/uv/tools", REINSTALLABLE, "uv tools in HOME: `42space scan` offers to manage them"),
]
LARGE_BINARY = 20 * 2**20


@dataclass
class Entry:
    path: Path
    size: int
    kind: str
    hint: str = ""


def known_entries(paths: Paths) -> list[Entry]:
    entries: list[Entry] = []
    for pattern, kind, hint in RULES:
        for match in sorted(paths.home.glob(pattern)):
            if match.is_dir() and not match.is_symlink():
                entries.append(Entry(match, dir_size(match), kind, hint))
    for directory in (paths.home / ".local" / "bin", paths.home / "bin"):
        if directory.is_dir():
            for file in directory.iterdir():
                if file.is_file() and not file.is_symlink() and file.stat().st_size > LARGE_BINARY:
                    entries.append(Entry(file, file.stat().st_size, REINSTALLABLE,
                                         "large binary: manage it with a recipe (42space add … --url …)"))
    dumps = list(paths.home.glob(".zcompdump*"))
    if len(dumps) > 2:
        size = sum(f.stat().st_size for f in dumps if f.is_file())
        entries.append(Entry(paths.home / ".zcompdump*", size, CACHE,
                             f"{len(dumps)} per-host zsh completion dumps; set ZSH_COMPDUMP to one file"))
    return sorted(entries, key=lambda entry: entry.size, reverse=True)


def top_level(paths: Paths, limit: int) -> list[Entry]:
    entries = [
        Entry(child, dir_size(child) if child.is_dir() else child.stat().st_size, UNKNOWN)
        for child in paths.home.iterdir()
        if not child.is_symlink()
    ]
    return sorted(entries, key=lambda entry: entry.size, reverse=True)[:limit]

"""HOME quota accounting and cache relocation.

Rule of thumb: caches are safe to move to goinfre (they regenerate), anything
reinstallable is better described by a recipe, and data must stay in HOME
because goinfre content does not follow you to the next machine."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from space42.core import manifest
from space42.core.paths import Paths
from space42.lib.fs import dir_size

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
    (".vscode/extensions", REINSTALLABLE, "`42space scan` then `review`: moves them to goinfre and tracks them"),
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


# ------------------------------------------------------------- relocate ----
class RelocateError(ValueError):
    pass


def relocate(paths: Paths, target: Path, kind: str, accept_loss: bool = False, drop: bool = False) -> Path:
    """Move a HOME directory into goinfre, leave a symlink, and record it so
    every machine recreates the link target."""
    target = Path(target).expanduser().absolute()
    if target == paths.home or not target.is_relative_to(paths.home):
        raise RelocateError(f"{target} is not inside {paths.home}")
    if target.is_symlink():
        raise RelocateError(f"{target} is already a symlink")
    if not target.is_dir():
        raise RelocateError(f"{target} is not a directory")
    if kind not in (CACHE, "data"):
        raise RelocateError("--class must be 'cache' or 'data'")
    if kind == "data" and not accept_loss:
        raise RelocateError(
            "data moved to goinfre does NOT follow you to other machines and is lost if goinfre is wiped; "
            "pass --accept-loss if that is really fine"
        )
    if drop and kind != CACHE:
        raise RelocateError("--drop is only allowed for caches")
    if not paths.goinfre_available():
        raise RelocateError(f"{paths.goinfre_user} is not available")

    relative = target.relative_to(paths.home).as_posix()
    slug = relative.replace("/", "__")
    destination = paths.root / "relocated" / slug
    destination.mkdir(parents=True, exist_ok=True)
    for child in list(target.iterdir()):
        moved = destination / child.name
        if drop or moved.exists():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        else:
            shutil.move(str(child), str(moved))
    target.rmdir()
    target.symlink_to(destination)

    data = manifest.read_spec_data(paths, "relocations") or {
        "name": "relocations",
        "kind": "relocation",
        "strategy": "link",
        "create_target": True,
        "links": {},
    }
    data["links"][f"~/{relative}"] = f"{{root}}/relocated/{slug}"
    manifest.save_spec(paths, data)
    return destination

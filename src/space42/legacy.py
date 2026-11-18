"""Migration from 42space v1 and detection of hand-made goinfre setups."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import atomic_write
from .paths import Paths
from .shellfiles import BLOCK_END, BLOCK_START, diff

MIGRATED = "# 42space-migrated: "
V1_PAIRS = (
    ("# 42space: npm global bin", re.compile(r'^export PATH=".*/42space/npm-global/bin:\$PATH"$')),
    ("# 42space: completion", re.compile(r'^eval "\$\(42space --completion (bash|zsh)\)"$')),
)
LEGACY_HINT = re.compile(r"/goinfre/|NPM_CONFIG_|COREPACK_HOME|UV_[A-Z_]+=|PNPM_HOME")


@dataclass
class MigrationPlan:
    rc_changes: list[tuple[Path, str, str]] = field(default_factory=list)  # file, old, new
    move_state: bool = False
    suggestions: list[str] = field(default_factory=list)


def comment_v1_lines(text: str) -> str:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index].rstrip("\n")
        matched = False
        for marker, follower in V1_PAIRS:
            if line == marker:
                out.append(MIGRATED + lines[index])
                if index + 1 < len(lines) and follower.match(lines[index + 1].rstrip("\n")):
                    out.append(MIGRATED + lines[index + 1])
                    index += 1
                matched = True
                break
        if not matched:
            out.append(lines[index])
        index += 1
    return "".join(out)


def _outside_block_lines(text: str) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith(BLOCK_START):
            inside = True
        elif line.startswith(BLOCK_END):
            inside = False
        elif not inside:
            result.append((number, line))
    return result


def _legacy_npm_packages(paths: Paths) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        bin_dir = Path(entry)
        if not str(bin_dir).startswith(str(paths.goinfre_user)) or str(bin_dir).startswith(str(paths.root) + "/"):
            continue
        modules = bin_dir.parent / "lib" / "node_modules"
        if not modules.is_dir():
            continue
        names: list[str] = []
        for child in sorted(modules.iterdir()):
            if child.name.startswith("@") and child.is_dir():
                names += [f"{child.name}/{sub.name}" for sub in sorted(child.iterdir())]
            elif not child.name.startswith(".") and child.name not in ("npm", "corepack"):
                names.append(child.name)
        if names:
            found[str(bin_dir.parent)] = names
    return found


def plan_migration(paths: Paths) -> MigrationPlan:
    result = MigrationPlan()
    result.move_state = paths.v1_state.exists()
    for file in paths.rc_files:
        if not file.exists():
            continue
        old = file.read_text()
        new = comment_v1_lines(old)
        if new != old:
            result.rc_changes.append((file, old, new))
        for number, line in _outside_block_lines(new):
            stripped = line.strip()
            if stripped.startswith("#") or not LEGACY_HINT.search(line):
                continue
            result.suggestions.append(
                f"{file.name}:{number}: {stripped}\n      → consider `42space env set` / `42space path add` "
                "so it is generated per machine instead of hard-coded"
            )
    for prefix, names in _legacy_npm_packages(paths).items():
        result.suggestions.append(
            f"npm packages in unmanaged prefix {prefix}:\n      → "
            + "\n      → ".join(f"42space add npm:{name}" for name in names)
        )
    for directory in (paths.home / ".local" / "bin", paths.home / "bin"):
        if not directory.is_dir():
            continue
        for entry in sorted(directory.iterdir()):
            if entry.is_symlink() and os.readlink(entry).startswith(str(paths.goinfre_user.parent)):
                state = "dangling on this machine" if not entry.exists() else "breaks on other machines"
                result.suggestions.append(
                    f"{entry} → {os.readlink(entry)} ({state})\n      → manage it with a recipe "
                    "(e.g. `42space add python@3.11`) so its target is recreated everywhere"
                )
    return result


def render_plan(plan: MigrationPlan) -> str:
    parts: list[str] = []
    if plan.move_state:
        parts.append("• move v1 state.json to ~/.local/state/42space/state.v1.json")
    for file, old, new in plan.rc_changes:
        parts.append(f"• comment out 42space v1 lines in {file}:\n" + diff(old, new, str(file)))
    return "\n".join(parts)


def apply_migration(paths: Paths, plan: MigrationPlan) -> None:
    from .shellfiles import update_rc

    if plan.move_state and paths.v1_state.exists():
        paths.state_dir.mkdir(parents=True, exist_ok=True)
        os.replace(paths.v1_state, paths.state_dir / "state.v1.json")
    for file, _old, new in plan.rc_changes:
        update_rc(paths, file, new)


def write_v1_note(paths: Paths) -> None:
    atomic_write(paths.state_dir / "MIGRATED", "migrated from 42space v1\n")

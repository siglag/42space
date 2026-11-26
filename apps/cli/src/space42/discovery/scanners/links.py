"""Symlinks and PATH entries that hard-code machine-local goinfre paths.
They work on the machine where they were made and break everywhere else."""

from __future__ import annotations

import os
import re
from pathlib import Path

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate

CPYTHON_TARGET = re.compile(r"/cpython-(\d+\.\d+)[^/]*/bin/python")


def links(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    found: list[Candidate] = []
    goinfre = str(paths.goinfre_user.parent) + "/"
    for directory in (paths.home / ".local" / "bin", paths.home / "bin"):
        if not directory.is_dir():
            continue
        for entry in sorted(directory.iterdir()):
            if not entry.is_symlink():
                continue
            target = os.readlink(entry)
            if not target.startswith(goinfre):
                continue
            state = "dangling here" if not entry.exists() else "breaks on other machines"
            python = CPYTHON_TARGET.search(target)
            action = {"type": "add", "target": f"python@{python.group(1)}"} if python else {"type": "none"}
            hint = "" if python else "manage the tool with a recipe; its binary is then exposed through 42space bin/"
            found.append(Candidate("link", str(entry), f"{entry} → {target} ({state})", action, hint))
    return found


def path_entries(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    found: list[Candidate] = []
    seen: set[str] = set()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry or entry in seen:
            continue
        seen.add(entry)
        inside = entry.startswith(str(paths.goinfre_user) + "/")
        if inside and not entry.startswith(str(paths.root) + "/") and entry != str(paths.root):
            state = "missing here" if not Path(entry).is_dir() else "hard-coded"
            found.append(Candidate("path", entry, f"PATH entry {entry} is {state} in a shell rc file",
                                   hint="manage what lives there with 42space, then remove the export line"))
    return found

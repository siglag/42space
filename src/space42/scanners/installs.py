"""Tools unpacked by hand into /goinfre/$USER.

A directory with executables in ``bin/`` that matches a catalog recipe becomes
a one-step `add`. Anything else is reported with a hint: detecting an install
is not the same as knowing how to reproduce it."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ..catalog import CATALOG
from ..inbox import Candidate
from ..manifest import ToolSpec
from ..paths import Paths
from ..sync import VERSION_RE

CPYTHON = re.compile(r"^cpython-(\d+\.\d+)")


def _executables(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(e.name for e in directory.iterdir() if e.is_file() and os.access(e, os.X_OK))


def _version(entry: Path, detect: dict) -> str | None:
    match = re.match(detect["dir"], entry.name)
    if not match:
        return None
    if match.groupdict().get("version"):
        return match.group("version")
    command = detect.get("version_cmd")
    if not command:
        return None
    try:
        output = subprocess.run(
            [str(entry / command[0]), *command[1:]],
            check=False, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = VERSION_RE.search(output.stdout + output.stderr)
    return found.group(1) if found else None


def _managed_pythons(specs: dict[str, ToolSpec]) -> set[str]:
    versions: set[str] = set()
    for spec in specs.values():
        if spec.strategy == "uv-python":
            versions |= {str(v) for v in spec.data.get("versions") or [spec.version]}
    return versions


def _match_catalog(entry: Path) -> tuple[str, str] | None:
    for name, recipe in CATALOG.items():
        detect = recipe.get("detect")
        if detect:
            version = _version(entry, detect)
            if version:
                return name, version
    return None


def installs(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    if not paths.goinfre_user.is_dir():
        return []
    found: list[Candidate] = []
    pythons = _managed_pythons(specs)
    for entry in sorted(paths.goinfre_user.iterdir()):
        if entry == paths.root or entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
            continue
        interpreters = sorted({m.group(1) for d in entry.iterdir() if (m := CPYTHON.match(d.name))})
        if interpreters:
            for version in interpreters:
                if version not in pythons:
                    found.append(Candidate("python", f"{entry.name}:{version}",
                                           f"Python {version} in {entry} is not tracked",
                                           {"type": "add", "target": f"python@{version}"}))
            continue
        executables = _executables(entry / "bin")
        if not executables:
            continue
        matched = _match_catalog(entry)
        if matched:
            name, version = matched
            if name in specs and specs[name].version == version:
                continue
            found.append(Candidate("install", entry.name, f"{name} {version} installed by hand in {entry}",
                                   {"type": "add", "target": f"{name}@{version}"},
                                   hint=f"after it is managed, {entry} can be deleted"))
        else:
            shown = ", ".join(executables[:4]) + ("…" if len(executables) > 4 else "")
            found.append(Candidate("install", entry.name, f"unmanaged install {entry} (bin: {shown})",
                                   hint="describe it so other machines get it: "
                                        "42space add <name>@<version> --url <download-url>"))
    return found

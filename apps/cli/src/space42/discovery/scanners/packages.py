"""Globally installed npm packages and uv tools that are not in the manifest.
These are fully reproducible, so accepting one is a single `add`."""

from __future__ import annotations

import os
from pathlib import Path

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.engine.strategies.packages import package_name

IGNORED_NPM = {"npm", "corepack"}


def _managed(specs: dict[str, ToolSpec], strategy: str) -> set[str]:
    names: set[str] = set()
    for spec in specs.values():
        if spec.strategy == strategy:
            names |= {package_name(p).lower() for p in spec.packages}
    return names


def npm_prefixes(paths: Paths) -> list[Path]:
    """The managed prefix plus any hand-made prefix on PATH that lives in goinfre."""
    prefixes = [paths.tools / "npm-global"]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        bin_dir = Path(entry)
        inside_goinfre = str(bin_dir).startswith(str(paths.goinfre_user) + "/")
        if inside_goinfre and not str(bin_dir).startswith(str(paths.root) + "/") and bin_dir.name == "bin":
            prefix = bin_dir.parent
            if (prefix / "lib" / "node_modules").is_dir() and prefix not in prefixes:
                prefixes.append(prefix)
    return prefixes


def node_modules(prefix: Path) -> list[str]:
    modules = prefix / "lib" / "node_modules"
    names: list[str] = []
    if not modules.is_dir():
        return names
    for child in sorted(modules.iterdir()):
        if child.name.startswith("@") and child.is_dir():
            names += [f"{child.name}/{sub.name}" for sub in sorted(child.iterdir()) if not sub.name.startswith(".")]
        elif not child.name.startswith(".") and child.name not in IGNORED_NPM:
            names.append(child.name)
    return names


def npm(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    managed = _managed(specs, "npm-global")
    found: list[Candidate] = []
    for prefix in npm_prefixes(paths):
        for name in node_modules(prefix):
            if name.lower() in managed:
                continue
            where = "the managed prefix" if prefix == paths.tools / "npm-global" else prefix
            found.append(
                Candidate("npm", name, f"npm package {name} (in {where}) is not tracked",
                          {"type": "add", "target": f"npm:{name}"})
            )
    return found


def uv(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    managed = {name.replace("_", "-") for name in _managed(specs, "uv-tool")}
    found: list[Candidate] = []
    locations = [paths.tools / "uv-tools" / "tools", paths.home / ".local" / "share" / "uv" / "tools"]
    for location in locations:
        if not location.is_dir():
            continue
        for tool in sorted(location.iterdir()):
            if tool.is_dir() and tool.name.lower() not in managed:
                in_home = location.is_relative_to(paths.home)
                note = " (stored in HOME: re-adding moves it to goinfre)" if in_home else ""
                found.append(
                    Candidate("uv", tool.name, f"uv tool {tool.name} is not tracked{note}",
                              {"type": "add", "target": f"uv:{tool.name}"})
                )
    return found

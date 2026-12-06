"""Resolved versions of package sets (npm globals, uv tools).

Lives in the env repo next to the manifest, so a package installed as
"latest" on one machine is installed at exactly that version everywhere else
until you run `42space upgrade`."""

from __future__ import annotations

import json

from space42.core.paths import Paths
from space42.lib.fs import atomic_write, read_json_quarantine

SCHEMA = 1


def load(paths: Paths) -> dict[str, dict[str, str]]:
    data, _moved = read_json_quarantine(paths.lock_file)  # a corrupt lock is moved aside, then treated as empty
    tools = (data or {}).get("tools", {})
    if not isinstance(tools, dict):
        return {}
    return {tool: dict(versions) for tool, versions in tools.items() if isinstance(versions, dict)}


def _save(paths: Paths, tools: dict[str, dict[str, str]]) -> None:
    body = {"schema": SCHEMA, "tools": {name: dict(sorted(v.items())) for name, v in sorted(tools.items()) if v}}
    atomic_write(paths.lock_file, json.dumps(body, indent=2) + "\n")


def get(paths: Paths, tool: str) -> dict[str, str]:
    return load(paths).get(tool, {})


def update(paths: Paths, tool: str, versions: dict[str, str], keep: set[str]) -> bool:
    """Record resolved versions for ``tool``; drop packages not in ``keep``.
    Returns True if the file changed."""
    tools = load(paths)
    current = tools.get(tool, {})
    merged = {name: version for name, version in {**current, **versions}.items() if name in keep}
    if merged == current:
        return False
    tools[tool] = merged
    _save(paths, tools)
    return True


def prune(paths: Paths, tools_in_use: set[str]) -> bool:
    tools = load(paths)
    kept = {name: versions for name, versions in tools.items() if name in tools_in_use}
    if kept == tools:
        return False
    _save(paths, kept)
    return True


def forget(paths: Paths, tool: str) -> bool:
    tools = load(paths)
    if tool not in tools:
        return False
    del tools[tool]
    _save(paths, tools)
    return True

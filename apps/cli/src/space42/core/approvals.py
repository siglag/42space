"""Approval of script recipes, pinned to the sha256 of their exact content.

Stored in ~/.local/state/42space (persistent HOME, so one approval covers every
42 machine) but deliberately *outside* the git-synced env repo: a commit
pulled from a remote can never approve its own script."""

from __future__ import annotations

import json

from space42.core.machine import now
from space42.core.paths import Paths
from space42.lib.fs import atomic_write, sha256_text


def _file(paths: Paths):
    return paths.state_dir / "approvals.json"


def _copies(paths: Paths):
    return paths.state_dir / "approved"


def _load(paths: Paths) -> dict[str, dict[str, str]]:
    try:
        return json.loads(_file(paths).read_text())
    except (OSError, ValueError):
        return {}


def status(paths: Paths, name: str, content: str) -> str:
    """'approved', 'changed' (approved before, edited since) or 'new'."""
    record = _load(paths).get(name)
    if record is None:
        return "new"
    return "approved" if record.get("sha256") == sha256_text(content) else "changed"


def is_approved(paths: Paths, name: str, content: str) -> bool:
    return status(paths, name, content) == "approved"


def approved_content(paths: Paths, name: str) -> str | None:
    copy = _copies(paths) / f"{name}.sh"
    return copy.read_text() if copy.exists() else None


def approve(paths: Paths, name: str, content: str) -> None:
    data = _load(paths)
    data[name] = {"sha256": sha256_text(content), "approved_at": now()}
    atomic_write(_copies(paths) / f"{name}.sh", content, mode=0o600)
    atomic_write(_file(paths), json.dumps(data, indent=2, sort_keys=True) + "\n", mode=0o600)

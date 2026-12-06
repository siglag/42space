"""Detected changes waiting for the user's decision.

Scanners re-detect most candidates on every run (an unmanaged npm package is
found again until it is added), so the pending set is replaced by each scan.
Event-like candidates (an rc file line that appeared) are *sticky*: they stay
until reviewed. Ignored candidates are remembered forever by id."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from space42.core.machine import now
from space42.core.paths import Paths
from space42.lib.fs import atomic_write, read_json_quarantine, sha256_text


@dataclass
class Candidate:
    kind: str  # npm | uv | install | python | link | path | rc
    key: str  # unique within its kind
    summary: str
    action: dict[str, str] = field(default_factory=lambda: {"type": "none"})
    hint: str = ""
    sticky: bool = False

    @property
    def id(self) -> str:
        return sha256_text(f"{self.kind}\0{self.key}")[:8]

    @property
    def automatic(self) -> bool:
        return self.action.get("type", "none") != "none"


def _file(paths: Paths):
    return paths.state_dir / "inbox.json"


def load(paths: Paths) -> dict[str, Any]:
    """The inbox state. A corrupt file is moved aside (see read_json_quarantine) and replaced by an empty one."""
    data, _moved = read_json_quarantine(_file(paths), check=_valid_shape)
    data = data or {}
    data.setdefault("pending", {})
    data.setdefault("ignored", [])
    data.setdefault("last_scan", "")
    return data


def _valid_shape(data: dict[str, Any]) -> bool:
    return (isinstance(data.get("pending", {}), dict) and isinstance(data.get("ignored", []), list)
            and isinstance(data.get("last_scan", ""), str))


def save(paths: Paths, data: dict[str, Any]) -> None:
    atomic_write(_file(paths), json.dumps(data, indent=2, sort_keys=True) + "\n", mode=0o600)


KIND_ORDER = ("npm", "uv", "vscode", "repo", "python", "install", "script", "build", "rc", "link", "path")


_FIELDS = {f.name for f in fields(Candidate)}


def _candidate(item: Any) -> Candidate | None:
    """Rebuild a candidate from its saved form. Malformed entries (hand-edited or from another version) are skipped."""
    if not isinstance(item, dict):
        return None
    known = {key: value for key, value in item.items() if key in _FIELDS}
    try:
        candidate = Candidate(**known)
    except TypeError:  # a required field is missing
        return None
    if not all(isinstance(getattr(candidate, name), str) for name in ("kind", "key", "summary", "hint")):
        return None
    if not isinstance(candidate.action, dict):
        return None
    return candidate


def pending(paths: Paths) -> list[Candidate]:
    items = [c for c in (_candidate(item) for item in load(paths)["pending"].values()) if c]
    rank = {kind: index for index, kind in enumerate(KIND_ORDER)}
    return sorted(items, key=lambda c: (rank.get(c.kind, len(rank)), c.key.lower()))


def merge(paths: Paths, found: list[Candidate]) -> list[Candidate]:
    """Replace the pending set with this scan's findings (plus sticky ones).
    Returns the candidates that were not pending before."""
    data = load(paths)
    ignored = set(data["ignored"])
    previous = data["pending"]
    current = {cid: item for cid, item in previous.items() if isinstance(item, dict) and item.get("sticky")}
    for candidate in found:
        if candidate.id not in ignored:
            current[candidate.id] = asdict(candidate)
    data["pending"] = current
    data["last_scan"] = now()
    save(paths, data)
    return [c for c in (_candidate(item) for cid, item in current.items() if cid not in previous) if c]


def resolve(paths: Paths, candidate_id: str, ignore: bool = False) -> None:
    data = load(paths)
    data["pending"].pop(candidate_id, None)
    if ignore and candidate_id not in data["ignored"]:
        data["ignored"].append(candidate_id)
    save(paths, data)

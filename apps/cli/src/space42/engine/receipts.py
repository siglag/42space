"""Install receipts: what is installed on this machine, and from which recipe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from space42.core import machine
from space42.core.manifest import ToolSpec
from space42.core.paths import Paths


def receipt_path(paths: Paths, name: str) -> Path:
    return paths.receipts / f"{name}.json"


def read_receipt(paths: Paths, name: str) -> dict[str, Any] | None:
    return machine.read_json(receipt_path(paths, name))


def write_receipt(paths: Paths, spec: ToolSpec, prefix: Path, verify: str) -> None:
    machine.write_json(
        receipt_path(paths, spec.name),
        {
            "tool": spec.name,
            "version": spec.version,
            "strategy": spec.strategy,
            "recipe_hash": spec.recipe_hash,
            "path": str(prefix),
            "installed_at": machine.now(),
            "verify": verify,
            "spec": spec.data,  # lets a kept install be exposed exactly as it was installed
            "script_sha": spec.script_sha,
        },
    )

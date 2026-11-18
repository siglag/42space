"""Reconcile desired state (HOME manifest) with this machine (goinfre)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import machine, manifest, shellfiles, strategies
from .config import load_config, load_env
from .fsutil import (
    ChecksumError,
    LockBusy,
    OfflineError,
    atomic_symlink,
    atomic_write,
    download,
    file_lock,
    remove_path,
)
from .manifest import ToolSpec, render
from .paths import Paths

EXIT_OK, EXIT_ERROR, EXIT_PARTIAL, EXIT_OFFLINE = 0, 1, 10, 20


@dataclass
class Step:
    name: str
    action: str  # skip | install | repair | system | unsupported | failed | blocked | offline
    reason: str = ""
    prefix: Path | None = None
    error: str = ""


@dataclass
class Report:
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def count(self, *actions: str) -> int:
        return sum(1 for step in self.steps if step.action in actions)

    @property
    def failed(self) -> int:
        return self.count("failed", "blocked")

    @property
    def offline(self) -> int:
        return self.count("offline")

    def summary(self) -> dict[str, Any]:
        return {
            "at": machine.now(),
            "ok": self.count("skip", "install", "repair", "system"),
            "failed": self.failed,
            "offline": self.offline,
            "unsupported": self.count("unsupported"),
            "secs": round(self.seconds, 1),
        }


# ------------------------------------------------------------- receipts ----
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
        },
    )

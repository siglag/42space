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


# ------------------------------------------------------- system versions ----
VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def satisfies(found: str, constraint: str) -> bool:
    constraint = constraint.strip()
    match = re.match(r"^(>=|==|>|<=|<)?\s*(\d+(?:\.\d+)*)$", constraint)
    if not match:
        return False
    operator, wanted = match.group(1) or ">=", _version_tuple(match.group(2))
    have = _version_tuple(found)[: max(len(wanted), 1)] if operator == "==" else _version_tuple(found)
    return {
        ">=": have >= wanted,
        ">": have > wanted,
        "==": have == wanted,
        "<=": have <= wanted,
        "<": have < wanted,
    }[operator]


def system_version(env: strategies.RunEnv, spec: ToolSpec) -> str | None:
    command = spec.data.get("system_cmd")
    if not command:
        bins = spec.expose.get("bin", [])
        if not bins:
            return None
        command = [Path(bins[0]).name, "--version"]
    managed = str(env.paths.root)
    search = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not d.startswith(managed)]
    program = shutil.which(command[0], path=os.pathsep.join(search))
    if program is None:
        return None
    try:
        output = subprocess.run(
            [program, *command[1:]], check=False, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = VERSION_RE.search(output.stdout + output.stderr)
    return match.group(1) if match else None


# ---------------------------------------------------------------- verify ----
def verify(env: strategies.RunEnv, spec: ToolSpec, prefix: Path) -> None:
    strategy = strategies.get(spec)
    for name, path in strategy.bins(env, spec, prefix).items():
        if not os.access(path, os.X_OK):
            raise RuntimeError(f"expected executable missing: {name} ({path})")
    check = spec.data.get("verify")
    if not check or not check.get("run"):
        return
    context = env.context(spec) | {"prefix": str(prefix)}
    command = render(check["run"], context)
    try:
        output = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=60, env=env.subprocess_env(), stdin=subprocess.DEVNULL
        )
    except (OSError, subprocess.TimeoutExpired) as caught:
        raise RuntimeError(f"verify failed: {caught}") from caught
    expect = render(check.get("expect", ""), context)
    text = output.stdout + output.stderr
    if output.returncode != 0 or (expect and expect not in text):
        raise RuntimeError(f"verify failed: {' '.join(command)} -> {text.strip()[:200]!r}")

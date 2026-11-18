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


# --------------------------------------------------------------- planning ----
def plan(env: strategies.RunEnv, specs: dict[str, ToolSpec], order: list[str]) -> list[Step]:
    steps: list[Step] = []
    for name in order:
        spec = specs[name]
        strategy = strategies.get(spec)
        wanted_arch = spec.data.get("when", {}).get("arch")
        if wanted_arch and env.facts["arch"] not in (
            [wanted_arch] if isinstance(wanted_arch, str) else wanted_arch
        ):
            steps.append(Step(name, "unsupported", f"needs arch {wanted_arch}"))
            continue
        constraint = spec.data.get("prefer_system")
        if constraint:
            found = system_version(env, spec)
            if found and satisfies(found, constraint):
                steps.append(Step(name, "system", f"system has {found} ({constraint})"))
                continue
        prefix = strategy.prefix(env, spec)
        receipt = read_receipt(env.paths, name)
        if receipt and receipt.get("recipe_hash") == spec.recipe_hash:
            if strategy.check(env, spec, prefix):
                steps.append(Step(name, "skip", "up to date", prefix))
            else:
                steps.append(Step(name, "repair", "installed files missing", prefix))
        elif receipt:
            steps.append(Step(name, "install", "recipe changed", prefix))
        else:
            steps.append(Step(name, "install", "not installed", prefix))
    return steps


# -------------------------------------------------------------- executing ----
def _prefetch(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step], workers: int) -> dict[str, BaseException]:
    jobs: list[tuple[str, str, str | None]] = []
    errors: dict[str, BaseException] = {}
    for step in steps:
        if step.action not in ("install", "repair"):
            continue
        spec = specs[step.name]
        try:
            for url, checksum in strategies.get(spec).artifacts(env, spec):
                jobs.append((step.name, url, checksum))
        except Exception as caught:  # noqa: BLE001 - reported per tool
            errors[step.name] = caught
    if not jobs:
        return errors
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(download, url, env.paths.downloads, checksum): name for name, url, checksum in jobs}
        for future, name in futures.items():
            try:
                future.result()
            except Exception as caught:  # noqa: BLE001
                errors.setdefault(name, caught)
    return errors


def _apply_step(env: strategies.RunEnv, spec: ToolSpec, step: Step) -> None:
    strategy = strategies.get(spec)
    prefix = strategy.install(env, spec)
    try:
        verify(env, spec, prefix)
    except Exception:
        if spec.strategy in ("archive", "binary"):
            shutil.rmtree(prefix, ignore_errors=True)  # never activate a broken payload
        raise
    strategy.activate(env, spec, prefix)
    write_receipt(env.paths, spec, prefix, "ok")
    step.prefix = prefix


def _clean_tmp(paths: Paths) -> None:
    if paths.tmp.is_dir():
        for entry in paths.tmp.iterdir():
            remove_path(entry)


# --------------------------------------------------------------- exposing ----
def environment(paths: Paths, cfg: dict[str, Any], specs: dict[str, ToolSpec], steps: list[Step]) -> tuple[list[str], dict[str, str]]:
    context = paths.template_context()
    path_entries = [str(paths.bin)]
    variables: dict[str, str] = {}
    for policy in cfg.get("policies", {}).values():
        if policy.get("enabled", True):
            path_entries += render(policy.get("path", []), context)
            variables.update(render(policy.get("env", {}), context))
    active = {s.name for s in steps if s.action in ("skip", "install", "repair", "system")}
    for name, spec in specs.items():
        if name in active:
            expose = spec.expose
            path_entries += render(expose.get("path", []), context)
            variables.update(render(expose.get("env", {}), context))
    user_env = load_env(paths)
    path_entries += render(user_env["path"], context)
    variables.update({k: str(v) for k, v in render(user_env["vars"], context).items()})
    unique: list[str] = []
    for entry in path_entries:
        if entry not in unique:
            unique.append(entry)
    return unique, variables


def build_bin(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step], report: Report) -> None:
    paths = env.paths
    links: dict[str, Path] = {}
    owner: dict[str, str] = {}
    for step in steps:
        if step.action not in ("skip", "install", "repair") or step.prefix is None:
            continue
        spec = specs[step.name]
        for name, target in strategies.get(spec).bins(env, spec, step.prefix).items():
            if name in owner and owner[name] != step.name:
                report.warnings.append(f"{name}: provided by {owner[name]} and {step.name}; using {step.name}")
            links[name] = target
            owner[name] = step.name
    stamp = time.strftime("%Y%m%d%H%M%S")
    new_dir = Path(tempfile.mkdtemp(prefix=f"bin.{stamp}.", dir=paths.root))
    new_dir.chmod(0o755)
    for name, target in sorted(links.items()):
        os.symlink(target, new_dir / name)
    if paths.bin.exists() and not paths.bin.is_symlink():
        os.replace(paths.bin, paths.root / f"bin.legacy.{stamp}")
    atomic_symlink(new_dir.name, paths.bin)
    for old in paths.root.glob("bin.*"):
        if old != new_dir and not old.name.startswith("bin.legacy"):
            remove_path(old)


def apply_links(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step], report: Report) -> None:
    active = {s.name for s in steps if s.action in ("skip", "install", "repair")}
    root = str(env.paths.root)
    for name, spec in specs.items():
        if name not in active or "links" not in spec.data:
            continue
        context = env.context(spec)
        for home_path, target_template in spec.data["links"].items():
            link = env.paths.home / home_path.removeprefix("~/")
            target = Path(render(target_template, context))
            if spec.data.get("create_target"):
                target.mkdir(parents=True, exist_ok=True)
            if link.is_symlink():
                current = os.readlink(link)
                if current == str(target):
                    continue
                if not current.startswith(root) and not current.startswith(str(env.paths.goinfre_user)):
                    report.warnings.append(f"{link}: points to {current}; not replacing (owned by someone else)")
                    continue
            elif link.exists():
                report.warnings.append(f"{link}: exists and is not a symlink; left untouched")
                continue
            atomic_symlink(target, link)

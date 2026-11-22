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

from . import approvals, gitsync, lockfile, machine, manifest, shellfiles, strategies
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
    action: str  # skip | install | repair | system | unsupported | failed | blocked | offline | approval
    reason: str = ""
    prefix: Path | None = None
    error: str = ""
    kept: str = ""  # version still exposed because the new one could not be installed
    kept_spec: ToolSpec | None = None  # the recipe that produced the kept install

    @property
    def exposed(self) -> bool:
        return self.prefix is not None and (self.action in ("skip", "install", "repair") or bool(self.kept))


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
            "approval": self.count("approval"),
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
            "spec": spec.data,  # lets a kept install be exposed exactly as it was installed
            "script_sha": spec.script_sha,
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
        if spec.strategy == "script":
            content = (env.paths.repo / spec.data["script"]).read_text()
            if not approvals.is_approved(env.paths, name, content):
                steps.append(Step(name, "approval", f"run `42space recipe approve {name}`"))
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
        if spec.strategy in ("archive", "binary", "script"):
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
def spec_for(specs: dict[str, ToolSpec], step: Step) -> ToolSpec:
    """The recipe matching what is actually exposed for this step."""
    return step.kept_spec or specs[step.name]


def environment(paths: Paths, cfg: dict[str, Any], specs: dict[str, ToolSpec], steps: list[Step]) -> tuple[list[str], dict[str, str]]:
    context = paths.template_context()
    path_entries = [str(paths.bin)]
    variables: dict[str, str] = {}
    for policy in cfg.get("policies", {}).values():
        if policy.get("enabled", True):
            path_entries += render(policy.get("path", []), context)
            variables.update(render(policy.get("env", {}), context))
    for step in steps:
        if step.exposed or step.action == "system":
            expose = spec_for(specs, step).expose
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


def lazy_functions(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step]) -> dict[str, str]:
    """Shell functions that source a tool's script on first call (expose.lazy)."""
    functions: dict[str, str] = {}
    for step in steps:
        spec = spec_for(specs, step)
        lazy = spec.expose.get("lazy")
        if lazy and step.exposed:
            context = env.context(spec) | {"prefix": str(step.prefix)}
            functions.update(render(lazy, context))
    return functions


def build_bin(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step], report: Report) -> None:
    paths = env.paths
    links: dict[str, Path] = {}
    owner: dict[str, str] = {}
    for step in steps:
        if not step.exposed:
            continue
        spec = spec_for(specs, step)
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
    root = str(env.paths.root)
    for step in steps:
        spec = spec_for(specs, step)
        if not step.exposed or "links" not in spec.data:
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


def relocation_targets(env: strategies.RunEnv, specs: dict[str, ToolSpec]) -> list[str]:
    targets: list[str] = []
    for spec in specs.values():
        if spec.data.get("create_target") and "links" in spec.data:
            targets += [render(target, env.context(spec)) for target in spec.data["links"].values()]
    return sorted(set(targets))


# ------------------------------------------------------------------ entry ----
def run(
    paths: Paths,
    *,
    dry_run: bool = False,
    auto: bool = False,
    out: Callable[[str], None] = print,
) -> tuple[int, Report]:
    report = Report()
    started = time.monotonic()
    cfg = load_config(paths)
    if not paths.goinfre_available():
        out(f"error: {paths.goinfre_user} is missing or not writable; nothing can be installed here")
        return EXIT_ERROR, report
    paths.ensure_layout()
    generation = manifest.write_generation(paths)
    shellfiles.write_shell_files(paths, cfg)

    if auto and paths.last_auto.exists():
        age = time.time() - paths.last_auto.stat().st_mtime
        if age < cfg["restore"].get("retry_minutes", 10) * 60:
            return EXIT_OK, report

    try:
        with file_lock(paths.locks / "sync.lock", blocking=not auto):
            if auto:
                paths.last_auto.touch()
            code = _locked_run(paths, cfg, generation, report, dry_run, out)
    except LockBusy:
        out("another sync is already running")
        return EXIT_OK, report
    report.seconds = time.monotonic() - started
    if not dry_run:
        machine.write_marker(paths, manifest.compute_generation(paths), report.summary())
        if auto:
            _write_notice(paths, report)
    return code, report


def _write_notice(paths: Paths, report: Report) -> None:
    summary = report.summary()
    if report.failed:
        text = f"42space: sync finished with {summary['failed']} failure(s); run '42space status'"
    elif report.offline:
        text = f"42space: offline, {summary['offline']} tool(s) deferred; will retry"
    else:
        text = f"42space: environment ready ({summary['ok']} tools, {summary['secs']}s). Open a new shell to load it."
    waiting = [step.name for step in report.steps if step.action == "approval"]
    if waiting:
        text += f"\n42space: {len(waiting)} script recipe(s) need approval: 42space recipe approve {' '.join(waiting)}"
    atomic_write(paths.notice, text + "\n")


def _locked_run(paths: Paths, cfg: dict[str, Any], generation: str, report: Report, dry_run: bool, out: Callable[[str], None]) -> int:
    specs = manifest.load_specs(paths)
    order = manifest.topo_order(specs)
    env = strategies.RunEnv(paths=paths, facts=machine.facts(), log=lambda message: None)
    steps = plan(env, specs, order)
    report.steps = steps

    if dry_run:
        return EXIT_OK

    _clean_tmp(paths)
    download_errors = _prefetch(env, specs, steps, cfg["restore"].get("parallel_downloads", 4))
    failed: set[str] = set()
    for step in steps:
        spec = specs[step.name]
        broken = [r for r in spec.requires if r in failed]
        if broken and step.action in ("install", "repair", "skip"):
            step.action, step.error = "blocked", f"requires {', '.join(broken)}"
            failed.add(step.name)
            continue
        if step.action == "approval" and not _keep_previous(env, spec, step):
            failed.add(step.name)  # nothing usable yet: dependents wait for the approval too
        if step.action not in ("install", "repair"):
            if step.action == "skip" and step.prefix is not None:
                env.extra_path += _bin_dirs(env, spec, step.prefix)
            continue
        out(f"  {step.name}: {step.reason} → installing")
        try:
            if step.name in download_errors:
                raise download_errors[step.name]
            _apply_step(env, spec, step)
            env.extra_path += _bin_dirs(env, spec, step.prefix)
        except OfflineError as caught:
            step.action, step.error = "offline", str(caught)
        except (ChecksumError, RuntimeError, OSError, manifest.ManifestError) as caught:
            step.action, step.error = "failed", str(caught)
        if step.action in ("offline", "failed"):
            if _keep_previous(env, spec, step):
                env.extra_path += _bin_dirs(env, step.kept_spec, step.prefix)
            else:
                failed.add(step.name)

    if _record_lock(env, specs, steps):
        generation = manifest.write_generation(paths)  # the lock is part of the desired state
        if cfg["remote"].get("auto_commit", True):
            try:
                committed = gitsync.commit(paths, "42space: lock package versions")
            except RuntimeError as caught:  # never leave PATH half-built over a commit
                committed = False
                report.warnings.append(f"lock file saved but not committed: {caught}")
            if committed and cfg["remote"].get("auto_push") and gitsync.remote_url(paths):
                try:
                    gitsync.push(paths)
                except RuntimeError as caught:
                    report.warnings.append(f"lock file committed but not pushed: {caught}")
    paths_list, variables = environment(paths, cfg, specs, steps)
    build_bin(env, specs, steps, report)
    apply_links(env, specs, steps, report)
    shellfiles.write_targets(paths, relocation_targets(env, specs))
    atomic_write(paths.env_sh, shellfiles.render_env_sh(paths_list, variables, lazy_functions(env, specs, steps)))

    if report.failed:
        return EXIT_PARTIAL
    if report.offline:
        return EXIT_OFFLINE
    atomic_write(paths.applied, generation + "\n")
    return EXIT_OK


PACKAGE_STRATEGIES = tuple(manifest.PACKAGE_STRATEGIES)


def _record_lock(env: strategies.RunEnv, specs: dict[str, ToolSpec], steps: list[Step]) -> bool:
    """Write exact versions of package sets so other machines install the same ones."""
    package_sets = {name for name, spec in specs.items() if spec.strategy in PACKAGE_STRATEGIES}
    changed = lockfile.prune(env.paths, package_sets)
    for step in steps:
        if step.name in package_sets and step.exposed and not step.kept:
            spec = specs[step.name]
            versions = strategies.get(spec).resolved(env, spec, step.prefix)
            keep = {strategies._package_name(p) for p in spec.packages}
            changed |= lockfile.update(env.paths, spec.name, versions, keep)
    return changed


def _keep_previous(env: strategies.RunEnv, spec: ToolSpec, step: Step) -> bool:
    """Fall back to the last good install when the wanted one is unavailable,
    so a failed upgrade or an unapproved script edit never empties PATH."""
    receipt = read_receipt(env.paths, spec.name)
    if not receipt or not receipt.get("path"):
        return False
    previous = Path(receipt["path"])
    old = ToolSpec(receipt["spec"], script_sha=receipt.get("script_sha", "")) if "spec" in receipt else spec
    bins = strategies.get(old).bins(env, old, previous)
    if not previous.is_dir() or not all(os.access(path, os.X_OK) for path in bins.values()):
        return False
    step.prefix = previous
    step.kept_spec = old
    step.kept = receipt.get("version") or "previous install"
    return True


def _bin_dirs(env: strategies.RunEnv, spec: ToolSpec, prefix: Path | None) -> list[str]:
    if prefix is None:
        return []
    dirs = {str(path.parent) for path in strategies.get(spec).bins(env, spec, prefix).values()}
    return sorted(dirs)

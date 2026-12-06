"""Read-only diagnostics."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from space42.core import machine, manifest
from space42.core.config import load_config
from space42.core.manifest import package_name, render
from space42.core.paths import Paths
from space42.engine import strategies
from space42.integrations import git, vscode
from space42.integrations.shell import blocks_installed
from space42.maintenance.migration import plan_migration

OK, WARN, FAIL = "ok", "warn", "fail"


def home_usage(paths: Paths) -> tuple[int, int, float]:
    usage = shutil.disk_usage(paths.home)
    return usage.used, usage.total, usage.used * 100 / usage.total if usage.total else 0.0


def run(paths: Paths) -> list[tuple[str, str, str]]:
    checks: list[tuple[str, str, str]] = []
    add = checks.append

    if paths.goinfre_available():
        add((OK, "goinfre", str(paths.goinfre_user)))
    else:
        add((FAIL, "goinfre", f"{paths.goinfre_user} missing or not writable"))

    try:
        cfg = load_config(paths)
        specs = manifest.load_specs(paths)
        manifest.topo_order(specs)
        add((OK, "manifest", f"{len(specs)} tool(s) in {paths.tools_d}"))
    except (ValueError, manifest.ManifestError) as caught:
        add((FAIL, "manifest", str(caught)))
        cfg, specs = None, {}

    generation = manifest.compute_generation(paths)
    applied = machine.applied_generation(paths)
    if applied == generation:
        add((OK, "machine", f"{machine.hostname()} up to date"))
    elif applied:
        add((WARN, "machine", "behind the manifest; run `42space sync`"))
    else:
        add((WARN, "machine", "never synced on this machine; run `42space sync`"))

    if paths.launcher.exists():
        text = paths.launcher.read_text(errors="replace")
        if "42space launcher" in text:
            add((OK, "launcher", str(paths.launcher)))
        else:
            add((WARN, "launcher", f"{paths.launcher} is the old pip shim; run ./install.sh from the repo"))
    else:
        add((WARN, "launcher", f"{paths.launcher} not found"))

    installed = blocks_installed(paths)
    for file, present in installed.items():
        add((OK if present else WARN, "shell", f"{file.name}: {'integrated' if present else 'not integrated (42space shell install)'}"))

    migration = plan_migration(paths)
    if migration.move_state or migration.rc_changes:
        add((WARN, "v1 leftovers", "42space v1 state or rc lines found; run `42space migrate`"))

    path_dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    if str(paths.bin) in path_dirs and cfg is not None:
        context = paths.template_context()
        for name, policy in cfg.get("policies", {}).items():
            if not policy.get("enabled", True):
                continue
            for key, value in render(policy.get("env", {}), context).items():
                actual = os.environ.get(key)
                if actual is not None and actual != value:
                    add((WARN, "override", f"{key}={actual} (policy {name} wants {value}); set later in an rc file?"))
    npm_bins = [d for d in path_dirs if d.rstrip("/").endswith("npm-global/bin") and os.path.isdir(d)]
    if len(set(npm_bins)) > 1:
        add((WARN, "PATH", "multiple npm global bins: " + ", ".join(dict.fromkeys(npm_bins))))
    for directory in dict.fromkeys(path_dirs):
        try:
            mode = os.stat(directory).st_mode
        except OSError:
            continue
        if mode & (stat.S_IWGRP | stat.S_IWOTH) and not mode & stat.S_ISVTX:
            add((FAIL, "PATH", f"{directory} is group/world-writable"))

    for directory in (paths.home / ".local" / "bin", paths.home / "bin"):
        if directory.is_dir():
            for entry in sorted(directory.iterdir()):
                if entry.is_symlink() and not entry.exists():
                    add((WARN, "dangling", f"{entry} → {os.readlink(entry)}"))

    used, total, percent = home_usage(paths)
    limits = (cfg or {}).get("storage", {"home_warn_pct": 80, "home_block_pct": 95})
    level = FAIL if percent >= limits["home_block_pct"] else WARN if percent >= limits["home_warn_pct"] else OK
    add((level, "HOME", f"{percent:.0f}% used ({used / 2**30:.1f}G of {total / 2**30:.1f}G)"))

    for name in specs:
        receipt = machine.read_json(paths.receipts / f"{name}.json")
        if receipt is None:
            add((WARN, "tool", f"{name}: not installed on this machine"))
        elif not Path(receipt.get("path", "/nonexistent")).exists():
            add((FAIL, "tool", f"{name}: receipt exists but files are gone"))

    checks += vscode_checks(paths, specs)

    moved = sorted({f for d in (paths.repo, paths.state_dir) if d.is_dir() for f in d.glob("*.corrupt.*")})
    if moved:
        names = ", ".join(dict.fromkeys(f.name.split(".corrupt.")[0] for f in moved))
        add((WARN, "corrupt", f"unreadable file(s) moved aside, now ignored: {names}. Inspect, then delete the *.corrupt.* files"))

    remote = git.remote_url(paths)
    add((OK if remote else WARN, "remote", remote or "no git remote (42space remote set <url>)"))
    pending = git.summary(paths)
    if pending:
        add((WARN, "repo", f"{pending}; other machines do not see them yet (42space remote status)"))
    return checks


def vscode_checks(paths: Paths, specs: dict[str, manifest.ToolSpec]) -> list[tuple[str, str, str]]:
    """VS Code CLI on PATH and every profile the manifest targets exists."""

    spec = specs.get(vscode.SPEC_NAME)
    if spec is None or not spec.packages:
        return []
    checks: list[tuple[str, str, str]] = []
    cli = shutil.which("code") or shutil.which("codium")
    if cli:
        checks.append((OK, "vscode", f"{len(spec.packages)} extension(s), CLI {cli}"))
    else:
        checks.append((WARN, "vscode", "`code` is not on PATH; extensions cannot be installed until it is"))
    strategy = strategies.get(spec)
    wanted = {
        profile
        for extension in spec.packages
        for profile in vscode.target_profiles(strategy.options(spec, package_name(extension)))
        if profile
    }
    missing = sorted(wanted - set(vscode.profiles(paths.home)))
    if missing:
        detail = (f"profile(s) {', '.join(missing)} do not exist; create them in VS Code "
                  "(Manage › Profiles) or see `42space vscode profiles`")
        checks.append((FAIL, "vscode", detail))
    return checks

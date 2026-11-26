"""Helpers shared by commands."""

from __future__ import annotations

import os
import sys

from space42.cli.report import print_report
from space42.cli.ui import fail, hint, label, muted, success, warning
from space42.core import manifest
from space42.core.config import CONFIG_TEMPLATE, load_config
from space42.core.paths import Paths
from space42.engine import sync as syncmod
from space42.integrations import git, shell
from space42.lib.fs import atomic_write


def ensure_initialized(paths: Paths) -> None:
    paths.tools_d.mkdir(parents=True, exist_ok=True)
    if not paths.config_file.exists():
        atomic_write(paths.config_file, CONFIG_TEMPLATE)
    git.ensure_repo(paths)
    cfg = load_config(paths)
    shell.write_shell_files(paths, cfg)
    manifest.write_generation(paths)
    if paths.goinfre_available():
        paths.ensure_layout()


def record_change(paths: Paths, message: str) -> None:
    manifest.write_generation(paths)
    cfg = load_config(paths)
    if not cfg["remote"].get("auto_commit", True):
        return
    try:
        committed = git.commit(paths, message)
    except RuntimeError as caught:  # the change itself is already saved
        print(warning(f"saved, but not committed to {paths.repo}: {caught}"))
        hint("the next change made with 42space commits everything", sys.stdout)
        return
    if committed:
        print(muted(f"committed: {message}"))
        if cfg["remote"].get("auto_push") and git.remote_url(paths):
            try:
                git.push(paths)
                print(muted("pushed to remote"))
            except RuntimeError as caught:
                print(warning(f"push failed: {caught}"))


def run_sync(paths: Paths, *, dry_run=False, auto=False, quiet=False, verbose=True) -> int:
    say = (lambda message: None) if quiet else print
    if not paths.goinfre_available() and not quiet:
        fail(f"{paths.goinfre_user} is missing or not writable; nothing can be installed on this machine")
        hint("your manifest in HOME is kept; run `42space sync` on a machine where goinfre is available")
        return syncmod.EXIT_ERROR
    try:
        code, report = syncmod.run(paths, dry_run=dry_run, auto=auto, out=say)
    except manifest.ManifestError as caught:
        return fail(str(caught))
    if quiet:
        return code
    if dry_run:
        print(label("plan"))
        for step in report.steps:
            print(f"  {step.action:12} {step.name:16} {muted(step.reason)}")
        return code
    if report.steps:
        print_report(report, verbose)
    summary = report.summary()
    parts = [f"{summary['ok']} ok"]
    parts += [f"{summary[key]} {word}" for key, word in (("failed", "failed"), ("offline", "deferred")) if summary[key]]
    if summary["approval"]:
        parts.append(f"{summary['approval']} waiting for approval")
    print((success if code == 0 else warning)(", ".join(parts)) + muted(f" ({summary['secs']}s)"))
    if summary["failed"]:
        hint("the previous install stays on PATH where there was one; `42space doctor` helps diagnose", sys.stdout)
    elif summary["offline"]:
        hint("deferred tools need the network; they are retried at the next login or `42space sync`", sys.stdout)
    if code == 0 and str(paths.bin) not in os.environ.get("PATH", "").split(os.pathsep):
        print(muted("open a new shell to load the environment"))
    return code


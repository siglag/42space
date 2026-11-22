"""Helpers shared by commands."""

from __future__ import annotations

import os
import sys

from .. import gitsync, manifest, shellfiles
from .. import sync as syncmod
from ..config import CONFIG_TEMPLATE, load_config
from ..fsutil import atomic_write
from ..paths import Paths
from ..ui import fail, hint, label, muted, print_report, success, warning


def ensure_initialized(paths: Paths) -> None:
    paths.tools_d.mkdir(parents=True, exist_ok=True)
    if not paths.config_file.exists():
        atomic_write(paths.config_file, CONFIG_TEMPLATE)
    gitsync.ensure_repo(paths)
    cfg = load_config(paths)
    shellfiles.write_shell_files(paths, cfg)
    manifest.write_generation(paths)
    if paths.goinfre_available():
        paths.ensure_layout()


def record_change(paths: Paths, message: str) -> None:
    manifest.write_generation(paths)
    cfg = load_config(paths)
    if not cfg["remote"].get("auto_commit", True):
        return
    try:
        committed = gitsync.commit(paths, message)
    except RuntimeError as caught:  # e.g. no git identity: the change itself is already saved
        print(warning(f"saved, but not committed to {paths.repo}: {caught}"))
        hint("set `git config --global user.name/user.email`; the next change commits everything", sys.stdout)
        return
    if committed:
        print(muted(f"committed: {message}"))
        if cfg["remote"].get("auto_push") and gitsync.remote_url(paths):
            try:
                gitsync.push(paths)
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


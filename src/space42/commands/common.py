"""Helpers shared by commands."""

from __future__ import annotations

import os

from .. import gitsync, manifest, shellfiles
from .. import sync as syncmod
from ..config import CONFIG_TEMPLATE, load_config
from ..fsutil import atomic_write
from ..paths import Paths
from ..ui import fail, label, muted, print_report, success, warning


def ensure_initialized(paths: Paths) -> None:
    paths.tools_d.mkdir(parents=True, exist_ok=True)
    if not paths.config_file.exists():
        atomic_write(paths.config_file, CONFIG_TEMPLATE)
    gitsync.ensure_repo(paths)
    cfg = load_config(paths)
    shellfiles.write_shell_files(paths, cfg["restore"].get("on_login", "background"))
    manifest.write_generation(paths)
    if paths.goinfre_available():
        paths.ensure_layout()


def record_change(paths: Paths, message: str) -> None:
    manifest.write_generation(paths)
    cfg = load_config(paths)
    if cfg["remote"].get("auto_commit", True) and gitsync.commit(paths, message):
        print(muted(f"committed: {message}"))
        if cfg["remote"].get("auto_push") and gitsync.remote_url(paths):
            try:
                gitsync.push(paths)
                print(muted("pushed to remote"))
            except RuntimeError as caught:
                print(warning(f"push failed: {caught}"))


def run_sync(paths: Paths, *, dry_run=False, auto=False, quiet=False, verbose=True) -> int:
    say = (lambda message: None) if quiet else print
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
    line = f"{summary['ok']} ok, {summary['failed']} failed, {summary['offline']} deferred ({summary['secs']}s)"
    print((success if code == 0 else warning)(line))
    if code == 0 and str(paths.bin) not in os.environ.get("PATH", "").split(os.pathsep):
        print(muted("open a new shell to load the environment"))
    return code


"""scan and review: detect untracked changes, then decide what to do with each."""

from __future__ import annotations

import argparse
import json
import sys
import time

from .. import inbox, journal, manifest, scanners, vscode
from ..config import load_config
from ..fsutil import LockBusy, atomic_write, file_lock
from ..inbox import Candidate
from ..paths import Paths
from ..ui import label, muted, success, warning
from .common import ensure_initialized, record_change, run_sync


def schedule_next_scan(paths: Paths, hours: float) -> None:
    atomic_write(paths.shell_dir / "next_scan", f"{int(time.time() + hours * 3600)}\n")


def describe(action: dict[str, str]) -> str:
    if action.get("type") == "add":
        return " ".join(["42space add", action["target"], *action.get("flags", [])])
    if action.get("type") == "env_set":
        return f"42space env set {action['value']}"
    if action.get("type") == "vscode_adopt":
        return "move ~/.vscode/extensions to goinfre and track every extension"
    if action.get("type") == "add_url":
        return f"42space add {action['name']}@{action['version']} --url {action['url']}"
    return ""


def _notify(paths: Paths, message: str) -> None:
    if paths.goinfre_available():
        existing = paths.notice.read_text() if paths.notice.exists() else ""
        atomic_write(paths.notice, existing + message + "\n")


def cmd_scan(paths: Paths, args) -> int:
    ensure_initialized(paths)
    cfg = load_config(paths)
    try:
        with file_lock(paths.state_dir / "scan.lock", blocking=not args.background):
            schedule_next_scan(paths, cfg["observe"].get("scan_interval_h", 6))
            found, errors = scanners.run_all(paths, manifest.load_specs(paths))
            new = inbox.merge(paths, found)
    except LockBusy:
        return 0
    if args.background:
        if new:
            _notify(paths, f"42space: {len(new)} new untracked change(s) found; run '42space review'")
        return 0
    total = len(inbox.pending(paths))
    for error in errors:
        print(warning(f"scanner {error}"))
    if not total:
        print(success("nothing untracked found"))
        return 0
    print(f"{total} candidate(s) to review ({len(new)} new); run {label('42space review')}")
    return 0


def _print(candidate: Candidate, prefix: str = "") -> None:
    print(f"{prefix}{candidate.summary} {muted('[' + candidate.id + ']')}")
    if candidate.automatic:
        print(f"    → {describe(candidate.action)}")
    if candidate.hint:
        print(muted(f"    {candidate.hint}"))


def _add_args(*argv: str) -> argparse.Namespace:
    """Arguments for `42space add`, with every option at its command-line default."""
    from ..cli import build_parser

    return build_parser().parse_args(["add", *argv, "--no-sync"])


def _apply(paths: Paths, action: dict[str, str]) -> bool:
    from .environment import cmd_env
    from .tools import cmd_add

    if action["type"] == "add":
        return cmd_add(paths, _add_args(action["target"], *action.get("flags", []))) == 0
    if action["type"] == "vscode_adopt":
        try:
            adopted = vscode.adopt(paths)
        except (RuntimeError, OSError) as caught:
            print(warning(f"    {caught}"))
            return False
        record_change(paths, f"42space: adopt {len(adopted)} vscode extensions")
        return True
    if action["type"] == "add_url":
        archive = bool(journal.ARCHIVE.search(action["url"]))
        extra = [] if archive else ["--binary"]
        args = _add_args(f"{action['name']}@{action['version']}", "--url", action["url"], *extra)
        return cmd_add(paths, args) == 0
    if action["type"] == "env_set":
        return cmd_env(paths, argparse.Namespace(action="set", value=action["value"])) == 0
    return False


def cmd_review(paths: Paths, args) -> int:
    items = inbox.pending(paths)
    if not items:
        print("nothing to review (run `42space scan` to look again)")
        return 0
    interactive = sys.stdin.isatty() and not args.list and not args.yes
    if not interactive and not args.yes:
        for candidate in items:
            _print(candidate, "• ")
        return 0

    accepted: set[str] = set()
    changed = False
    for index, candidate in enumerate(items, 1):
        key = json.dumps(candidate.action, sort_keys=True)
        if candidate.automatic and key in accepted:
            inbox.resolve(paths, candidate.id)  # same fix as an earlier candidate
            continue
        if args.yes:
            answer = "a" if candidate.automatic else "s"
        else:
            print()
            _print(candidate, f"[{index}/{len(items)}] ")
            options = "[a]ccept " if candidate.automatic else "[d]one by hand "
            answer = input(f"  {options}[i]gnore forever, [s]kip, [q]uit? ").strip().lower()[:1]
        if answer == "q":
            break
        if answer == "a" and candidate.automatic:
            if _apply(paths, candidate.action):
                inbox.resolve(paths, candidate.id)
                accepted.add(key)
                changed = True
        elif answer == "d":
            inbox.resolve(paths, candidate.id)
        elif answer == "i":
            inbox.resolve(paths, candidate.id, ignore=True)
    if changed and paths.goinfre_available():
        return run_sync(paths, verbose=False)
    return 0

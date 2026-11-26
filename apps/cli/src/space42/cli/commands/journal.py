"""journal: inspect or clear the recorded install-like commands."""

from __future__ import annotations

import time

from space42.cli.ui import fail, muted, success
from space42.core.paths import Paths
from space42.integrations.shell import journal


def cmd_journal(paths: Paths, args) -> int:
    if args.action == "clear":
        journal.clear(paths)
        print(success("journal cleared"))
        return 0
    if args.n < 1:
        return fail("-n must be at least 1")
    journal.ingest(paths)
    entries = journal.entries(paths)[-args.n:]
    if not entries:
        print("journal is empty (install-like commands appear here once the shell hook sees them)")
        return 0
    for entry in entries:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.t)) if entry.t else "?"
        status = "" if entry.exit == 0 else f" (exit {entry.exit})"
        print(f"{muted(when)} {entry.cmd}{muted(status)}")
        print(muted(f"                 in {entry.cwd}"))
    return 0

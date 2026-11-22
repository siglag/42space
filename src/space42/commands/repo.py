"""log and remote status: what the env repo (~/.config/42space) holds and has not shared yet."""

from __future__ import annotations

from .. import gitsync
from ..paths import Paths
from ..ui import fail, label, muted, warning


def cmd_log(paths: Paths, args) -> int:
    if not gitsync.available():
        return fail("git is not installed")
    if args.n < 0:
        return fail("-n must be 0 (everything) or more")
    commits = gitsync.history(paths, args.n, args.patch)
    if not commits:
        print(f"no commits yet in {paths.repo}")
        return 0
    pending = set(gitsync.unpushed(paths) or [])
    for commit in commits:
        mark = warning("↑") if commit["sha"] in pending else " "
        when = " " * max(0, 14 - len(commit["when"])) + muted(commit["when"])
        print(f"{mark} {label(commit['sha'])} {when}  {commit['subject']}")
        if args.patch and commit["patch"]:
            print(muted("    " + commit["patch"].replace("\n", "\n    ")))
    if pending:
        print(muted(f"\n↑ {len(pending)} not pushed yet: 42space remote push"))
    return 0

"""log and remote status: what the env repo (~/.config/42space) holds and has not shared yet."""

from __future__ import annotations

import sys

from .. import gitsync
from ..paths import Paths
from ..ui import fail, hint, label, muted, success, warning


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


def remote_status(paths: Paths) -> int:
    """Remote, settings, commits not pushed and files not committed."""
    from ..config import load_config

    remote = load_config(paths)["remote"]
    url = gitsync.remote_url(paths)
    on_off = {True: success("on"), False: muted("off")}
    print(f"{'repo':12} {paths.repo}")
    print(f"{'remote':12} {url or warning('none (42space remote set <git-url>)')}")
    print(f"{'auto-commit':12} {on_off[bool(remote.get('auto_commit', True))]}")
    print(f"{'auto-push':12} {on_off[bool(remote.get('auto_push', False))]}")
    pending = gitsync.unpushed(paths)
    if pending:
        print()
        print(label(f"{len(pending)} commit(s) not pushed"))
        shown = {c["sha"]: c for c in gitsync.history(paths, len(pending))}
        for sha in pending[:10]:
            print(f"  {warning('↑')} {sha} {shown.get(sha, {}).get('subject', '')}")
        if len(pending) > 10:
            print(muted(f"  … and {len(pending) - 10} more (42space log)"))
    changes = gitsync.uncommitted(paths)
    if changes:
        print()
        print(label(f"{len(changes)} file(s) not committed"))
        for line in changes:
            print(f"  {warning(line[:2].strip() or '?'):>2} {line[3:]}")
    print()
    if not pending and not changes:
        print(success("everything is committed" + (" and pushed" if url else "")))
    if changes:
        hint("the next change made with 42space commits them too", sys.stdout)
    if pending:
        hint("send them with `42space remote push`", sys.stdout)
    return 0


def remote_toggle(paths: Paths, setting: str, value: str | None) -> int:
    """Show or switch auto_commit / auto_push in config.toml."""
    from ..config import load_config, set_value

    key = setting.replace("-", "_")
    current = bool(load_config(paths)["remote"].get(key, key == "auto_commit"))
    if value is None:
        print(f"{setting}: {'on' if current else 'off'}")
        return 0
    wanted = {"on": True, "true": True, "yes": True, "off": False, "false": False, "no": False}.get(value.lower())
    if wanted is None:
        return fail(f"usage: 42space remote {setting} on|off")
    if key == "auto_push" and wanted and not gitsync.remote_url(paths):
        return fail("no remote to push to; run `42space remote set <git-url>` first")
    if not set_value(paths, "remote", key, wanted):
        print(f"{setting} is already {value.lower()}")
        return 0
    state = "on" if wanted else "off"
    print(f"{success(setting + ' ' + state)} {muted('(saved in config.toml; applies on every machine)')}")
    if gitsync.commit(paths, f"42space: turn {setting} {state}"):  # even with auto-commit off: record the switch
        print(muted(f"committed: 42space: turn {setting} {state}"))
    if key == "auto_push" and wanted:
        pending = gitsync.unpushed(paths) or []
        if pending:
            hint(f"{len(pending)} earlier commit(s) are not pushed yet; send them with `42space remote push`",
                 sys.stdout)
    if key == "auto_commit" and not wanted:
        hint("changes stay uncommitted until you commit them; `42space remote status` lists them", sys.stdout)
    return 0

"""shell, migrate, remote, enable, disable."""

from __future__ import annotations

import sys

from .. import gitsync, legacy, manifest, shellfiles
from ..paths import Paths
from ..ui import fail, label, muted, success
from .common import ensure_initialized
from .repo import remote_status, remote_toggle


def cmd_shell(paths: Paths, args) -> int:
    if args.action == "status":
        for file, present in shellfiles.blocks_installed(paths).items():
            print(f"{file}: {'integrated' if present else 'not integrated'}")
        return 0
    if args.action == "uninstall":
        changed = shellfiles.remove_blocks(paths)
        for file in changed:
            print(f"{success('removed')} 42space block from {file}")
        if not changed:
            print("no 42space block found")
        return 0
    ensure_initialized(paths)
    changes = shellfiles.install_blocks(paths, dry_run=args.dry_run)
    for file, text in changes:
        print(text)
        print(f"{'would update' if args.dry_run else success('updated')} {file} {muted('(backup in ~/.local/state/42space/backups)')}")
    if not changes:
        print("shell integration already installed")
    elif not args.dry_run:
        print(muted("open a new terminal to activate"))
    return 0


def cmd_migrate(paths: Paths, args) -> int:
    plan = legacy.plan_migration(paths)
    text = legacy.render_plan(plan)
    if text:
        print(label("migration"))
        print(text)
        if not args.yes and not args.dry_run:
            if not sys.stdin.isatty():
                return fail("re-run with --yes to apply (no terminal to confirm)")
            if input("apply these changes? [y/N] ").strip().lower() not in ("y", "yes"):
                print("nothing changed")
                return 1
        if not args.dry_run:
            legacy.apply_migration(paths, plan)
            print(success("v1 setup migrated"))
    else:
        print("no 42space v1 leftovers found")
    if not args.dry_run:
        ensure_initialized(paths)
        for file, _ in shellfiles.install_blocks(paths):
            print(f"{success('integrated')} {file}")
    if plan.suggestions:
        print()
        print(label("suggestions (not applied; act on the ones you agree with)"))
        for suggestion in plan.suggestions:
            print(f"  • {suggestion}")
    return 0


def cmd_remote(paths: Paths, args) -> int:
    ensure_initialized(paths)
    if not gitsync.available():
        return fail("git is not installed")
    try:
        if args.action in ("auto-commit", "auto-push"):
            return remote_toggle(paths, args.action, args.value)
        if args.action == "set":
            if not args.value:
                return fail("usage: 42space remote set <git-url>")
            gitsync.set_remote(paths, args.value)
            gitsync.commit(paths, "42space: snapshot")
            print(f"{success('remote set')} {args.value} {muted('(run `42space remote push`)')}")
        elif args.action == "push":
            gitsync.push(paths)
            print(success("pushed"))
        elif args.action == "pull":
            gitsync.pull(paths)
            manifest.write_generation(paths)
            print(success("pulled") + muted(" (run `42space sync` to apply)"))
        elif args.action == "status":
            return remote_status(paths)
        else:
            print(gitsync.remote_url(paths) or "no remote configured")
    except RuntimeError as caught:
        return fail(str(caught))
    return 0


def cmd_enable(paths: Paths, args) -> int:
    args.dry_run = False
    args.action = "install"
    return cmd_shell(paths, args)


def cmd_disable(paths: Paths, args) -> int:
    changed = shellfiles.remove_blocks(paths)
    print(success("42space disabled") if changed else "shell integration was not installed")
    print(muted(f"tools, caches and {paths.repo} were left untouched"))
    return 0


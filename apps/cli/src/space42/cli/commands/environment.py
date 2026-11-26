"""env and path."""

from __future__ import annotations

import re

from space42.cli.commands.common import ensure_initialized, record_change, run_sync
from space42.cli.ui import fail, muted
from space42.core.config import load_env, save_env
from space42.core.paths import Paths


def cmd_env(paths: Paths, args) -> int:
    ensure_initialized(paths)
    data = load_env(paths)
    if args.action == "list":
        for key, value in data["vars"].items():
            print(f"{key}={value}")
        for entry in data["path"]:
            print(f"PATH+={entry}")
        if not data["vars"] and not data["path"]:
            print(muted("no managed variables yet: 42space env set KEY=VALUE"))
        return 0
    if args.action == "set":
        if not args.value or "=" not in args.value:
            return fail("usage: 42space env set KEY=VALUE")
        key, value = args.value.split("=", 1)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key) or key == "PATH":
            return fail(f"invalid variable name {key!r} (use `42space path add` for PATH)")
        data["vars"][key] = paths.templated(value)
    else:
        if not args.value:
            return fail("usage: 42space env unset KEY")
        if args.value not in data["vars"]:
            known = ", ".join(sorted(data["vars"])) or "none"
            return fail(f"{args.value} is not a managed variable (managed: {known})")
        del data["vars"][args.value]
    save_env(paths, data)
    record_change(paths, f"42space: env {args.action} {args.value.split('=')[0]}")
    return run_sync(paths, quiet=True) if paths.goinfre_available() else 0


def cmd_path(paths: Paths, args) -> int:
    ensure_initialized(paths)
    data = load_env(paths)
    if args.action == "list":
        for entry in data["path"]:
            print(entry)
        if not data["path"]:
            print(muted("no managed PATH entries yet: 42space path add <dir>"))
        return 0
    if not args.dir:
        return fail(f"usage: 42space path {args.action} <dir>")
    entry = paths.templated(args.dir)
    if args.action == "add":
        if entry not in data["path"]:
            data["path"].append(entry)
    elif entry in data["path"]:
        data["path"].remove(entry)
    else:
        return fail(f"{entry} is not a managed PATH entry (see `42space path list`)")
    save_env(paths, data)
    record_change(paths, f"42space: path {args.action} {entry}")
    return run_sync(paths, quiet=True) if paths.goinfre_available() else 0


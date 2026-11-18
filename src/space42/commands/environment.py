"""env and path."""

from __future__ import annotations

import re

from ..config import load_env, save_env
from ..paths import Paths
from ..ui import fail
from .common import ensure_initialized, record_change, run_sync


def cmd_env(paths: Paths, args) -> int:
    ensure_initialized(paths)
    data = load_env(paths)
    if args.action == "list":
        for key, value in data["vars"].items():
            print(f"{key}={value}")
        for entry in data["path"]:
            print(f"PATH+={entry}")
        return 0
    if args.action == "set":
        if not args.value or "=" not in args.value:
            return fail("usage: 42space env set KEY=VALUE")
        key, value = args.value.split("=", 1)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key) or key == "PATH":
            return fail(f"invalid variable name {key!r} (use `42space path add` for PATH)")
        data["vars"][key] = value.replace(str(paths.root), "{root}")
    else:
        if not args.value or args.value not in data["vars"]:
            return fail(f"{args.value} is not managed")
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
        return 0
    if not args.dir:
        return fail(f"usage: 42space path {args.action} <dir>")
    entry = args.dir.replace(str(paths.root), "{root}").replace(str(paths.home), "{home}")
    if args.action == "add":
        if entry not in data["path"]:
            data["path"].append(entry)
    elif entry in data["path"]:
        data["path"].remove(entry)
    else:
        return fail(f"{entry} is not managed")
    save_env(paths, data)
    record_change(paths, f"42space: path {args.action} {entry}")
    return run_sync(paths, quiet=True) if paths.goinfre_available() else 0


"""recipe: write, inspect and approve script recipes."""

from __future__ import annotations

import sys
import time

from space42.cli.commands.common import ensure_initialized, record_change, run_sync
from space42.cli.ui import fail, label, muted, success, warning
from space42.core import approvals, manifest
from space42.core.manifest import FORBIDDEN, NAME_RE
from space42.core.paths import Paths
from space42.integrations.shell import diff, journal
from space42.lib.fs import atomic_write

TEMPLATE = """\
#!/bin/sh
# 42space script recipe for {name}. Runs with `sh -e` in an empty scratch directory.
#   $PREFIX   install everything here (bin/ is exposed on PATH)
#   $VERSION  the version from tools.d/{name}.toml ({version})
#   $WORK     scratch directory, deleted afterwards
#   $CACHE    machine-local cache directory
# It only runs after `42space recipe approve {name}`; every edit needs a new approval.
#
# Example:
#   curl -fsSL "https://example.com/{name}-$VERSION-linux-x64.tar.gz" -o "$WORK/{name}.tgz"
#   tar -xzf "$WORK/{name}.tgz" -C "$PREFIX" --strip-components=1
{observed}
echo "edit $0 before approving it" >&2
exit 1
"""


def _script_path(paths: Paths, name: str):
    return paths.repo / "scripts" / f"{name}.sh"


def _observed(paths: Paths, name: str) -> str:
    journal.ingest(paths)
    matches = [e for e in journal.entries(paths) if name.lower() in e.cmd.lower()][-8:]
    if not matches:
        return ""
    lines = ["#", "# Commands the journal saw (for reference; NOT executed):"]
    for entry in matches:
        when = time.strftime("%Y-%m-%d", time.localtime(entry.t)) if entry.t else "?"
        lines += [f"#   [{when}] in {entry.cwd}", f"#     {entry.cmd}"]
    return "\n".join(lines)


def _new(paths: Paths, args) -> int:
    name = args.name
    if not NAME_RE.match(name):
        return fail(f"invalid name {name!r}")
    if not args.version:
        return fail("--version is required")
    if manifest.spec_file(paths, name).exists():
        return fail(f"{name} is already managed ({manifest.spec_file(paths, name)})")
    script = _script_path(paths, name)
    if not script.exists():
        observed = _observed(paths, name)
        atomic_write(script, TEMPLATE.format(name=name, version=args.version, observed=observed), mode=0o644)
    expose = {"bin": args.bin} if args.bin else {"bin_dirs": ["bin"]}
    manifest.save_spec(paths, {"name": name, "kind": "cli", "version": args.version, "strategy": "script",
                               "script": f"scripts/{name}.sh", "expose": expose})
    print(f"{success('created')} {script}")
    print(f"edit it, then run {label(f'42space recipe approve {name}')}")
    record_change(paths, f"42space: add script recipe {name}")
    return 0


def _show(paths: Paths, args) -> int:
    script = _script_path(paths, args.name)
    if not script.exists():
        return fail(f"no script recipe named {args.name}")
    content = script.read_text()
    print(content, end="" if content.endswith("\n") else "\n")
    state = approvals.status(paths, args.name, content)
    print(muted(f"--- {state}"))
    return 0


def _approve(paths: Paths, args) -> int:
    script = _script_path(paths, args.name)
    if not script.exists():
        return fail(f"no script recipe named {args.name}")
    content = script.read_text()
    if approvals.is_approved(paths, args.name, content):
        print(f"{args.name} is already approved")
        return 0
    for number, line in enumerate(content.splitlines(), 1):
        if not line.lstrip().startswith("#") and FORBIDDEN.search(line):
            return fail(f"line {number} escalates privileges; 42space never runs sudo/su/pkexec")
    previous = approvals.approved_content(paths, args.name)
    print(label(f"review {script}"))
    print(diff(previous, content, str(script)) if previous else content)
    if not args.yes:
        if not sys.stdin.isatty():
            return fail("re-run with --yes to approve without a terminal")
        if input("approve and run this script? [y/N] ").strip().lower() not in ("y", "yes"):
            print("not approved")
            return 1
    approvals.approve(paths, args.name, content)
    print(success(f"approved {args.name}") + muted(" (stored outside the env repo; valid on every machine)"))
    record_change(paths, f"42space: update script recipe {args.name}")  # the reviewed script goes to the repo
    return run_sync(paths, verbose=False) if paths.goinfre_available() else 0


def _list(paths: Paths, args) -> int:
    specs = {n: s for n, s in manifest.load_specs(paths).items() if s.strategy == "script"}
    if not specs:
        print("no script recipes (create one with `42space recipe new <name> --version <v>`)")
        return 0
    for name, spec in specs.items():
        state = approvals.status(paths, name, (paths.repo / spec.data["script"]).read_text())
        shown = success(state) if state == "approved" else warning(state)
        print(f"  {name:16} {spec.version:12} {shown}")
    return 0


def cmd_recipe(paths: Paths, args) -> int:
    ensure_initialized(paths)
    if args.action != "list" and not args.name:
        return fail(f"usage: 42space recipe {args.action} <name>")
    return {"new": _new, "show": _show, "approve": _approve, "list": _list}[args.action](paths, args)

"""42space command line interface."""

from __future__ import annotations

import argparse
import sys

from . import __version__, shellfiles
from .commands.environment import cmd_env, cmd_path
from .commands.journal import cmd_journal
from .commands.recipe import cmd_recipe
from .commands.review import cmd_review, cmd_scan
from .commands.setup import cmd_disable, cmd_enable, cmd_migrate, cmd_remote, cmd_shell
from .commands.state import cmd_doctor, cmd_init, cmd_status, cmd_sync
from .commands.storage import cmd_quota, cmd_relocate
from .commands.tools import cmd_add, cmd_gc, cmd_remove
from .commands.upgrade import cmd_rollback, cmd_upgrade
from .commands.vscode import cmd_vscode
from .paths import Paths
from .ui import fail


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="42space", description="Portable development environment for 42 machines.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--completion", choices=("bash", "zsh"), help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    helps = shellfiles.COMMANDS

    p = sub.add_parser("sync", help=helps["sync"])
    p.add_argument("--dry-run", action="store_true", help="show the plan only")
    p.add_argument("--auto", action="store_true", help="non-interactive (used at login)")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="also list up-to-date tools")

    sub.add_parser("status", help=helps["status"])
    sub.add_parser("doctor", help=helps["doctor"])
    sub.add_parser("init", help=helps["init"])
    sub.add_parser("enable", help=helps["enable"])
    sub.add_parser("disable", help=helps["disable"])

    p = sub.add_parser("add", help=helps["add"])
    p.add_argument("tool", help="name@version | npm:<pkg> | uv:<pkg> | vscode:<ext-id> | python@X.Y")
    p.add_argument("--url", help="download url for a custom tool (archive or binary)")
    p.add_argument("--binary", action="store_true", help="url is a single executable, not an archive")
    p.add_argument("--strip", type=int, default=1, help="leading archive path components to drop (default 1)")
    p.add_argument("--bin", action="append", help="executable path inside the archive (repeatable)")
    p.add_argument("--sha256", help="expected checksum (otherwise verified upstream or pinned on first use)")
    p.add_argument("--prefer-system", metavar="CONSTRAINT", help="skip install if the system has e.g. '>=22'")
    p.add_argument("--pre-release", action="store_true", help="VS Code: follow the extension's pre-release channel")
    p.add_argument("--stable", action="store_true", help="VS Code: switch the extension back to stable releases")
    p.add_argument("--profile", action="append", metavar="NAME",
                   help="VS Code: install into this profile (repeatable; 'Default' is the default profile)")
    p.add_argument("--no-sync", action="store_true", help="only record, do not install now")

    p = sub.add_parser("scan", help=helps["scan"])
    p.add_argument("--background", action="store_true", help=argparse.SUPPRESS)

    p = sub.add_parser("review", help=helps["review"])
    p.add_argument("--list", action="store_true", help="only list candidates")
    p.add_argument("--yes", action="store_true", help="accept every candidate that has an automatic fix")

    p = sub.add_parser("journal", help=helps["journal"])
    p.add_argument("action", nargs="?", choices=("show", "clear"), default="show")
    p.add_argument("-n", type=int, default=30, help="entries to show (default 30)")

    p = sub.add_parser("recipe", help=helps["recipe"])
    p.add_argument("action", choices=("new", "show", "approve", "list"))
    p.add_argument("name", nargs="?")
    p.add_argument("--version", help="tool version (recipe new)")
    p.add_argument("--bin", action="append", help="executable path under $PREFIX (recipe new; default: bin/*)")
    p.add_argument("--yes", action="store_true", help="approve without asking (recipe approve)")

    p = sub.add_parser("quota", help=helps["quota"])
    p.add_argument("--top", type=int, default=0, metavar="N", help="also list the N largest HOME entries")

    p = sub.add_parser("relocate", help=helps["relocate"])
    p.add_argument("path", help="directory inside HOME")
    p.add_argument("--class", dest="kind", required=True, choices=("cache", "data"))
    p.add_argument("--accept-loss", action="store_true", help="required for --class data")
    p.add_argument("--drop", action="store_true", help="delete cache contents instead of moving them")

    p = sub.add_parser("upgrade", help=helps["upgrade"])
    p.add_argument("tools", nargs="*", help="default: every catalog tool and package set")
    p.add_argument("--to", metavar="VERSION", help="exact version (one tool)")

    p = sub.add_parser("rollback", help=helps["rollback"])
    p.add_argument("tool")

    p = sub.add_parser("remove", help=helps["remove"])
    p.add_argument("tool")
    p.add_argument("--profile", action="append", metavar="NAME",
                   help="VS Code: only take the extension out of this profile (repeatable)")

    p = sub.add_parser("gc", help=helps["gc"])
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("vscode", help=helps["vscode"])
    p.add_argument("action", nargs="?", choices=("list", "profiles"), default="list")

    p = sub.add_parser("env", help=helps["env"])
    p.add_argument("action", choices=("set", "unset", "list"))
    p.add_argument("value", nargs="?")

    p = sub.add_parser("path", help=helps["path"])
    p.add_argument("action", choices=("add", "remove", "list"))
    p.add_argument("dir", nargs="?")

    p = sub.add_parser("shell", help=helps["shell"])
    p.add_argument("action", choices=("install", "uninstall", "status"))
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("migrate", help=helps["migrate"])
    p.add_argument("--yes", action="store_true", help="apply without asking")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("remote", help=helps["remote"])
    p.add_argument("action", choices=("set", "show", "push", "pull"))
    p.add_argument("url", nargs="?")
    return parser



HANDLERS = {
    "init": cmd_init,
    "sync": cmd_sync,
    "status": cmd_status,
    "doctor": cmd_doctor,
    "add": cmd_add,
    "remove": cmd_remove,
    "upgrade": cmd_upgrade,
    "rollback": cmd_rollback,
    "quota": cmd_quota,
    "relocate": cmd_relocate,
    "scan": cmd_scan,
    "review": cmd_review,
    "journal": cmd_journal,
    "recipe": cmd_recipe,
    "gc": cmd_gc,
    "vscode": cmd_vscode,
    "env": cmd_env,
    "path": cmd_path,
    "shell": cmd_shell,
    "migrate": cmd_migrate,
    "remote": cmd_remote,
    "enable": cmd_enable,
    "disable": cmd_disable,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.completion:  # kept for the v1 `eval "$(42space --completion zsh)"` rc line
        print(shellfiles.completion_zsh() if args.completion == "zsh" else shellfiles.completion_bash(), end="")
        return 0
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.detect()
    try:
        return HANDLERS[args.command](paths, args)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except (ValueError, OSError) as caught:
        return fail(str(caught))



if __name__ == "__main__":
    raise SystemExit(main())

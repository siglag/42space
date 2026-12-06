"""Entry point: dispatch a command and turn unexpected errors into one-line messages."""

from __future__ import annotations

import os
import sys

from space42.cli import tui
from space42.cli.commands.clean import cmd_clean
from space42.cli.commands.environment import cmd_env, cmd_path
from space42.cli.commands.journal import cmd_journal
from space42.cli.commands.recipe import cmd_recipe
from space42.cli.commands.repo import cmd_log
from space42.cli.commands.repos import cmd_repos
from space42.cli.commands.review import cmd_review, cmd_scan
from space42.cli.commands.setup import cmd_disable, cmd_enable, cmd_migrate, cmd_remote, cmd_shell
from space42.cli.commands.state import cmd_doctor, cmd_init, cmd_status, cmd_sync
from space42.cli.commands.storage import cmd_quota, cmd_relocate
from space42.cli.commands.tools import cmd_add, cmd_gc, cmd_remove
from space42.cli.commands.upgrade import cmd_rollback, cmd_upgrade
from space42.cli.commands.vscode import cmd_vscode
from space42.cli.parser import build_parser
from space42.cli.ui import fail, hint, muted
from space42.core.paths import Paths
from space42.integrations import shell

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
    "clean": cmd_clean,
    "vscode": cmd_vscode,
    "repos": cmd_repos,
    "env": cmd_env,
    "path": cmd_path,
    "shell": cmd_shell,
    "migrate": cmd_migrate,
    "remote": cmd_remote,
    "log": cmd_log,
    "enable": cmd_enable,
    "disable": cmd_disable,
}


def cmd_tui(paths: Paths, args) -> int:
    return tui.run(paths, HANDLERS)


HANDLERS["tui"] = cmd_tui


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.completion:  # kept for the v1 `eval "$(42space --completion zsh)"` rc line
        print(shell.completion_zsh() if args.completion == "zsh" else shell.completion_bash(), end="")
        return 0
    if args.command is None:
        parser.print_help()
        return 0
    try:
        return HANDLERS[args.command](Paths.detect(), args)
    except (KeyboardInterrupt, EOFError):  # Ctrl-C, or Ctrl-D at a prompt
        print(file=sys.stderr)
        print(muted("cancelled"), file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError) as caught:
        return fail(str(caught))
    except Exception as caught:  # last resort: never show a bare traceback
        if os.environ.get("SPACE42_DEBUG"):
            raise
        fail(f"unexpected {type(caught).__name__}: {caught}")
        hint("this is a bug in 42space; re-run with SPACE42_DEBUG=1 to see the traceback")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

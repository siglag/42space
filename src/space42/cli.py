"""42space command line interface."""

from __future__ import annotations

import argparse
import difflib
import os
import re
import sys

from . import __version__, shellfiles
from .commands.environment import cmd_env, cmd_path
from .commands.journal import cmd_journal
from .commands.recipe import cmd_recipe
from .commands.repo import cmd_log
from .commands.repos import cmd_repos
from .commands.review import cmd_review, cmd_scan
from .commands.setup import cmd_disable, cmd_enable, cmd_migrate, cmd_remote, cmd_shell
from .commands.state import cmd_doctor, cmd_init, cmd_status, cmd_sync
from .commands.storage import cmd_quota, cmd_relocate
from .commands.tools import cmd_add, cmd_gc, cmd_remove
from .commands.upgrade import cmd_rollback, cmd_upgrade
from .commands.vscode import cmd_vscode
from .paths import Paths
from .ui import fail, hint, muted

GROUPS: list[tuple[str, list[str]]] = [
    ("Tools", ["add", "remove", "upgrade", "rollback", "status", "vscode", "repos"]),
    ("This machine", ["sync", "doctor", "gc", "quota", "relocate"]),
    ("Learn what changed", ["scan", "review", "journal", "recipe"]),
    ("Environment", ["env", "path"]),
    ("Setup", ["init", "enable", "disable", "shell", "migrate", "remote", "log"]),
]

OVERVIEW_EXAMPLES = """\
examples:
  42space add node@22.11.0                     install a tool on every machine
  42space add vscode:ms-python.python --pre-release --profile Python
  42space status                               what is managed and installed here
  42space sync                                 restore everything on this machine

Run `42space <command> --help` for a command's options and examples."""

EXAMPLES: dict[str, str] = {
    "add": """\
kinds of tools:
  name@version          built-in recipe (node, go, nvim, ...) or a custom one with --url
  npm:<package>         global npm package
  uv:<package>          Python CLI tool installed with uv
  python@X.Y            Python interpreter installed with uv
  vscode:<publisher.id> VS Code extension, kept in goinfre
  repo:<path>           git repo in goinfre: its remote and secret files (cloned again elsewhere)

examples:
  42space add node@22.11.0
  42space add npm:typescript
  42space add uv:ruff
  42space add mytool@1.2 --url https://example.com/mytool-1.2-linux.tar.gz --bin bin/mytool
  42space add vscode:esbenp.prettier-vscode
  42space add vscode:ms-python.python --pre-release           follow the pre-release channel
  42space add vscode:ms-python.python --stable                back to stable releases
  42space add vscode:ms-python.python --profile Python --profile Default
  42space add repo:/goinfre/$USER/myproject                   + its .env and other secrets
  42space add repo:/goinfre/$USER/myproject --secret config/local.json""",
    "remove": """\
examples:
  42space remove go
  42space remove npm:typescript
  42space remove vscode:ms-python.python
  42space remove vscode:ms-python.python --profile Web    keep it in its other profiles
  42space remove repo:myproject                           stop syncing (the clone stays)
  42space remove repo:myproject --secret .env             stop syncing one secret file""",
    "upgrade": """\
examples:
  42space upgrade                     every catalog tool and package set
  42space upgrade node                newest release on node's major line
  42space upgrade go --to 1.24.0      exact version
  42space upgrade vscode-extensions   newest extension versions (channels are kept)""",
    "rollback": """\
examples:
  42space rollback go""",
    "vscode": """\
examples:
  42space vscode              extensions, locked versions, channels, profiles and their state here
  42space vscode profiles     the profiles VS Code knows about and how many extensions use each""",
    "sync": """\
examples:
  42space sync --dry-run      show what would be installed
  42space sync -v             also list tools that are up to date""",
    "relocate": """\
examples:
  42space relocate ~/.cache --class cache
  42space relocate ~/.local/share/big --class data --accept-loss""",
    "review": """\
examples:
  42space review              decide one finding at a time
  42space review --yes        accept every finding that has an automatic fix""",
    "recipe": """\
examples:
  42space recipe new mytool --version 1.2
  42space recipe approve mytool
  42space recipe list""",
    "env": """\
examples:
  42space env set EDITOR=nvim
  42space env set CARGO_HOME={cache}/cargo     {root} {cache} {tools} {home} are expanded per machine
  42space env unset EDITOR
  42space env list""",
    "path": """\
examples:
  42space path add '{home}/scripts'
  42space path remove '{home}/scripts'""",
    "remote": """\
examples:
  42space remote set git@github.com:<you>/42space-env.git
  42space remote status       commits not pushed and files not committed
  42space remote auto-push on push after every change (auto-commit on|off works the same way)
  42space remote push
  42space remote pull && 42space sync""",
    "log": """\
examples:
  42space log                 every change to your environment repo (↑ = not pushed yet)
  42space log -n 5 -p         the last five, with what they changed""",
    "quota": """\
examples:
  42space quota --top 10""",
}


class Parser(argparse.ArgumentParser):
    """argparse with friendlier errors: suggestions for typos and a pointer to --help."""

    def error(self, message: str) -> None:  # type: ignore[override]
        match = re.search(r"invalid choice: '([^']*)'", message)
        if match:
            wrong = match.group(1)
            # Python versions differ: "choose from 'add', 'status'" or "choose from add, status"
            listed = message.split("choose from", 1)[-1].strip().removesuffix(")")
            choices = [choice.strip().strip("'\"") for choice in listed.split(",") if choice.strip()]
            kind = "command" if "<command>" in message else "choice"
            message = f"unknown {kind} {wrong!r}"
            close = difflib.get_close_matches(wrong, choices, n=1)
            if close:
                message += f"; did you mean {close[0]!r}?"
            elif choices:
                message += f" (choose from {', '.join(choices)})"
        self.print_usage(sys.stderr)
        fail(message)
        print(f"run `{self.prog} --help` for usage and examples", file=sys.stderr)
        raise SystemExit(2)


def _overview() -> str:
    helps = shellfiles.COMMANDS
    width = max(len(name) for name in helps) + 2
    lines = []
    for title, names in GROUPS:
        lines.append(f"{title}:")
        lines += [f"  {name:{width}}{helps[name]}" for name in names]
        lines.append("")
    return "\n".join(lines).rstrip()


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="42space",
        usage="42space <command> [options]",
        description="Portable development environment for 42 machines.\n"
        "A small, git-tracked description of your tools lives in HOME; the installs live in goinfre.\n\n"
        + _overview(),
        epilog=OVERVIEW_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"42space {__version__}")
    parser.add_argument("--completion", choices=("bash", "zsh"), help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", metavar="<command>", help=argparse.SUPPRESS, parser_class=Parser)
    helps = shellfiles.COMMANDS

    def command(name: str) -> argparse.ArgumentParser:
        return sub.add_parser(
            name,
            help=helps[name],
            description=helps[name][0].upper() + helps[name][1:] + ".",
            epilog=EXAMPLES.get(name),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    p = command("sync")
    p.add_argument("--dry-run", action="store_true", help="show the plan only")
    p.add_argument("--auto", action="store_true", help="non-interactive (used at login)")
    p.add_argument("--quiet", action="store_true", help="print nothing; only set the exit code")
    p.add_argument("-v", "--verbose", action="store_true", help="also list up-to-date tools")

    for name in ("status", "doctor", "init", "enable", "disable"):
        command(name)

    p = command("add")
    p.add_argument("tool", metavar="TOOL", help="what to add (see the kinds below)")
    p.add_argument("--no-sync", action="store_true", help="only record it; install on the next sync")
    custom = p.add_argument_group("custom downloads (name@version --url ...)")
    custom.add_argument("--url", help="download url (archive or binary); the version in it becomes a template")
    custom.add_argument("--binary", action="store_true", help="the url is a single executable, not an archive")
    custom.add_argument("--strip", type=int, default=1, metavar="N",
                        help="leading archive path components to drop (default 1)")
    custom.add_argument("--bin", action="append", metavar="PATH",
                        help="executable inside the archive (repeatable; default: everything in bin/)")
    custom.add_argument("--sha256", help="expected checksum (otherwise verified upstream or pinned on first use)")
    custom.add_argument("--prefer-system", metavar="CONSTRAINT", help="skip the install if the system has e.g. '>=22'")
    code = p.add_argument_group("VS Code extensions (vscode:<publisher.name>)")
    code.add_argument("--pre-release", action="store_true", help="follow the extension's pre-release channel")
    code.add_argument("--stable", action="store_true", help="switch the extension back to stable releases")
    code.add_argument("--profile", action="append", metavar="NAME",
                      help="install into this VS Code profile (repeatable; 'Default' is the default profile)")
    repo = p.add_argument_group("git repos (repo:<path>)")
    repo.add_argument("--secret", action="append", metavar="PATH",
                      help="also sync this git-ignored file (repeatable; .env, *.pem, ... are found by themselves)")

    p = command("scan")
    p.add_argument("--background", action="store_true", help=argparse.SUPPRESS)

    p = command("review")
    p.add_argument("--list", action="store_true", help="only list findings")
    p.add_argument("--yes", action="store_true", help="accept every finding that has an automatic fix")

    p = command("journal")
    p.add_argument("action", nargs="?", choices=("show", "clear"), default="show")
    p.add_argument("-n", type=int, default=30, metavar="N", help="entries to show (default 30)")

    p = command("recipe")
    p.add_argument("action", choices=("new", "show", "approve", "list"))
    p.add_argument("name", nargs="?", help="recipe name (all actions but list)")
    p.add_argument("--version", help="tool version (recipe new)")
    p.add_argument("--bin", action="append", metavar="PATH",
                   help="executable path under $PREFIX (recipe new; default: bin/*)")
    p.add_argument("--yes", action="store_true", help="approve without asking (recipe approve)")

    p = command("quota")
    p.add_argument("--top", type=int, default=0, metavar="N", help="also list the N largest HOME entries")

    p = command("relocate")
    p.add_argument("path", help="directory inside HOME")
    p.add_argument("--class", dest="kind", required=True, choices=("cache", "data"),
                   help="cache: safe to lose; data: needs --accept-loss")
    p.add_argument("--accept-loss", action="store_true", help="required for --class data")
    p.add_argument("--drop", action="store_true", help="delete cache contents instead of moving them")

    p = command("upgrade")
    p.add_argument("tools", nargs="*", metavar="TOOL", help="default: every catalog tool and package set")
    p.add_argument("--to", metavar="VERSION", help="exact version (one tool)")

    p = command("rollback")
    p.add_argument("tool", metavar="TOOL")

    p = command("remove")
    p.add_argument("tool", metavar="TOOL", help="a tool name, npm:<pkg>, uv:<pkg>, vscode:<publisher.name> or repo:<name>")
    p.add_argument("--profile", action="append", metavar="NAME",
                   help="VS Code: only take the extension out of this profile (repeatable)")
    p.add_argument("--secret", action="append", metavar="PATH",
                   help="repo: only stop syncing this secret file (repeatable)")

    p = command("gc")
    p.add_argument("--dry-run", action="store_true", help="only show what would be deleted")

    command("repos")

    p = command("vscode")
    p.add_argument("action", nargs="?", choices=("list", "profiles"), default="list")

    p = command("env")
    p.add_argument("action", choices=("set", "unset", "list"))
    p.add_argument("value", nargs="?", metavar="KEY[=VALUE]")

    p = command("path")
    p.add_argument("action", choices=("add", "remove", "list"))
    p.add_argument("dir", nargs="?", metavar="DIR")

    p = command("shell")
    p.add_argument("action", choices=("install", "uninstall", "status"))
    p.add_argument("--dry-run", action="store_true", help="show the rc file changes only")

    p = command("migrate")
    p.add_argument("--yes", action="store_true", help="apply without asking")
    p.add_argument("--dry-run", action="store_true", help="show the plan only")

    p = command("log")
    p.add_argument("-n", type=int, default=0, metavar="N", help="only the N newest commits (default: all)")
    p.add_argument("-p", "--patch", action="store_true", help="also show what each commit changed")

    p = command("remote")
    p.add_argument("action", choices=("set", "show", "status", "push", "pull", "auto-commit", "auto-push"))
    p.add_argument("value", nargs="?", metavar="URL|on|off", help="git url (set) or on/off (auto-commit, auto-push)")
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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.completion:  # kept for the v1 `eval "$(42space --completion zsh)"` rc line
        print(shellfiles.completion_zsh() if args.completion == "zsh" else shellfiles.completion_bash(), end="")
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

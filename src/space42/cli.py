# PYTHON_ARGCOMPLETE_OK
from __future__ import annotations

import argparse
import os
import sys

import argcomplete

from . import __version__
from .core import disable as disable_storage
from .core import doctor as run_doctor
from .core import enable as enable_storage
from .core import init_state
from .core import shell_rc
from .core import status as get_status

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"


def color(code: str, text: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"{code}{text}{RESET}"


def label(text: str) -> str:
    return color(BOLD + CYAN, text)


def success(text: str) -> str:
    return color(GREEN, text)


def warning(text: str) -> str:
    return color(YELLOW, text)


def error(text: str) -> str:
    return color(RED, text)


def muted(text: str) -> str:
    return color(DIM, text)


def print_status() -> None:
    values = get_status()
    print(label("42space status"))
    print()
    for name, value in values.items():
        display_value = value or "not configured"
        if name == "enabled":
            display_value = success(display_value) if value == "yes" else warning(display_value)
        else:
            display_value = muted(display_value)
        print(f"{name:12} {display_value}")


def command_init() -> int:
    try:
        state = init_state()
    except RuntimeError as caught_error:
        print(f"{error('error:')} {caught_error}", file=sys.stderr)
        return 1

    print(f"{success('initialized:')} {state.machine_root}")
    return 0


def command_enable() -> int:
    try:
        state = enable_storage()
    except RuntimeError as caught_error:
        print(f"{error('error:')} {caught_error}", file=sys.stderr)
        return 1

    print(success("42space enabled"))
    print(f"{label('machine root:')} {state.machine_root}")
    print(f"{label('npm cache:')}   {state.npm_cache}")
    print(f"{label('npm prefix:')}  {state.npm_prefix}")
    if state.pnpm_store:
        print(f"{label('pnpm store:')}  {state.pnpm_store}")
    rc_file = shell_rc()
    if rc_file:
        print(f"{label('shell:')}       {rc_file}")
        print(muted("restart your shell to use global npm binaries and completion"))
    else:
        print(f"{label('shell:')}       {warning('unsupported shell')}")
    return 0


def command_disable() -> int:
    try:
        state = disable_storage()
    except RuntimeError as caught_error:
        print(f"{error('error:')} {caught_error}", file=sys.stderr)
        return 1

    print(success("42space disabled"))
    print(f"{label('machine root:')} {state.machine_root}")
    print(muted("npm and shell configuration restored"))
    print(muted("42space data was left untouched"))
    return 0


def command_doctor() -> int:
    checks = run_doctor()
    failed = False
    print(label("42space doctor"))
    print()
    for name, passed, detail in checks:
        marker = success("✓") if passed else error("✗")
        detail_text = muted(detail)
        print(f"{marker} {name:12} {detail_text}")
        failed |= not passed
    print()
    if failed:
        print(error("Some checks failed."))
    else:
        print(success("Everything looks good."))
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="42space",
        description="Keep development-tool storage off the 42 home quota.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--completion",
        choices=("bash", "zsh"),
        help=argparse.SUPPRESS,
    )

    commands = parser.add_subparsers(dest="command")
    commands.add_parser("init", help="initialize local 42space storage")
    commands.add_parser("enable", help="configure supported package managers")
    commands.add_parser("disable", help="restore package manager configuration")
    commands.add_parser("status", help="show current storage configuration")
    commands.add_parser("doctor", help="check the 42space setup")
    return parser


def main() -> int:
    parser = build_parser()
    argcomplete.autocomplete(parser)
    args = parser.parse_args()

    if args.completion:
        print(argcomplete.shellcode(["42space"], shell=args.completion), end="")
        return 0

    if args.command == "init":
        return command_init()
    if args.command == "enable":
        return command_enable()
    if args.command == "disable":
        return command_disable()
    if args.command == "status":
        print_status()
        return 0
    if args.command == "doctor":
        return command_doctor()

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

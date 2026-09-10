# PYTHON_ARGCOMPLETE_OK
from __future__ import annotations

import argparse
import sys

import argcomplete

from . import __version__
from .core import disable as disable_storage
from .core import doctor as run_doctor
from .core import enable as enable_storage
from .core import init_state
from .core import shell_rc
from .core import status as get_status


def print_status() -> None:
    values = get_status()
    for name, value in values.items():
        print(f"{name:12} {value or 'not configured'}")


def command_init() -> int:
    try:
        state = init_state()
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"initialized: {state.machine_root}")
    return 0


def command_enable() -> int:
    try:
        state = enable_storage()
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"enabled: {state.machine_root}")
    print(f"npm cache: {state.npm_cache}")
    print(f"npm prefix: {state.npm_prefix}")
    if state.pnpm_store:
        print(f"pnpm store: {state.pnpm_store}")
    rc_file = shell_rc()
    if rc_file:
        print(f"shell path: {rc_file}")
        print("restart your shell to use global npm binaries and completion")
    else:
        print("shell path: unsupported shell")
    return 0


def command_disable() -> int:
    try:
        state = disable_storage()
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"disabled: {state.machine_root}")
    print("npm and shell configuration restored")
    print("42space data was left untouched")
    return 0


def command_doctor() -> int:
    checks = run_doctor()
    failed = False
    for name, passed, detail in checks:
        marker = "OK" if passed else "FAIL"
        print(f"[{marker:4}] {name:12} {detail}")
        failed |= not passed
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

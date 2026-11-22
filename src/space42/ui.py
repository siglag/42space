"""Terminal output helpers."""

from __future__ import annotations

import os
import re
import sys

from . import sync as syncmod

RESET, BOLD, DIM, RED, GREEN, YELLOW, CYAN = "\033[0m", "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[36m"


def color(code: str, text: str, stream=None) -> str:
    stream = stream or sys.stdout
    if not stream.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"{code}{text}{RESET}"


ANSI = re.compile(r"\033\[[0-9;]*m")


def visible_len(text: str) -> int:
    return len(ANSI.sub("", text))


def pad(text: str, width: int) -> str:
    """Left-align to ``width`` visible columns, ignoring colour codes."""
    return text + " " * max(0, width - visible_len(text))


def label(text: str) -> str:
    return color(BOLD + CYAN, text)


def success(text: str) -> str:
    return color(GREEN, text)


def warning(text: str) -> str:
    return color(YELLOW, text)


def error(text: str) -> str:
    return color(RED, text, sys.stderr)


def muted(text: str) -> str:
    return color(DIM, text)


def fail(message: str) -> int:
    print(f"{error('error:')} {message}", file=sys.stderr)
    return 1


def hint(message: str, stream=None) -> None:
    """A follow-up line under an error or warning: what to do next (stderr unless told otherwise)."""
    stream = stream or sys.stderr
    print(color(DIM, f"hint: {message}", stream), file=stream)


def print_report(report: syncmod.Report, verbose: bool = True) -> None:
    symbols = {
        "skip": success("✓"),
        "install": success("✓"),
        "repair": success("✓"),
        "system": success("✓"),
        "unsupported": muted("-"),
        "failed": error("✗"),
        "blocked": error("✗"),
        "offline": warning("…"),
        "approval": warning("?"),
    }
    words = {"skip": "up to date", "install": "installed", "repair": "repaired"}
    for step in report.steps:
        if not verbose and step.action == "skip":
            continue
        detail = step.error or words.get(step.action, step.reason)
        if step.kept:
            detail += f" (still using {step.kept})"
        print(f"  {symbols.get(step.action, '?')} {step.name:16} {muted(detail)}")
    for message in report.warnings:
        print(f"  {warning('!')} {message}")


"""Printing a sync report."""

from __future__ import annotations

from space42.cli.ui import error, muted, success, warning
from space42.engine.report import Report


def print_report(report: Report, verbose: bool = True) -> None:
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


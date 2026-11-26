"""Version strings: finding them in tool output and comparing them to constraints."""

from __future__ import annotations

import re

VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def satisfies(found: str, constraint: str) -> bool:
    constraint = constraint.strip()
    match = re.match(r"^(>=|==|>|<=|<)?\s*(\d+(?:\.\d+)*)$", constraint)
    if not match:
        return False
    operator, wanted = match.group(1) or ">=", _version_tuple(match.group(2))
    have = _version_tuple(found)[: max(len(wanted), 1)] if operator == "==" else _version_tuple(found)
    return {
        ">=": have >= wanted,
        ">": have > wanted,
        "==": have == wanted,
        "<=": have <= wanted,
        "<": have < wanted,
    }[operator]

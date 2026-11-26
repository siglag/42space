"""Change detection. Each scanner inspects one source and returns candidates;
none of them executes recorded commands or changes anything."""

from __future__ import annotations

from collections.abc import Callable

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.discovery.scanners import installs, journal, links, packages, rcfiles, repos, vscode

Scanner = Callable[[Paths, dict[str, ToolSpec]], list[Candidate]]

SCANNERS: dict[str, Scanner] = {
    "journal": journal.commands,  # first: ingests the journal the others read
    "npm": packages.npm,
    "uv": packages.uv,
    "vscode": vscode.extensions,
    "installs": installs.installs,
    "repos": repos.repositories,
    "links": links.links,
    "path": links.path_entries,
    "rc": rcfiles.rcfiles,
}


def run_all(paths: Paths, specs: dict[str, ToolSpec]) -> tuple[list[Candidate], list[str]]:
    found: list[Candidate] = []
    errors: list[str] = []
    for name, scanner in SCANNERS.items():
        try:
            found += scanner(paths, specs)
        except OSError as caught:
            errors.append(f"{name}: {caught}")
    return found, errors

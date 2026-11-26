"""Lines added to shell startup files since the last scan.

The first scan only records a baseline. Later scans diff against it and turn
new ``export``/``PATH`` lines into sticky candidates. A plain ``export KEY=value``
can be moved into env.toml automatically; anything with expansions only gets a hint."""

from __future__ import annotations

import difflib
import re

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.integrations.shell import BLOCK_END, BLOCK_START
from space42.lib.fs import atomic_write

TRACKED = (".zshrc", ".bashrc", ".profile", ".zprofile", ".bash_profile")
EXPORT = re.compile(r"^\s*export\s+([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
PLAIN_VALUE = re.compile(r"""^(?:"([^"$`\\]*)"|'([^']*)'|([^\s"'$`\\;&|]*))$""")


def _without_block(lines: list[str]) -> list[str]:
    result, inside = [], False
    for line in lines:
        if line.startswith(BLOCK_START):
            inside = True
        elif line.startswith(BLOCK_END):
            inside = False
        elif not inside:
            result.append(line)
    return result


def _candidate(file: str, line: str) -> Candidate | None:
    match = EXPORT.match(line)
    if not match and "PATH=" not in line:
        return None
    key = f"{file}:{line.strip()}"
    summary = f"new line in ~/{file}: {line.strip()}"
    if match and match.group(1) != "PATH":
        value = PLAIN_VALUE.match(match.group(2).strip())
        if value:
            plain = next(group for group in value.groups() if group is not None)
            return Candidate("rc", key, summary, {"type": "env_set", "value": f"{match.group(1)}={plain}"},
                             hint=f"then delete the line from ~/{file}", sticky=True)
    return Candidate("rc", key, summary, sticky=True,
                     hint="make it portable with `42space env set` / `42space path add`, then delete the line")


def rcfiles(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    snapshots = paths.state_dir / "rc-snapshots"
    found: list[Candidate] = []
    for name in TRACKED:
        file = paths.home / name
        if not file.is_file():
            continue
        current = _without_block(file.read_text(errors="replace").splitlines())
        snapshot = snapshots / name
        if snapshot.exists():
            previous = snapshot.read_text(errors="replace").splitlines()
            for line in difflib.ndiff(previous, current):
                if line.startswith("+ "):
                    candidate = _candidate(name, line[2:])
                    if candidate:
                        found.append(candidate)
        atomic_write(snapshot, "\n".join(current) + "\n", mode=0o600)
    return found

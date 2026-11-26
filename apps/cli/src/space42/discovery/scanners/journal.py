"""Commands from the journal that cannot be turned into a declarative recipe.

`curl … | sh` and source builds are recorded so you can wrap them in a script
recipe (which only ever runs after you approve its exact content)."""

from __future__ import annotations

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.integrations.shell import journal

HINT = "wrap it in a script recipe you approve: 42space recipe new <name> --version <version>"


def commands(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    found: list[Candidate] = []
    for entry in journal.ingest(paths):
        if entry.exit != 0:
            continue
        short = entry.cmd if len(entry.cmd) <= 90 else entry.cmd[:87] + "…"
        if journal.PIPED_INSTALLER.search(entry.cmd):
            found.append(Candidate("script", entry.cmd, f"installer piped into a shell: {short}", hint=HINT, sticky=True))
        elif journal.SOURCE_BUILD.search(entry.cmd):
            found.append(Candidate("build", f"{entry.cwd}\0{entry.cmd}", f"source build in {entry.cwd}: {short}",
                                   hint=HINT, sticky=True))
    return found

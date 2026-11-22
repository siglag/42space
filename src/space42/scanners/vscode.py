"""VS Code extensions: still stored in HOME, or installed but untracked."""

from __future__ import annotations

from .. import vscode
from ..fsutil import human_bytes
from ..inbox import Candidate
from ..manifest import ToolSpec
from ..paths import Paths
from ..strategies import _package_name, _vscode_entries, vscode_channel


def extensions(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    in_home = vscode.home_extensions(paths)
    if in_home:
        size = human_bytes(vscode.home_size(paths))
        return [Candidate("vscode", "home", f"{len(in_home)} VS Code extensions stored in HOME ({size})",
                          {"type": "vscode_adopt"},
                          hint="moved to goinfre without re-downloading; other machines reinstall them from the list")]
    spec = specs.get(vscode.SPEC_NAME)
    managed = {_package_name(p).lower() for p in spec.packages} if spec else set()
    installed = _vscode_entries(paths.tools / "vscode-extensions")
    found = []
    for extension, entry in sorted(installed.items()):
        if extension in managed:
            continue
        action = {"type": "add", "target": f"vscode:{extension}"}
        if vscode_channel(entry):
            action["flags"] = ["--pre-release"]
        found.append(Candidate("vscode", extension, f"VS Code extension {extension} is not tracked", action))
    return found

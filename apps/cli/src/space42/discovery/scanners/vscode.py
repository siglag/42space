"""VS Code extensions: still stored in HOME, or installed but untracked."""

from __future__ import annotations

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.engine.strategies.packages import package_name
from space42.integrations import vscode
from space42.lib.fs import human_bytes


def extensions(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    in_home = vscode.home_extensions(paths)
    if in_home:
        size = human_bytes(vscode.home_size(paths))
        return [Candidate("vscode", "home", f"{len(in_home)} VS Code extensions stored in HOME ({size})",
                          {"type": "vscode_adopt"},
                          hint="moved to goinfre without re-downloading; other machines reinstall them from the list")]
    spec = specs.get(vscode.SPEC_NAME)
    managed = {package_name(p).lower() for p in spec.packages} if spec else set()
    installed = vscode.entries(paths.tools / "vscode-extensions")
    found = []
    for extension, entry in sorted(installed.items()):
        if extension in managed:
            continue
        action = {"type": "add", "target": f"vscode:{extension}"}
        if vscode.is_pre_release(entry):
            action["flags"] = ["--pre-release"]
        found.append(Candidate("vscode", extension, f"VS Code extension {extension} is not tracked", action))
    return found

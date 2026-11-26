"""The strategy interface and the environment strategies run in."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from space42.core.manifest import ToolSpec
from space42.core.paths import Paths


@dataclass
class RunEnv:
    paths: Paths
    facts: dict[str, Any]
    log: Callable[[str], None] = lambda message: None
    extra_path: list[str] = field(default_factory=list)

    def context(self, spec: ToolSpec | None = None) -> dict[str, str]:
        context = self.paths.template_context()
        if spec is not None:
            arch = self.facts.get("arch", "")
            arch_map = spec.source.get("arch_map", {})
            context.update(name=spec.name, version=spec.version, arch=arch_map.get(arch, arch))
        return context

    def subprocess_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join(self.extra_path + [env.get("PATH", "")])
        env.update(extra or {})
        return env

    def which(self, program: str) -> str | None:
        return shutil.which(program, path=self.subprocess_env()["PATH"])

    def run(self, command: list[str], extra_env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
        self.log("$ " + " ".join(command))
        process = subprocess.run(
            command,
            check=False,
            cwd=cwd,
            env=self.subprocess_env(extra_env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if process.returncode != 0:
            tail = (process.stderr or process.stdout).strip().splitlines()[-8:]
            raise RuntimeError(f"{command[0]} exited with {process.returncode}\n    " + "\n    ".join(tail))


def _executables(directory: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    if directory.is_dir():
        for entry in sorted(directory.iterdir()):
            if entry.is_file() and os.access(entry, os.X_OK):
                found[entry.name] = entry
    return found


class Strategy:
    name = ""
    network = True

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return env.paths.tools / spec.name / (spec.version or "default")

    def artifacts(self, env: RunEnv, spec: ToolSpec) -> list[tuple[str, str | None]]:
        return []

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        raise NotImplementedError

    def activate(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> None:
        pass

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        return prefix.exists() and all(path.exists() for path in self.bins(env, spec, prefix).values())

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        """Exact package versions installed, for the lock file (package sets only)."""
        return {}

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        expose = spec.expose
        found: dict[str, Path] = {}
        for directory in expose.get("bin_dirs", []):
            found.update(_executables(prefix / directory))
        for relative in expose.get("bin", []):
            path = prefix / relative
            found[path.name] = path
        return found

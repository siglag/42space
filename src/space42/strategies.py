"""Install strategies. Each one knows where a tool lives, how to install it,
how to check it cheaply and which executables it exposes."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .fsutil import OfflineError, atomic_symlink, download, extract, offline_forced
from .manifest import ToolSpec, render
from .paths import Paths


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

    def run(self, command: list[str], extra_env: dict[str, str] | None = None) -> None:
        self.log("$ " + " ".join(command))
        process = subprocess.run(
            command,
            check=False,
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

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        expose = spec.expose
        found: dict[str, Path] = {}
        for directory in expose.get("bin_dirs", []):
            found.update(_executables(prefix / directory))
        for relative in expose.get("bin", []):
            path = prefix / relative
            found[path.name] = path
        return found


class ArchiveStrategy(Strategy):
    name = "archive"

    def artifacts(self, env: RunEnv, spec: ToolSpec) -> list[tuple[str, str | None]]:
        source = spec.source
        url = render(source["url"], env.context(spec))
        checksum = source.get("sha256")
        if isinstance(checksum, dict):
            checksum = checksum.get(env.facts.get("arch", ""))
        if not checksum:
            raise RuntimeError(
                f"no sha256 pinned for {spec.name} on {env.facts.get('arch')}; "
                f"re-run `42space add` or set source.sha256 in {spec.path}"
            )
        return [(url, checksum)]

    def _payload(self, env: RunEnv, spec: ToolSpec, staging: Path, archive: Path) -> None:
        extract(archive, staging, int(spec.source.get("strip", 0)))

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        (url, checksum), = self.artifacts(env, spec)
        archive = download(url, env.paths.downloads, checksum)
        final = self.prefix(env, spec)
        if final.exists():
            shutil.rmtree(final)  # no valid receipt: leftover from an older recipe
        final.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{spec.name}.", dir=env.paths.tmp))
        try:
            self._payload(env, spec, staging, archive)
            os.rename(staging, final)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return final

    def activate(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> None:
        atomic_symlink(prefix.name, prefix.parent / "current")


class BinaryStrategy(ArchiveStrategy):
    name = "binary"

    def _binary_name(self, env: RunEnv, spec: ToolSpec) -> str:
        if spec.source.get("rename"):
            return spec.source["rename"]
        url = render(spec.source["url"], env.context(spec))
        return url.rstrip("/").rsplit("/", 1)[-1]

    def _payload(self, env: RunEnv, spec: ToolSpec, staging: Path, archive: Path) -> None:
        target = staging / self._binary_name(env, spec)
        shutil.copyfile(archive, target)
        os.chmod(target, 0o755)

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        found = super().bins(env, spec, prefix)
        if not found:
            name = self._binary_name(env, spec)
            found[name] = prefix / name
        return found

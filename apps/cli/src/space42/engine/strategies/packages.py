"""Package managers: global npm packages, uv tools and uv-managed Pythons."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from space42.core import lockfile
from space42.core.manifest import ToolSpec, package_name, render, unpinned
from space42.engine.strategies.base import RunEnv, Strategy, _executables
from space42.lib.net import OfflineError, offline_forced


def _npm_version(prefix: Path, name: str) -> str | None:
    try:
        return json.loads((prefix / "lib" / "node_modules" / name / "package.json").read_text()).get("version")
    except (OSError, ValueError):
        return None


class NpmGlobalStrategy(Strategy):
    name = "npm-global"

    def _wanted(self, env: RunEnv, spec: ToolSpec) -> list[str]:
        locked = lockfile.get(env.paths, spec.name)
        return [f"{p}@{locked[p]}" if unpinned(p) and p in locked else p for p in spec.packages]

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return Path(render(spec.data.get("prefix", "{tools}/npm-global"), env.context(spec)))

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        prefix = self.prefix(env, spec)
        if not spec.packages:
            prefix.mkdir(parents=True, exist_ok=True)
            return prefix
        if offline_forced():
            raise OfflineError("offline: npm needs the network")
        npm = env.which("npm")
        if npm is None:
            raise RuntimeError("npm not found; add node first (42space add node@<version>)")
        env.run(
            [npm, "install", "--global", "--prefix", str(prefix), "--no-fund", "--no-audit", *self._wanted(env, spec)],
            {"NPM_CONFIG_CACHE": str(env.paths.cache / "npm")},
        )
        return prefix

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        locked = lockfile.get(env.paths, spec.name)
        for package in spec.packages:
            version = _npm_version(prefix, package_name(package))
            if version is None or (unpinned(package) and package in locked and locked[package] != version):
                return False
        return True

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        names = [package_name(p) for p in spec.packages]
        return {name: version for name in names if (version := _npm_version(prefix, name))}

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        return _executables(prefix / "bin")


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _uv_version(prefix: Path, name: str) -> str | None:
    """Version from the tool venv's dist-info (no subprocess)."""
    wanted = _normalize(name)
    for dist in (prefix / "tools" / wanted).glob("lib/python*/site-packages/*.dist-info"):
        project, _, version = dist.name[: -len(".dist-info")].rpartition("-")
        if _normalize(project) == wanted:
            return version
    return None


class UvToolStrategy(Strategy):
    name = "uv-tool"

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return Path(render(spec.data.get("prefix", "{tools}/uv-tools"), env.context(spec)))

    def _env(self, env: RunEnv, prefix: Path) -> dict[str, str]:
        return {
            "UV_TOOL_DIR": str(prefix / "tools"),
            "UV_TOOL_BIN_DIR": str(prefix / "bin"),
            "UV_CACHE_DIR": str(env.paths.cache / "uv"),
            "UV_PYTHON_INSTALL_DIR": str(env.paths.tools / "uv-python"),
        }

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        prefix = self.prefix(env, spec)
        prefix.mkdir(parents=True, exist_ok=True)
        if not spec.packages:
            return prefix
        if offline_forced():
            raise OfflineError("offline: uv needs the network")
        uv = env.which("uv")
        if uv is None:
            raise RuntimeError("uv not found in PATH")
        locked = lockfile.get(env.paths, spec.name)
        for package in spec.packages:
            if unpinned(package) and package in locked:
                args = [f"{package}=={locked[package]}"]
            else:
                args = ["--upgrade", package] if unpinned(package) else [package]
            env.run([uv, "tool", "install", "--quiet", *args], self._env(env, prefix))
        return prefix

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        locked = lockfile.get(env.paths, spec.name)
        for package in spec.packages:
            name = package_name(package)
            if not (prefix / "tools" / _normalize(name)).exists():
                return False
            if unpinned(package) and package in locked and _uv_version(prefix, name) != locked[package]:
                return False
        return True

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        names = [package_name(p) for p in spec.packages]
        return {name: version for name in names if (version := _uv_version(prefix, name))}

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        found: dict[str, Path] = {}
        bin_dir = prefix / "bin"
        if bin_dir.is_dir():
            for entry in sorted(bin_dir.iterdir()):
                if os.access(entry, os.X_OK):
                    found[entry.name] = entry
        return found


class UvPythonStrategy(Strategy):
    name = "uv-python"

    def _versions(self, spec: ToolSpec) -> list[str]:
        versions = spec.data.get("versions") or [spec.version]
        return [str(v) for v in versions]

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return Path(render(spec.data.get("prefix", "{tools}/uv-python"), env.context(spec)))

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        prefix = self.prefix(env, spec)
        prefix.mkdir(parents=True, exist_ok=True)
        if offline_forced():
            raise OfflineError("offline: uv needs the network")
        uv = env.which("uv")
        if uv is None:
            raise RuntimeError("uv not found in PATH")
        env.run(
            [uv, "python", "install", *self._versions(spec)],
            {"UV_PYTHON_INSTALL_DIR": str(prefix), "UV_CACHE_DIR": str(env.paths.cache / "uv")},
        )
        return prefix

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for version in self._versions(spec):
            minor = ".".join(version.split(".")[:2])
            candidates = sorted(prefix.glob(f"cpython-{version}*/bin/python{minor}"))
            real = [c for c in candidates if not c.parent.parent.is_symlink()] or candidates
            if real:
                found[f"python{minor}"] = real[-1]
        return found

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        return len(self.bins(env, spec, prefix)) == len(self._versions(spec))

"""VS Code extensions as a locked package set, per profile and release channel."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from space42.core import lockfile
from space42.core.manifest import ToolSpec, package_name, render, unpinned
from space42.engine.strategies.base import RunEnv, Strategy
from space42.integrations import vscode
from space42.lib.net import OfflineError, offline_forced


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _vscode_entry_problem(
    prefix: Path, extension: str, entry: dict[str, Any] | None, options: dict[str, Any], locked: str | None
) -> str | None:
    """Why an installed extension does not satisfy the manifest, or None when it does.

    A version newer than the lock is fine: VS Code updates extensions by itself,
    and the lock follows (the next sync records the new version)."""
    name = package_name(extension).lower()
    if entry is None:
        return "not installed"
    if vscode.package_manifest(prefix, name, entry) is None:
        return "files missing or corrupt"
    installed = str(entry.get("version", ""))
    explicit = extension[len(package_name(extension)):].lstrip("@")
    if explicit and installed != explicit:
        return f"{installed} installed, {explicit} wanted"
    if not explicit and locked and installed != locked:
        older = _version_key(installed) < _version_key(locked)
        if older or not _version_key(installed):
            return f"{installed} installed, older than the locked {locked}"
    if options.get("pre_release") not in (None, vscode.is_pre_release(entry)):
        return "on the " + ("stable" if options["pre_release"] else "pre-release") + " channel"
    return None


class VscodeExtensionStrategy(Strategy):
    """VS Code extensions installed into goinfre; ~/.vscode/extensions links there.

    Each extension can target named profiles (``profiles``) and the pre-release
    channel (``pre_release``) through ``package_options``."""

    name = "vscode-ext"

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return Path(render(spec.data.get("prefix", "{tools}/vscode-extensions"), env.context(spec)))

    @staticmethod
    def options(spec: ToolSpec, name: str) -> dict[str, Any]:
        return spec.data.get("package_options", {}).get(name.lower(), {})

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        prefix = self.prefix(env, spec)
        prefix.mkdir(parents=True, exist_ok=True)
        locked = {k.lower(): v for k, v in lockfile.get(env.paths, spec.name).items()}
        work = self._missing(env, spec, prefix)
        for extension in spec.packages:  # unlocked: install the newest version (first add, upgrade)
            name = package_name(extension).lower()
            if unpinned(extension) and name not in locked:
                work += [(extension, target) for target in vscode.target_profiles(self.options(spec, name))
                         if (extension, target) not in work]
        if not work:
            return prefix
        if offline_forced():
            raise OfflineError("offline: extensions come from the marketplace")
        code = env.which("code") or env.which("codium")
        if code is None:
            raise RuntimeError("VS Code CLI (`code`) not found in PATH; open VS Code once or add it to PATH")
        problems: list[str] = []
        for extension, profile in work:
            name = package_name(extension).lower()
            options = self.options(spec, name)
            try:
                installed = vscode.profile_entries(env.paths.home, prefix, profile).get(name)
            except vscode.MissingProfile as caught:
                if str(caught) not in problems:
                    problems.append(str(caught))
                continue
            if installed is not None and vscode.package_manifest(prefix, name, installed) is None:
                # registered, but the files are gone or damaged: VS Code would say "already installed" and skip it
                version = str(installed.get("version", ""))
                note = vscode.forget_stale(env.paths.home, prefix, profile, name, env.paths.backups)
                moved = vscode.quarantine_folder(prefix, name, version, env.paths.backups)
                if note:
                    env.log(f"{extension}: {note}")
                if moved:
                    env.log(f"{extension}: broken files moved to {moved}")
                installed = None
            wanted = options.get("pre_release")
            switching = installed is not None and wanted is not None and vscode.is_pre_release(installed) != wanted
            pinned = locked.get(name) if unpinned(extension) else None
            requested = f"{name}@{pinned}" if pinned and not switching else extension
            command = [code, "--extensions-dir", str(prefix)]
            if profile:
                command += ["--profile", profile]
            command += ["--install-extension", requested]
            if wanted:
                command.append("--pre-release")
            command.append("--force")
            env.run(command)
        if problems:
            raise vscode.MissingProfile("\n    ".join(problems))
        return prefix

    def problems(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> list[tuple[str, str | None, str]]:
        """(extension, profile, why) for every install that sync would redo."""
        locked = {k.lower(): v for k, v in lockfile.get(env.paths, spec.name).items()}
        registries: dict[str | None, dict[str, dict[str, Any]] | None] = {}
        found: list[tuple[str, str | None, str]] = []
        for extension in spec.packages:
            name = package_name(extension).lower()
            options = self.options(spec, name)
            for profile in vscode.target_profiles(options):
                if profile not in registries:
                    try:
                        registries[profile] = vscode.profile_entries(env.paths.home, prefix, profile)
                    except vscode.MissingProfile:
                        registries[profile] = None
                if registries[profile] is None:
                    found.append((extension, profile, "profile does not exist"))
                    continue
                entry = registries[profile].get(name)
                why = _vscode_entry_problem(prefix, extension, entry, options, locked.get(name))
                if why:
                    found.append((extension, profile, why))
        return found

    def _missing(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> list[tuple[str, str | None]]:
        """(extension, profile) pairs whose install is absent, corrupt or on the wrong version/channel."""
        return [(extension, profile) for extension, profile, _why in self.problems(env, spec, prefix)]

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        return prefix.is_dir() and not self._missing(env, spec, prefix)

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        found: dict[str, str] = {}
        for extension in spec.packages:
            name = package_name(extension)
            for profile in vscode.target_profiles(self.options(spec, name)):
                try:
                    entry = vscode.profile_entries(env.paths.home, prefix, profile).get(name.lower())
                except vscode.MissingProfile:
                    continue
                if entry and entry.get("version"):
                    found[name] = entry["version"]
                    break
        return found

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        return {}

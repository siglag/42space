"""Install strategies. Each one knows where a tool lives, how to install it,
how to check it cheaply and which executables it exposes."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import approvals, lockfile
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


def _package_name(spec_string: str) -> str:
    """'@scope/pkg@1.2' -> '@scope/pkg', 'ruff==0.6' -> 'ruff'."""
    if spec_string.startswith("@"):
        scope, _, rest = spec_string[1:].partition("/")
        return "@" + scope + "/" + rest.split("@", 1)[0]
    return re.split(r"[@=<>~!\[ ]", spec_string, maxsplit=1)[0]


def _unpinned(spec_string: str) -> bool:
    return _package_name(spec_string) == spec_string


def _npm_version(prefix: Path, name: str) -> str | None:
    try:
        return json.loads((prefix / "lib" / "node_modules" / name / "package.json").read_text()).get("version")
    except (OSError, ValueError):
        return None


class NpmGlobalStrategy(Strategy):
    name = "npm-global"

    def _wanted(self, env: RunEnv, spec: ToolSpec) -> list[str]:
        locked = lockfile.get(env.paths, spec.name)
        return [f"{p}@{locked[p]}" if _unpinned(p) and p in locked else p for p in spec.packages]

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
            version = _npm_version(prefix, _package_name(package))
            if version is None or (_unpinned(package) and package in locked and locked[package] != version):
                return False
        return True

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        names = [_package_name(p) for p in spec.packages]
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
            if _unpinned(package) and package in locked:
                args = [f"{package}=={locked[package]}"]
            else:
                args = ["--upgrade", package] if _unpinned(package) else [package]
            env.run([uv, "tool", "install", "--quiet", *args], self._env(env, prefix))
        return prefix

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        locked = lockfile.get(env.paths, spec.name)
        for package in spec.packages:
            name = _package_name(package)
            if not (prefix / "tools" / _normalize(name)).exists():
                return False
            if _unpinned(package) and package in locked and _uv_version(prefix, name) != locked[package]:
                return False
        return True

    def resolved(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, str]:
        names = [_package_name(p) for p in spec.packages]
        return {name: version for name in names if (version := _uv_version(prefix, name))}

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        found: dict[str, Path] = {}
        bin_dir = prefix / "bin"
        if bin_dir.is_dir():
            for entry in sorted(bin_dir.iterdir()):
                if os.access(entry, os.X_OK):
                    found[entry.name] = entry
        return found


def _vscode_entries(prefix: Path) -> dict[str, dict[str, Any]]:
    """Read VS Code's extension registry, retaining release-channel metadata."""
    try:
        entries = json.loads((prefix / "extensions.json").read_text())
    except (OSError, ValueError):
        return {}
    return {
        entry["identifier"]["id"].lower(): entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("identifier"), dict)
        and isinstance(entry["identifier"].get("id"), str)
    }


def _vscode_index(prefix: Path) -> dict[str, str]:
    """{extension id: version} from VS Code's own extensions.json."""
    return {name: entry.get("version", "") for name, entry in _vscode_entries(prefix).items()}


def _vscode_package(prefix: Path, name: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    relative = entry.get("relativeLocation")
    candidates = [prefix / relative] if isinstance(relative, str) else []
    candidates.extend(prefix.glob(f"{name}-{entry.get('version', '')}*"))
    for directory in candidates:
        try:
            package = json.loads((directory / "package.json").read_text())
        except (OSError, ValueError):
            continue
        extension_id = f"{package.get('publisher', '')}.{package.get('name', '')}".lower()
        if extension_id == name and package.get("version") == entry.get("version"):
            return package
    return None


VSCODE_PRODUCTS = ("Code", "VSCodium", "Code - OSS", "Code - Insiders")
DEFAULT_PROFILE = "Default"


def _vscode_user_dir(home: Path) -> Path | None:
    """VS Code's per-user settings directory (the first product that has one)."""
    for product in VSCODE_PRODUCTS:
        user_dir = home / ".config" / product / "User"
        if (user_dir / "globalStorage" / "storage.json").is_file():
            return user_dir
    return None


def vscode_profiles(home: Path) -> dict[str, dict[str, Any]]:
    """Named VS Code profiles of this account: {name: record from storage.json}."""
    user_dir = _vscode_user_dir(home)
    if user_dir is None:
        return {}
    try:
        profiles = json.loads((user_dir / "globalStorage" / "storage.json").read_text()).get("userDataProfiles", [])
    except (OSError, ValueError, AttributeError):
        return {}
    return {
        item["name"]: item
        for item in profiles if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def is_default_profile(profile: str | None) -> bool:
    return not profile or profile.lower() == DEFAULT_PROFILE.lower()


def vscode_target_profiles(options: dict[str, Any]) -> list[str | None]:
    """Profiles an extension is installed into; None stands for the default profile."""
    profiles = options.get("profiles", [])
    if isinstance(profiles, str):
        profiles = [profiles]
    if options.get("profile"):  # older single-profile form
        profiles = [options["profile"], *profiles]
    targets: list[str | None] = []
    for profile in profiles:
        target = None if is_default_profile(profile) else profile
        if target not in targets:
            targets.append(target)
    return targets or [None]


class MissingProfile(RuntimeError):
    pass


def vscode_profile_entries(home: Path, prefix: Path, profile: str | None) -> dict[str, dict[str, Any]]:
    """The extension registry a profile uses. Raises MissingProfile if it does not exist."""
    if is_default_profile(profile):
        return _vscode_entries(prefix)
    record = vscode_profiles(home).get(profile)
    if record is None:
        known = ", ".join(sorted(vscode_profiles(home))) or "none yet"
        raise MissingProfile(
            f"VS Code profile {profile!r} does not exist (known: {known}); "
            "create it in VS Code (Manage › Profiles), then run `42space sync`"
        )
    if (record.get("useDefaultFlags") or {}).get("extensions"):
        return _vscode_entries(prefix)  # the profile shares the default profile's extensions
    location = record.get("location")
    user_dir = _vscode_user_dir(home)
    if not isinstance(location, str) or user_dir is None:
        return {}
    return _vscode_entries(user_dir / "profiles" / location)


def vscode_channel(entry: dict[str, Any]) -> bool:
    """True when VS Code tracks the extension's pre-release channel."""
    metadata = entry.get("metadata") or {}
    return bool(metadata.get("preRelease") or metadata.get("isPreReleaseVersion"))


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _vscode_entry_problem(
    prefix: Path, extension: str, entry: dict[str, Any] | None, options: dict[str, Any], locked: str | None
) -> str | None:
    """Why an installed extension does not satisfy the manifest, or None when it does.

    A version newer than the lock is fine: VS Code updates extensions by itself,
    and the lock follows (the next sync records the new version)."""
    name = _package_name(extension).lower()
    if entry is None:
        return "not installed"
    if _vscode_package(prefix, name, entry) is None:
        return "files missing or corrupt"
    installed = str(entry.get("version", ""))
    explicit = extension[len(_package_name(extension)):].lstrip("@")
    if explicit and installed != explicit:
        return f"{installed} installed, {explicit} wanted"
    if not explicit and locked and installed != locked:
        older = _version_key(installed) < _version_key(locked)
        if older or not _version_key(installed):
            return f"{installed} installed, older than the locked {locked}"
    if options.get("pre_release") not in (None, vscode_channel(entry)):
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
            name = _package_name(extension).lower()
            if _unpinned(extension) and name not in locked:
                work += [(extension, target) for target in vscode_target_profiles(self.options(spec, name))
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
            name = _package_name(extension).lower()
            options = self.options(spec, name)
            try:
                installed = vscode_profile_entries(env.paths.home, prefix, profile).get(name)
            except MissingProfile as caught:
                if str(caught) not in problems:
                    problems.append(str(caught))
                continue
            wanted = options.get("pre_release")
            switching = installed is not None and wanted is not None and vscode_channel(installed) != wanted
            pinned = locked.get(name) if _unpinned(extension) else None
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
            raise MissingProfile("\n    ".join(problems))
        return prefix

    def problems(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> list[tuple[str, str | None, str]]:
        """(extension, profile, why) for every install that sync would redo."""
        locked = {k.lower(): v for k, v in lockfile.get(env.paths, spec.name).items()}
        registries: dict[str | None, dict[str, dict[str, Any]] | None] = {}
        found: list[tuple[str, str | None, str]] = []
        for extension in spec.packages:
            name = _package_name(extension).lower()
            options = self.options(spec, name)
            for profile in vscode_target_profiles(options):
                if profile not in registries:
                    try:
                        registries[profile] = vscode_profile_entries(env.paths.home, prefix, profile)
                    except MissingProfile:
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
            name = _package_name(extension)
            for profile in vscode_target_profiles(self.options(spec, name)):
                try:
                    entry = vscode_profile_entries(env.paths.home, prefix, profile).get(name.lower())
                except MissingProfile:
                    continue
                if entry and entry.get("version"):
                    found[name] = entry["version"]
                    break
        return found

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        return {}


class GitReposStrategy(Strategy):
    """Git repositories in goinfre: cloned from their remote where missing, with
    their secret files linked back in from HOME (see repos.py)."""

    name = "git-repos"

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return env.paths.root

    @staticmethod
    def entries(env: RunEnv, spec: ToolSpec) -> dict[str, dict[str, Any]]:
        """{name: {remote, path (rendered), secrets}} of every synced repo."""
        context = env.paths.template_context()
        return {
            name: {**entry, "path": Path(render(entry["path"], context)), "secrets": list(entry.get("secrets", []))}
            for name, entry in spec.data.get("repos", {}).items()
        }

    def problems(self, env: RunEnv, spec: ToolSpec) -> dict[str, str]:
        """{repo: what sync would do there} for repos that are not in place on this machine."""
        from . import repos

        found: dict[str, str] = {}
        for name, entry in self.entries(env, spec).items():
            path = entry["path"]
            if not repos.is_repo(path):
                found[name] = "not cloned here" if not path.exists() else f"{path} exists but is not a git repo"
                continue
            unlinked = [s for s in entry["secrets"] if not repos.secret_ok(env.paths, name, path, s)]
            if unlinked:
                found[name] = "secret files not linked: " + ", ".join(unlinked)
        return found

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        return not self.problems(env, spec)

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        from . import repos

        errors: list[str] = []
        for name, entry in self.entries(env, spec).items():
            path = entry["path"]
            if path.exists() and not repos.is_repo(path):
                errors.append(f"{name}: {path} exists but is not a git repo; move it away to let 42space clone")
                continue
            if not path.exists():
                if offline_forced():
                    raise OfflineError("offline: repos are cloned from their remote")
                ssh = os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")  # never hang on a prompt
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    env.run(["git", "clone", "--quiet", entry["remote"], str(path)],
                            {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": ssh})
                except RuntimeError as caught:
                    errors.append(f"{name}: clone failed: {caught}")
                    continue
            elif (actual := repos.origin(path)) and actual != entry["remote"]:
                errors.append(f"{name}: {path} is a clone of {actual}, not {entry['remote']}")
                continue
            for secret in entry["secrets"]:
                message = repos.link_secret(env.paths, name, path, secret)
                if message:
                    env.log(f"{name}: {message}")
        if errors:
            raise RuntimeError("\n    ".join(errors))
        return env.paths.root

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        return {}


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


class ScriptStrategy(Strategy):
    """A user-written shell script, run only if its exact content is approved.
    It gets $PREFIX (install target), $VERSION, $WORK (scratch dir) and $CACHE."""

    name = "script"

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        # One directory per script revision: a failing edit never destroys the last good install.
        revision = f"{spec.version}-{spec.script_sha[:8]}" if spec.script_sha else spec.version
        return env.paths.tools / spec.name / revision

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        content = (env.paths.repo / spec.data["script"]).read_text()
        if not approvals.is_approved(env.paths, spec.name, content):
            raise RuntimeError(f"script not approved: run `42space recipe approve {spec.name}`")
        if offline_forced():
            raise OfflineError("offline: script recipes may need the network")
        final = self.prefix(env, spec)
        if final.exists():
            shutil.rmtree(final)
        final.mkdir(parents=True)
        work = Path(tempfile.mkdtemp(prefix=f"{spec.name}.", dir=env.paths.tmp))
        try:
            script = work / "recipe.sh"
            script.write_text(content)  # run exactly what was checked
            extra = {"PREFIX": str(final), "VERSION": spec.version, "WORK": str(work),
                     "CACHE": str(env.paths.cache), "TMPDIR": str(work)}
            env.run(["/bin/sh", "-e", str(script)], extra, cwd=work)
        except BaseException:
            shutil.rmtree(final, ignore_errors=True)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return final

    def activate(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> None:
        atomic_symlink(prefix.name, prefix.parent / "current")


class EnvStrategy(Strategy):
    """Only contributes env vars / PATH entries / links."""

    name = "env"
    network = False

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        return env.paths.root

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        return env.paths.root

    def check(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> bool:
        return True

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        return {}


class LinkStrategy(EnvStrategy):
    name = "link"


STRATEGY_TABLE: dict[str, Strategy] = {
    strategy.name: strategy
    for strategy in (
        ArchiveStrategy(),
        BinaryStrategy(),
        NpmGlobalStrategy(),
        UvToolStrategy(),
        UvPythonStrategy(),
        EnvStrategy(),
        LinkStrategy(),
        ScriptStrategy(),
        VscodeExtensionStrategy(),
        GitReposStrategy(),
    )
}


def get(spec: ToolSpec) -> Strategy:
    return STRATEGY_TABLE[spec.strategy]

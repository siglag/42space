"""Desired state: one TOML file per managed tool in ``tools.d/``."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from space42.core.config import SCHEMA
from space42.core.paths import Paths
from space42.lib import tomlw
from space42.lib.fs import atomic_write, sha256_text

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
STRATEGIES = {
    "archive", "binary", "npm-global", "uv-tool", "uv-python", "env", "link", "script", "vscode-ext", "git-repos",
}
SCRIPT_PATH = re.compile(r"^scripts/[A-Za-z0-9._-]+\.sh$")
PACKAGE_STRATEGIES = {"npm-global", "uv-tool", "vscode-ext"}
VSCODE_OPTIONS = {"pre_release", "profile", "profiles"}
FORBIDDEN = re.compile(r"(^|[\s;&|(`])(sudo|su|pkexec|doas)(\s|$)")


class ManifestError(ValueError):
    pass


class _Context(dict):
    def __missing__(self, key: str) -> str:
        raise ManifestError(f"unknown placeholder {{{key}}}")


def render(value: Any, context: dict[str, str]) -> Any:
    if isinstance(value, str):
        return value.format_map(_Context(context))
    if isinstance(value, list):
        return [render(item, context) for item in value]
    if isinstance(value, dict):
        return {key: render(item, context) for key, item in value.items()}
    return value


@dataclass
class ToolSpec:
    data: dict[str, Any]
    path: Path | None = None
    script_sha: str = ""  # sha256 of the script file, for script recipes

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def strategy(self) -> str:
        return self.data["strategy"]

    @property
    def version(self) -> str:
        return str(self.data.get("version", ""))

    @property
    def kind(self) -> str:
        return self.data.get("kind", "tool")

    @property
    def requires(self) -> list[str]:
        return list(self.data.get("requires", []))

    @property
    def source(self) -> dict[str, Any]:
        return dict(self.data.get("source", {}))

    @property
    def expose(self) -> dict[str, Any]:
        return dict(self.data.get("expose", {}))

    @property
    def packages(self) -> list[str]:
        return list(self.data.get("packages", []))

    @property
    def recipe_hash(self) -> str:
        relevant = {k: v for k, v in self.data.items() if k != "meta"}
        if self.script_sha:
            relevant["_script"] = self.script_sha
        return sha256_text(json.dumps(relevant, sort_keys=True))[:16]


def validate(data: dict[str, Any], origin: str = "") -> list[str]:
    where = f"{origin}: " if origin else ""
    errors: list[str] = []
    name = data.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append(f"{where}invalid or missing name {name!r}")
    strategy = data.get("strategy")
    if strategy not in STRATEGIES:
        errors.append(f"{where}unknown strategy {strategy!r} (known: {', '.join(sorted(STRATEGIES))})")
    if strategy in {"archive", "binary"}:
        if not data.get("version"):
            errors.append(f"{where}'version' is required for {strategy}")
        url = data.get("source", {}).get("url", "")
        if not url:
            errors.append(f"{where}source.url is required for {strategy}")
    if strategy in PACKAGE_STRATEGIES and not isinstance(data.get("packages", []), list):
        errors.append(f"{where}'packages' must be a list")
    if strategy == "vscode-ext":
        options = data.get("package_options", {})
        if not isinstance(options, dict):
            errors.append(f"{where}'package_options' must be a table")
        else:
            packages = {str(package).lower() for package in data.get("packages", [])}
            for extension, option in options.items():
                if str(extension).lower() not in packages:
                    errors.append(f"{where}package_options references unmanaged extension {extension!r}")
                if not isinstance(option, dict):
                    errors.append(f"{where}options for {extension!r} must be a table")
                    continue
                unknown = set(option) - VSCODE_OPTIONS
                if unknown:
                    errors.append(
                        f"{where}unsupported options for {extension!r}: {', '.join(sorted(unknown))} "
                        f"(known: {', '.join(sorted(VSCODE_OPTIONS))})"
                    )
                if "pre_release" in option and not isinstance(option["pre_release"], bool):
                    errors.append(f"{where}{extension!r}.pre_release must be true or false")
                if "profile" in option and not _profile_name(option["profile"]):
                    errors.append(f"{where}{extension!r}.profile must be a non-empty string")
                profiles = option.get("profiles", [])
                if not isinstance(profiles, list) or not all(_profile_name(item) for item in profiles):
                    errors.append(f"{where}{extension!r}.profiles must be a list of profile names")
    if strategy == "git-repos":
        errors += _validate_repos(data.get("repos", {}), where)
    if strategy == "uv-python" and not (data.get("versions") or data.get("version")):
        errors.append(f"{where}uv-python needs 'versions'")
    if strategy == "script":
        if not data.get("version"):
            errors.append(f"{where}'version' is required for script")
        if not SCRIPT_PATH.match(str(data.get("script", ""))):
            errors.append(f"{where}'script' must look like scripts/<name>.sh")
    if strategy == "link" and not isinstance(data.get("links"), dict):
        errors.append(f"{where}link needs a [links] table")
    if not isinstance(data.get("requires", []), list):
        errors.append(f"{where}'requires' must be a list")
    for function in data.get("expose", {}).get("lazy", {}):
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", function):
            errors.append(f"{where}invalid shell function name in expose.lazy: {function!r}")
    unknown_when = set(data.get("when", {})) - {"arch"}
    if unknown_when:
        errors.append(f"{where}unsupported 'when' keys: {', '.join(sorted(unknown_when))}")
    body = json.dumps({k: v for k, v in data.items() if k != "meta"})
    if "/goinfre/" in body:
        errors.append(f"{where}literal /goinfre/ path; use {{root}}, {{tools}}, {{cache}} or {{goinfre}}")
    for text in _strings(data):
        if FORBIDDEN.search(text):
            errors.append(f"{where}privilege escalation is not allowed: {text!r}")
            break
    return errors


def _validate_repos(repos: Any, where: str) -> list[str]:
    if not isinstance(repos, dict):
        return [f"{where}'repos' must be a table"]
    errors: list[str] = []
    for name, entry in repos.items():
        if not isinstance(entry, dict):
            errors.append(f"{where}repos.{name} must be a table")
            continue
        for key in ("remote", "path"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                errors.append(f"{where}repos.{name}.{key} is required")
        secrets = entry.get("secrets", [])
        if not isinstance(secrets, list) or not all(
            isinstance(s, str) and s and not s.startswith("/") and ".." not in s.split("/") and s.split("/")[0] != ".git"
            for s in secrets
        ):
            errors.append(f"{where}repos.{name}.secrets must be paths inside the repo")
        unknown = set(entry) - {"remote", "path", "secrets"}
        if unknown:
            errors.append(f"{where}repos.{name}: unknown keys {', '.join(sorted(unknown))}")
    return errors


def _profile_name(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    return []


def load_specs(paths: Paths) -> dict[str, ToolSpec]:
    specs: dict[str, ToolSpec] = {}
    errors: list[str] = []
    if not paths.tools_d.is_dir():
        return specs
    for file in sorted(paths.tools_d.glob("*.toml")):
        try:
            with open(file, "rb") as handle:
                data = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as caught:
            errors.append(f"{file.name}: {caught}")
            continue
        problems = validate(data, file.name)
        if problems:
            errors.extend(problems)
            continue
        if data["name"] in specs:
            errors.append(f"{file.name}: duplicate tool name {data['name']!r}")
            continue
        spec = ToolSpec(data, file)
        if spec.strategy == "script":
            script = paths.repo / data["script"]
            if not script.is_file():
                errors.append(f"{file.name}: script {data['script']} not found")
                continue
            spec.script_sha = sha256_text(script.read_text())
        specs[data["name"]] = spec
    if errors:
        raise ManifestError("invalid manifest:\n  " + "\n  ".join(errors))
    return specs


def spec_file(paths: Paths, name: str) -> Path:
    return paths.tools_d / f"{name}.toml"


def save_spec(paths: Paths, data: dict[str, Any]) -> Path:
    problems = validate(data)
    if problems:
        raise ManifestError("; ".join(problems))
    target = spec_file(paths, data["name"])
    header = "Managed by 42space. Hand edits are fine; run `42space sync` afterwards."
    atomic_write(target, tomlw.dumps(data, header=header))
    return target


def read_spec_data(paths: Paths, name: str) -> dict[str, Any] | None:
    target = spec_file(paths, name)
    if not target.exists():
        return None
    with open(target, "rb") as handle:
        return tomllib.load(handle)


def topo_order(specs: dict[str, ToolSpec]) -> list[str]:
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(name: str, chain: list[str]) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise ManifestError("dependency cycle: " + " -> ".join(chain + [name]))
        if name not in specs:
            raise ManifestError(f"{chain[-1]} requires unknown tool {name!r}")
        state[name] = 1
        for requirement in specs[name].requires:
            visit(requirement, chain + [name])
        state[name] = 2
        order.append(name)

    for name in sorted(specs):
        visit(name, [])
    return order


def compute_generation(paths: Paths) -> str:
    parts = [f"schema={SCHEMA}"]
    files = [paths.config_file, paths.env_file, paths.lock_file]
    if paths.tools_d.is_dir():
        files += sorted(paths.tools_d.glob("*.toml"))
    if (paths.repo / "scripts").is_dir():
        files += sorted((paths.repo / "scripts").glob("*.sh"))
    for file in files:
        if file.exists():
            parts.append(f"{file.name}\0{file.read_text()}")
    return sha256_text("\n\0".join(parts))[:20]


def write_generation(paths: Paths) -> str:
    generation = compute_generation(paths)
    current = paths.generation_file.read_text().strip() if paths.generation_file.exists() else ""
    if current != generation:
        atomic_write(paths.generation_file, generation + "\n")
    return generation


# package specs inside package sets (npm, uv, VS Code)


def package_name(spec_string: str) -> str:
    """'@scope/pkg@1.2' -> '@scope/pkg', 'ruff==0.6' -> 'ruff'."""
    if spec_string.startswith("@"):
        scope, _, rest = spec_string[1:].partition("/")
        return "@" + scope + "/" + rest.split("@", 1)[0]
    return re.split(r"[@=<>~!\[ ]", spec_string, maxsplit=1)[0]


def unpinned(spec_string: str) -> bool:
    return package_name(spec_string) == spec_string

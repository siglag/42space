"""Desired state: one TOML file per managed tool in ``tools.d/``."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import tomlw
from .config import SCHEMA
from .fsutil import atomic_write, sha256_text
from .paths import Paths

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
STRATEGIES = {"archive", "binary", "npm-global", "uv-tool", "uv-python", "env", "link"}
PACKAGE_STRATEGIES = {"npm-global", "uv-tool"}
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
    if strategy == "uv-python" and not (data.get("versions") or data.get("version")):
        errors.append(f"{where}uv-python needs 'versions'")
    if strategy == "link" and not isinstance(data.get("links"), dict):
        errors.append(f"{where}link needs a [links] table")
    if not isinstance(data.get("requires", []), list):
        errors.append(f"{where}'requires' must be a list")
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


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    return []

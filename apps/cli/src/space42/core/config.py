"""Global settings (config.toml) and managed environment (env.toml)."""

from __future__ import annotations

import copy
import re
import tomllib
from typing import Any

from space42.core.paths import Paths
from space42.lib import tomlw
from space42.lib.fs import atomic_write

SCHEMA = 2

DEFAULT_CONFIG: dict[str, Any] = {
    "schema": SCHEMA,
    "storage": {"home_warn_pct": 80, "home_block_pct": 95},
    "restore": {
        # off | notify | background (background also prints a notice)
        "on_login": "background",
        "parallel_downloads": 4,
        "retry_minutes": 10,
    },
    "remote": {"auto_commit": True, "auto_push": False},
    # Background change detection (started from the shell at most this often).
    # shell_hook records install-like commands (redacted) so scans can draft recipes.
    "observe": {"background_scan": True, "scan_interval_h": 6, "shell_hook": True},
    # Cache/prefix policies: keep bulky, regenerable data in goinfre.
    "policies": {
        "npm": {
            "enabled": True,
            "env": {
                "NPM_CONFIG_CACHE": "{cache}/npm",
                "NPM_CONFIG_PREFIX": "{tools}/npm-global",
            },
            "path": ["{tools}/npm-global/bin"],
        },
        # pnpm >= 10 reads pnpm_config_*, older releases npm_config_*.
        "pnpm": {
            "enabled": True,
            "env": {"pnpm_config_store_dir": "{cache}/pnpm-store", "npm_config_store_dir": "{cache}/pnpm-store"},
        },
        "corepack": {"enabled": True, "env": {"COREPACK_HOME": "{cache}/corepack"}},
        "uv": {
            "enabled": True,
            "env": {
                "UV_CACHE_DIR": "{cache}/uv",
                "UV_PYTHON_INSTALL_DIR": "{tools}/uv-python",
                "UV_TOOL_DIR": "{tools}/uv-tools/tools",
                "UV_TOOL_BIN_DIR": "{tools}/uv-tools/bin",
            },
            "path": ["{tools}/uv-tools/bin"],
        },
        "pip": {"enabled": True, "env": {"PIP_CACHE_DIR": "{cache}/pip"}},
        "go": {
            "enabled": True,
            "env": {"GOMODCACHE": "{cache}/go-mod", "GOCACHE": "{cache}/go-build"},
        },
        "xdg-cache": {"enabled": False, "env": {"XDG_CACHE_HOME": "{cache}/xdg"}},
    },
}

CONFIG_TEMPLATE = """\
# 42space settings. Only overrides go here; defaults live in the app.
# Run `42space sync` after editing.
schema = 2

[restore]
# What a new or out-of-date machine does when a shell starts:
#   "background" restore automatically and print a notice (default)
#   "notify"     only print a one-line hint
#   "off"        do nothing
on_login = "background"

[observe]
# background_scan = true   # look for untracked changes in the background
# scan_interval_h = 6
# shell_hook = true        # record install-like commands to help draft recipes

# [policies.xdg-cache]
# enabled = true          # move ~/.cache to goinfre for shells (big HOME saver)
"""


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _load_toml(path) -> dict[str, Any]:
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def load_config(paths: Paths) -> dict[str, Any]:
    config = copy.deepcopy(DEFAULT_CONFIG)
    if paths.config_file.exists():
        try:
            config = deep_merge(config, _load_toml(paths.config_file))
        except tomllib.TOMLDecodeError as caught:
            raise ValueError(f"{paths.config_file}: {caught}") from caught
    return config


def load_env(paths: Paths) -> dict[str, Any]:
    data: dict[str, Any] = {"vars": {}, "path": []}
    if paths.env_file.exists():
        try:
            loaded = _load_toml(paths.env_file)
        except tomllib.TOMLDecodeError as caught:
            raise ValueError(f"{paths.env_file}: {caught}") from caught
        data["vars"] = dict(loaded.get("vars", {}))
        data["path"] = list(loaded.get("path", []))
    return data


def save_env(paths: Paths, data: dict[str, Any]) -> None:
    body = {"path": data.get("path", []), "vars": data.get("vars", {})}
    header = (
        "Managed environment. Values may use {home} {user} {goinfre} {root} {cache} {tools}.\n"
        "Edit with `42space env` / `42space path`, or by hand followed by `42space sync`."
    )
    atomic_write(paths.env_file, tomlw.dumps(body, header=header))


def set_value(paths: Paths, section: str, key: str, value: bool) -> bool:
    """Set ``[section] key`` in config.toml, keeping comments and layout. Returns True if it changed."""
    text = paths.config_file.read_text() if paths.config_file.exists() else CONFIG_TEMPLATE
    literal = "true" if value else "false"
    lines = text.splitlines()
    header = next((i for i, line in enumerate(lines) if line.strip() == f"[{section}]"), None)
    if header is None:
        lines += ["", f"[{section}]", f"{key} = {literal}"]
    else:
        end = next((i for i in range(header + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        existing = next(
            (i for i in range(header + 1, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None
        )
        if existing is None:
            lines.insert(header + 1, f"{key} = {literal}")
        else:
            lines[existing] = f"{key} = {literal}"
    updated = "\n".join(lines) + "\n"
    tomllib.loads(updated)  # never write a file that no longer parses
    if updated == text:
        return False
    atomic_write(paths.config_file, updated)
    return True

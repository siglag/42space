"""Machine identity, platform facts and the per-machine marker in goinfre."""

from __future__ import annotations

import json
import os
import platform
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from space42.core.config import SCHEMA
from space42.core.paths import Paths
from space42.lib.fs import atomic_write


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def hostname() -> str:
    return socket.gethostname().split(".")[0]


def machine_id() -> str:
    forced = os.environ.get("SPACE42_MACHINE_ID")
    if forced:
        return forced
    try:
        return Path("/etc/machine-id").read_text().strip() or hostname()
    except OSError:
        return hostname()


def os_release() -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                data[key] = value.strip().strip('"')
    except OSError:
        pass
    return data


def facts() -> dict[str, Any]:
    release = os_release()
    libc, libc_version = platform.libc_ver()
    return {
        "arch": platform.machine(),
        "libc": f"{libc} {libc_version}".strip(),
        "os": f"{release.get('ID', 'unknown')} {release.get('VERSION_ID', '')}".strip(),
        "hostname": hostname(),
    }


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        # Keep the evidence, then behave as if it never existed.
        try:
            os.replace(path, path.with_name(f"{path.name}.corrupt.{int(datetime.now().timestamp())}"))
        except OSError:
            pass
        return None


def write_json(path: Path, data: dict[str, Any]) -> None:
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_marker(paths: Paths) -> dict[str, Any] | None:
    marker = read_json(paths.marker)
    if marker and marker.get("machine_id") != machine_id():
        return None
    return marker


def write_marker(paths: Paths, generation: str, summary: dict[str, Any]) -> None:
    marker = read_marker(paths) or {"created": now()}
    marker.update(
        schema=SCHEMA,
        machine_id=machine_id(),
        hostname=hostname(),
        last_sync=summary,
        generation=generation,
    )
    write_json(paths.marker, marker)


def applied_generation(paths: Paths) -> str:
    try:
        return paths.applied.read_text().strip()
    except OSError:
        return ""

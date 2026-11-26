"""Strategies that only contribute environment variables, PATH entries and links."""

from __future__ import annotations

from pathlib import Path

from space42.core.manifest import ToolSpec
from space42.engine.strategies.base import RunEnv, Strategy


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

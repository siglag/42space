"""Install strategies. Each one knows where a tool lives, how to install it,
how to check it cheaply and which executables it exposes."""

from __future__ import annotations

from space42.core.manifest import ToolSpec
from space42.engine.strategies.archive import ArchiveStrategy, BinaryStrategy
from space42.engine.strategies.base import RunEnv, Strategy
from space42.engine.strategies.env import EnvStrategy, LinkStrategy
from space42.engine.strategies.packages import NpmGlobalStrategy, UvPythonStrategy, UvToolStrategy
from space42.engine.strategies.repos import GitReposStrategy
from space42.engine.strategies.script import ScriptStrategy
from space42.engine.strategies.vscode import VscodeExtensionStrategy

__all__ = ["STRATEGY_TABLE", "RunEnv", "Strategy", "get"]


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

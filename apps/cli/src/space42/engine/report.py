"""What a sync did: one step per tool, and the exit codes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from space42.core import machine
from space42.core.manifest import ToolSpec

EXIT_OK, EXIT_ERROR, EXIT_PARTIAL, EXIT_OFFLINE = 0, 1, 10, 20


@dataclass
class Step:
    name: str
    action: str  # skip | install | repair | system | unsupported | failed | blocked | offline | approval
    reason: str = ""
    prefix: Path | None = None
    error: str = ""
    kept: str = ""  # version still exposed because the new one could not be installed
    kept_spec: ToolSpec | None = None  # the recipe that produced the kept install

    @property
    def exposed(self) -> bool:
        return self.prefix is not None and (self.action in ("skip", "install", "repair") or bool(self.kept))


@dataclass
class Report:
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def count(self, *actions: str) -> int:
        return sum(1 for step in self.steps if step.action in actions)

    @property
    def failed(self) -> int:
        return self.count("failed", "blocked")

    @property
    def offline(self) -> int:
        return self.count("offline")

    def summary(self) -> dict[str, Any]:
        return {
            "at": machine.now(),
            "ok": self.count("skip", "install", "repair", "system"),
            "failed": self.failed,
            "offline": self.offline,
            "unsupported": self.count("unsupported"),
            "approval": self.count("approval"),
            "secs": round(self.seconds, 1),
        }

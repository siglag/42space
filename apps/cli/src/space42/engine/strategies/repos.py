"""Git repositories cloned into goinfre, with their secret files linked from HOME."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from space42.core.manifest import ToolSpec, render
from space42.engine.strategies.base import RunEnv, Strategy
from space42.integrations import repos
from space42.lib.net import OfflineError, offline_forced


class GitReposStrategy(Strategy):
    """Git repositories in goinfre: cloned from their remote where missing, with
    their secret files linked back in from HOME (see space42.integrations.repos)."""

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

        errors: list[str] = []
        for name, entry in self.entries(env, spec).items():
            path = entry["path"]
            if path.exists() and not repos.is_repo(path):
                problem = repos.adopt_directory(env.paths, name, path, entry["secrets"])
                if problem:
                    errors.append(f"{name}: {problem}")
                    continue
                env.log(f"{name}: {path} held only secret files; they were saved to HOME")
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

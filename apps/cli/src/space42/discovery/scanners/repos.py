"""Git repos in goinfre that are not synced, and new secret files in synced ones."""

from __future__ import annotations

from pathlib import Path

from space42.core.manifest import ToolSpec, render
from space42.core.paths import Paths
from space42.discovery.inbox import Candidate
from space42.integrations import repos


def _shown(items: list[str]) -> str:
    return ", ".join(items[:3]) + (", …" if len(items) > 3 else "")


def repositories(paths: Paths, specs: dict[str, ToolSpec]) -> list[Candidate]:
    if not paths.goinfre_available():
        return []
    spec = specs.get(repos.SPEC_NAME)
    synced = {}
    for name, entry in (spec.data.get("repos", {}) if spec else {}).items():
        synced[Path(render(entry["path"], paths.template_context()))] = (name, set(entry.get("secrets", [])))
    found: list[Candidate] = []
    for repo in repos.find_repos(paths.goinfre_user, skip={paths.root}):
        shown = paths.templated(str(repo))
        secrets = repos.detect_secrets(repo)
        if repo in synced:
            name, known = synced[repo]
            for secret in sorted(set(secrets) - known):
                found.append(Candidate("repo", f"{shown}:{secret}", f"new secret file {secret} in synced repo {name}",
                                       {"type": "add", "target": f"repo:{repo}", "flags": ["--secret", secret]}))
            continue
        if not repos.origin(repo):
            found.append(Candidate("repo", shown, f"git repo {shown} has no remote",
                                   hint="add one and push (git remote add origin <url>); repos sync through it"))
            continue
        extra = f" + {len(secrets)} secret file(s): {_shown(secrets)}" if secrets else ""
        found.append(Candidate("repo", shown, f"git repo {shown} is not synced{extra}",
                               {"type": "add", "target": f"repo:{repo}"},
                               hint="other machines clone it from its remote; secrets stay in HOME, never in git"))
    return found

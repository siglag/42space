"""add/remove repo:<path> and the repos command: git repos synced by remote + secret files."""

from __future__ import annotations

import re
from pathlib import Path

from space42.cli.ui import error, label, muted, pad, success, warning
from space42.core import machine, manifest
from space42.core.paths import Paths
from space42.engine import strategies
from space42.integrations import repos


def _new_spec() -> dict:
    return {"name": repos.SPEC_NAME, "kind": "repos", "strategy": "git-repos", "repos": {}}


def _short(paths: Paths, path: Path) -> str:
    return paths.templated(str(path))


def _find(data: dict, paths: Paths, ident: str) -> str | None:
    """Repo entry by name or by path."""
    if ident in data.get("repos", {}):
        return ident
    templated = paths.templated(str(Path(ident).expanduser().absolute()))
    return next((name for name, entry in data.get("repos", {}).items() if entry["path"] == templated), None)


def _unique_name(data: dict, repo: Path) -> str:
    base = re.sub(r"[^a-z0-9._-]+", "-", repo.name.lower()).strip("-.") or "repo"
    name, number = base, 2
    while name in data["repos"]:
        name, number = f"{base}-{number}", number + 1
    return name


def _check_secret(repo: Path, relative: str) -> str:
    """Validate a secret named on the command line; returns it normalised."""
    relative = Path(relative).as_posix().removeprefix("./")
    if not repos.valid_secret_path(relative):
        raise manifest.ManifestError(f"{relative!r} must be a path inside the repo")
    if not (repo / relative).is_file() and not (repo / relative).is_symlink():
        raise manifest.ManifestError(f"{repo / relative} does not exist")
    if repos.tracked(repo, relative):
        raise manifest.ManifestError(f"{relative} is committed to the repo, so it already travels with it")
    if not repos.ignored(repo, relative):
        print(warning(f"  {relative} is not in .gitignore; add it so it is never committed by accident"))
    return relative


def _unpushed_hint(repo: Path) -> None:
    process = repos.git(repo, "rev-list", "--count", "@{u}..HEAD")
    if process.returncode != 0:
        print(warning("  this branch has no upstream: other machines only get what is pushed to the remote"))
    elif process.stdout.strip() not in ("", "0"):
        print(warning(f"  {process.stdout.strip()} local commit(s) are not pushed: other machines will not get them"))


def add_repo(paths: Paths, location: str, extra_secrets: list[str]) -> tuple[str, str]:
    repo = Path(location).expanduser().absolute()
    if not repos.is_repo(repo):
        raise manifest.ManifestError(f"{repo} is not a git repository (no .git inside)")
    if repo.is_relative_to(paths.home):
        raise manifest.ManifestError(f"{repo} is in HOME, which every machine already shares; nothing to sync")
    remote = repos.origin(repo)
    if not remote:
        raise manifest.ManifestError(
            f"{repo} has no 'origin' remote. Other machines clone it from there, so add one and push first:\n"
            "  git remote add origin <url> && git push -u origin HEAD"
        )
    data = manifest.read_spec_data(paths, repos.SPEC_NAME) or _new_spec()
    data.setdefault("repos", {})
    name = _find(data, paths, str(repo)) or _unique_name(data, repo)
    entry = data["repos"].get(name, {})
    detected = repos.detect_secrets(repo)
    secrets = sorted(set(entry.get("secrets", [])) | set(detected) | {_check_secret(repo, s) for s in extra_secrets})
    data["repos"][name] = {"remote": remote, "path": _short(paths, repo), "secrets": secrets}
    manifest.save_spec(paths, data)
    problems = [message for s in secrets if (message := repos.link_secret(paths, name, repo, s))]
    print(f"{success('syncing repo')} {name}: {remote} → {_short(paths, repo)}")
    if secrets:
        print(f"  secret files: {', '.join(secrets)}")
        print(muted(f"  kept in {paths.secrets / name} (HOME, mode 600), never in git; linked into the repo"))
    else:
        print(muted("  no secret files found (.env, *.pem, ...); add one with --secret <path>"))
    for message in problems:
        print(warning(f"  {message}"))
    _unpushed_hint(repo)
    return repos.SPEC_NAME, f"42space: sync repo {name}"


def remove_repo(paths: Paths, ident: str, secrets: list[str]) -> str | None:
    """Stop syncing a repo (or only some of its secrets). The clone stays; secrets become real files again."""
    data = manifest.read_spec_data(paths, repos.SPEC_NAME) or _new_spec()
    name = _find(data, paths, ident)
    if name is None:
        known = ", ".join(sorted(data.get("repos", {}))) or "none"
        raise manifest.ManifestError(f"{ident} is not a synced repo (synced: {known})")
    entry = data["repos"][name]
    repo = Path(manifest.render(entry["path"], paths.template_context()))
    dropping = [Path(s).as_posix().removeprefix("./") for s in secrets] or list(entry.get("secrets", []))
    unknown = sorted(set(dropping) - set(entry.get("secrets", [])))
    if unknown:
        raise manifest.ManifestError(f"{', '.join(unknown)} not synced for {name}")
    for secret in dropping:
        repos.unlink_secret(paths, name, repo, secret)
    if secrets:
        entry["secrets"] = [s for s in entry["secrets"] if s not in dropping]
        print(f"{success('stopped syncing')} {', '.join(dropping)} of {name} {muted('(a real copy stays in the repo)')}")
        message = f"42space: stop syncing secrets of {name}"
    else:
        del data["repos"][name]
        print(f"{success('stopped syncing')} repo {name} {muted('(the clone stays where it is)')}")
        message = f"42space: stop syncing repo {name}"
    if dropping:
        print(muted(f"  saved copies stay in {paths.secrets / name}; delete them when no longer needed"))
    manifest.save_spec(paths, data)
    return message


def cmd_repos(paths: Paths, args) -> int:
    spec = manifest.load_specs(paths).get(repos.SPEC_NAME)
    if spec is None or not spec.data.get("repos"):
        print("no repos synced yet")
        print(muted("  42space add repo:<path>          sync a git repo in goinfre (remote + secret files)"))
        print(muted("  42space scan && 42space review   find the repos in goinfre"))
        return 0
    env = strategies.RunEnv(paths=paths, facts=machine.facts())
    strategy = strategies.get(spec)
    entries = strategy.entries(env, spec)
    problems = strategy.problems(env, spec) if paths.goinfre_available() else {}
    print(label(f"synced repos ({len(entries)})"))
    width = max(len(name) for name in entries) + 2
    for name, entry in sorted(entries.items()):
        count = len(entry["secrets"])
        secrets = f"{count} secret file{'s' if count != 1 else ''}" if count else muted("no secrets")
        state = error("✗ " + problems[name]) if name in problems else success("✓ in place")
        print(f"  {pad(name, width)}{pad(secrets, 17)}{state}")
        print(muted(f"  {' ' * width}{_short(paths, entry['path'])} ← {entry['remote']}"))
    if problems:
        print(muted("\nrun `42space sync` to clone missing repos and link their secrets"))
    return 0

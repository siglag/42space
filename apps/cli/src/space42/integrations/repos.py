"""Git repositories kept in goinfre: remembered by their remote, plus their secret files.

Only the remote and the secret files are synced. On another machine the repo
is cloned again from its remote; the secret files (.env and friends, which are
git-ignored and therefore not in the remote) live in HOME under
``~/.local/state/42space/secrets/<repo>/`` and are symlinked into the clone.
HOME follows you to every 42 machine, so secrets never enter the env repo, its
git history or any remote."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from space42.core.paths import Paths
from space42.lib.fs import move_file

SPEC_NAME = "repos"
MAX_SECRET_BYTES = 1 << 20
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "vendor", "dist", "build", "target", "__pycache__", ".cache",
             ".next", ".turbo", ".gradle", ".idea", ".vscode"}
SECRET_PATTERNS = (
    ".env", ".env.*", "*.env", ".envrc", ".npmrc", ".pypirc", ".netrc",
    "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa*", "id_ecdsa*", "id_ed25519*",
    "credentials*.json", "service-account*.json", "*secret*",
)
NOT_SECRETS = re.compile(r"\.(example|sample|template|dist|defaults?|tpl)$|\.pub$", re.IGNORECASE)


def git(directory: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(directory), *args], check=check, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


def is_repo(directory: Path) -> bool:
    return (directory / ".git").exists()


def origin(directory: Path) -> str | None:
    process = git(directory, "config", "--get", "remote.origin.url")
    return process.stdout.strip() or None


def find_repos(root: Path, skip: set[Path], depth: int = 3) -> list[Path]:
    """Git repositories under ``root`` (not inside other repos, not under ``skip``)."""
    found: list[Path] = []

    def walk(directory: Path, level: int) -> None:
        try:
            children = sorted(entry for entry in directory.iterdir() if entry.is_dir() and not entry.is_symlink())
        except OSError:
            return
        for child in children:
            if child in skip or child.name in SKIP_DIRS:
                continue
            if is_repo(child):
                found.append(child)
            elif level < depth and not child.name.startswith("."):
                walk(child, level + 1)

    walk(root, 1)
    return found


def looks_secret(relative: str) -> bool:
    name = relative.rsplit("/", 1)[-1]
    return not NOT_SECRETS.search(name) and any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_PATTERNS)


def tracked(repo: Path, relative: str) -> bool:
    return git(repo, "ls-files", "--error-unmatch", "--", relative).returncode == 0


def ignored(repo: Path, relative: str) -> bool:
    return git(repo, "check-ignore", "-q", "--", relative).returncode == 0


def detect_secrets(repo: Path) -> list[str]:
    """Small git-ignored files whose names look like secrets (.env, *.pem, ...), relative to the repo."""
    candidates: list[str] = []
    for directory, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            path = Path(directory, name)
            relative = path.relative_to(repo).as_posix()
            if not looks_secret(relative):
                continue
            try:
                if path.is_symlink() or path.stat().st_size > MAX_SECRET_BYTES:
                    continue
            except OSError:
                continue
            candidates.append(relative)
    if not candidates:
        return []
    process = subprocess.run(["git", "-C", str(repo), "check-ignore", "--stdin"], input="\n".join(candidates),
                             capture_output=True, text=True, check=False)
    return sorted(set(process.stdout.split("\n")) - {""})


def valid_secret_path(relative: str) -> bool:
    parts = Path(relative).parts
    return bool(parts) and not Path(relative).is_absolute() and ".." not in parts and parts[0] != ".git"


def store_path(paths: Paths, name: str, relative: str) -> Path:
    return paths.secrets / name / relative


def _private(store: Path, top: Path) -> None:
    os.chmod(store, 0o600)
    for parent in store.parents:
        if parent == top.parent:
            break
        os.chmod(parent, 0o700)


def link_secret(paths: Paths, name: str, repo: Path, relative: str) -> str | None:
    """Make ``repo/relative`` a symlink to its copy in HOME, capturing the file first if needed.
    Returns a message when something needs attention, None when all is well."""
    store = store_path(paths, name, relative)
    target = repo / relative
    message = None
    if target.is_symlink():
        if os.readlink(target) == str(store):
            return None if store.exists() else f"{relative}: the saved copy is gone ({store})"
        return f"{relative}: is a symlink to {os.readlink(target)}; left alone"
    if target.exists():
        if not target.is_file():
            return f"{relative}: is not a regular file; left alone"
        if is_repo(repo) and tracked(repo, relative):
            # git owns this file: moving it would show as deleted and break pulls. Leave it alone.
            return (f"{relative}: is tracked by git, so it is not linked from HOME "
                    f"(`git rm --cached {relative}` in the repo lets 42space keep it instead)")
        store.parent.mkdir(parents=True, exist_ok=True)
        if store.exists() and store.read_bytes() != target.read_bytes():
            # both changed: keep the newer copy, never lose the other
            backup = store.with_name(f"{store.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
            newer_here = target.stat().st_mtime > store.stat().st_mtime
            shutil.copy2(store if newer_here else target, backup)
            os.chmod(backup, 0o600)
            message = f"{relative}: this machine had a different copy; kept the newer one, the other is {backup}"
            if not newer_here:
                target.unlink()
        if target.exists():
            move_file(target, store)
    elif not store.exists():
        return f"{relative}: no saved copy yet (create it in the repo and run `42space sync`)"
    _private(store, paths.secrets)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(store)
    return message


def adopt_directory(paths: Paths, name: str, path: Path, secrets: list[str]) -> str | None:
    """Prepare a goinfre folder that is not a clone yet but holds only the listed secret files.

    The secrets move into HOME (their saved copy), the folder is cleared, and the caller can clone into it.
    Returns a message when the folder holds anything else, or when a saved copy would be overwritten."""
    if not path.exists():
        return None
    if not path.is_dir():
        return f"{path} exists and is not a directory"
    files = [item for item in path.rglob("*") if item.is_file() or item.is_symlink()]
    extra = sorted(str(item.relative_to(path)) for item in files if str(item.relative_to(path)) not in secrets)
    if extra:
        return (f"{path} exists but is not a git repo and holds files that are not secrets "
                f"({', '.join(extra[:3])}{' ...' if len(extra) > 3 else ''}); move it away to let 42space clone")
    different = []
    for item in files:
        relative = str(item.relative_to(path))
        store = store_path(paths, name, relative)
        if store.exists() and store.read_bytes() != item.read_bytes():
            different.append(relative)
    if different:  # two different copies: never guess which one is right
        return (f"{path}: a saved copy of {', '.join(different)} differs from this one in HOME; "
                "compare them and remove one, then sync again")
    for item in files:
        relative = str(item.relative_to(path))
        store = store_path(paths, name, relative)
        store.parent.mkdir(parents=True, exist_ok=True)
        if store.exists():
            item.unlink()  # the same secret is already saved: the duplicate here goes
        else:
            move_file(item, store)
        _private(store, paths.secrets)
    for directory in sorted((d for d in path.rglob("*") if d.is_dir()), key=lambda d: len(d.parts), reverse=True):
        directory.rmdir()
    path.rmdir()
    return None


def secret_ok(paths: Paths, name: str, repo: Path, relative: str) -> bool:
    store = store_path(paths, name, relative)
    target = repo / relative
    if target.is_symlink():
        return os.readlink(target) == str(store)
    return not target.exists() and not store.exists()  # nothing saved and nothing to save: nothing to do


def unlink_secret(paths: Paths, name: str, repo: Path, relative: str) -> None:
    """Put a real copy back in the clone (the saved copy in HOME is kept)."""
    store = store_path(paths, name, relative)
    target = repo / relative
    if target.is_symlink() and os.readlink(target) == str(store) and store.exists():
        target.unlink()
        shutil.copy2(store, target)

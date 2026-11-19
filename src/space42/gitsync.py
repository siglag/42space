"""The environment repo (~/.config/42space) as a git repository."""

from __future__ import annotations

import shutil
import subprocess

from .fsutil import atomic_write
from .paths import Paths

GITIGNORE = """\
# machine-derived or private files: never commit
.generation
state.json
secrets/
*.local.toml
"""


def available() -> bool:
    return shutil.which("git") is not None


def git(paths: Paths, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    process = subprocess.run(
        ["git", "-C", str(paths.repo), *args], check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL
    )
    if check and process.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {(process.stderr or process.stdout).strip()}")
    return process


def is_repo(paths: Paths) -> bool:
    return (paths.repo / ".git").exists()


def ensure_repo(paths: Paths) -> bool:
    if not available():
        return False
    paths.repo.mkdir(parents=True, exist_ok=True)
    ignore = paths.repo / ".gitignore"
    if not ignore.exists():
        atomic_write(ignore, GITIGNORE)
    if not is_repo(paths):
        git(paths, "init", "-q", "-b", "main")
    return True


def commit(paths: Paths, message: str) -> bool:
    """Commit everything in the repo if anything changed. Returns True if committed."""
    if not is_repo(paths):
        return False
    git(paths, "add", "-A")
    if git(paths, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    git(paths, "commit", "-q", "-m", message)
    return True


def remote_url(paths: Paths) -> str | None:
    if not is_repo(paths):
        return None
    process = git(paths, "remote", "get-url", "origin", check=False)
    return process.stdout.strip() if process.returncode == 0 else None


def set_remote(paths: Paths, url: str) -> None:
    ensure_repo(paths)
    if remote_url(paths) is None:
        git(paths, "remote", "add", "origin", url)
    else:
        git(paths, "remote", "set-url", "origin", url)


def push(paths: Paths) -> str:
    commit(paths, "42space: snapshot")
    return git(paths, "push", "-u", "origin", "main").stderr.strip()


def pull(paths: Paths) -> str:
    process = git(paths, "pull", "--ff-only", "origin", "main", check=False)
    if process.returncode != 0:
        raise RuntimeError(
            "pull failed (no fast-forward possible?). Resolve manually in "
            f"{paths.repo}:\n{(process.stderr or process.stdout).strip()}"
        )
    return process.stdout.strip()

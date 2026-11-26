"""The environment repo (~/.config/42space) as a git repository."""

from __future__ import annotations

import shutil
import subprocess

from space42.core.paths import Paths
from space42.lib.fs import atomic_write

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


# Used only when git has no identity configured, so commits still work on a fresh account
# and git never guesses an address from the machine's hostname.
FALLBACK_IDENTITY = ("42space", "42space@localhost")


def _identity_args(paths: Paths) -> list[str]:
    name = git(paths, "config", "user.name", check=False).stdout.strip()
    email = git(paths, "config", "user.email", check=False).stdout.strip()
    args = []
    if not name:
        args += ["-c", f"user.name={FALLBACK_IDENTITY[0]}"]
    if not email:
        args += ["-c", f"user.email={FALLBACK_IDENTITY[1]}"]
    return args


def commit(paths: Paths, message: str) -> bool:
    """Commit everything in the repo if anything changed. Returns True if committed."""
    if not is_repo(paths):
        return False
    git(paths, "add", "-A")
    if git(paths, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    git(paths, *_identity_args(paths), "commit", "-q", "-m", message)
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


def history(paths: Paths, limit: int = 0, patch: bool = False) -> list[dict[str, str]]:
    """Commits of the env repo, newest first: hash, relative date, subject (and patch)."""
    if not is_repo(paths) or git(paths, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode:
        return []
    args = ["log", "--format=%x1e%h%x1f%cr%x1f%s"]
    if limit:
        args.append(f"-{limit}")
    if patch:
        args += ["-p", "--stat"]
    commits = []
    for record in git(paths, *args).stdout.split("\x1e")[1:]:
        header, _, body = record.partition("\n")
        sha, when, subject = header.split("\x1f", 2)
        commits.append({"sha": sha, "when": when, "subject": subject, "patch": body.strip("\n")})
    return commits


def unpushed(paths: Paths) -> list[str] | None:
    """Short hashes of commits the remote does not have (None without a remote)."""
    if remote_url(paths) is None or git(paths, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode:
        return None
    tracking = git(paths, "rev-parse", "--verify", "-q", "refs/remotes/origin/main", check=False)
    ref = "HEAD" if tracking.returncode else "refs/remotes/origin/main..HEAD"  # never pushed: everything
    return git(paths, "log", "--format=%h", ref).stdout.split()


def uncommitted(paths: Paths) -> list[str]:
    """`git status --porcelain` lines: files changed but not committed."""
    if not is_repo(paths):
        return []
    return [line for line in git(paths, "status", "--porcelain", "--untracked-files=all").stdout.splitlines() if line.strip()]


def summary(paths: Paths) -> str | None:
    """'N commits not pushed, M files not committed', or None when there is nothing to share."""
    parts = []
    pending = unpushed(paths) or []
    if pending:
        parts.append(f"{len(pending)} commit{'s' if len(pending) != 1 else ''} not pushed")
    changes = uncommitted(paths)
    if changes:
        parts.append(f"{len(changes)} file{'s' if len(changes) != 1 else ''} not committed")
    return ", ".join(parts) or None

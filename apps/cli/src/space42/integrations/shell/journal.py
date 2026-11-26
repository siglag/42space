"""The command journal: install-like commands recorded by the shell hook.

The hook appends raw ``epoch<TAB>exit<TAB>cwd<TAB>command`` lines (no forks,
no Python). Ingestion redacts secrets, moves entries into a capped JSON-lines
log and truncates the raw file. Journal entries are evidence for drafting
recipes. They are never executed."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass

from space42.core.paths import Paths
from space42.lib.fs import atomic_write

MAX_BYTES = 512 * 1024

REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b([A-Za-z0-9_]*(?:token|secret|passw(?:or)?d|api[_-]?key|auth)[A-Za-z0-9_]*)=(\S+)"),
     r"\1=<redacted>"),
    (re.compile(r"(?i)(authorization:\s*)(?:(?:bearer|basic|token)\s+)?[^\s'\"]+"), r"\1<redacted>"),
    (re.compile(r"(?i)(--(?:token|password|passwd|api-key|secret)[= ])\S+"), r"\1<redacted>"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{20,}|sk-[\w-]{20,}|xox[abp]-[\w-]{10,})"),
     "<redacted>"),
    (re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1<redacted>@"),
]

URL = re.compile(r"https?://[^\s'\"|;&)<>]+")
ARCHIVE = re.compile(r"\.(tar\.gz|tgz|tar\.xz|txz|tar\.bz2|tbz2|tar\.zst|zip)$", re.IGNORECASE)
PIPED_INSTALLER = re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b")
SOURCE_BUILD = re.compile(r"(\./configure\b|\bmake\s+(\S+\s+)*install\b|\bcmake\s+--install\b|\bmeson\s+install\b)")


@dataclass
class Entry:
    t: int
    exit: int
    cwd: str
    cmd: str


def redact(text: str) -> str:
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def raw_file(paths: Paths):
    return paths.state_dir / "journal.raw"


def log_file(paths: Paths):
    return paths.state_dir / "journal.jsonl"


def ensure_raw(paths: Paths) -> None:
    """Create the raw file private, so shell appends keep mode 0600."""
    raw = raw_file(paths)
    if not raw.exists():
        paths.state_dir.mkdir(parents=True, exist_ok=True)
        raw.touch(mode=0o600)


def _parse(line: str) -> Entry | None:
    parts = line.rstrip("\n").split("\t", 3)
    if len(parts) != 4:
        return None
    try:
        return Entry(int(parts[0] or 0), int(parts[1] or 0), parts[2], redact(parts[3]))
    except ValueError:
        return None


def ingest(paths: Paths) -> list[Entry]:
    """Move raw hook output into the redacted log. Safe if interrupted:
    a leftover ``.processing`` file is picked up by the next run."""
    raw, processing = raw_file(paths), paths.state_dir / "journal.processing"
    if raw.exists() and raw.stat().st_size and not processing.exists():
        os.replace(raw, processing)
        ensure_raw(paths)
    if not processing.exists():
        return []
    entries = [e for e in map(_parse, processing.read_text(errors="replace").splitlines()) if e]
    log = log_file(paths)
    existing = log.read_text() if log.exists() else ""
    text = existing + "".join(json.dumps(asdict(e)) + "\n" for e in entries)
    if len(text) > MAX_BYTES:
        text = text[-MAX_BYTES:].split("\n", 1)[-1]
    atomic_write(log, text, mode=0o600)
    processing.unlink()
    return entries


def entries(paths: Paths) -> list[Entry]:
    log = log_file(paths)
    if not log.exists():
        return []
    result = []
    for line in log.read_text(errors="replace").splitlines():
        try:
            result.append(Entry(**json.loads(line)))
        except (ValueError, TypeError):
            continue
    return result


def clear(paths: Paths) -> None:
    for file in (log_file(paths), paths.state_dir / "journal.processing"):
        file.unlink(missing_ok=True)
    raw = raw_file(paths)
    if raw.exists():
        atomic_write(raw, "", mode=0o600)


# ---------------------------------------------------------------- analysis --
def downloads(entry: Entry) -> list[str]:
    if entry.exit != 0 or not re.search(r"\b(curl|wget)\b", entry.cmd):
        return []
    return URL.findall(entry.cmd)


def find_download(paths: Paths, directory_name: str) -> str | None:
    """Most recent successful download whose file name matches an unpacked directory."""
    stem = directory_name.lower()
    for entry in reversed(entries(paths)):
        for url in downloads(entry):
            filename = url.rstrip("/").rsplit("/", 1)[-1].lower()
            base = ARCHIVE.sub("", filename)
            if base and (base == stem or base.startswith(stem) or stem.startswith(base)):
                return url
    return None

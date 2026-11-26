"""quota and relocate: keep the HOME quota under control."""

from __future__ import annotations

from pathlib import Path

from space42.cli.commands.common import ensure_initialized, record_change, run_sync
from space42.cli.ui import fail, label, muted, success, warning
from space42.core.paths import Paths
from space42.lib.fs import human_bytes
from space42.maintenance import doctor, storage


def _short(paths: Paths, path: Path) -> str:
    return "~/" + path.relative_to(paths.home).as_posix() if path.is_relative_to(paths.home) else str(path)


def cmd_quota(paths: Paths, args) -> int:
    used, total, percent = doctor.home_usage(paths)
    usage = f"{human_bytes(used)} / {human_bytes(total)} ({percent:.0f}%)"
    print(f"{label('HOME')} {warning(usage) if percent >= 80 else usage}")
    entries = storage.known_entries(paths)
    if entries:
        print()
        print(label("reclaimable"))
        for entry in entries:
            if entry.size < 1 * 2**20:
                continue
            print(f"  {human_bytes(entry.size):>7}  {entry.kind:13} {_short(paths, entry.path)}")
            print(muted(f"           {entry.hint}"))
        caches = sum(e.size for e in entries if e.kind == storage.CACHE)
        reinstall = sum(e.size for e in entries if e.kind == storage.REINSTALLABLE)
        print(f"\n  caches {success(human_bytes(caches))} (safe), reinstallable {human_bytes(reinstall)}")
    if args.top:
        print()
        print(label(f"largest entries in HOME (top {args.top})"))
        for entry in storage.top_level(paths, args.top):
            print(f"  {human_bytes(entry.size):>7}  {_short(paths, entry.path)}")
    return 0


def cmd_relocate(paths: Paths, args) -> int:
    ensure_initialized(paths)
    target = Path(args.path).expanduser()
    try:
        destination = storage.relocate(paths, target, args.kind, accept_loss=args.accept_loss, drop=args.drop)
    except (storage.RelocateError, OSError) as caught:
        return fail(str(caught))
    print(f"{success('relocated')} {_short(paths, target.absolute())} → {destination}")
    print(muted("every machine now recreates the target; the symlink lives in HOME"))
    record_change(paths, f"42space: relocate {_short(paths, target.absolute())}")
    return run_sync(paths, quiet=True)

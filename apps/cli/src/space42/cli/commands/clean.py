"""clean: clear caches that programs rebuild on their own (browsers, for now)."""

from __future__ import annotations

from space42.cli.ui import label, muted, success, warning
from space42.core.paths import Paths
from space42.lib.fs import human_bytes
from space42.maintenance import browsers


def cmd_clean(paths: Paths, args) -> int:
    reports = browsers.clean(paths, dry_run=args.dry_run)
    if not reports:
        print(success("no browser caches found"))
        return 0
    print(label("browser caches" + (" (dry run)" if args.dry_run else "")))
    total = freed = 0
    for report in reports:
        status = warning("running: skipped") if report.running else muted("closed")
        print(f"  {report.browser:10} {human_bytes(report.size):>9}  {status}")
        for target in report.targets:
            print(muted(f"      {human_bytes(target.size):>9}  {browsers.describe(target.path, paths.home)}"))
        total += report.size
        freed += report.freed
    print()
    if args.dry_run:
        skipped = sum(report.size for report in reports if report.running)
        print(f"would free {human_bytes(total - skipped)}; run `42space clean browsers` to clear it")
    else:
        print(success(f"freed {human_bytes(freed)}"))
    if any(report.running for report in reports):
        print(muted("close the running browsers and run this again to clear their caches too"))
    return 0

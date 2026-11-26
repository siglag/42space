"""upgrade and rollback."""

from __future__ import annotations

import copy

from space42.cli.commands.common import ensure_initialized, record_change, run_sync
from space42.cli.commands.tools import pin_checksum
from space42.cli.ui import fail, muted, success, warning
from space42.core import catalog, lockfile, machine, manifest
from space42.core.paths import Paths
from space42.lib.net import OfflineError

VERSIONED = ("archive", "binary")
PACKAGE_SETS = ("npm-global", "uv-tool", "vscode-ext")


def _upgrade_versioned(paths: Paths, data: dict, target: str | None, facts: dict) -> str | None:
    """Move a downloaded tool to a new version; returns a change message or None."""
    current = str(data["version"])
    version = target or catalog.latest_version(data["name"], current)
    if version == current:
        print(f"  {data['name']:16} {muted('already at ' + current)}")
        return None
    previous = {"version": current, "sha256": copy.deepcopy(data["source"].get("sha256", {}))}
    data["version"] = version
    data["source"]["sha256"] = {facts["arch"]: pin_checksum(paths, data, facts)}
    data.setdefault("meta", {})["previous"] = previous
    manifest.save_spec(paths, data)
    print(f"  {data['name']:16} {current} → {success(version)}")
    return f"{data['name']} {current} → {version}"


def _upgrade_packages(paths: Paths, name: str) -> str:
    lockfile.forget(paths, name)
    (paths.receipts / f"{name}.json").unlink(missing_ok=True)  # force a reinstall at the newest versions
    print(f"  {name:16} unpinned packages will move to their newest versions")
    return f"{name} to latest"


def cmd_upgrade(paths: Paths, args) -> int:
    ensure_initialized(paths)
    specs = manifest.load_specs(paths)
    names = args.tools or sorted(specs)
    if args.to and len(names) != 1:
        return fail("--to needs exactly one tool")
    unknown = [name for name in names if name not in specs]
    if unknown:
        return fail(f"not managed: {', '.join(unknown)}")
    facts = machine.facts()
    changes: list[str] = []
    for name in names:
        spec = specs[name]
        try:
            if spec.strategy in VERSIONED:
                if args.tools or name in catalog.CATALOG:
                    change = _upgrade_versioned(paths, manifest.read_spec_data(paths, name), args.to, facts)
                    if change:
                        changes.append(change)
            elif spec.strategy in PACKAGE_SETS:
                changes.append(_upgrade_packages(paths, name))
            elif args.tools:
                print(f"  {name:16} {warning(f'{spec.strategy} recipes are upgraded by editing them')}")
        except (OfflineError, RuntimeError, manifest.ManifestError) as caught:
            print(f"  {name:16} {warning(str(caught))}")
    if not changes:
        return 0
    record_change(paths, "42space: upgrade " + ", ".join(changes))
    return run_sync(paths, verbose=False)


def cmd_rollback(paths: Paths, args) -> int:
    ensure_initialized(paths)
    data = manifest.read_spec_data(paths, args.tool)
    if data is None:
        return fail(f"{args.tool} is not managed")
    if data.get("strategy") not in VERSIONED:
        return fail("rollback works for downloaded tools; package sets and scripts are versioned in the env repo's git history")
    previous = data.get("meta", {}).get("previous")
    if not previous:
        return fail(f"no previous version recorded for {args.tool}")
    current = {"version": str(data["version"]), "sha256": data["source"].get("sha256", {})}
    data["version"], data["source"]["sha256"] = previous["version"], previous["sha256"]
    data["meta"]["previous"] = current  # rolling back twice returns to where you were
    manifest.save_spec(paths, data)
    print(f"{success('rolled back')} {args.tool} {current['version']} → {previous['version']}")
    record_change(paths, f"42space: rollback {args.tool} to {previous['version']}")
    return run_sync(paths, verbose=False)

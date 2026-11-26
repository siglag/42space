"""init, sync, status, doctor."""

from __future__ import annotations

import shutil

from space42.cli.commands.common import ensure_initialized, run_sync
from space42.cli.ui import error, fail, label, muted, pad, success, warning
from space42.core import machine, manifest
from space42.core.paths import Paths
from space42.engine import strategies
from space42.engine import sync as syncmod
from space42.integrations import git
from space42.lib.fs import human_bytes
from space42.maintenance import doctor


def cmd_init(paths: Paths, args) -> int:
    ensure_initialized(paths)
    print(f"{success('initialized')} {paths.repo}")
    if paths.goinfre_available():
        print(f"{label('machine root:')} {paths.root}")
    else:
        print(warning(f"goinfre unavailable at {paths.goinfre_user}"))
    if paths.v1_state.exists():
        print(warning("42space v1 state found: run `42space migrate`"))
    return 0


def cmd_sync(paths: Paths, args) -> int:
    ensure_initialized(paths)
    return run_sync(paths, dry_run=args.dry_run, auto=args.auto, quiet=args.quiet, verbose=args.verbose)


def tool_state(paths: Paths, step: syncmod.Step) -> str:
    receipt = syncmod.read_receipt(paths, step.name)
    return {
        "skip": success("installed"),
        "system": success("system"),
        "repair": error("broken"),
        "unsupported": muted("unsupported"),
    }.get(step.action, warning("outdated" if receipt else "missing"))


def cmd_status(paths: Paths, args) -> int:
    print(label("42space status"))
    facts = machine.facts()
    print(f"{'machine':10} {facts['hostname']} ({facts['os']}, {facts['arch']})")
    if paths.goinfre_available():
        free = human_bytes(shutil.disk_usage(paths.goinfre_user).free)
        print(f"{'goinfre':10} {paths.root} {muted(f'({free} free)')}")
    else:
        print(f"{'goinfre':10} {warning('unavailable')}")
    generation = manifest.compute_generation(paths)
    applied = machine.applied_generation(paths)
    state = success("up to date") if applied == generation else warning("out of date: run `42space sync`")
    print(f"{'manifest':10} {state}")
    marker = machine.read_marker(paths)
    if marker and marker.get("last_sync"):
        last = marker["last_sync"]
        counts = "ok={ok} failed={failed} offline={offline}".format(**last)
        print(f"{'last sync':10} {last['at']} {muted(counts)}")
    used, total, percent = doctor.home_usage(paths)
    usage = f"{human_bytes(used)} / {human_bytes(total)} ({percent:.0f}%)"
    print(f"{'HOME':10} {warning(usage) if percent >= 80 else usage}")
    print(f"{'remote':10} {git.remote_url(paths) or muted('none')}")
    pending = git.summary(paths)
    if pending:
        print(f"{'repo':10} {warning(pending)} {muted('(42space remote status)')}")
    try:
        specs = manifest.load_specs(paths)
        order = manifest.topo_order(specs)
    except manifest.ManifestError as caught:
        return fail(str(caught))
    if not specs:
        print(muted("\nno tools managed yet: try `42space add node@22.11.0` or `42space add npm:typescript`"))
        return 0
    env = strategies.RunEnv(paths=paths, facts=facts)
    print()
    for step in syncmod.plan(env, specs, order):
        spec = specs[step.name]
        print(f"  {step.name:16} {pad(tool_state(paths, step), 12)} {pad(muted(spec.strategy), 12)} "
              f"{muted(_contents(spec))}")
    if any(spec.strategy == "vscode-ext" for spec in specs.values()):
        print(muted("\nVS Code channels and profiles: 42space vscode"))
    return 0


def _contents(spec: manifest.ToolSpec, width: int = 60) -> str:
    """Version of a tool, or a short summary of a package set."""
    if spec.version:
        return spec.version
    items = spec.packages or [str(v) for v in spec.data.get("versions", [])] or sorted(spec.data.get("repos", {}))
    text = ", ".join(items)
    if len(text) <= width:
        return text
    shown = text[: width - 12].rsplit(", ", 1)[0]
    return f"{shown}, … ({len(items)} total)"


def cmd_doctor(paths: Paths, args) -> int:
    print(label("42space doctor"))
    print()
    marks = {doctor.OK: success("✓"), doctor.WARN: warning("!"), doctor.FAIL: error("✗")}
    worst = 0
    for level, name, detail in doctor.run(paths):
        print(f"{marks[level]} {name:13} {muted(detail) if level == doctor.OK else detail}")
        worst = max(worst, {doctor.OK: 0, doctor.WARN: 1, doctor.FAIL: 2}[level])
    print()
    print([success("Everything looks good."), warning("Some warnings."), error("Some checks failed.")][worst])
    return 1 if worst == 2 else 0


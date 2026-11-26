"""vscode: show managed extensions, their release channel and profiles."""

from __future__ import annotations

from space42.cli.ui import error, fail, label, muted, pad, success, warning
from space42.core import lockfile, machine, manifest
from space42.core.manifest import package_name
from space42.core.paths import Paths
from space42.engine import strategies
from space42.integrations import vscode


def _load(paths: Paths) -> manifest.ToolSpec | None:
    return manifest.load_specs(paths).get(vscode.SPEC_NAME)


def _profile_names(options: dict) -> list[str]:
    return [profile or vscode.DEFAULT_PROFILE for profile in vscode.target_profiles(options)]


def _state(problems: list[tuple[str | None, str]]) -> str:
    """Install state of one extension on this machine, from the same check sync uses."""
    if not problems:
        return success("✓ installed")
    return error("✗ " + "; ".join(f"{why} ({profile or vscode.DEFAULT_PROFILE})" for profile, why in problems))


def _list(paths: Paths) -> int:
    spec = _load(paths)
    if spec is None or not spec.packages:
        print("no VS Code extensions managed yet")
        print(muted("  42space add vscode:<publisher.name>   track one extension"))
        print(muted("  42space scan && 42space review        adopt everything in ~/.vscode/extensions"))
        return 0
    env = strategies.RunEnv(paths=paths, facts=machine.facts())
    strategy = strategies.get(spec)
    prefix = strategy.prefix(env, spec)
    locked = {k.lower(): v for k, v in lockfile.get(paths, spec.name).items()}
    here = paths.goinfre_available()
    problems: dict[str, list[tuple[str | None, str]]] = {}
    for extension, profile, why in strategy.problems(env, spec, prefix) if here else []:
        problems.setdefault(package_name(extension).lower(), []).append((profile, why))
    print(label(f"VS Code extensions ({len(spec.packages)} managed)"))
    rows = []
    for extension in sorted(spec.packages, key=str.lower):
        name = package_name(extension).lower()
        options = strategy.options(spec, name)
        version = extension.partition("@")[2] or locked.get(name, "latest")
        channel = {True: warning("pre-release"), False: "stable"}.get(options.get("pre_release"), muted("default"))
        state = _state(problems.get(name, [])) if here else muted("goinfre unavailable")
        rows.append((name, version, channel, ", ".join(_profile_names(options)), state))
    widths = [max(len(row[column]) if column != 2 else 11 for row in rows) + 2 for column in range(4)]
    for name, version, channel, profiles, state in rows:
        cells = (name, muted(version), channel, profiles)
        print("  " + "".join(pad(cell, width) for cell, width in zip(cells, widths, strict=True)) + state)
    return 0


def _profiles(paths: Paths) -> int:
    spec = _load(paths)
    usage: dict[str, int] = {vscode.DEFAULT_PROFILE: 0}
    if spec is not None:
        strategy = strategies.get(spec)
        for extension in spec.packages:
            for profile in _profile_names(strategy.options(spec, package_name(extension))):
                usage[profile] = usage.get(profile, 0) + 1
    existing = vscode.profiles(paths.home)
    print(label("VS Code profiles"))
    for profile in [vscode.DEFAULT_PROFILE, *sorted(existing)]:
        count = usage.get(profile, 0)
        shared = (existing.get(profile, {}).get("useDefaultFlags") or {}).get("extensions")
        note = muted(" (shares the default profile's extensions)") if shared else ""
        print(f"  {pad(profile, 20)}{count} managed extension{'s' if count != 1 else ''}{note}")
    unknown = sorted(set(usage) - set(existing) - {vscode.DEFAULT_PROFILE})
    for profile in unknown:
        print(f"  {pad(profile, 20)}{error('does not exist')} {muted('(create it in VS Code: Manage › Profiles)')}")
    if not existing:
        print(muted("  no named profiles found in ~/.config/Code (or VSCodium); create one in VS Code first"))
    return 1 if unknown else 0


def cmd_vscode(paths: Paths, args) -> int:
    try:
        if args.action == "profiles":
            return _profiles(paths)
        return _list(paths)
    except manifest.ManifestError as caught:
        return fail(str(caught))

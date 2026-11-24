"""add, remove, gc."""

from __future__ import annotations

import copy
import re
from pathlib import Path

from .. import catalog, lockfile, machine, manifest, strategies, vscode
from ..fsutil import OfflineError, download, fetch_text, human_bytes, remove_path
from ..paths import Paths
from ..ui import fail, muted, success, warning
from .common import ensure_initialized, record_change, run_sync
from .repos import add_repo, remove_repo


def _pin_checksum(paths: Paths, data: dict, facts: dict) -> str:
    spec = manifest.ToolSpec(data)
    env = strategies.RunEnv(paths=paths, facts=facts)
    context = env.context(spec)
    url = manifest.render(spec.source["url"], context)
    print(muted(f"downloading {url}"))
    digest = download(url, paths.downloads).name
    checksums_url = spec.source.get("checksums_url")
    if checksums_url:
        listing = fetch_text(manifest.render(checksums_url, context))
        filename = url.rsplit("/", 1)[-1]
        official = next((line.split()[0] for line in listing.splitlines() if line.strip().endswith(filename)), None)
        if official is None:
            raise RuntimeError(f"{filename} not listed in {checksums_url}")
        if official != digest:
            raise RuntimeError(f"checksum mismatch against upstream list: {official} != {digest}")
        print(muted(f"sha256 verified against upstream checksums: {digest[:16]}…"))
    else:
        print(warning(f"sha256 pinned on first use: {digest[:16]}… (no upstream checksum list)"))
    return digest


def _add_package(paths: Paths, name: str, strategy: str, package: str, requires: list[str], new: dict | None = None) -> str:
    data = manifest.read_spec_data(paths, name) or new or {
        "name": name, "kind": "packages", "strategy": strategy, "packages": [],
    }
    if package in data["packages"]:
        print(muted(f"{package} is already in {name}"))
        return name
    data["packages"] = sorted(set(data["packages"]) | {package})
    if requires:
        data["requires"] = requires
    manifest.save_spec(paths, data)
    return name


EXTENSION_ID = re.compile(r"^[A-Za-z0-9][\w-]*\.[A-Za-z0-9][\w.-]*(@[\w.+-]+)?$")


def _add_vscode(paths: Paths, extension: str, args) -> tuple[str, str]:
    """Track an extension, its release channel and the profiles it belongs to."""
    if not EXTENSION_ID.match(extension):
        raise manifest.ManifestError(
            f"{extension!r} is not an extension id; use publisher.name, e.g. vscode:esbenp.prettier-vscode"
        )
    data = manifest.read_spec_data(paths, vscode.SPEC_NAME) or vscode.new_spec()
    key = strategies._package_name(extension).lower()
    existing = next((p for p in data["packages"] if strategies._package_name(p).lower() == key), None)
    if existing and existing != extension:
        data["packages"].remove(existing)  # same extension, new casing or pin
    data["packages"] = sorted(set(data["packages"]) | {extension})
    options = data.setdefault("package_options", {})
    current = options.get(key, {})
    changes: list[str] = []
    channel = True if args.pre_release else False if args.stable else None
    if channel is not None and current.get("pre_release", False) != channel:
        current["pre_release"] = channel
        changes.append("pre-release" if channel else "stable")
        # the locked version belongs to the old channel
        locked = lockfile.get(paths, vscode.SPEC_NAME)
        lockfile.update(paths, vscode.SPEC_NAME, {}, {name for name in locked if name.lower() != key})
    profiles = strategies.vscode_target_profiles(current)
    wanted = [None if strategies.is_default_profile(p) else p for p in args.profile or []]
    if any(profile not in profiles for profile in wanted):
        if current.get("profiles") is None and current.get("profile") is None:
            profiles = []  # until now: the default profile only
        profiles += [profile for profile in wanted if profile not in profiles]
        current.pop("profile", None)
        current["profiles"] = sorted(p or strategies.DEFAULT_PROFILE for p in profiles)
        changes.append("profiles " + ", ".join(current["profiles"]))
    if current:
        options[key] = current
    elif not options:
        data.pop("package_options")
    if not changes and existing == extension:
        print(muted(f"{extension} is already managed"))
    manifest.save_spec(paths, data)
    detail = f" ({'; '.join(changes)})" if changes else ""
    return vscode.SPEC_NAME, f"42space: add vscode extension {extension}{detail}"


def cmd_add(paths: Paths, args) -> int:
    ensure_initialized(paths)
    target: str = args.tool
    facts = machine.facts()
    if (args.pre_release or args.stable or args.profile) and not target.startswith("vscode:"):
        return fail("--pre-release, --stable and --profile only apply to vscode:<publisher.extension>")
    if args.pre_release and args.stable:
        return fail("choose one release channel: --pre-release or --stable")
    if args.secret and not target.startswith("repo:"):
        return fail("--secret only applies to repo:<path>")
    try:
        if target.startswith("repo:"):
            name, message = add_repo(paths, target[5:], args.secret or [])
        elif target.startswith("npm:"):
            requires = ["node"] if manifest.read_spec_data(paths, "node") else []
            name = _add_package(paths, "npm-globals", "npm-global", target[4:], requires)
            message = f"42space: add npm package {target[4:]}"
        elif target.startswith("vscode:"):
            name, message = _add_vscode(paths, target[7:], args)
        elif target.startswith("uv:"):
            requires = ["uv"] if manifest.read_spec_data(paths, "uv") else []
            name = _add_package(paths, "uv-tools", "uv-tool", target[3:], requires)
            message = f"42space: add uv tool {target[3:]}"
        elif re.match(r"^python@\d+\.\d+(\.\d+)?$", target):
            version = target.split("@", 1)[1]
            data = manifest.read_spec_data(paths, "python") or {
                "name": "python", "kind": "runtime", "strategy": "uv-python", "versions": [],
            }
            data["versions"] = sorted(set(map(str, data["versions"])) | {version})
            if manifest.read_spec_data(paths, "uv"):
                data["requires"] = ["uv"]  # use the managed uv, not whatever the machine has
            manifest.save_spec(paths, data)
            name, message = "python", f"42space: add python {version}"
        else:
            name, _, version = target.partition("@")
            if not version:
                return fail(f"a version is required: 42space add {name}@<version>")
            if args.url:
                data = {
                    "kind": "cli",
                    "strategy": "binary" if args.binary else "archive",
                    "source": {"url": args.url.replace(version, "{version}")},
                }
                if not args.binary:
                    data["source"]["strip"] = args.strip
                    data["expose"] = {"bin": args.bin} if args.bin else {"bin_dirs": ["bin"]}
                elif args.bin:
                    data["source"]["rename"] = Path(args.bin[0]).name
            elif name in catalog.CATALOG:
                data = copy.deepcopy(catalog.CATALOG[name])
                data.pop("detect", None)  # scanner/upgrade metadata stays in the catalog
                data.pop("latest", None)
            else:
                known = ", ".join(sorted(catalog.CATALOG))
                return fail(f"no built-in recipe for {name!r} (known: {known}); pass --url to describe it")
            data = {"name": name, "version": version, **data}
            if args.prefer_system:
                data["prefer_system"] = args.prefer_system
            data["meta"] = {"added": machine.now(), "added_on": facts["hostname"]}
            data["source"]["sha256"] = {facts["arch"]: args.sha256 or _pin_checksum(paths, data, facts)}
            manifest.save_spec(paths, data)
            message = f"42space: add {name} {version}"
    except (OfflineError, RuntimeError, manifest.ManifestError) as caught:
        return fail(str(caught))
    print(f"{success('added')} {name} → {manifest.spec_file(paths, name)}")
    record_change(paths, message)
    if args.no_sync:
        return 0
    return run_sync(paths, verbose=False)


def _remove_from_profiles(paths: Paths, data: dict, package: str, profiles: list[str]) -> bool:
    """Drop profiles from an extension; True when it still belongs to another one."""
    key = package.lower()
    options = data.get("package_options", {}).get(key, {})
    current = strategies.vscode_target_profiles(options)
    dropping = {None if strategies.is_default_profile(p) else p for p in profiles}
    unknown = dropping - set(current)
    if unknown:
        names = ", ".join(sorted(p or strategies.DEFAULT_PROFILE for p in unknown))
        raise manifest.ManifestError(f"{package} is not installed in profile {names}")
    left = [p for p in current if p not in dropping]
    if not left:
        return False
    options.pop("profile", None)
    options["profiles"] = sorted(p or strategies.DEFAULT_PROFILE for p in left)
    manifest.save_spec(paths, data)
    print(f"{success('removed')} {package} from profile {', '.join(sorted(profiles))} "
          f"{muted('(still in ' + ', '.join(options['profiles']) + ')')}")
    return True


def cmd_remove(paths: Paths, args) -> int:
    if args.profile and not args.tool.startswith("vscode:"):
        return fail("--profile only applies to vscode:<publisher.extension>")
    if args.secret and not args.tool.startswith("repo:"):
        return fail("--secret only applies to repo:<name>")
    if args.tool.startswith("repo:"):
        try:
            message = remove_repo(paths, args.tool[5:], args.secret or [])
        except manifest.ManifestError as caught:
            return fail(str(caught))
        record_change(paths, message)
        return run_sync(paths, quiet=True) if paths.goinfre_available() else 0
    if args.tool.startswith(("npm:", "uv:", "vscode:")):
        kind, package = args.tool.split(":", 1)
        name = {"npm": "npm-globals", "uv": "uv-tools", "vscode": vscode.SPEC_NAME}[kind]
        data = manifest.read_spec_data(paths, name)
        packages = data.get("packages", []) if data else []
        if kind == "vscode":  # extension ids are case-insensitive
            package = next((p for p in packages if p.lower() == package.lower()), package)
        if package not in packages:
            return fail(f"{package} is not managed (see `42space status`)")
        if args.profile:
            try:
                if _remove_from_profiles(paths, data, package, args.profile):
                    record_change(paths, f"42space: remove {package} from profile {', '.join(args.profile)}")
                    return run_sync(paths, quiet=True) if paths.goinfre_available() else 0
            except manifest.ManifestError as caught:
                return fail(str(caught))
        data["packages"].remove(package)
        data.get("package_options", {}).pop(package.lower(), None)
        manifest.save_spec(paths, data)
        print(f"{success('removed')} {package} from {name} {muted('(installed files stay until reinstall)')}")
    elif manifest.NAME_RE.match(args.tool) and (file := manifest.spec_file(paths, args.tool)).exists():
        file.unlink()
        (paths.receipts / f"{args.tool}.json").unlink(missing_ok=True)
        print(f"{success('removed')} {args.tool} {muted('(files stay until `42space gc`)')}")
    else:
        return fail(f"{args.tool} is not managed (see `42space status`)")
    record_change(paths, f"42space: remove {args.tool}")
    return run_sync(paths, quiet=True) if paths.goinfre_available() else 0


def _size(item: Path) -> int:
    if item.is_file():
        return item.stat().st_size
    return sum(f.stat().st_size for f in item.rglob("*") if f.is_file() and not f.is_symlink())


def cmd_gc(paths: Paths, args) -> int:
    if not paths.goinfre_available() or not paths.tools.is_dir():
        print("nothing to collect")
        return 0
    specs = manifest.load_specs(paths)
    env = strategies.RunEnv(paths=paths, facts=machine.facts())
    keep: set[Path] = set()
    referenced: set[str] = set()
    for spec in specs.values():
        keep.add(strategies.get(spec).prefix(env, spec).resolve())
        previous = spec.data.get("meta", {}).get("previous", {})
        if previous.get("version"):
            keep.add((paths.tools / spec.name / str(previous["version"])).resolve())  # instant rollback
        for checksum in (spec.source.get("sha256"), previous.get("sha256")):
            if isinstance(checksum, dict):
                referenced |= set(checksum.values())
            elif checksum:
                referenced.add(checksum)
    shared = {"npm-global", "uv-tools", "uv-python"}
    garbage: list[Path] = []
    for tool_dir in sorted(paths.tools.iterdir()):
        if tool_dir.name in shared or not tool_dir.is_dir():
            continue
        for version_dir in sorted(tool_dir.iterdir()):
            if version_dir.name != "current" and version_dir.resolve() not in keep:
                garbage.append(version_dir)
    for file in sorted(paths.downloads.glob("*")):
        if file.is_file() and file.name not in referenced:
            garbage.append(file)
    quarantine = paths.downloads / "quarantine"
    if quarantine.is_dir():
        garbage.append(quarantine)
    total = 0
    for item in garbage:
        size = _size(item)
        total += size
        print(f"  {'would remove' if args.dry_run else 'removed'} {item} {muted(human_bytes(size))}")
        if not args.dry_run:
            remove_path(item)
            parent = item.parent
            if parent.parent == paths.tools and not [p for p in parent.iterdir() if p.name != "current"]:
                remove_path(parent)
    print(f"{human_bytes(total)} {'reclaimable' if args.dry_run else 'reclaimed'}")
    return 0


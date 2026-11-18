"""add, remove, gc."""

from __future__ import annotations

import copy
import re
from pathlib import Path

from .. import catalog, machine, manifest, strategies
from ..fsutil import OfflineError, download, fetch_text, human_bytes, remove_path
from ..paths import Paths
from ..ui import fail, muted, success, warning
from .common import ensure_initialized, record_change, run_sync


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


def _add_package(paths: Paths, name: str, strategy: str, package: str, requires: list[str]) -> str:
    data = manifest.read_spec_data(paths, name) or {"name": name, "kind": "packages", "strategy": strategy, "packages": []}
    if package in data["packages"]:
        print(muted(f"{package} is already in {name}"))
        return name
    data["packages"] = sorted(set(data["packages"]) | {package})
    if requires:
        data["requires"] = requires
    manifest.save_spec(paths, data)
    return name


def cmd_add(paths: Paths, args) -> int:
    ensure_initialized(paths)
    target: str = args.tool
    facts = machine.facts()
    try:
        if target.startswith("npm:"):
            requires = ["node"] if manifest.read_spec_data(paths, "node") else []
            name = _add_package(paths, "npm-globals", "npm-global", target[4:], requires)
            message = f"42space: add npm package {target[4:]}"
        elif target.startswith("uv:"):
            name = _add_package(paths, "uv-tools", "uv-tool", target[3:], [])
            message = f"42space: add uv tool {target[3:]}"
        elif re.match(r"^python@\d+\.\d+(\.\d+)?$", target):
            version = target.split("@", 1)[1]
            data = manifest.read_spec_data(paths, "python") or {
                "name": "python", "kind": "runtime", "strategy": "uv-python", "versions": [],
            }
            data["versions"] = sorted(set(map(str, data["versions"])) | {version})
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

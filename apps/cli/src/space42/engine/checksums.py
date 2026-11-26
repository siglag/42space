"""Pinning a download's sha256 when a tool is added or upgraded."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from space42.core import manifest
from space42.core.paths import Paths
from space42.engine.strategies import RunEnv
from space42.lib.net import download, fetch_text


@dataclass
class Pinned:
    sha256: str
    verified_upstream: bool  # False: pinned on first use, there is no upstream checksum list


def pin_checksum(paths: Paths, data: dict, facts: dict, announce: Callable[[str], None] = lambda url: None) -> Pinned:
    """Download a tool's archive for this machine and return its checksum.

    The checksum is checked against the upstream list when the recipe names one
    (``source.checksums_url``); otherwise it is trusted on first use."""
    spec = manifest.ToolSpec(data)
    context = RunEnv(paths=paths, facts=facts).context(spec)
    url = manifest.render(spec.source["url"], context)
    announce(url)
    digest = download(url, paths.downloads).name
    checksums_url = spec.source.get("checksums_url")
    if not checksums_url:
        return Pinned(digest, verified_upstream=False)
    listing = fetch_text(manifest.render(checksums_url, context))
    filename = url.rsplit("/", 1)[-1]
    official = next((line.split()[0] for line in listing.splitlines() if line.strip().endswith(filename)), None)
    if official is None:
        raise RuntimeError(f"{filename} not listed in {checksums_url}")
    if official != digest:
        raise RuntimeError(f"checksum mismatch against upstream list: {official} != {digest}")
    return Pinned(digest, verified_upstream=True)

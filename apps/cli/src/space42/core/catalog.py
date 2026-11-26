"""Built-in recipe templates so common tools are one `42space add` away.

``detect`` lets the scanner recognise a hand-made install: ``dir`` is matched
against directory names in goinfre (a ``version`` group wins), otherwise
``version_cmd`` is run inside the directory. ``latest`` says where `42space
upgrade` finds the newest version."""

from __future__ import annotations

import json
import re
from typing import Any

from space42.lib.net import fetch_text

CATALOG: dict[str, dict[str, Any]] = {
    "node": {
        "kind": "runtime",
        "strategy": "archive",
        "source": {
            "url": "https://nodejs.org/dist/v{version}/node-v{version}-linux-{arch}.tar.xz",
            "strip": 1,
            "checksums_url": "https://nodejs.org/dist/v{version}/SHASUMS256.txt",
            "arch_map": {"x86_64": "x64", "aarch64": "arm64"},
        },
        "expose": {"bin": ["bin/node", "bin/npm", "bin/npx", "bin/corepack"]},
        "verify": {"run": ["{prefix}/bin/node", "--version"], "expect": "v{version}"},
        "detect": {"dir": r"^node-v(?P<version>\d+\.\d+\.\d+)-linux"},
        "latest": {"kind": "node-index", "url": "https://nodejs.org/dist/index.json"},
    },
    "go": {
        "kind": "runtime",
        "strategy": "archive",
        "source": {
            "url": "https://go.dev/dl/go{version}.linux-{arch}.tar.gz",
            "strip": 1,
            "arch_map": {"x86_64": "amd64", "aarch64": "arm64"},
        },
        "expose": {"bin": ["bin/go", "bin/gofmt"]},
        "verify": {"run": ["{prefix}/bin/go", "version"], "expect": "go{version}"},
        "detect": {"dir": r"^go(\d[\d.]*)?$", "version_cmd": ["bin/go", "version"]},
        "latest": {"kind": "go-json", "url": "https://go.dev/dl/?mode=json"},
    },
    "nvim": {
        "kind": "cli",
        "strategy": "archive",
        "source": {
            "url": "https://github.com/neovim/neovim/releases/download/v{version}/nvim-linux-{arch}.tar.gz",
            "strip": 1,
            "arch_map": {"aarch64": "arm64"},
        },
        "expose": {"bin": ["bin/nvim"]},
        "verify": {"run": ["{prefix}/bin/nvim", "--version"], "expect": "v{version}"},
        "detect": {"dir": r"^nvim(-linux.*)?$", "version_cmd": ["bin/nvim", "--version"]},
        "latest": {"kind": "github", "url": "https://api.github.com/repos/neovim/neovim/releases/latest"},
    },
}


def latest_version(name: str, current: str) -> str:
    """Newest version of a catalog tool; node stays on the current major line (LTS-friendly)."""
    source = CATALOG.get(name, {}).get("latest")
    if source is None:
        raise RuntimeError(f"no known release feed for {name}; pass --to <version>")
    data = json.loads(fetch_text(source["url"]))
    if source["kind"] == "node-index":
        major = current.split(".")[0]
        versions = [r["version"].lstrip("v") for r in data if r["version"].lstrip("v").split(".")[0] == major]
    elif source["kind"] == "go-json":
        versions = [r["version"].removeprefix("go") for r in data if r.get("stable")]
    elif source["kind"] == "github":
        versions = [data["tag_name"].lstrip("v")]
    else:
        raise RuntimeError(f"unknown release feed kind {source['kind']!r}")
    versions = [v for v in versions if re.fullmatch(r"\d+(\.\d+)*", v)]
    if not versions:
        raise RuntimeError(f"could not find a release of {name}")
    return max(versions, key=lambda v: tuple(int(part) for part in v.split(".")))

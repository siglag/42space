"""Built-in recipe templates so common tools are one `42space add` away.

``detect`` lets the scanner recognise a hand-made install: ``dir`` is matched
against directory names in goinfre (a ``version`` group wins), otherwise
``version_cmd`` is run inside the directory."""

from __future__ import annotations

from typing import Any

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
    },
}

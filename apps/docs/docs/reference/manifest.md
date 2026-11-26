---
sidebar_position: 2
description: The tools.d/*.toml format, field by field.
---

# Manifest format

Each managed tool is one TOML file in `~/.config/42space/tools.d/`. Commands
write them for you, but hand edits are fine: run `42space sync` afterwards.

## Common fields

| Field | Type | Meaning |
|---|---|---|
| `name` | string | unique name: lowercase letters, digits, `.`, `_`, `-` |
| `strategy` | string | how it is installed (see below) |
| `version` | string | version, for downloads and scripts |
| `kind` | string | informational: `cli`, `runtime`, `packages`, `repos` |
| `requires` | list | other tools that must be installed first |
| `prefer_system` | string | skip the install when the system has e.g. `>=22` |
| `when.arch` | string or list | only install on these architectures |
| `meta` | table | written by 42space (when added, previous version); ignored for change detection |

Strings can use placeholders that expand per machine: `{home}`, `{user}`,
`{goinfre}`, `{root}`, `{cache}`, `{tools}`, `{bin}`, plus `{name}`,
`{version}` and `{arch}` for the tool itself. Literal `/goinfre/` paths are
rejected so the manifest stays portable.

## Strategies

### `archive` and `binary`

A release archive, or a single executable.

```toml
name = "nvim"
version = "0.11.5"
strategy = "archive"

[source]
url = "https://github.com/neovim/neovim/releases/download/v{version}/nvim-linux-{arch}.tar.gz"
strip = 1
arch_map = { aarch64 = "arm64" }
sha256 = { x86_64 = "…" }
# checksums_url = "…/SHASUMS256.txt"   # verify against an upstream list
# rename = "tool"                       # binary: file name of the executable

[expose]
bin = ["bin/nvim"]          # or: bin_dirs = ["bin"]

[verify]
run = ["{prefix}/bin/nvim", "--version"]
expect = "v{version}"
```

### `npm-global`, `uv-tool`, `vscode-ext`

Package sets: a `packages` list. Unpinned packages resolve to the version in
`42space.lock`.

```toml
name = "npm-globals"
strategy = "npm-global"
packages = ["typescript", "@nestjs/cli@10"]
requires = ["node"]
```

`vscode-ext` also takes per-extension options:

```toml
[package_options."ms-python.python"]
pre_release = true
profiles = ["Python", "Default"]
```

### `uv-python`

```toml
name = "python"
strategy = "uv-python"
versions = ["3.11", "3.12"]
```

### `script`

```toml
name = "mytool"
version = "1.2"
strategy = "script"
script = "scripts/mytool.sh"   # must be scripts/<name>.sh

[expose]
bin_dirs = ["bin"]
```

See [Script recipes](../guide/script-recipes.md).

### `git-repos`

```toml
name = "repos"
strategy = "git-repos"

[repos.myproject]
remote = "git@github.com:you/myproject.git"
path = "{goinfre}/myproject"
secrets = [".env", "certs/dev.pem"]
```

Secret paths are relative to the repo and may not leave it.

### `env` and `link`

Contribute only environment, PATH and links.

```toml
name = "dotfiles"
strategy = "link"

[links]
"~/.vscode/extensions" = "{tools}/vscode-extensions"
```

## `expose`

| Key | Meaning |
|---|---|
| `bin` | executables to link into the single PATH directory |
| `bin_dirs` | directories whose executables are all linked |
| `path` | extra PATH entries |
| `env` | environment variables |
| `lazy` | shell functions that source a script on first call (`name = "{prefix}/load.sh"`) |

## The lock file

`~/.config/42space/42space.lock` records the exact version of every unpinned
package, per package set. It is committed with the rest of the repo.
`42space upgrade` clears it for a set so the next sync installs the newest
versions.

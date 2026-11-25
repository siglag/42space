---
sidebar_position: 4
description: Where 42space keeps things, and the environment variables it reads.
---

# Files and variables

## In HOME (follows you)

| Path | Contents |
|---|---|
| `~/.config/42space/` | the environment repo (git): `config.toml`, `env.toml`, `tools.d/`, `scripts/`, `42space.lock` |
| `~/.local/state/42space/` | private state: approvals, journal, review inbox, rc backups |
| `~/.local/state/42space/secrets/<repo>/` | secret files of synced repos (mode 600; never in git) |
| `~/.local/share/42space/app/42space.pyz` | the app |
| `~/.local/share/42space/shell/` | generated shell init, completion and hook files |
| `~/.local/bin/42space` | the launcher |

## In goinfre (this machine)

| Path | Contents |
|---|---|
| `/goinfre/$USER/42space/bin/` | links to every exposed executable: the one PATH entry |
| `/goinfre/$USER/42space/tools/<name>/<version>/` | installs |
| `/goinfre/$USER/42space/cache/` | npm, uv, pip and go caches, and downloads |
| `/goinfre/$USER/42space/receipts/` | what is installed on this machine |
| `/goinfre/$USER/42space/env.sh` | generated environment for shells |

## Environment variables

| Variable | Meaning |
|---|---|
| `SPACE42_HOME` | persistent home directory (default `$HOME`) |
| `SPACE42_GOINFRE` | machine-local storage (default `/goinfre/$USER`) |
| `SPACE42_USER` | login name (default `$USER`) |
| `SPACE42_MACHINE_ID` | machine identifier override |
| `SPACE42_OFFLINE` | `1` behaves as if there were no network |
| `SPACE42_DEBUG` | `1` shows full tracebacks for unexpected errors |
| `SPACE42_PYTHON` | Python interpreter used by `install.sh` and the launcher |
| `SPACE42_APP` | path of the app the launcher runs |
| `SPACE42_ALLOW_HTTP` | allow plain-HTTP downloads (for tests only) |
| `NO_COLOR` | disable coloured output |

# Contributing to 42space

Thanks for helping. Bug reports, ideas, docs fixes and pull requests are all welcome.

## Before you start

- **Bugs:** open an issue with the output of `42space --version`,
  `42space doctor` and the failing command (run it with `SPACE42_DEBUG=1` for
  the traceback). Remove anything private from the output first.
- **Features:** open an issue first for anything bigger than a small fix, so we
  can agree on the approach before you spend time on it.
- **Security problems:** don't open an issue; see [SECURITY.md](SECURITY.md).

## Development setup

The repository is a monorepo managed with [pnpm](https://pnpm.io) workspaces:

| Path | What lives there |
|---|---|
| `apps/cli/` | the `42space` app: Python 3.11+, standard library only |
| `apps/docs/` | the documentation site (Docusaurus), deployed to Vercel |
| `.github/` | CI, the release workflow, issue and PR templates |

You need Linux, git and Python 3.11+ for the CLI, plus Node 20+ and pnpm for
the workspace tasks and the docs. Use pnpm: npm and yarn installs are refused.

```bash
git clone https://github.com/siglag/42space && cd 42space
pnpm install        # docs dependencies; the CLI has none
pnpm test           # every app's tests
pnpm lint           # ruff for the CLI, tsc for the docs
pnpm build          # dist/42space.pyz and the static docs site
pnpm dev            # the docs at http://localhost:3000, reloading on save
./install.sh        # build and install your copy of 42space
```

You can also work on the CLI alone, without Node:

```bash
cd apps/cli
PYTHONPATH=src:tests python3 -m unittest discover -s tests   # the full suite
PYTHONPATH=src python3 -m space42 --help                     # run from the source tree
ruff check src tests scripts
```

The tests run in a sandbox: a temporary HOME and goinfre, a local HTTP server
instead of the network, and no access to your git config. They never touch your
real HOME. Set `SPACE42_HOME`, `SPACE42_GOINFRE` and `SPACE42_OFFLINE=1` the
same way to try changes by hand without affecting your setup.

> **On a 42 machine**, keep `node_modules` out of your HOME quota with pnpm's
> global virtual store, which links packages from the store in goinfre:
> `export pnpm_config_enable_global_virtual_store=true` before `pnpm install`.

## Architecture

`apps/cli/src/space42` is split into layers. Each one may import only from the
layers below it, and `tests/test_architecture.py` fails the build otherwise:

| Layer | Responsibility |
|---|---|
| `cli/` | parsing arguments, one module per command group in `cli/commands/`, terminal output. The only layer that prints. |
| `maintenance/` | `doctor` checks, HOME quota and relocation, migration from v1 |
| `discovery/` | the scanners behind `scan`, and the review inbox |
| `engine/` | planning and running a sync, receipts, version checks, checksum pinning; `engine/strategies/` has one module per kind of tool |
| `integrations/` | the outside systems: the git environment repo, the shell (rc blocks, generated scripts, completion, command journal), VS Code, project repos and their secrets |
| `core/` | the domain: paths, settings, the manifest and lock file, the tool catalog, machine state, script approvals, the command list |
| `lib/` | building blocks with no knowledge of 42space: atomic files, downloads, archives, a TOML writer |

Where things usually go:

- **A new command:** a `cmd_*` function in `cli/commands/`, its arguments in
  `cli/parser.py`, its handler in `cli/app.py` and its one-line help in
  `core/commands.py` (which also feeds shell completion).
- **A new kind of tool:** a `Strategy` subclass in `engine/strategies/`,
  registered in `engine/strategies/__init__.py`, with its manifest rules in
  `core/manifest.py`.
- **A new scan:** a module in `discovery/scanners/`, listed in its `__init__.py`.

Imports are absolute (`from space42.core.paths import Paths`). Code below the
`cli` layer reports progress through callbacks or return values, never `print`.

## Rules of thumb

- **Standard library only.** 42space ships as one zipapp that runs on any
  Python 3.11+. Don't add dependencies.
- **Never require root.** No `sudo`, no system paths.
- **Keep shell startup free.** Nothing in the shell init may start Python or
  touch the network.
- **Keep HOME small.** Large data belongs in goinfre.
- **Never lose data.** Back up before replacing, refuse rather than overwrite,
  and keep the previous install working when a new one fails.
- **Clear messages.** Errors say what went wrong and what to do next.

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(vscode): …`, `fix(sync): …`, `docs: …`, `test: …`, `ci: …`. The scope is
  the area of the code; the subject is imperative and lowercase.
- Keep commits small and focused; each should pass the tests.
- Add or update tests for every behaviour change, and docs in `apps/docs/docs/`
  for anything a user will see.
- Add a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md) for
  user-facing changes.
- CI must pass: lint, tests on Python 3.11 to 3.14, and the docs build.

## Releasing (maintainers)

1. Move the `[Unreleased]` entries in `CHANGELOG.md` to a new version section
   and update the links at the bottom.
2. Bump `__version__` in `apps/cli/src/space42/__init__.py` (the only place it lives).
3. Commit (`chore: release 0.x.y`), merge to `main`, then tag and push:
   `git tag v0.x.y && git push origin v0.x.y`.
4. The release workflow checks the tag against the version, runs the tests,
   and publishes `42space.pyz` with its checksum and the changelog notes.

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).

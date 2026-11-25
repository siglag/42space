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

You need Linux, Python 3.11+, git, and optionally `ruff`. 42space uses only the
standard library, so there is nothing to install.

```bash
git clone https://github.com/siglag/42space && cd 42space
PYTHONPATH=src:tests python3 -m unittest discover -s tests   # the full suite
PYTHONPATH=src python3 -m space42 --help                     # run from the source tree
ruff check src tests scripts
./install.sh                                                  # rebuild and install your copy
```

The tests run in a sandbox: a temporary HOME and goinfre, and a local HTTP
server instead of the network. They never touch your real HOME. Set
`SPACE42_HOME`, `SPACE42_GOINFRE` and `SPACE42_OFFLINE=1` the same way to try
changes by hand without affecting your setup.

## Project layout

| Path | What lives there |
|---|---|
| `src/space42/cli.py` | the argument parser and help |
| `src/space42/commands/` | one module per command group |
| `src/space42/strategies.py` | how each kind of tool is installed and checked |
| `src/space42/sync.py` | planning and running a sync |
| `src/space42/scanners/` | the detectors behind `scan` |
| `src/space42/shellfiles.py` | generated shell init, hook and completion |
| `tests/` | `unittest` suites; `helpers.py` has the sandbox |
| `website/` | the documentation site ([website/README.md](website/README.md)) |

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
- Add or update tests for every behaviour change, and docs in `website/docs/`
  for anything a user will see.
- Add a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md) for
  user-facing changes.
- CI must pass: lint, tests on Python 3.11 to 3.14, and the website build.

## Releasing (maintainers)

1. Move the `[Unreleased]` entries in `CHANGELOG.md` to a new version section
   and update the links at the bottom.
2. Bump `__version__` in `src/space42/__init__.py` (the only place it lives).
3. Commit (`chore: release 0.x.y`), merge to `main`, then tag and push:
   `git tag v0.x.y && git push origin v0.x.y`.
4. The release workflow checks the tag against the version, runs the tests,
   and publishes `42space.pyz` with its checksum and the changelog notes.

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).

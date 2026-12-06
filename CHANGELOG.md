# Changelog

All notable changes to 42space are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Until 1.0, a minor
version may change behaviour; such changes are called out below.

## [Unreleased]

### Added

- TUI panels are bordered and keys show as tags. Tools, Repos and VS Code open
  into their items: Enter opens one, its keys act on it (upgrade, roll back,
  sync, repair, stop managing). Changing actions ask first.
- `42space clean browsers [--dry-run]` clears browser caches (Chrome, Chromium,
  Brave, Firefox, Zen, native and flatpak) and skips any browser that is running.
  Profiles, cookies, history and bookmarks are never touched.
- `42space vscode repair` reinstalls every managed extension whose files are
  missing or damaged. `--dry-run` lists them first. Broken folders are moved to
  the state backups, not deleted.

### Fixed

- Repo secrets: a secret that git tracks is no longer moved out of the clone
  (it would show as deleted and break pulls); `repos` says so and how to fix it.
- A goinfre folder that is not a clone yet but holds only the repo's secret
  files is adopted: the secrets are saved to HOME and the repo is cloned. Two
  different copies of a secret are never overwritten; sync says which to compare.
- Extensions that VS Code still listed but whose files were gone were never
  reinstalled: `code --install-extension` answers "already installed", and
  `sync` reported success. `sync` now clears the stale registry entry first
  (backed up) and reinstalls.

## [0.7.0] - 2026-12-06

### Added

- `42space tui`: a full-screen console over every command. Run any command and
  keep its output and exit code, see the status, doctor, repos, VS Code,
  journal, storage and remote panels, decide the inbox findings (apply, mark
  done, ignore), and review everything run in the session. Commands that change
  this machine ask for `y` first. See the [console guide](https://42space.vercel.app/docs/guide/console).

### Fixed

- Damaged state files no longer crash a command. A corrupt or wrongly shaped
  inbox, lock file or approvals file is moved aside (`<name>.corrupt.<time>`),
  and `doctor` reports it. Before, an inbox with an unexpected entry crashed
  `review`, and a damaged lock file was silently treated as empty.
- Unexpected errors show one line and point to the saved traceback
  (`~/.local/state/42space/console-errors.log`) instead of a bare crash.

### Changed

- The repository is a pnpm monorepo: the app lives in `apps/cli` and the
  documentation site in `apps/docs`. `./install.sh` at the root still installs.
- The `space42` package is organised in layers (`cli`, `maintenance`,
  `discovery`, `engine`, `integrations`, `core`, `lib`) that only depend
  downwards, enforced by a test. Commands and behaviour are unchanged.

## [0.6.0] - 2026-11-25

### Added

- Sync projects in goinfre: `42space add repo:<path>` remembers a repo's
  remote and its git-ignored secret files. Other machines clone it again and
  link the secrets, which are kept in HOME with mode 600 and never in git.
- `42space repos` shows whether each synced repo is cloned and its secrets
  linked; `42space remove repo:<name> [--secret PATH]` stops syncing.
- Scans find unsynced repos in goinfre and new secret files in synced ones.
- VS Code profiles: `--profile NAME` (repeatable) on `add` and `remove`, and
  `42space vscode profiles`.
- VS Code release channels: `--pre-release` and `--stable`, kept when
  adopting extensions.
- `42space vscode` lists extensions with version, channel, profiles and state.
- `42space log` shows the environment repo's history and marks unpushed commits.
- `42space remote status`, `remote auto-commit on|off` and `remote auto-push on|off`.
- `status` and `doctor` warn about unpushed commits and uncommitted files;
  `doctor` checks the VS Code CLI and the profiles the manifest uses.
- Help grouped by task with examples, and suggestions for mistyped commands.
- `review` summarises your decisions and asks again on unknown answers.
- Documentation site at [42space.vercel.app](https://42space.vercel.app).

### Fixed

- VS Code extensions updated by VS Code past the lock are no longer reported
  as broken; the lock follows them.
- Profile installs are checked in the profile's own registry, which stops a
  reinstall loop.
- `upgrade` moves VS Code extensions to their newest versions.
- Accepting a finding in `review` passes every `add` option.
- `remove` only removes manifests inside `tools.d`.
- A failed commit to the environment repo no longer stops `sync` from
  building PATH.
- The lock commit made by `sync` is pushed when auto-push is on.
- Unexpected errors are reported in one line (`SPACE42_DEBUG=1` for the traceback).
- Coloured columns in `status` and `vscode` line up.
- Changes are committed even when git has no `user.name` or `user.email`
  (as `42space <42space@localhost>`), instead of failing on a fresh account.
- Typo suggestions work on Python 3.12, whose error messages list choices
  without quotes.

## [0.5.0] - 2026-11-18

### Added

- Lazily loaded shell functions (`expose.lazy`), for tools such as nvm.
- `recipe approve` commits the reviewed script.
- uv tools and Pythons depend on the managed uv.

### Fixed

- pnpm 10+ uses the goinfre store.
- A kept install is exposed with the recipe that produced it.

## [0.4.0] - 2026-11-18

### Added

- Lock file: npm globals, uv tools and VS Code extensions resolve to exact
  versions in `42space.lock`.
- `42space upgrade` and `42space rollback`; `gc` keeps the previous version.
- VS Code extensions as a locked package set, adopted from HOME into goinfre
  without re-downloading.

### Fixed

- The previous install stays on PATH when a new one can't be installed.
- Each script recipe revision installs into its own directory.

## [0.3.0] - 2026-11-18

### Added

- Command journal: a shell hook records install-like commands, with secrets redacted.
- Script recipes, run only after their exact content is approved.
- `scan` and `review`: find untracked packages, hand-made installs, hard-coded
  goinfre paths and new rc exports, and turn them into recipes.
- `quota` and `relocate` for HOME usage.

## [0.2.0] - 2026-11-18

### Changed

- Rewritten as a declarative environment manager: tools described in
  `tools.d/*.toml`, installed into goinfre by `sync`, with checksummed
  transactional installs, a git-versioned environment repo, zero-fork shell
  startup and migration from 0.1.

## [0.1.0] - 2026-09-10

- First version: npm and pnpm relocation to goinfre and shell PATH setup.

[Unreleased]: https://github.com/siglag/42space/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/siglag/42space/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/siglag/42space/releases/tag/v0.6.0
[0.5.0]: https://github.com/siglag/42space/commits/29bcb6f
[0.4.0]: https://github.com/siglag/42space/commits/9e20550
[0.3.0]: https://github.com/siglag/42space/commits/d29fa32
[0.2.0]: https://github.com/siglag/42space/commits/f9ab022
[0.1.0]: https://github.com/siglag/42space/commits/a151934

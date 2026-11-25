# 42space

Portable development environment for 42 School machines.

**Documentation: [42space.vercel.app](https://42space.vercel.app)** (source in [`website/`](website/)).

Your persistent HOME (~4 GB) keeps a small, git-tracked description of your
tools. Each machine's `/goinfre/$USER` holds the actual installs. Log into any
machine and 42space restores everything there, in the background, without
slowing down your shell.

```
HOME (persistent)                         /goinfre/$USER/42space (per machine)
~/.local/bin/42space        launcher      bin/ → tools/*      one PATH entry
~/.local/share/42space/     app + shell   tools/<name>/<ver>  installs
~/.config/42space/          env repo(git) cache/              npm/uv/pip/go caches + downloads
  config.toml  env.toml                   receipts/           what's installed here
  tools.d/<name>.toml                     env.sh              generated per machine
```

## Install

```bash
git clone <this repo> ~/MyPrjects/42space && cd ~/MyPrjects/42space
./install.sh          # stdlib-only zipapp (~35 KB) + launcher; does not edit rc files
42space migrate       # shows a diff, then adds one block to ~/.zshrc and ~/.bashrc
```

## Daily use

```bash
42space add node@22.11.0          # built-in recipe, checksum verified upstream
42space add nvim@0.11.5
42space add npm:typescript        # global npm packages
42space add uv:ruff               # Python CLI tools
42space add python@3.11           # interpreters via uv
42space add vscode:esbenp.prettier-vscode   # VS Code extensions (kept in goinfre)
42space add mytool@1.2 --url https://…/mytool-1.2-linux.tar.gz --bin bin/mytool
42space env set EDITOR=nvim       # managed env vars (per-machine paths via {root} {cache} {tools})
42space path add '{home}/scripts'

42space status | doctor | sync | gc
42space remote set git@github.com:<you>/42space-env.git && 42space remote push
```

`42space --help` lists every command by task; `42space <command> --help` shows
its options and examples. A mistyped command gets the closest match suggested.

### Sharing changes between machines

Every change is committed to the env repo (`~/.config/42space`). Other machines
see it once it is pushed:

```bash
42space remote status        # remote, auto-commit/auto-push, unpushed commits, uncommitted files
42space log                  # history of the env repo (↑ = not pushed yet); -n 5 -p for diffs
42space remote push          # send what is pending
42space remote auto-push on  # push after every change, sync's lock updates included
42space remote auto-commit off   # leave changes uncommitted until you commit them yourself
```

`42space status` and `42space doctor` warn when commits are waiting to be pushed
or files (hand edits, for example) are not committed.

## VS Code extensions

Extensions live in goinfre (`~/.vscode/extensions` links there) and are
recorded in `tools.d/vscode-extensions.toml`, so every machine installs the
same ones. Each extension can follow the pre-release channel and target one
or more [VS Code profiles](https://code.visualstudio.com/docs/editor/profiles):

```bash
42space add vscode:ms-python.python --pre-release           # follow pre-releases
42space add vscode:ms-python.python --stable                # back to stable releases
42space add vscode:ms-python.python --profile Python        # only in the "Python" profile
42space add vscode:esbenp.prettier-vscode --profile Web --profile Default   # several profiles
42space remove vscode:esbenp.prettier-vscode --profile Web  # keep it in the others

42space vscode            # version, channel, profiles and install state of every extension
42space vscode profiles   # profiles VS Code knows about, and which ones the manifest needs
```

```toml
# tools.d/vscode-extensions.toml (hand edits are fine; run `42space sync` afterwards)
packages = ["esbenp.prettier-vscode", "ms-python.python"]

[package_options."ms-python.python"]
pre_release = true
profiles = ["Python"]
```

- Without `profiles`, an extension goes to the default profile. `Default`
  names it explicitly.
- Profiles themselves are created in VS Code (Manage › Profiles). They live
  in `~/.config/Code`, which is in HOME, so they follow you to every machine.
  `42space doctor` reports profiles the manifest uses that don't exist.
- The locked version is installed everywhere, pre-releases included.
  Changing channel drops the old lock entry, so the next sync fetches the
  newest version on the new channel.
- `42space scan` offers to adopt extensions still stored in HOME without
  re-downloading them, and keeps the channel you chose in VS Code.

## Projects in goinfre

Repos you work on in goinfre disappear when you change machines. 42space
remembers only two things about each one: its git remote and its secret files.
On another machine it clones the repo again, if it isn't there already, and puts
the secrets back.

```bash
42space add repo:/goinfre/$USER/myproject            # remote + .env, *.pem, ... found by name
42space add repo:/goinfre/$USER/myproject --secret config/local.json
42space repos                                        # is each repo cloned and are its secrets linked?
42space remove repo:myproject --secret .env          # stop syncing one file (a real copy stays)
42space remove repo:myproject                        # stop syncing the repo (the clone stays)
```

- **Secrets never go to git.** They move to
  `~/.local/state/42space/secrets/<repo>/` (mode 600). HOME follows you to
  every 42 machine, and that folder is outside the env repo. The file in the
  project becomes a symlink to it, so every machine edits the same copy. Only
  git-ignored files are synced this way; committed files already travel with
  the repo.
- **Only pushed work travels.** Other machines clone from the remote, so push
  before you leave. `add` warns about unpushed commits.
- **Nothing is overwritten.** If a project path is taken by something else, or
  a machine has a different copy of a secret, 42space reports it, keeps the
  newer copy and saves the other next to it.
- `42space scan` finds repos in goinfre and offers them in `42space review`,
  along with new secret files in repos that are already synced.
- Tools that refuse symlinks (for example a Docker `COPY .env`) need
  `42space remove repo:<name> --secret .env`, which leaves a plain copy behind.

## Versions, upgrades and rollback

npm globals, uv tools and VS Code extensions resolve to exact versions in
`~/.config/42space/42space.lock`. That file is committed with the rest of the
repo, so every machine installs exactly the same versions.

```bash
42space upgrade                 # catalog tools to their newest release (node stays on its major line),
                                # package sets to their newest versions
42space upgrade go --to 1.24.0  # exact version
42space rollback go             # instant: the previous version is kept until it is superseded
```

If a new version can't be installed (download failure, offline, a script
waiting for re-approval), the previous install stays on PATH.

## Learning what you changed

```bash
42space scan              # also runs in the background (at most every 6 h)
42space review            # accept / ignore / skip each finding
42space review --yes      # accept every finding that has an automatic fix
```

The scanners find:

- untracked global npm packages, uv tools and VS Code extensions (extensions still in
  HOME can be moved to goinfre without re-downloading)
- tools unpacked by hand into goinfre (node, go and nvim are recognised by
  version), and uv-installed Pythons
- symlinks and PATH entries hard-coded to goinfre
- new `export` lines in your rc files

Nothing is ever replayed from history. Accepting a finding turns it into a
recipe (`42space add …`) or a managed variable (`42space env set …`). Findings
with no safe automatic fix come with a hint instead.

### Command journal

A tiny shell hook records install-like commands (`curl`/`wget` downloads,
`tar x`, `npm i -g`, `make install`, `export …`) together with their exit code
and directory:

- **Private.** Stored in `~/.local/state/42space` with mode 0600, and secrets
  (tokens, passwords, `Authorization:` headers, URL credentials) are redacted
  on ingestion.
- **Skippable.** Commands typed with a leading space are not recorded.
- **Cheap.** It costs nothing in zsh: no forks.

Scans use the journal as evidence. If you unpacked a tarball into goinfre, the
recorded download becomes a ready-to-accept `42space add name@ver --url …`.
`42space journal` shows the entries; `42space journal clear` wipes them.
Disable it with `[observe] shell_hook = false`.

### Script recipes

For things that can't be described declaratively (`curl … | sh` installers,
source builds):

```bash
42space recipe new mytool --version 1.2    # template, pre-filled with matching journal commands
$EDITOR ~/.config/42space/scripts/mytool.sh
42space recipe approve mytool              # shows the script (or a diff), asks, then installs
```

A script runs only if its exact sha256 is approved, and any edit needs a new
approval. Approvals live in `~/.local/state/42space`, outside the git-synced
repo, so a pulled commit can never approve itself. One approval covers all your
42 machines. Scripts that call `sudo`/`su`/`pkexec` are refused.

#### Example: nvm without `curl | bash`

nvm's installer writes to `~/.nvm` and edits your rc files. As a recipe it
lives in goinfre instead, and it costs nothing at shell startup because
`expose.lazy` defines a stub that loads `nvm.sh` on first use:

```toml
# ~/.config/42space/tools.d/nvm.toml
name = "nvm"
version = "0.41.0"
strategy = "script"
script = "scripts/nvm.sh"

[expose.lazy]
nvm = "{prefix}/load.sh"

[expose.env]
NVM_DIR = "{cache}/nvm"
```

```sh
# ~/.config/42space/scripts/nvm.sh
git clone --quiet --depth 1 --branch "v$VERSION" https://github.com/nvm-sh/nvm.git "$WORK/nvm"
cp -R "$WORK/nvm/." "$PREFIX/" && rm -rf "$PREFIX/.git"
mkdir -p "$CACHE/nvm"
# nvm refuses to run with a global npm prefix; drop it only in shells that use nvm
printf 'unset NPM_CONFIG_PREFIX npm_config_prefix\n. "%s/nvm.sh"\n' "$PREFIX" > "$PREFIX/load.sh"
```

## HOME quota

```bash
42space quota --top 10                       # caches vs reinstallables vs the rest
42space relocate ~/.cache --class cache      # move to goinfre, leave a tracked symlink
```

Relocated caches are recreated on every machine before anything writes to them.
Data (`--class data`) is refused unless you pass `--accept-loss`, because
goinfre does not follow you to the next machine.

Every change is committed to `~/.config/42space`. On another machine the shell
notices the manifest changed and runs `42space sync --auto` in the background.
A one-line notice is printed when it finishes.

## Guarantees

- **Idempotent.** A second `sync` does nothing.
- **Transactional.** Installs go to a staging dir and are renamed into place.
  A tool is only activated after it verifies, and an interrupted run is
  cleaned up next time.
- **Pinned.** Downloads are HTTPS-only and checked against a sha256. Checksums
  are verified against upstream lists when one exists, or pinned on first use.
- **Fast shell startup.** The shell hook does two `read`s and sources one file:
  no Python, no network.
- **Never clobbers.** Rc files are edited only between markers, with backups in
  `~/.local/state/42space/backups`. Link targets owned by something else are
  left alone.
- **Offline-tolerant.** Tools that need the network are deferred and retried.
  Cached downloads still install offline.

Login behaviour lives in `~/.config/42space/config.toml` (`[restore] on_login`):
`background` (default), `notify` or `off`.

## Development

```bash
PYTHONPATH=src:tests python3 -m unittest discover -s tests   # sandboxed; never touches real HOME
ruff check src
./install.sh                                                  # rebuild + reinstall after changes
```

All roots can be redirected with `SPACE42_HOME`, `SPACE42_GOINFRE`,
`SPACE42_USER`, `SPACE42_MACHINE_ID` and `SPACE42_OFFLINE`. Set
`SPACE42_DEBUG=1` to get a traceback instead of the one-line error. See
`~/MyPrjects/42env/PLAN.md` for the architecture and roadmap.

# 42space

[![CI](https://github.com/siglag/42space/actions/workflows/ci.yml/badge.svg)](https://github.com/siglag/42space/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/siglag/42space)](https://github.com/siglag/42space/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-teal.svg)](LICENSE)

**Log in to any 42 machine. Your setup is already there.**

On a 42 cluster, HOME follows you everywhere but is small (about 4 GB), and
`/goinfre` is big but belongs to one machine. 42space keeps a tiny,
git-tracked description of your environment in HOME and rebuilds it in
goinfre on whichever machine you sit at: your tools, VS Code extensions,
projects and their secret files. No sudo, no dependencies, no slower shell.

📖 **Documentation: [42space.vercel.app](https://42space.vercel.app)**

```text
HOME (follows you)                       /goinfre/$USER (this machine)
~/.config/42space/      git repo         42space/bin/          one PATH entry
  tools.d/*.toml        what to install  42space/tools/        the installs
  42space.lock          exact versions   42space/cache/        npm, uv, pip, go caches
~/.local/state/42space/                  myproject/            cloned from its remote
  secrets/<repo>/       .env, keys (600)   .env → secrets in HOME
```

## Install

Requires Linux and Python 3.11+.

```bash
git clone https://github.com/siglag/42space ~/42space
~/42space/install.sh     # builds a single-file app and a launcher; does not edit rc files
42space migrate          # shows a diff, then adds one block to ~/.zshrc and ~/.bashrc
```

## A quick tour

```bash
42space add node@22.11.0                    # built-in recipe, checksum verified upstream
42space add npm:typescript                  # global npm packages, uv tools, Pythons
42space add vscode:ms-python.python --pre-release --profile Python
42space add repo:/goinfre/$USER/myproject   # cloned again elsewhere; .env kept in HOME
42space add jq@1.7.1 --binary --bin jq \
  --url https://github.com/jqlang/jq/releases/download/jq-1.7.1/jq-linux-amd64

42space status                              # what is installed on this machine
42space scan && 42space review              # adopt what you installed by hand
42space upgrade && 42space rollback node    # move versions safely
42space remote set git@github.com:you/42space-env.git && 42space remote push
```

Open a terminal on a new machine and 42space restores everything in the
background. `42space --help` lists every command, and the
[guide](https://42space.vercel.app/docs/guide/introduction) covers each one.

## Guarantees

- **No sudo.** Everything installs as your user. Scripts that call `sudo` are refused.
- **Pinned.** HTTPS downloads checked against a sha256; packages locked to exact versions.
- **Transactional.** Installs are staged and verified before they go live; the
  previous version stays on PATH if an upgrade fails.
- **Reviewed.** Nothing found by a scan is replayed until you accept it, and
  script recipes run only once their exact content is approved.
- **Secrets stay out of git.** Project secrets live in HOME with mode 600, never
  in the environment repo.
- **Fast shells.** Shell startup reads two files and sources one: no Python, no network.

## Contributing

This is a pnpm monorepo: the app is in [`apps/cli`](apps/cli) (Python,
standard library only) and the documentation site in [`apps/docs`](apps/docs).

Bug reports, ideas and pull requests are welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and conventions,
and [SECURITY.md](SECURITY.md) to report a vulnerability privately.

## License

[MIT](LICENSE). Not affiliated with 42 Network.

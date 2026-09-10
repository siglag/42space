# 42space

Keep development-tool storage off the 42 home quota by using the workstation's local `/goinfre` storage.

## Status

42space is currently focused on Node.js tooling:

- npm cache
- npm global prefix
- pnpm store
- shell PATH integration
- CLI tab completion for Bash and Zsh
- machine-local state with persistent configuration in `$HOME`

Project source code stays in `$HOME` and Git. `node_modules` relocation is intentionally not enabled yet because npm can replace a symlink during install/reify.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

42space status
42space init
42space enable
42space doctor
```

`42space enable` automatically configures CLI completion for the active Bash or Zsh shell. Restart the shell after enabling to load the new completion configuration.

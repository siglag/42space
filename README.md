# 42space

Keep development-tool storage off the 42 home quota by using the workstation's local `/goinfre` storage.

## Status

42space is currently focused on Node.js tooling:

- npm cache
- npm global prefix
- pnpm store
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

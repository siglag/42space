# 42space CLI

The `42space` command-line app: Python 3.11+, standard library only, shipped
as a single-file zipapp. See the [repository README](../../README.md) for what
it does and the [documentation](https://42space.vercel.app) for how to use it.

```bash
pnpm test        # or: PYTHONPATH=src:tests python3 -m unittest discover -s tests
pnpm lint        # ruff check src tests scripts
pnpm build       # dist/42space.pyz
sh install.sh    # build and install your copy
```

The package layout is described in [CONTRIBUTING.md](../../CONTRIBUTING.md#architecture).

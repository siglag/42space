# 42space docs

The documentation site, built with [Docusaurus](https://docusaurus.io/) and
deployed to [42space.vercel.app](https://42space.vercel.app). It is part of the
repository's pnpm workspace, so run pnpm from the repository root:

```bash
pnpm install
pnpm dev                                   # http://localhost:3000, reloads on save
pnpm --filter @42space/docs build          # static site in apps/docs/build (fails on broken links)
pnpm --filter @42space/docs check-types
```

Docs live in `docs/guide/` and `docs/reference/`; each folder is one sidebar,
ordered by `sidebar_position`. The landing page is `src/pages/index.tsx`.

> **On a 42 machine:** `node_modules` would take about 1 GB of your HOME quota.
> `export pnpm_config_enable_global_virtual_store=true` before `pnpm install`
> keeps the packages in pnpm's store in goinfre and leaves only links here.

## Deploying on Vercel

| Setting | Value |
|---|---|
| Root Directory | `apps/docs` |
| Framework Preset | Docusaurus (v2+) |
| Install / Build / Output | defaults (Vercel installs from the workspace root with pnpm) |
| Environment variable | `ENABLE_EXPERIMENTAL_COREPACK=1`, so Vercel uses the pnpm version pinned in the root `package.json` |

Every push to `main` deploys production; pull requests get preview URLs.
`vercel.json` holds redirects (`/github`). Vercel Analytics is enabled through
`@docusaurus/plugin-vercel-analytics` and only reports on Vercel.

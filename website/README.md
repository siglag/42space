# 42space website

The documentation site, built with [Docusaurus](https://docusaurus.io/).

```bash
cd website
pnpm install
pnpm dev            # http://localhost:3000, reloads on save
pnpm build          # static site in build/ (fails on broken links)
pnpm check-types
```

Docs live in `docs/guide/` and `docs/reference/`; each folder is one sidebar,
ordered by `sidebar_position`. The landing page is `src/pages/index.tsx`.

> **On a 42 machine:** `node_modules` is about 1 GB and would fill your HOME
> quota. Keep it in goinfre:
> `mkdir -p /goinfre/$USER/42space-website && ln -s /goinfre/$USER/42space-website/node_modules node_modules`
> before `pnpm install`.

## Deploying on Vercel

1. Import the repository in Vercel.
2. Set **Root Directory** to `website`. Vercel detects Docusaurus and pnpm;
   the build command is `pnpm build` and the output directory `build`.
3. Every push to `main` deploys production; pull requests get preview URLs.

`vercel.json` holds redirects (`/github`). Vercel Analytics is enabled through
`@docusaurus/plugin-vercel-analytics` and only reports on Vercel.

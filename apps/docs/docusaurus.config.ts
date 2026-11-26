import type * as Preset from '@docusaurus/preset-classic';
import type { Config } from '@docusaurus/types';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { themes as prismThemes } from 'prism-react-renderer';

const repo = 'https://github.com/siglag/42space';
const uppercase = new Set(['cli', 'vscode', 'toml', 'env']);

// On a 42 machine, webpack's build cache (~400 MB) would count against the HOME quota:
// keep it in goinfre instead. Elsewhere it stays in node_modules/.cache as usual.
const goinfre = process.env.SPACE42_GOINFRE ?? (process.env.USER ? `/goinfre/${process.env.USER}` : '');
const webpackCache = goinfre && existsSync(goinfre) ? join(goinfre, '.cache', '42space-docs') : undefined;

const config: Config = {
  title: '42space',
  tagline: 'Your development environment, on every 42 machine.',
  favicon: 'img/favicon.svg',
  url: 'https://42space.vercel.app',
  baseUrl: '/',
  organizationName: 'siglag',
  projectName: '42space',
  onBrokenLinks: 'throw',
  i18n: { defaultLocale: 'en', locales: ['en'] },
  markdown: {
    mermaid: true,
    hooks: { onBrokenMarkdownLinks: 'throw' },
  },
  themes: [
    '@docusaurus/theme-mermaid',
    [
      '@easyops-cn/docusaurus-search-local',
      { hashed: true, indexBlog: false, docsRouteBasePath: '/docs', highlightSearchTermsOnTargetPage: true },
    ],
  ],
  presets: [
    [
      'classic',
      {
        docs: {
          sidebarPath: './sidebars.ts',
          editUrl: `${repo}/tree/main/apps/docs/`,
          showLastUpdateTime: true,
          async sidebarItemsGenerator({ defaultSidebarItemsGenerator, ...args }) {
            const items = await defaultSidebarItemsGenerator(args);
            const title = (label: string) =>
              label
                .split('-')
                .map((word) => (uppercase.has(word) ? word.toUpperCase() : word[0].toUpperCase() + word.slice(1)))
                .join(' ');
            return items.map((item) => (item.type === 'category' ? { ...item, label: title(item.label) } : item));
          },
        },
        blog: false,
        theme: { customCss: './src/css/custom.css' },
        sitemap: { lastmod: 'date', changefreq: 'weekly', priority: 0.5, filename: 'sitemap.xml' },
      } satisfies Preset.Options,
    ],
  ],
  plugins: [
    ['vercel-analytics', {}],
    function buildCache() {
      return {
        name: 'build-cache',
        configureWebpack() {
          return webpackCache ? { cache: { type: 'filesystem', cacheDirectory: webpackCache } } : {};
        },
      };
    },
    function tailwind() {
      return {
        name: 'tailwind',
        configurePostCss(options) {
          options.plugins.push(require('@tailwindcss/postcss'));
          return options;
        },
      };
    },
  ],
  themeConfig: {
    image: 'img/social-card.svg',
    colorMode: { defaultMode: 'dark', respectPrefersColorScheme: false },
    docs: { sidebar: { hideable: false, autoCollapseCategories: true } },
    navbar: {
      title: '42space',
      logo: { alt: '42space logo', src: 'img/logo.svg' },
      items: [
        { type: 'docSidebar', sidebarId: 'guide', position: 'left', label: 'Guide' },
        { type: 'docSidebar', sidebarId: 'reference', position: 'left', label: 'Reference' },
        { href: repo, label: 'GitHub', position: 'right' },
      ],
    },
    footer: {
      style: 'light',
      links: [
        {
          title: 'Docs',
          items: [
            { label: 'Introduction', to: '/docs/guide/introduction' },
            { label: 'Quick start', to: '/docs/guide/quick-start' },
            { label: 'Commands', to: '/docs/reference/cli' },
          ],
        },
        {
          title: 'Project',
          items: [
            { label: 'GitHub', href: repo },
            { label: 'Issues', href: `${repo}/issues` },
          ],
        },
      ],
      copyright: `MIT © ${new Date().getFullYear()} 42space contributors. Not affiliated with 42 Network.`,
    },
    prism: {
      theme: prismThemes.vsLight,
      darkTheme: prismThemes.dracula,
      additionalLanguages: ['bash', 'toml', 'json'],
    },
    mermaid: { theme: { light: 'neutral', dark: 'dark' } },
  } satisfies Preset.ThemeConfig,
};

export default config;

import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import clsx from 'clsx';
import {
  ArrowRight,
  Check,
  Copy,
  FolderGit2,
  HardDrive,
  KeyRound,
  Layers,
  ScanSearch,
  ShieldCheck,
} from 'lucide-react';
import { type ReactNode, useState } from 'react';
import Terminal, { type Line } from '../components/Terminal';
import styles from './index.module.css';

const INSTALL = 'git clone https://github.com/siglag/42space && 42space/install.sh';

const login: Line[] = [
  { text: 'student@c2r6s7 ~ $ ', tone: 'prompt' },
  { text: '42space: new machine, restoring in the background…', tone: 'muted' },
  { text: '  ✓ node              22.11.0', tone: 'ok' },
  { text: '  ✓ npm-globals       typescript, pnpm', tone: 'ok' },
  { text: '  ✓ python            3.11, 3.12', tone: 'ok' },
  { text: '  ✓ vscode            17 extensions', tone: 'ok' },
  { text: '  ✓ repos             myproject · .env linked', tone: 'ok' },
  { text: '42space: ready in 38s. Open a new shell.', tone: 'accent' },
];

const features = [
  {
    icon: Layers,
    title: 'Tools on every machine',
    text: 'node, go, nvim, npm and uv tools, Python, any release download. Described once, installed wherever you log in.',
  },
  {
    icon: HardDrive,
    title: 'HOME stays small',
    text: 'Installs and caches live in goinfre. HOME keeps a few kilobytes of TOML, and quota tells you what else fills it.',
  },
  {
    icon: FolderGit2,
    title: 'Projects follow you',
    text: 'Repos in goinfre are remembered by their remote and cloned again on the next machine.',
  },
  {
    icon: KeyRound,
    title: 'Secrets never touch git',
    text: '.env files and keys stay in HOME with private permissions, linked into your clones.',
  },
  {
    icon: ScanSearch,
    title: 'Learns what you did',
    text: 'Scans spot what you installed by hand and turn it into a recipe, after you say yes.',
  },
  {
    icon: ShieldCheck,
    title: 'Pinned, no sudo',
    text: 'Checksums on every download, exact versions in a lock file, instant rollback. Nothing ever asks for root.',
  },
];

const steps = [
  { command: '42space add node@22.11.0', text: 'Describe a tool once. It is recorded in HOME and committed to your environment repo.' },
  { command: '42space remote push', text: 'HOME already follows you on the cluster. The remote is your backup and your bridge elsewhere.' },
  { command: 'log in anywhere', text: 'A new machine restores everything in the background. Your shell stays instant.' },
];

const commands = [
  ['add', 'manage a tool, extension or repo'],
  ['status', 'what is installed here'],
  ['sync', 'restore this machine'],
  ['scan · review', 'adopt what you installed by hand'],
  ['upgrade · rollback', 'move versions safely'],
  ['quota', 'what fills your HOME'],
];

function CopyCommand({ command }: { command: string }): ReactNode {
  const [copied, setCopied] = useState(false);
  return (
    <div className={styles.copy}>
      <code>
        <span className={styles.dollar}>$</span> {command}
      </code>
      <button
        type="button"
        aria-label="Copy install command"
        onClick={() => {
          navigator.clipboard?.writeText(command).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          });
        }}
      >
        {copied ? <Check size={16} /> : <Copy size={16} />}
      </button>
    </div>
  );
}

function Hero(): ReactNode {
  return (
    <header className={styles.hero}>
      <div className={styles.grid} aria-hidden />
      <div className="mx-auto grid max-w-6xl items-center gap-12 px-6 lg:grid-cols-[1.05fr_1fr]">
        <div>
          <p className={styles.kicker}>for 42 students · no sudo · zero dependencies</p>
          <h1 className={styles.title}>
            Log in anywhere.
            <br />
            <span className={styles.gradient}>Your setup is already there.</span>
          </h1>
          <p className={styles.lead}>
            42space keeps a tiny, git-tracked description of your tools in HOME and rebuilds them in{' '}
            <code>/goinfre</code> on whichever machine you sit at: tools, VS Code extensions, projects and their
            secrets.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link className="button button--primary button--lg" to="/docs/guide/introduction">
              Get started <ArrowRight size={18} className="ml-1 align-[-3px]" />
            </Link>
            <Link className="button button--secondary button--outline button--lg" to="/docs/reference/cli">
              Commands
            </Link>
          </div>
          <CopyCommand command={INSTALL} />
        </div>
        <Terminal title="new machine, first shell" lines={login} />
      </div>
    </header>
  );
}

function TwoPlaces(): ReactNode {
  return (
    <section className="mx-auto max-w-6xl px-6 py-20">
      <h2 className={styles.sectionTitle}>Two places, each doing what it is good at</h2>
      <p className={styles.sectionLead}>
        HOME follows you but is small. goinfre is big but stays on one machine. 42space never mixes them up.
      </p>
      <div className="mt-10 grid items-stretch gap-6 md:grid-cols-[1fr_auto_1fr]">
        <div className={styles.place}>
          <div className={styles.placeHead}>
            <span>HOME</span>
            <small>follows you · ~4 GB</small>
          </div>
          <pre className={styles.tree}>{`~/.config/42space/      git repo
  tools.d/node.toml
  tools.d/repos.toml
  42space.lock
~/.local/state/42space/
  secrets/myproject/.env  (600)`}</pre>
        </div>
        <div className={styles.arrow} aria-hidden>
          <span>sync</span>
          <ArrowRight size={28} />
        </div>
        <div className={styles.place}>
          <div className={styles.placeHead}>
            <span>/goinfre/$USER</span>
            <small>this machine · fast · big</small>
          </div>
          <pre className={styles.tree}>{`42space/bin/           one PATH entry
42space/tools/node/22.11.0/
42space/cache/          npm · uv · pip · go
myproject/              cloned from its remote
  .env → secrets in HOME`}</pre>
        </div>
      </div>
    </section>
  );
}

export default function Home(): ReactNode {
  return (
    <Layout title="Your environment on every 42 machine" description="Portable development environment for 42 machines">
      <Hero />
      <main>
        <TwoPlaces />
        <section className="mx-auto max-w-6xl px-6 pb-20">
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {features.map(({ icon: Icon, title, text }) => (
              <div key={title} className={styles.card}>
                <Icon className={styles.cardIcon} size={22} aria-hidden />
                <h3>{title}</h3>
                <p>{text}</p>
              </div>
            ))}
          </div>
        </section>
        <section className={styles.band}>
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className={styles.sectionTitle}>Three steps</h2>
            <ol className={styles.steps}>
              {steps.map(({ command, text }, index) => (
                <li key={command}>
                  <span className={styles.stepNumber}>{index + 1}</span>
                  <code>{command}</code>
                  <p>{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>
        <section className="mx-auto max-w-6xl px-6 py-20">
          <h2 className={styles.sectionTitle}>The commands you will actually use</h2>
          <div className={clsx('mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3')}>
            {commands.map(([name, text]) => (
              <div key={name} className={styles.command}>
                <code>42space {name}</code>
                <span>{text}</span>
              </div>
            ))}
          </div>
          <div className="mt-14 text-center">
            <Link className="button button--primary button--lg" to="/docs/guide/quick-start">
              Read the quick start <ArrowRight size={18} className="ml-1 align-[-3px]" />
            </Link>
          </div>
        </section>
      </main>
    </Layout>
  );
}

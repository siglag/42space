---
sidebar_position: 3
description: "The interactive console (42space tui): run any command, see its output and what changed."
---

# The console

`42space tui` opens a full-screen console over every command. It runs the same
commands as the terminal, in the same window, and keeps each result, so you can
see what is going on without guessing:

```bash
42space tui
```

The left column lists the panels. The right side shows the selected one.

| Panel | What it shows |
|---|---|
| **Overview** | `status`: this machine, the manifest, the last sync, HOME usage |
| **Doctor** | `doctor`: every check, marked ✓ ! ✗ |
| **Inbox** | what `scan` found, with a decision for each finding (see below) |
| **Repos**, **VS Code**, **Journal**, **Storage**, **Remote** | the matching command |
| **Activity** | every command run in this session, with its exit code and output |
| **Help** | the keys |

## Running commands

Press `:` (or `/`) and type any command, exactly as on the command line:

```text
: add node@22.11.0
: journal -n 50
: remove npm:typescript
```

Each result appears in the output area with its exit code and how long it took.
Press `h` to see all of them again in **Activity**; Enter opens one.

Some keys start a command with its name filled in: `a` add, `x` remove, `u`
upgrade, `b` rollback. `s` syncs, `S` syncs as a dry run, `c` scans, `g` runs
`gc --dry-run` and `G` runs `gc`.

## Commands that change this machine ask first

Anything that installs, removes, upgrades, syncs or deletes asks you to confirm
with `y`. Any other key cancels. Previews (`--dry-run`) and reads run at once.

## The inbox

`scan` looks for things you installed by hand, PATH lines in your shell, and
similar changes. The **Inbox** panel lists them one by one:

- **Enter** applies the fix when there is one (for example, adding the package
  to 42space).
- **d** marks it done by hand: you handled it yourself.
- **i** ignores it forever.

The inbox is the same as `42space review`; the console just shows each finding
with its decision in front of you.

## When something fails

The console does not crash. A command that fails shows its error and exit code,
and the console keeps running. If something inside 42space itself goes wrong,
the full traceback is saved to `~/.local/state/42space/console-errors.log` and
the screen shows one line that says so. Attach that file to a bug report.

Damaged state files (an inbox or lock file that cannot be read) are moved aside
rather than read or overwritten, and `doctor` says which ones. See
[troubleshooting](./troubleshooting.md).

## Keys

| Key | Action |
|---|---|
| `←` `→` or `[` `]` | switch panel |
| `↑` `↓` or `j` `k` | move, or scroll |
| `PgUp` `PgDn` | scroll faster |
| `Enter` | run, or act on the selected row |
| `:` or `/` | type any command (`Esc` cancels) |
| `r` | run this panel again |
| `a` `x` `u` `b` | prefill add, remove, upgrade, rollback |
| `s` / `S` | sync (asks first) / sync as a dry run |
| `c` | scan for untracked changes |
| `g` / `G` | `gc --dry-run` / `gc` (asks first) |
| `v` | the inbox |
| `h` | activity |
| `d` | doctor |
| `?` | help |
| `q` | quit |

The console needs an interactive terminal. In a script, use the plain commands.

## Drilling into items

Tools, Repos and VS Code list their items. Press Enter on one to open it: its
facts show, and the keys in the tag line act on that item (for example `u`
upgrades a tool, `r` repairs broken VS Code extensions). Esc goes back. Anything
that changes the machine asks for `y` first.

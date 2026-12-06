"""`42space tui`: a full-screen console over every command.

The console runs the same handlers as the command line, in-process, and keeps
every result: the command, its output, its exit code and how long it took.
It decides nothing the commands would not decide; it chooses what to run,
asks before anything that changes this machine, and shows what happened.

The state (what is selected, what ran, what is being typed) lives in
`Console`, which knows nothing about the terminal, so it is unit-tested
directly. `run` and `_paint` are the only parts that touch curses.
"""

from __future__ import annotations

import builtins
import contextlib
import curses
import io
import os
import shlex
import sys
import tempfile
import textwrap
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from space42.cli.commands import review as review_cmd
from space42.cli.commands.common import run_sync
from space42.cli.parser import build_parser
from space42.cli.ui import fail
from space42.core import machine
from space42.core.paths import Paths
from space42.discovery import inbox

INBOX = "Inbox"
ACTIVITY = "Activity"
HELP = "Help"

# (panel title, the command it shows; None for panels built from state)
SECTIONS: list[tuple[str, list[str] | None]] = [
    ("Overview", ["status"]),
    ("Doctor", ["doctor"]),
    (INBOX, None),
    ("Tools", None),
    ("Repos", None),
    ("VS Code", None),
    ("Journal", ["journal"]),
    ("Storage", ["quota", "--top", "8"]),
    ("Remote", ["remote", "status"]),
    (ACTIVITY, None),
    (HELP, None),
]
SECTION_COMMANDS = {tuple(argv) for _, argv in SECTIONS if argv}
# Commands that only read: running them leaves the cached panels valid.
READ_ONLY = {"status", "doctor", "repos", "vscode", "journal", "quota", "log", "scan", "remote"}

KEEP_HISTORY = 200
PAGE = 10


class _Question(RuntimeError):
    """Raised instead of prompting: the console has no terminal to answer on."""


@dataclass
class Outcome:
    argv: list[str]
    code: int
    output: str
    seconds: float
    at: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def command(self) -> str:
        return "42space " + shlex.join(self.argv)


def needs_confirmation(argv: list[str]) -> bool:
    """True for commands that change this machine or the environment repo."""
    if not argv or "--dry-run" in argv or "--list" in argv:
        return False
    command, rest = argv[0], argv[1:2]
    if command in {"sync", "gc", "clean", "upgrade", "rollback", "remove", "relocate", "disable", "migrate"}:
        return True
    if command == "review":
        return "--yes" in argv
    if command == "recipe":
        return rest == ["approve"]
    if command == "journal":
        return rest == ["clear"]
    if command == "vscode":
        return rest == ["repair"]
    if command == "shell":
        return rest in (["install"], ["uninstall"])
    if command in {"env", "path"}:
        return rest in (["set"], ["unset"], ["add"], ["remove"])
    if command == "remote":
        return rest in (["set"], ["push"], ["pull"])
    return False


def check_line(argv: list[str], handlers: dict[str, Callable]) -> str | None:
    """Why a typed command cannot run in the console, or None if it can."""
    if not argv:
        return "type a command, for example: status"
    if argv[0] == "tui":
        return "the console is already open"
    if argv[0] not in handlers:
        return f"unknown command {argv[0]!r} (see `42space --help`)"
    return None


@contextlib.contextmanager
def _no_questions():
    """Commands that would prompt get a clear error instead, and see a non-terminal stdin."""
    real_input, real_stdin = builtins.input, sys.stdin

    def refuse(prompt: str = "") -> str:
        raise _Question("this command asks a question; re-run it with --yes, or answer it in a terminal")

    builtins.input = refuse
    sys.stdin = io.StringIO("")
    try:
        yield
    finally:
        builtins.input = real_input
        sys.stdin = real_stdin


def _record_crash(paths: Paths, argv: list[str]) -> Path | None:
    target = paths.state_dir / "console-errors.log"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a") as handle:
            handle.write(f"--- {datetime.now().isoformat(timespec='seconds')} 42space {shlex.join(argv)}\n")
            handle.write(traceback.format_exc() + "\n")
    except OSError:
        return None
    return target


def _run_guarded(paths: Paths, argv: list[str], action: Callable[[], int]) -> int:
    """Run an action; every failure becomes printed text and an exit code, never an escape."""
    try:
        return action()
    except _Question as caught:
        print(f"error: {caught}")
        return 2
    except SystemExit as stop:  # argparse exits on bad arguments; the message is already printed
        if isinstance(stop.code, int):
            return stop.code
        return 0 if stop.code is None else 1
    except KeyboardInterrupt:
        print("cancelled")
        return 130
    except (ValueError, OSError, RuntimeError) as caught:
        print(f"error: {caught}")
        return 1
    except Exception as caught:  # noqa: BLE001 - a bug: say so, keep the console alive, keep the evidence
        print(f"error: unexpected {type(caught).__name__}: {caught}")
        saved = _record_crash(paths, argv)
        print(f"full traceback saved to {saved}" if saved else "could not save the traceback")
        return 1


def capture(paths: Paths, argv: list[str], action: Callable[[], int]) -> Outcome:
    """Run ``action`` with its output captured, including output written by child processes."""
    started = time.monotonic()
    text = io.StringIO()
    sys.stdout.flush()
    sys.stderr.flush()
    with tempfile.TemporaryFile() as sink:
        saved_out, saved_err = os.dup(1), os.dup(2)
        try:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
            with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text), _no_questions():
                code = _run_guarded(paths, argv, action)
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os.dup2(saved_out, 1)
            os.dup2(saved_err, 2)
            os.close(saved_out)
            os.close(saved_err)
        sink.seek(0)
        raw = sink.read().decode(errors="replace")
    return Outcome(
        argv=list(argv),
        code=code,
        output=(text.getvalue() + raw).rstrip("\n"),
        seconds=time.monotonic() - started,
        at=datetime.now().strftime("%H:%M:%S"),
    )


def command_action(paths: Paths, argv: list[str], handlers: dict[str, Callable]) -> Callable[[], int]:
    def action() -> int:
        args = build_parser().parse_args(argv)
        if args.command is None:
            build_parser().print_help()
            return 0
        return handlers[args.command](paths, args)

    return action


def decide_action(paths: Paths, candidate: inbox.Candidate, choice: str) -> Callable[[], int]:
    """The inbox decisions: accept applies the fix, done and ignore only record the decision."""

    def action() -> int:
        if choice == "accept":
            if not candidate.automatic:
                print("this finding has no automatic fix: use d (done by hand) or i (ignore forever)")
                return 1
            if not review_cmd.apply_action(paths, candidate.action):
                print("could not apply it; the lines above say why")
                return 1
            inbox.resolve(paths, candidate.id)
            print(f"applied: {candidate.summary}")
            return run_sync(paths, verbose=False) if paths.goinfre_available() else 0
        if choice == "done":
            inbox.resolve(paths, candidate.id)
            print(f"marked done by hand: {candidate.summary}")
            return 0
        inbox.resolve(paths, candidate.id, ignore=True)
        print(f"ignored forever: {candidate.summary}")
        return 0

    return action


HELP_INTRO = [
    "The console runs every 42space command in this window and keeps each result.",
    "",
    "Type a command after : (or /), for example  : add node@22.11.0  or  : journal -n 50",
]
HELP_KEYS = [
    ("← →  [ ]", "switch panel"),
    ("↑ ↓  j k", "move, or scroll"),
    ("PgUp PgDn", "scroll faster"),
    ("Enter", "run, or act on the selected row"),
    (": or /", "type any command (Esc cancels)"),
    ("r", "run this panel again"),
    ("a x u b", "prefill add, remove, upgrade, rollback"),
    ("s  S", "sync (asks first) / sync --dry-run"),
    ("c", "scan for untracked changes"),
    ("g  G", "gc --dry-run / gc (asks first)"),
    ("v", "the inbox"),
    ("h", "activity: everything run here, with output"),
    ("d", "doctor"),
    ("?", "this help"),
    ("q", "quit"),
]
HELP_OUTRO = [
    "",
    "Inbox: Enter applies the fix, d marks it done by hand, i ignores it forever.",
    "Commands that change this machine ask for y first. Nothing keeps running when you quit.",
]


@dataclass
class Action:
    key: str
    label: str
    argv: list[str] | None = None  # a command to run (asks first when it changes the machine)


@dataclass
class Row:
    """One selectable item of a list panel: its line, its facts, and the keys that act on it."""

    label: str
    sub: str = ""
    facts: list[str] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)


ITEM_PANELS = {"Tools", "Repos", "VS Code"}


def item_rows(paths: Paths, title: str) -> list[Row]:
    """The rows of an item panel, read from the same manifest and state the commands use."""
    from space42.core import lockfile, machine, manifest
    from space42.core.manifest import package_name
    from space42.engine import strategies
    from space42.engine.strategies.base import RunEnv
    from space42.integrations import vscode

    try:
        specs = manifest.load_specs(paths)
    except manifest.ManifestError as caught:
        return [Row(label="manifest has errors", sub=str(caught).splitlines()[0][:80],
                    facts=str(caught).splitlines()[1:])]
    env = RunEnv(paths=paths, facts=machine.facts())
    if title == "Repos":
        spec = specs.get("repos")
        if spec is None:
            return []
        problems = strategies.get(spec).problems(env, spec)
        rows = []
        for name, entry in spec.data.get("repos", {}).items():
            state = problems.get(name, "in place")
            rows.append(Row(
                label=name, sub=str(entry.get("remote", "")),
                facts=[f"path      {entry.get('path', '')}", f"secrets   {', '.join(entry.get('secrets', [])) or 'none'}",
                       f"state     {state}"],
                actions=[Action("s", "sync (clone and link secrets)", ["sync"]),
                         Action("x", "stop managing this repo", ["remove", f"repo:{name}"])]))
        return rows
    if title == "VS Code":
        spec = specs.get(vscode.SPEC_NAME)
        if spec is None:
            return []
        strategy = strategies.get(spec)
        prefix = strategy.prefix(env, spec)
        broken: dict[str, str] = {}
        for extension, profile, why in strategy.problems(env, spec, prefix):
            broken.setdefault(package_name(extension).lower(), f"{why} ({profile or 'Default'})")
        locked = {k.lower(): v for k, v in lockfile.get(paths, spec.name).items()}
        rows = []
        for extension in sorted(spec.packages, key=str.lower):
            name = package_name(extension).lower()
            rows.append(Row(
                label=name, sub=extension.partition("@")[2] or locked.get(name, "latest"),
                facts=[f"state     {broken.get(name, 'installed')}"],
                actions=[Action("r", "repair all broken extensions", ["vscode", "repair"]),
                         Action("x", "stop managing this extension", ["remove", f"vscode:{name}"])]))
        return rows
    rows = []  # Tools: every spec that is not a repo set or an extension set
    for name, spec in sorted(specs.items()):
        if name in ("repos", vscode.SPEC_NAME):
            continue
        version = spec.version or lockfile.get(paths, name).get(name, "")
        rows.append(Row(
            label=name, sub=f"{spec.strategy}" + (f" · {version}" if version else ""),
            facts=[f"strategy  {spec.strategy}", f"file      {spec.path.name if spec.path else ''}"],
            actions=[Action("u", "upgrade to the newest version", ["upgrade", name]),
                     Action("b", "roll back to the previous version", ["rollback", name]),
                     Action("x", "stop managing this tool", ["remove", name])]))
    return rows


@dataclass
class Console:
    """Everything the screen shows, and what each key does. No terminal access here."""

    paths: Paths
    handlers: dict[str, Callable]
    index: int = 0
    shown: Outcome | None = None
    scroll: int = 0
    cursor: int = 0
    detail: bool = False  # an item is open: its keys act on it
    history: list[Outcome] = field(default_factory=list)
    cache: dict[tuple[str, ...], Outcome] = field(default_factory=dict)
    mode: str = "browse"  # browse | input | confirm
    buffer: str = ""
    confirm_argv: list[str] = field(default_factory=list)
    message: str = ""
    level: str = "info"  # info | ok | error
    typed: list[str] = field(default_factory=list)
    running: bool = True
    before_run: Callable[[str], None] | None = None  # lets the screen repaint "running…" before a long command

    @property
    def title(self) -> str:
        return SECTIONS[self.index][0]

    def buffer_line(self) -> str:
        return "42space " + self.buffer

    def items(self) -> list[Row]:
        return item_rows(self.paths, self.title) if self.title in ITEM_PANELS else []

    def rows(self) -> list[Any]:
        """Selectable rows of the inbox and activity panels."""
        if self.title == INBOX:
            return inbox.pending(self.paths)
        if self.title == ACTIVITY:
            return self.history
        return []

    def _say(self, text: str, level: str = "info") -> None:
        self.message, self.level = text, level

    # -- running things ---------------------------------------------------------------

    def _store(self, outcome: Outcome) -> None:
        self.history.insert(0, outcome)
        del self.history[KEEP_HISTORY:]
        self.shown, self.scroll = outcome, 0
        if outcome.argv[:1] and (outcome.argv[0] not in READ_ONLY or needs_confirmation(outcome.argv)):
            self.cache.clear()  # a change makes every cached panel stale: the next visit runs it again
        if tuple(outcome.argv) in SECTION_COMMANDS:
            self.cache[tuple(outcome.argv)] = outcome
        if outcome.ok:
            self._say(f"ok · {outcome.command} · {outcome.seconds:.1f}s", "ok")
        else:
            first = next((line for line in outcome.output.splitlines() if line.strip()), "")
            self._say(f"exit {outcome.code} · {outcome.command} · {first[:120]}", "error")

    def execute(self, argv: list[str]) -> None:
        problem = check_line(argv, self.handlers)
        if problem:
            self._say(problem, "error")
            return
        self._say(f"running 42space {shlex.join(argv)} …")
        if self.before_run:
            self.before_run(self.message)
        self._store(capture(self.paths, argv, command_action(self.paths, argv, self.handlers)))

    def run_action(self, argv: list[str]) -> None:
        """Run a command, asking first when it would change this machine."""
        if needs_confirmation(argv):
            self.mode, self.confirm_argv = "confirm", argv
            self._say(f"run `42space {shlex.join(argv)}`? [y/N]", "info")
            return
        self.execute(argv)

    def refresh(self, force: bool = True) -> None:
        argv = SECTIONS[self.index][1]
        if argv is None:
            return
        cached = self.cache.get(tuple(argv))
        if cached and not force:
            self.shown, self.scroll = cached, 0
            return
        self.execute(argv)

    def select(self, index: int) -> None:
        self.index = index % len(SECTIONS)
        self.scroll = self.cursor = 0
        self.detail = False
        if self.mode == "browse":
            self._say("")
        if self.title == HELP:
            self.shown = None
        elif self.title in (INBOX, ACTIVITY) or self.title in ITEM_PANELS:
            pass
        else:
            self.refresh(force=False)

    def decide(self, candidate: inbox.Candidate, choice: str) -> None:
        argv = ["review", choice, candidate.id]
        self._say(f"{choice} · {candidate.summary}…")
        if self.before_run:
            self.before_run(self.message)
        self._store(capture(self.paths, argv, decide_action(self.paths, candidate, choice)))
        self.cursor = min(self.cursor, max(0, len(self.rows()) - 1))

    # -- keys ---------------------------------------------------------------------------

    def handle(self, key: str) -> None:
        if self.mode == "input":
            self._handle_input(key)
        elif self.mode == "confirm":
            argv, self.confirm_argv = self.confirm_argv, []
            self.mode = "browse"
            if key in ("y", "Y"):
                self.execute(argv)
            else:
                self._say("cancelled")
        else:
            self._handle_browse(key)

    def _open_input(self, prefill: str = "") -> None:
        self.mode, self.buffer = "input", prefill
        self._say("type a command, Enter to run, Esc to cancel")

    def _handle_input(self, key: str) -> None:
        if key == "ESC":
            self.mode, self.buffer = "browse", ""
            self._say("cancelled")
        elif key == "ENTER":
            line, self.buffer, self.mode = self.buffer.strip(), "", "browse"
            self._submit(line)
        elif key == "BACK":
            self.buffer = self.buffer[:-1]
        elif key == "UP" and self.typed:
            self.buffer = self.typed[-1]
        elif len(key) == 1 and key.isprintable():
            self.buffer += key

    def _submit(self, line: str) -> None:
        if not line:
            return
        try:
            argv = shlex.split(line)
        except ValueError as caught:
            self._say(f"could not read that: {caught}", "error")
            return
        if argv[:1] == ["42space"]:
            argv = argv[1:]
        self.typed.append(line)
        del self.typed[:-100]
        self.run_action(argv)

    def _move(self, delta: int) -> None:
        if self.title in (INBOX, ACTIVITY):
            self.cursor = min(max(0, self.cursor + delta), max(0, len(self.rows()) - 1))
        elif self.title in ITEM_PANELS:
            self.cursor = min(max(0, self.cursor + delta), max(0, len(self.items()) - 1))
        else:
            self.scroll = max(0, self.scroll + delta)

    def _handle_detail(self, key: str) -> bool:
        """Keys while an item is open. Returns True when the key was used here."""
        items = self.items()
        if not items:
            self.detail = False
            return False
        row = items[min(self.cursor, len(items) - 1)]
        if key in ("BACK", "ESC", "ENTER"):
            self.detail = False
            return True
        for action in row.actions:
            if key == action.key and action.argv:
                self.run_action(action.argv)
                return True
        return False

    def _handle_browse(self, key: str) -> None:
        if self.detail and self._handle_detail(key):
            return
        if key == "q":
            self.running = False
        elif key in ("LEFT", "["):
            self.select(self.index - 1)
        elif key in ("RIGHT", "]"):
            self.select(self.index + 1)
        elif key in ("UP", "k"):
            self._move(-1)
        elif key in ("DOWN", "j"):
            self._move(1)
        elif key == "PGUP":
            self._move(-PAGE)
        elif key == "PGDN":
            self._move(PAGE)
        elif key == "ENTER":
            self._act()
        elif key == "r":
            self.refresh(force=True)
        elif key in (":", "/"):
            self._open_input()
        elif key in ("a", "x", "u", "b"):
            prefix = {"a": "add ", "x": "remove ", "u": "upgrade ", "b": "rollback "}[key]
            self._open_input(prefix)
        elif key == "s":
            self.run_action(["sync"])
        elif key == "S":
            self.execute(["sync", "--dry-run"])
        elif key == "c":
            self.execute(["scan"])
        elif key == "g":
            self.execute(["gc", "--dry-run"])
        elif key == "G":
            self.run_action(["gc"])
        elif key == "C":
            self.execute(["clean", "browsers", "--dry-run"])
        elif key == "d" and self.title == INBOX:
            self._decide_selected("done")
        elif key == "i" and self.title == INBOX:
            self._decide_selected("ignore")
        elif key == "d":
            self.select(self.index_of("Doctor"))
        elif key == "h":
            self.select(self.index_of(ACTIVITY))
        elif key == "v":
            self.select(self.index_of(INBOX))
        elif key == "t":
            self.select(self.index_of("Tools"))
        elif key == "?":
            self.select(self.index_of(HELP))

    def index_of(self, title: str) -> int:
        return next(i for i, (name, _) in enumerate(SECTIONS) if name == title)

    def _decide_selected(self, choice: str) -> None:
        rows = self.rows()
        if self.title != INBOX or not rows:
            self._say("nothing selected")
            return
        self.decide(rows[min(self.cursor, len(rows) - 1)], choice)

    def _act(self) -> None:
        if self.title == INBOX:
            self._decide_selected("accept")
        elif self.title in ITEM_PANELS:
            if self.items():
                self.detail = True
                self._say("keys on the right act on this item · Esc goes back")
        elif self.title == ACTIVITY:
            rows = self.rows()
            if rows:
                self.shown, self.scroll = rows[min(self.cursor, len(rows) - 1)], 0
                self._say(f"showing: {rows[min(self.cursor, len(rows) - 1)].command}")
        elif self.title != HELP:
            self.refresh(force=True)


def _key_name(stdscr) -> str:
    key = stdscr.get_wch()
    if isinstance(key, str):
        return {"\n": "ENTER", "\r": "ENTER", "\x1b": "ESC", "\x7f": "BACK", "\b": "BACK", "\t": "TAB"}.get(key, key)
    names = {
        curses.KEY_UP: "UP", curses.KEY_DOWN: "DOWN", curses.KEY_LEFT: "LEFT", curses.KEY_RIGHT: "RIGHT",
        curses.KEY_PPAGE: "PGUP", curses.KEY_NPAGE: "PGDN", curses.KEY_ENTER: "ENTER",
        curses.KEY_BACKSPACE: "BACK", curses.KEY_RESIZE: "RESIZE",
    }
    return names.get(key, "")


_ATTR = {"ok": 3, "error": 4, "warn": 5, "muted": 6, "head": 1, "select": 2, "tag": 7, "border": 8}


def _attr(name: str) -> int:
    if curses.has_colors():
        return curses.color_pair(_ATTR[name])
    return curses.A_REVERSE if name in ("head", "select", "tag") else 0


def _line_attr(text: str) -> str:
    stripped = text.lstrip()
    if stripped.startswith(("error", "✗")) or "unexpected" in stripped[:40]:
        return "error"
    if stripped.startswith(("!", "warning", "⚠")):
        return "warn"
    if stripped.startswith(("✓", "ok")):
        return "ok"
    return ""


def _put(stdscr, row: int, col: int, text: str, width: int, attr: int = 0) -> None:
    with contextlib.suppress(curses.error):
        stdscr.addnstr(row, col, text, max(0, width), attr)


def _box(stdscr, top: int, left: int, height: int, width: int, title: str = "", focused: bool = False) -> None:
    """A bordered panel with its title in the top edge. The focused panel gets a bold border."""
    if height < 2 or width < 4:
        return
    style = _attr("select") if focused else _attr("border")
    bottom = top + height - 1
    right = left + width - 1
    _put(stdscr, top, left, "┌" + "─" * (width - 2) + "┐", width, style)
    _put(stdscr, bottom, left, "└" + "─" * (width - 2) + "┘", width, style)
    for row in range(top + 1, bottom):
        _put(stdscr, row, left, "│", 1, style)
        _put(stdscr, row, right, "│", 1, style)
    if title:
        tag = f" {title} "[: width - 4]
        _put(stdscr, top, left + 2, tag, len(tag), _attr("tag") if focused else style)


def _tags(stdscr, row: int, width: int, pairs: list[tuple[str, str]]) -> None:
    """Keys as tags: [key] label, the key highlighted, one line, cut at the edge."""
    col = 0
    for key, label in pairs:
        piece = f" {key} "
        if col + len(piece) + len(label) + 2 >= width:
            break
        _put(stdscr, row, col, piece, len(piece), _attr("tag"))
        _put(stdscr, row, col + len(piece), f" {label}  ", len(label) + 3, 0)
        col += len(piece) + len(label) + 3


def _tag_pairs(console: Console) -> list[tuple[str, str]]:
    if console.mode == "input":
        return [("Enter", "run"), ("Esc", "cancel"), ("↑", "last command")]
    if console.mode == "confirm":
        return [("y", "yes"), ("any", "no")]
    if console.detail:
        pairs = [("Esc", "back")]
        items = console.items()
        if items:
            pairs += [(a.key, a.label) for a in items[min(console.cursor, len(items) - 1)].actions]
        return pairs
    if console.title == INBOX:
        return [("⏎", "accept"), ("d", "done"), ("i", "ignore"), ("r", "refresh"), ("?", "help"), ("q", "quit")]
    if console.title == ACTIVITY:
        return [("⏎", "show output"), ("↑↓", "choose"), ("?", "help"), ("q", "quit")]
    if console.title in ITEM_PANELS:
        return [("⏎", "open"), ("↑↓", "choose"), (":", "command"), ("?", "help"), ("q", "quit")]
    return [("←→", "panel"), ("↑↓", "scroll"), (":", "command"), ("s", "sync"), ("C", "clean caches"),
            ("?", "help"), ("q", "quit")]


def _paint(stdscr, console: Console) -> None:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if height < 14 or width < 52:
        _put(stdscr, 0, 0, "enlarge the terminal to at least 52x14 (q quits)", width)
        stdscr.refresh()
        return
    menu_w = max(16, min(22, width // 4))
    head = f" 42space · {console.title} "
    _put(stdscr, 0, 0, head + " " * max(0, width - len(head) - len(machine.hostname()) - 2)
         + machine.hostname() + " ", width, _attr("head"))
    menu_h = len(SECTIONS) + 2
    _box(stdscr, 1, 0, min(menu_h, height - 6), menu_w, "panels")
    for row, (index, (title, _)) in enumerate(enumerate(SECTIONS), start=2):
        if row >= min(menu_h, height - 6) + 0:
            break
        selected = index == console.index
        count = f" {len(inbox.pending(console.paths))}" if title == INBOX else ""
        text = f"{'▸' if selected else ' '} {title}{count}"
        _put(stdscr, row, 1, text.ljust(menu_w - 2), menu_w - 2, _attr("select") if selected else 0)
    body_top, body_h = 1, height - 6
    body_x, body_w = menu_w, width - menu_w
    _box(stdscr, body_top, body_x, body_h + 2, body_w, console.title.lower(), focused=True)
    inner_h, inner_w = body_h, body_w - 2
    for offset, (text, style) in enumerate(_body(console, inner_h, inner_w)):
        _put(stdscr, body_top + 1 + offset, body_x + 1, text, inner_w, _attr(style) if style else 0)
    msg_top = height - 4
    _box(stdscr, msg_top, 0, 3, width, "status")
    if console.mode == "input":
        prompt, attr = console.buffer_line(), _attr("head")
    elif console.mode == "confirm":
        prompt, attr = console.message, _attr("warn")
    else:
        prompt, attr = console.message, (_attr(console.level) if console.level in _ATTR else 0)
    _put(stdscr, msg_top + 1, 1, prompt, width - 2, attr)
    _tags(stdscr, height - 1, width, _tag_pairs(console))
    if console.mode == "input":
        with contextlib.suppress(curses.error):
            stdscr.move(msg_top + 1, min(width - 2, len(console.buffer_line()) + 1))
    stdscr.refresh()


def _wrap(text: str, width: int, style: str = "", indent: str = "") -> list[tuple[str, str]]:
    """Long lines wrap rather than get cut off: a path or a help line must stay readable in narrow terminals."""
    if not text.strip():
        return [("", style)]
    return [(line, style) for line in textwrap.wrap(
        text, max(10, width), subsequent_indent=indent, break_long_words=True, break_on_hyphens=False)]


def _body(console: Console, height: int, width: int) -> list[tuple[str, str]]:
    if console.title == HELP:
        wrapped = [row for line in HELP_INTRO for row in _wrap(line, width)]
        wrapped.append(("", ""))
        for keys, meaning in HELP_KEYS:
            wrapped.extend(_wrap(f"{keys:<12}{meaning}", width, indent=" " * 12))
        wrapped.append(("", ""))
        for line in HELP_OUTRO + [f"Crashes, if any, are recorded in {console.paths.state_dir / 'console-errors.log'}"]:
            wrapped.extend(_wrap(line, width))
        return wrapped[:height]
    if console.title in ITEM_PANELS:
        return _item_body(console, height, width)
    if console.title in (INBOX, ACTIVITY):
        rows = console.rows()
        if not rows:
            empty = ("nothing to decide. Press c to scan for untracked changes."
                     if console.title == INBOX else "nothing run yet")
            return [(empty, "muted")]
        selected = min(console.cursor, len(rows) - 1)
        out: list[tuple[str, str]] = []
        for number, row in enumerate(rows):
            if console.title == INBOX:
                label = f"{row.summary}  [{row.id}]"
                detail = f"    → {row.hint or row.kind}"
            else:
                label = f"{'✓' if row.ok else '✗'} {row.at}  {row.command}"
                detail = f"    exit {row.code} · {row.seconds:.1f}s"
            marker = "›" if number == selected else " "
            style = "select" if number == selected else ""
            out.extend(_wrap(f"{marker} {label}", width, style, indent="  "))
            out.extend(_wrap(detail, width, "muted", indent="  "))
        top = max(0, 2 * selected - height // 2)
        return out[top: top + height]
    if console.shown is None:
        return [("press r to run this panel, or : to type a command", "muted")]
    shown = console.shown
    head = f"{shown.command}   exit {shown.code} · {shown.seconds:.1f}s"
    lines = _wrap(head, width, "head")
    for line in shown.output.splitlines() or ["(no output)"]:
        lines.extend(_wrap(line, width, _line_attr(line) or "", indent="    "))
    scroll = min(console.scroll, max(0, len(lines) - height))
    console.scroll = scroll
    return lines[scroll: scroll + height]


def _item_body(console: Console, height: int, width: int) -> list[tuple[str, str]]:
    items = console.items()
    if not items:
        return [("nothing here yet: add one with : (for example  : add node@22.11.0)", "muted")]
    selected = min(console.cursor, len(items) - 1)
    out: list[tuple[str, str]] = []
    for number, row in enumerate(items):
        marker = "›" if number == selected else " "
        style = "select" if number == selected else ""
        out.extend(_wrap(f"{marker} {row.label:<28} {row.sub}", width, style, indent="    "))
    if console.detail:
        row = items[selected]
        out.append(("", ""))
        out.append((f"{row.label}", "head"))
        for fact in row.facts:
            out.extend(_wrap(fact, width, "", indent="    "))
        out.append(("", ""))
        for action in row.actions:
            out.extend(_wrap(f"  [{action.key}]  {action.label}", width))
        if console.shown is not None:
            out.append(("", ""))
            out.append((f"last: {console.shown.command} → exit {console.shown.code}", "muted"))
    top = max(0, len(out) - height if console.detail and len(out) > height else 0)
    if not console.detail:
        top = max(0, min(selected, len(out) - 1) - height + 1)
    return out[top: top + height]


def _init_colors() -> None:
    if not curses.has_colors():
        return
    with contextlib.suppress(curses.error):  # some terminals refuse default colours: keep the plain ones
        curses.start_color()
        curses.use_default_colors()
        for pair, (fg, bg) in {1: (curses.COLOR_BLACK, curses.COLOR_CYAN), 2: (curses.COLOR_BLACK, curses.COLOR_WHITE),
                               3: (curses.COLOR_GREEN, -1), 4: (curses.COLOR_RED, -1),
                               5: (curses.COLOR_YELLOW, -1), 6: (curses.COLOR_WHITE, -1),
                               7: (curses.COLOR_BLACK, curses.COLOR_YELLOW), 8: (curses.COLOR_CYAN, -1)}.items():
            curses.init_pair(pair, fg, bg)


def _loop(stdscr, console: Console) -> None:
    _init_colors()
    with contextlib.suppress(curses.error):
        curses.curs_set(0)

    def repaint(_text: str) -> None:
        _paint(stdscr, console)

    console.before_run = repaint
    console.refresh(force=False)
    while console.running:
        _paint(stdscr, console)
        with contextlib.suppress(curses.error):
            curses.curs_set(1 if console.mode == "input" else 0)
        key = _key_name(stdscr)
        if not key or key == "RESIZE":
            continue
        try:
            console.handle(key)
        except Exception as caught:  # noqa: BLE001 - a UI bug must not end the session: record it and keep going
            saved = _record_crash(console.paths, ["tui", key])
            console._say(f"console error: {caught} (details in {saved})" if saved else f"console error: {caught}",
                         "error")


def run(paths: Paths, handlers: dict[str, Callable]) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("the console needs an interactive terminal; use the plain commands instead")
    os.environ.setdefault("ESCDELAY", "25")

    def main(stdscr) -> None:
        _loop(stdscr, Console(paths=paths, handlers=handlers))

    try:
        curses.wrapper(main)
    except curses.error as caught:
        return fail(f"the terminal could not be set up: {caught}")
    return 0

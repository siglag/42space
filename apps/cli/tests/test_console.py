"""The interactive console (`42space tui`): what runs, what asks first, what is kept, and that nothing escapes."""

from __future__ import annotations

import subprocess
import unittest

from helpers import Sandbox

from space42.cli.app import HANDLERS
from space42.cli.tui import (
    ACTIVITY,
    HELP,
    HELP_KEYS,
    INBOX,
    SECTIONS,
    Console,
    capture,
    check_line,
    needs_confirmation,
)
from space42.discovery import inbox
from space42.discovery.inbox import Candidate


class ConfirmationTest(unittest.TestCase):
    def test_changing_commands_ask_first(self) -> None:
        for argv in (["sync"], ["gc"], ["clean", "browsers"], ["upgrade"], ["rollback", "node"], ["remove", "x"], ["review", "--yes"],
                     ["recipe", "approve", "x"], ["vscode", "repair"], ["env", "set", "A=1"], ["remote", "push"], ["shell", "install"]):
            with self.subTest(argv=argv):
                self.assertTrue(needs_confirmation(argv))

    def test_previews_and_reads_do_not_ask(self) -> None:
        for argv in (["sync", "--dry-run"], ["gc", "--dry-run"], ["status"], ["review", "--list"], ["env", "list"],
                     ["add", "node@22.11.0"], ["doctor"], []):
            with self.subTest(argv=argv):
                self.assertFalse(needs_confirmation(argv))


class CheckLineTest(unittest.TestCase):
    def test_refuses_empty_unknown_and_recursive_lines(self) -> None:
        self.assertIsNotNone(check_line([], HANDLERS))
        self.assertIn("unknown command", check_line(["nope"], HANDLERS))
        self.assertIn("already open", check_line(["tui"], HANDLERS))
        self.assertIsNone(check_line(["status"], HANDLERS))


class CaptureTest(Sandbox):
    def test_output_and_exit_code_are_kept(self) -> None:
        outcome = capture(self.paths, ["status"], lambda: HANDLERS["status"](self.paths, _args(["status"])))
        self.assertEqual(outcome.code, 0)
        self.assertIn("manifest", outcome.output)
        self.assertEqual(outcome.command, "42space status")

    def test_bad_arguments_become_an_exit_code_not_an_exit(self) -> None:
        from space42.cli.tui import command_action

        outcome = capture(self.paths, ["env"], command_action(self.paths, ["env"], HANDLERS))
        self.assertEqual(outcome.code, 2)
        self.assertIn("required", outcome.output)

    def test_questions_are_refused_not_answered(self) -> None:
        outcome = capture(self.paths, ["x"], lambda: input("continue? "))
        self.assertEqual(outcome.code, 2)
        self.assertIn("asks a question", outcome.output)

    def test_child_process_output_is_captured(self) -> None:
        def action() -> int:
            subprocess.run(["sh", "-c", "echo from-child"], check=True)
            return 0

        outcome = capture(self.paths, ["x"], action)
        self.assertIn("from-child", outcome.output)
        self.assertEqual(outcome.code, 0)

    def test_a_bug_becomes_a_message_and_a_saved_traceback(self) -> None:
        def broken() -> int:
            raise KeyError("boom")

        outcome = capture(self.paths, ["x"], broken)
        self.assertEqual(outcome.code, 1)
        self.assertIn("unexpected KeyError", outcome.output)
        self.assertTrue((self.paths.state_dir / "console-errors.log").exists())


class ConsoleTest(Sandbox):
    def console(self) -> Console:
        return Console(paths=self.paths, handlers=HANDLERS)

    def type_line(self, console: Console, text: str) -> None:
        console.handle(":")
        for char in text:
            console.handle(char)
        console.handle("ENTER")

    def test_panels_wrap_around(self) -> None:
        console = self.console()
        console.select(-1)
        self.assertEqual(console.title, HELP)
        console.select(len(SECTIONS))
        self.assertEqual(console.index, 0)

    def test_typed_command_runs_and_is_kept(self) -> None:
        console = self.console()
        self.type_line(console, "42space status")  # the leading program name is accepted too
        self.assertEqual(console.shown.argv, ["status"])
        self.assertEqual(console.history[0].argv, ["status"])
        self.assertTrue(console.message.startswith("ok"))

    def test_unknown_typed_command_runs_nothing(self) -> None:
        console = self.console()
        self.type_line(console, "frobnicate")
        self.assertEqual(console.history, [])
        self.assertEqual(console.level, "error")

    def test_escape_cancels_typing(self) -> None:
        console = self.console()
        console.handle(":")
        console.handle("s")
        console.handle("ESC")
        self.assertEqual(console.mode, "browse")
        self.assertEqual(console.history, [])

    def test_changing_command_waits_for_yes(self) -> None:
        console = self.console()
        console.run_action(["sync"])
        self.assertEqual(console.mode, "confirm")
        console.handle("n")
        self.assertEqual(console.history, [])
        console.run_action(["sync"])
        console.handle("y")
        self.assertEqual(len(console.history), 1)
        self.assertEqual(console.history[0].argv, ["sync"])

    def test_a_change_refreshes_the_panels_it_affects(self) -> None:
        console = self.console()
        console.select(0)  # Overview: status is cached now
        before = console.shown
        console.execute(["add", "--no-sync", "npm:left-pad"])
        self.assertEqual(console.history[0].code, 0)
        console.select(console.index_of(HELP))
        console.select(0)
        self.assertIsNot(console.shown, before)  # not the stale cached status
        self.assertEqual(console.shown.argv, ["status"])

    def test_accepting_an_inbox_finding_refreshes_the_status_panel(self) -> None:
        candidate = Candidate(kind="path", key="/x", summary="PATH entry missing",
                              action={"type": "env_set", "value": "NOT A VALID"})
        inbox.merge(self.paths, [candidate])
        console = self.console()
        console.select(0)
        cached = console.shown
        console.select(console.index_of(INBOX))
        console.handle("ENTER")  # the fix fails, but the attempt is recorded as a change
        console.select(0)
        self.assertIsNot(console.shown, cached)

    def test_help_panel_lists_the_keys_and_unbound_keys_do_nothing(self) -> None:
        console = self.console()
        console.select(console.index_of(HELP))
        self.assertIsNone(console.shown)
        self.assertTrue(any(keys.strip() == "q" for keys, _ in HELP_KEYS))
        before = (console.index, console.mode, console.history)
        console.handle("zz")
        self.assertEqual((console.index, console.mode, console.history), before)

    def test_activity_keeps_every_run_and_can_show_one_again(self) -> None:
        console = self.console()
        console.execute(["status"])
        console.execute(["doctor"])
        console.select(console.index_of(ACTIVITY))
        self.assertEqual(len(console.rows()), 2)
        console.handle("DOWN")
        console.handle("ENTER")
        self.assertEqual(console.shown.argv, ["status"])

    def test_inbox_decisions_are_recorded(self) -> None:
        candidate = Candidate(kind="npm", key="left-pad", summary="npm package left-pad is not managed")
        inbox.merge(self.paths, [candidate])
        console = self.console()
        console.select(console.index_of(INBOX))
        self.assertEqual([row.summary for row in console.rows()], [candidate.summary])

        console.handle("i")  # ignore forever
        self.assertEqual(console.rows(), [])
        self.assertIn(candidate.id, inbox.load(self.paths)["ignored"])

    def test_accept_without_an_automatic_fix_changes_nothing(self) -> None:
        candidate = Candidate(kind="npm", key="left-pad", summary="npm package left-pad is not managed")
        inbox.merge(self.paths, [candidate])
        console = self.console()
        console.select(console.index_of(INBOX))
        console.handle("ENTER")
        self.assertEqual(console.history[0].code, 1)
        self.assertIn("no automatic fix", console.history[0].output)
        self.assertEqual(len(inbox.pending(self.paths)), 1)


class DrillDownTest(Sandbox):
    def console(self) -> Console:
        return Console(paths=self.paths, handlers=HANDLERS)

    def test_enter_opens_an_item_and_escape_closes_it(self) -> None:
        console = self.console()
        console.select(console.index_of("VS Code"))
        console.items = lambda: [_row(actions=[])]
        console.handle("ENTER")
        self.assertTrue(console.detail)
        console.handle("ESC")
        self.assertFalse(console.detail)

    def test_repair_asks_before_it_changes_files(self) -> None:
        console = self.console()
        console.select(console.index_of("VS Code"))
        console.items = lambda: [_row(actions=[("r", ["vscode", "repair"])])]
        console.handle("ENTER")
        console.handle("r")
        self.assertEqual(console.mode, "confirm")
        console.handle("n")
        self.assertEqual(console.history, [])

    def test_upgrade_and_remove_items_need_a_yes_too(self) -> None:
        console = self.console()
        console.select(console.index_of("Tools"))
        console.items = lambda: [_row(actions=[("u", ["upgrade", "node"]), ("x", ["remove", "node"])])]
        console.handle("ENTER")
        console.handle("x")
        self.assertEqual((console.mode, console.confirm_argv), ("confirm", ["remove", "node"]))
        console.handle("n")
        self.assertEqual(console.history, [])

    def test_keys_outside_an_item_do_not_act_on_it(self) -> None:
        console = self.console()
        console.select(console.index_of("Tools"))
        console.items = lambda: [_row(actions=[("x", ["remove", "node"])])]
        console.handle("x")  # not open yet: x is the browse key for "type remove ..." and changes nothing
        self.assertEqual(console.history, [])
        self.assertEqual(console.mode, "input")


def _row(actions):
    from space42.cli.tui import Action, Row

    return Row(label="node", sub="archive", facts=["strategy  archive"],
               actions=[Action(key, "label", argv) for key, argv in actions])


def _args(argv: list[str]):
    from space42.cli.parser import build_parser

    return build_parser().parse_args(argv)


if __name__ == "__main__":
    unittest.main()

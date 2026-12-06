"""Damaged state files: a command never crashes on them; they are moved aside and reported."""

from __future__ import annotations

import json
import unittest

from helpers import Sandbox

from space42.discovery import inbox
from space42.maintenance import doctor


class CorruptStateTest(Sandbox):
    """A damaged state file must never crash a command: it is moved aside and the command carries on."""

    def write_inbox(self, text: str) -> None:
        target = self.paths.state_dir / "inbox.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def test_malformed_inbox_entries_are_skipped(self) -> None:
        self.write_inbox(json.dumps({"pending": {
            "a": {"kind": "npm"},  # missing fields
            "b": {"kind": "npm", "key": "k", "summary": "s", "extra": 1},  # unknown field: ignored
            "c": {"kind": "npm", "key": "k", "summary": "s", "action": "oops"},  # wrong shape
            "d": [1, 2],
        }}))
        found = inbox.pending(self.paths)
        self.assertEqual([c.summary for c in found], ["s"])

    def test_unreadable_inbox_is_moved_aside(self) -> None:
        for body in ("not json", "[1, 2]", '{"pending": [1]}', "\xff"):
            with self.subTest(body=body):
                self.write_inbox(body)
                self.assertEqual(inbox.pending(self.paths), [])
                moved = list(self.paths.state_dir.glob("inbox.json.corrupt.*"))
                self.assertTrue(moved)
                for path in moved:
                    path.unlink()

    def test_corrupt_lock_file_is_moved_aside_and_reported(self) -> None:
        from space42.core import lockfile

        self.paths.lock_file.parent.mkdir(parents=True, exist_ok=True)
        self.paths.lock_file.write_text("garbage")
        self.assertEqual(lockfile.load(self.paths), {})
        self.assertFalse(self.paths.lock_file.exists())
        self.assertTrue(any(name == "corrupt" for name, _ in self._doctor_names()))

    def _doctor_names(self) -> list[tuple[str, str]]:
        return [(name, detail) for _level, name, detail in doctor.run(self.paths)]

if __name__ == "__main__":
    unittest.main()

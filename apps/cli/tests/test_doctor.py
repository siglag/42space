"""doctor: checks that should not raise false alarms."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from helpers import Sandbox

from space42.maintenance import doctor


class PathCheckTest(Sandbox):
    def run_with_path(self, path_value: str) -> list[str]:
        saved = os.environ.get("PATH")
        os.environ["PATH"] = path_value
        try:
            return [detail for _level, name, detail in doctor.run(self.paths) if name == "PATH"]
        finally:
            os.environ["PATH"] = saved or ""

    def test_missing_npm_bin_directories_are_not_reported(self) -> None:
        real = Path(tempfile.mkdtemp(prefix="npm-global-")) / "npm-global" / "bin"
        real.mkdir(parents=True)
        missing = "/nonexistent/claude-code/npm-global/bin"
        details = self.run_with_path(f"{real}:{missing}:/usr/bin")
        self.assertFalse(any("multiple npm global bins" in d for d in details))

    def test_two_real_npm_bin_directories_are_reported(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="npm-global-"))
        first, second = base / "a" / "npm-global" / "bin", base / "b" / "npm-global" / "bin"
        first.mkdir(parents=True)
        second.mkdir(parents=True)
        details = self.run_with_path(f"{first}:{second}")
        self.assertTrue(any("multiple npm global bins" in d for d in details))


if __name__ == "__main__":
    unittest.main()



if __name__ == "__main__":
    unittest.main()

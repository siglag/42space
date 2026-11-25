from __future__ import annotations

import os
import unittest

from helpers import Sandbox

from space42 import gitsync


class GitIdentityTest(Sandbox):
    """The sandbox hides the developer's git config, as on a fresh account or a CI runner."""

    def _author(self) -> str:
        return gitsync.git(self.paths, "log", "-1", "--format=%an <%ae>").stdout.strip()

    def test_commits_without_a_configured_identity(self) -> None:
        gitsync.ensure_repo(self.paths)
        (self.paths.repo / "env.toml").write_text("path = []\n")
        self.assertTrue(gitsync.commit(self.paths, "first"))
        self.assertEqual(self._author(), "42space <42space@localhost>")

    def test_a_configured_identity_wins(self) -> None:
        gitsync.ensure_repo(self.paths)
        gitsync.git(self.paths, "config", "user.name", "Student")
        gitsync.git(self.paths, "config", "user.email", "student@example.com")
        (self.paths.repo / "env.toml").write_text("path = []\n")
        self.assertTrue(gitsync.commit(self.paths, "first"))
        self.assertEqual(self._author(), "Student <student@example.com>")

    def test_the_sandbox_hides_the_global_git_config(self) -> None:
        self.assertEqual(os.environ["GIT_CONFIG_GLOBAL"], os.devnull)


if __name__ == "__main__":
    unittest.main()

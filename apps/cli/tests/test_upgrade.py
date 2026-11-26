from __future__ import annotations

import contextlib
import io
import json
import subprocess
import unittest
from unittest import mock

from helpers import Sandbox

from space42 import cli
from space42.core import catalog, lockfile, manifest


class LatestVersionTest(unittest.TestCase):
    def feed(self, data):
        return mock.patch.object(catalog, "fetch_text", return_value=json.dumps(data))

    def test_node_stays_on_major_line(self) -> None:
        with self.feed([{"version": "v23.1.0"}, {"version": "v22.12.0"}, {"version": "v22.9.0"}]):
            self.assertEqual(catalog.latest_version("node", "22.1.0"), "22.12.0")

    def test_go_picks_newest_stable(self) -> None:
        feed = [{"version": "go1.24rc1", "stable": False}, {"version": "go1.23.4", "stable": True},
                {"version": "go1.22.10", "stable": True}]
        with self.feed(feed):
            self.assertEqual(catalog.latest_version("go", "1.22.0"), "1.23.4")

    def test_github_release_tag(self) -> None:
        with self.feed({"tag_name": "v0.12.0"}):
            self.assertEqual(catalog.latest_version("nvim", "0.11.0"), "0.12.0")

    def test_unknown_tool(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "--to"):
            catalog.latest_version("mystery", "1.0")


class UpgradeTest(Sandbox):
    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def run_hello(self) -> str:
        return subprocess.run([str(self.paths.bin / "hello")], capture_output=True, text=True, check=True).stdout.strip()

    def setUp(self) -> None:
        super().setUp()
        self.add_archive_spec("hello", "1.0.0")
        self.cli("sync")
        self.make_tool_archive("hello", "2.0.0")

    def test_upgrade_to_version_then_rollback_and_back(self) -> None:
        code, out = self.cli("upgrade", "hello", "--to", "2.0.0")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.run_hello(), "hello v2.0.0")
        data = manifest.read_spec_data(self.paths, "hello")
        self.assertEqual(data["meta"]["previous"]["version"], "1.0.0")

        self.assertEqual(self.cli("rollback", "hello")[0], 0)
        self.assertEqual(self.run_hello(), "hello v1.0.0")
        self.assertEqual(self.cli("rollback", "hello")[0], 0)
        self.assertEqual(self.run_hello(), "hello v2.0.0")

    def test_gc_keeps_previous_version(self) -> None:
        self.cli("upgrade", "hello", "--to", "2.0.0")
        self.cli("gc")
        self.assertTrue((self.paths.tools / "hello" / "1.0.0").is_dir())
        with self.env(SPACE42_OFFLINE="1"):
            self.assertEqual(self.cli("rollback", "hello")[0], 0)  # works offline
        self.assertEqual(self.run_hello(), "hello v1.0.0")

    def test_same_version_is_a_no_op(self) -> None:
        code, out = self.cli("upgrade", "hello", "--to", "1.0.0")
        self.assertEqual(code, 0)
        self.assertIn("already at 1.0.0", out)

    def test_custom_tool_needs_explicit_version(self) -> None:
        _code, out = self.cli("upgrade", "hello")
        self.assertIn("pass --to", out)

    def test_rollback_without_history(self) -> None:
        code, out = self.cli("rollback", "hello")
        self.assertEqual(code, 1)
        self.assertIn("no previous version", out)

    def test_package_set_upgrade_unpins(self) -> None:
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": []})
        lockfile.update(self.paths, "npm-globals", {"typescript": "5.0.0"}, {"typescript"})
        (self.paths.receipts / "npm-globals.json").write_text("{}")
        self.cli("upgrade", "npm-globals")
        self.assertEqual(lockfile.get(self.paths, "npm-globals"), {})

from __future__ import annotations

import stat
import time
import unittest

from helpers import Sandbox

from space42 import journal
from space42.scanners import installs
from space42.scanners import journal as journal_scanner


def write_raw(paths, *commands: tuple[int, str, str]) -> None:
    journal.ensure_raw(paths)
    with open(journal.raw_file(paths), "a") as handle:
        handle.writelines(f"{int(time.time())}\t{exit_code}\t{cwd}\t{command}\n" for exit_code, cwd, command in commands)


class RedactionTest(unittest.TestCase):
    def test_secrets_are_removed(self) -> None:
        cases = {
            "GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz123 make": "GITHUB_TOKEN=<redacted> make",
            'curl -H "Authorization: Bearer abc.def" https://x': 'curl -H "Authorization: <redacted>" https://x',
            "cli --password hunter2 run": "cli --password <redacted> run",
            "git clone https://me:pw@host/repo": "git clone https://<redacted>@host/repo",
            "echo sk-ABCDEFGHIJKLMNOPQRSTUVWX": "echo <redacted>",
        }
        for raw, expected in cases.items():
            self.assertEqual(journal.redact(raw), expected)

    def test_normal_commands_untouched(self) -> None:
        command = "curl -LO https://nodejs.org/dist/v22.1.0/node-v22.1.0-linux-x64.tar.xz"
        self.assertEqual(journal.redact(command), command)


class IngestTest(Sandbox):
    def test_ingest_redacts_moves_and_truncates(self) -> None:
        write_raw(self.paths, (0, "/tmp", "export API_KEY=supersecret"), (1, "/tmp", "tar xf missing.tgz"))
        entries = journal.ingest(self.paths)
        self.assertEqual([e.cmd for e in entries], ["export API_KEY=<redacted>", "tar xf missing.tgz"])
        self.assertEqual(journal.raw_file(self.paths).read_text(), "")
        self.assertNotIn("supersecret", journal.log_file(self.paths).read_text())
        self.assertEqual(stat.S_IMODE(journal.log_file(self.paths).stat().st_mode), 0o600)
        self.assertEqual(journal.ingest(self.paths), [])
        self.assertEqual(len(journal.entries(self.paths)), 2)

    def test_leftover_processing_file_is_recovered(self) -> None:
        self.paths.state_dir.mkdir(parents=True)
        (self.paths.state_dir / "journal.processing").write_text("1\t0\t/x\tgit clone https://e/r\n")
        self.assertEqual(len(journal.ingest(self.paths)), 1)

    def test_log_is_capped(self) -> None:
        long = "curl https://example.com/" + "x" * 1000
        write_raw(self.paths, *[(0, "/tmp", long)] * 700)
        journal.ingest(self.paths)
        self.assertLessEqual(journal.log_file(self.paths).stat().st_size, journal.MAX_BYTES)
        self.assertTrue(journal.entries(self.paths))


class CorrelationTest(Sandbox):
    def make_install(self, name: str) -> None:
        exe = self.goinfre / name / "bin" / "tool"
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)

    def test_download_drafts_add_url(self) -> None:
        self.make_install("zig-linux-x86_64-0.13.0")
        url = "https://ziglang.org/download/0.13.0/zig-linux-x86_64-0.13.0.tar.xz"
        write_raw(self.paths, (0, str(self.goinfre), f"curl -LO {url}"))
        journal.ingest(self.paths)
        (candidate,) = installs.installs(self.paths, {})
        self.assertEqual(candidate.action, {"type": "add_url", "name": "zig", "version": "0.13.0", "url": url})

    def test_failed_download_is_not_evidence(self) -> None:
        self.make_install("zig-linux-x86_64-0.13.0")
        write_raw(self.paths, (6, "/", "curl -LO https://ziglang.org/download/0.13.0/zig-linux-x86_64-0.13.0.tar.xz"))
        journal.ingest(self.paths)
        (candidate,) = installs.installs(self.paths, {})
        self.assertFalse(candidate.automatic)

    def test_piped_installer_and_source_build(self) -> None:
        write_raw(
            self.paths,
            (0, "/tmp", "curl -fsSL https://get.example.sh | sh"),
            (0, "/goinfre/u/src/tool", "./configure --prefix=/goinfre/u/tool && make install"),
            (1, "/tmp", "curl https://bad.example | bash"),
        )
        kinds = sorted(c.kind for c in journal_scanner.commands(self.paths, {}))
        self.assertEqual(kinds, ["build", "script"])

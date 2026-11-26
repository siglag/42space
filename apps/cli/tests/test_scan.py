from __future__ import annotations

import contextlib
import io
import tomllib

from helpers import Sandbox

from space42 import cli
from space42.core import manifest
from space42.discovery import inbox
from space42.discovery.inbox import Candidate
from space42.discovery.scanners import installs, links, packages, rcfiles


def make_exe(path, text: str = "#!/bin/sh\necho v1.2.3\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class InboxTest(Sandbox):
    def test_merge_replaces_detected_and_keeps_sticky(self) -> None:
        one, sticky = Candidate("npm", "a", "a"), Candidate("rc", "b", "b", sticky=True)
        self.assertEqual({c.key for c in inbox.merge(self.paths, [one, sticky])}, {"a", "b"})
        self.assertEqual(inbox.merge(self.paths, []), [])
        self.assertEqual([c.key for c in inbox.pending(self.paths)], ["b"])

    def test_ignored_never_returns(self) -> None:
        candidate = Candidate("npm", "a", "a")
        inbox.merge(self.paths, [candidate])
        inbox.resolve(self.paths, candidate.id, ignore=True)
        self.assertEqual(inbox.merge(self.paths, [candidate]), [])
        self.assertEqual(inbox.pending(self.paths), [])


class ScannerTest(Sandbox):
    def test_npm_reports_untracked_packages_only(self) -> None:
        modules = self.paths.tools / "npm-global" / "lib" / "node_modules"
        for name in ("typescript", "@nestjs/cli", "npm"):
            (modules / name).mkdir(parents=True)
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript@5"]})
        found = packages.npm(self.paths, manifest.load_specs(self.paths))
        self.assertEqual([c.action["target"] for c in found], ["npm:@nestjs/cli"])

    def test_uv_tools(self) -> None:
        (self.paths.tools / "uv-tools" / "tools" / "ruff").mkdir(parents=True)
        found = packages.uv(self.paths, {})
        self.assertEqual([c.action["target"] for c in found], ["uv:ruff"])

    def test_installs_match_catalog_and_report_unknown(self) -> None:
        make_exe(self.goinfre / "node-v22.1.0-linux-x64" / "bin" / "node")
        make_exe(self.goinfre / "mystery" / "bin" / "thing")
        (self.goinfre / "uv-python" / "cpython-3.11.9-linux-x86_64-gnu").mkdir(parents=True)
        (self.goinfre / "project").mkdir()  # no bin/: ignored
        found = {c.key: c for c in installs.installs(self.paths, {})}
        self.assertEqual(found["node-v22.1.0-linux-x64"].action["target"], "node@22.1.0")
        self.assertFalse(found["mystery"].automatic)
        self.assertEqual(found["uv-python:3.11"].action["target"], "python@3.11")
        self.assertNotIn("project", found)

    def test_go_version_from_command(self) -> None:
        make_exe(self.goinfre / "go" / "bin" / "go", "#!/bin/sh\necho go version go1.23.4 linux/amd64\n")
        found = installs.installs(self.paths, {})
        self.assertEqual(found[0].action["target"], "go@1.23.4")

    def test_links_into_goinfre(self) -> None:
        bin_dir = self.home / ".local" / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "python3.12").symlink_to(self.goinfre / "uv" / "cpython-3.12.1-linux" / "bin" / "python3.12")
        (bin_dir / "local").symlink_to("/usr/bin/env")
        found = links.links(self.paths, {})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].action["target"], "python@3.12")
        self.assertIn("dangling", found[0].summary)

    def test_rc_baseline_then_new_lines(self) -> None:
        zshrc = self.home / ".zshrc"
        zshrc.write_text("alias a=b\n")
        self.assertEqual(rcfiles.rcfiles(self.paths, {}), [])
        zshrc.write_text('alias a=b\nexport EDITOR="nvim"\nexport X="$HOME/y"\nalias c=d\n')
        found = {c.key.split(":", 1)[1]: c for c in rcfiles.rcfiles(self.paths, {})}
        self.assertEqual(found['export EDITOR="nvim"'].action, {"type": "env_set", "value": "EDITOR=nvim"})
        self.assertFalse(found['export X="$HOME/y"'].automatic)
        self.assertEqual(len(found), 2)
        self.assertEqual(rcfiles.rcfiles(self.paths, {}), [])  # snapshot moved forward


class ReviewTest(Sandbox):
    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def test_review_yes_applies_and_dedupes(self) -> None:
        for name in (".zshrc", ".bashrc"):
            (self.home / name).write_text("true\n")
        self.cli("scan")
        for name in (".zshrc", ".bashrc"):
            (self.home / name).write_text("true\nexport EDITOR=nvim\n")
        code, out = self.cli("scan")
        self.assertIn("2 candidate(s)", out)
        code, out = self.cli("review", "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(tomllib.loads(self.paths.env_file.read_text())["vars"], {"EDITOR": "nvim"})
        self.assertEqual(inbox.pending(self.paths), [])

    def test_review_yes_accepts_package_candidates(self) -> None:
        (self.paths.tools / "npm-global" / "lib" / "node_modules" / "left-pad").mkdir(parents=True)
        self.cli("scan")
        with self.env(SPACE42_OFFLINE="1"):
            _code, out = self.cli("review", "--yes")
        self.assertNotIn("Traceback", out)
        self.assertEqual(manifest.read_spec_data(self.paths, "npm-globals")["packages"], ["left-pad"])
        self.assertEqual(inbox.pending(self.paths), [])

    def test_interactive_review_reasks_and_summarises(self) -> None:
        from unittest import mock

        inbox.merge(self.paths, [Candidate("install", "x", "unmanaged install x"),
                                 Candidate("install", "y", "unmanaged install y")])
        answers = iter(["z", "i", ""])
        with mock.patch("sys.stdin.isatty", return_value=True), \
                mock.patch("builtins.input", side_effect=lambda prompt: next(answers)):
            code, out = self.cli("review")
        self.assertEqual(code, 0, out)
        self.assertIn("please answer", out)
        self.assertIn("review: 1 ignored, 1 skipped", out)
        self.assertEqual([c.key for c in inbox.pending(self.paths)], ["y"])

    def test_review_list_without_terminal(self) -> None:
        inbox.merge(self.paths, [Candidate("install", "x", "unmanaged install x", hint="describe it")])
        _code, out = self.cli("review", "--list")
        self.assertIn("unmanaged install x", out)
        self.assertEqual(len(inbox.pending(self.paths)), 1)

    def test_background_scan_writes_notice(self) -> None:
        (self.paths.tools / "npm-global" / "lib" / "node_modules" / "left-pad").mkdir(parents=True)
        self.cli("scan", "--background")
        self.assertIn("1 new untracked change", self.paths.notice.read_text())

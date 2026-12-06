from __future__ import annotations

import contextlib
import io
import os
import shutil
import stat
import subprocess

from helpers import Sandbox

from space42 import cli
from space42.core import manifest
from space42.discovery.scanners import installs
from space42.discovery.scanners import repos as repo_scanner
from space42.engine import sync as syncmod
from space42.integrations import repos

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def run(*args: str, cwd=None) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class RepoTest(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        if shutil.which("git") is None:
            self.skipTest("git missing")
        self._git = self.env(**GIT_ENV)
        self._git.__enter__()
        self.remote = self.home.parent / "remote.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.project = self.goinfre / "proj"
        self.project.mkdir()
        run("git", "init", "-q", "-b", "main", cwd=self.project)
        (self.project / ".gitignore").write_text(".env\n*.pem\nnode_modules/\n")
        (self.project / ".env.example").write_text("TOKEN=\n")
        (self.project / "README").write_text("hi\n")
        run("git", "add", "-A", cwd=self.project)
        run("git", "commit", "-q", "-m", "init", cwd=self.project)
        run("git", "remote", "add", "origin", str(self.remote), cwd=self.project)
        run("git", "push", "-q", "-u", "origin", "main", cwd=self.project)
        (self.project / ".env").write_text("TOKEN=secret\n")
        (self.project / "dev.pem").write_text("KEY\n")
        (self.project / "node_modules").mkdir()
        (self.project / "node_modules" / ".env").write_text("not mine\n")

    def tearDown(self) -> None:
        self._git.__exit__(None, None, None)
        super().tearDown()

    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def store(self, relative: str = ".env"):
        return self.paths.secrets / "proj" / relative

    def test_detects_ignored_secret_files_only(self) -> None:
        self.assertEqual(repos.detect_secrets(self.project), [".env", "dev.pem"])

    def test_add_records_remote_and_moves_secrets_to_home(self) -> None:
        code, out = self.cli("add", f"repo:{self.project}")
        self.assertEqual(code, 0, out)
        entry = manifest.read_spec_data(self.paths, "repos")["repos"]["proj"]
        self.assertEqual(entry, {"remote": str(self.remote), "path": "{goinfre}/proj", "secrets": [".env", "dev.pem"]})
        env_file = self.project / ".env"
        self.assertTrue(env_file.is_symlink())
        self.assertEqual(os.readlink(env_file), str(self.store()))
        self.assertEqual(env_file.read_text(), "TOKEN=secret\n")
        self.assertEqual(stat.S_IMODE(self.store().stat().st_mode), 0o600)
        for directory in (self.paths.secrets, self.paths.secrets / "proj"):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.assertNotIn("TOKEN=secret", "".join(p.read_text() for p in self.paths.tools_d.glob("*.toml")))

    def test_new_machine_clones_and_links_secrets(self) -> None:
        self.cli("add", f"repo:{self.project}")
        shutil.rmtree(self.goinfre)
        self.goinfre.mkdir()
        code, report = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual(code, 0, report.steps)
        self.assertEqual((self.project / "README").read_text(), "hi\n")
        self.assertEqual((self.project / ".env").read_text(), "TOKEN=secret\n")
        self.assertTrue((self.project / "dev.pem").is_symlink())
        _code, report = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual([s.action for s in report.steps], ["skip"])

    def test_diverged_copy_keeps_the_newer_one_and_a_backup(self) -> None:
        self.cli("add", f"repo:{self.project}")
        env_file = self.project / ".env"
        env_file.unlink()
        env_file.write_text("TOKEN=edited-here\n")  # e.g. `sed -i` replaced the link with a file
        os.utime(self.store(), (1, 1))
        code, _out = self.cli("sync")
        self.assertEqual(code, 0)
        self.assertTrue(env_file.is_symlink())
        self.assertEqual(env_file.read_text(), "TOKEN=edited-here\n")
        (backup,) = self.store().parent.glob(".env.*.bak")
        self.assertEqual(backup.read_text(), "TOKEN=secret\n")

    def test_remove_restores_real_files(self) -> None:
        self.cli("add", f"repo:{self.project}")
        code, out = self.cli("remove", "repo:proj", "--secret", "dev.pem")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.project / "dev.pem").is_symlink())
        self.assertEqual(manifest.read_spec_data(self.paths, "repos")["repos"]["proj"]["secrets"], [".env"])
        self.cli("remove", f"repo:{self.project}")
        self.assertEqual(manifest.read_spec_data(self.paths, "repos")["repos"], {})
        self.assertEqual((self.project / ".env").read_text(), "TOKEN=secret\n")
        self.assertFalse((self.project / ".env").is_symlink())
        self.assertTrue(self.store().exists())  # never deleted behind your back

    def test_add_rejects_what_cannot_be_synced(self) -> None:
        plain = self.goinfre / "plain"
        plain.mkdir()
        self.assertIn("not a git repository", self.cli("add", f"repo:{plain}")[1])
        run("git", "init", "-q", cwd=plain)
        self.assertIn("no 'origin' remote", self.cli("add", f"repo:{plain}")[1])
        code, out = self.cli("add", f"repo:{self.project}", "--secret", "README")
        self.assertEqual(code, 1)
        self.assertIn("committed to the repo", out)
        self.assertIn("only applies to repo:", self.cli("add", "npm:x", "--secret", ".env")[1])

    def test_clone_path_taken_by_something_else_fails_clearly(self) -> None:
        self.cli("add", f"repo:{self.project}")
        shutil.rmtree(self.project)
        self.project.mkdir()
        (self.project / "stray.txt").write_text("mine\n")  # not a secret: 42space must not touch it
        code, out = self.cli("sync")
        self.assertNotEqual(code, 0)
        self.assertIn("exists but is not a git repo", out)
        self.assertEqual((self.project / "stray.txt").read_text(), "mine\n")

    def test_folder_with_only_secrets_is_adopted_and_cloned(self) -> None:
        self.cli("add", f"repo:{self.project}")
        shutil.rmtree(self.project)
        self.project.mkdir()
        (self.project / ".env").write_text("TOKEN=secret\n")  # the same secret as the saved copy
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.project / "README").read_text(), "hi\n")
        self.assertEqual(self.store().read_text(), "TOKEN=secret\n")
        self.assertTrue((self.project / ".env").is_symlink())

    def test_folder_with_a_different_secret_is_left_alone(self) -> None:
        self.cli("add", f"repo:{self.project}")
        shutil.rmtree(self.project)
        self.project.mkdir()
        (self.project / ".env").write_text("TOKEN=different\n")
        code, out = self.cli("sync")
        self.assertNotEqual(code, 0)
        self.assertIn("differs from this one in HOME", out)
        self.assertEqual((self.project / ".env").read_text(), "TOKEN=different\n")
        self.assertEqual(self.store().read_text(), "TOKEN=secret\n")

    def test_tracked_secret_is_left_alone(self) -> None:
        self.cli("add", f"repo:{self.project}")
        env_file = self.project / ".env"
        env_file.unlink()
        env_file.write_text("TOKEN=tracked\n")
        run("git", "add", "-f", ".env", cwd=self.project)  # the repo now tracks this file
        run("git", "commit", "-q", "-m", "track env", cwd=self.project, )
        entry_message = repos.link_secret(self.paths, "proj", self.project, ".env")
        self.assertIsNotNone(entry_message)
        self.assertIn("tracked by git", entry_message)
        self.assertFalse(env_file.is_symlink())
        self.assertEqual(env_file.read_text(), "TOKEN=tracked\n")

    def test_scanner_offers_repos_and_new_secrets(self) -> None:
        bare = self.goinfre / "scratch"
        bare.mkdir()
        run("git", "init", "-q", cwd=bare)
        (bare / "bin").mkdir()
        (bare / "bin" / "tool").write_text("#!/bin/sh\n")
        (bare / "bin" / "tool").chmod(0o755)
        found = {c.key: c for c in repo_scanner.repositories(self.paths, {})}
        self.assertEqual(found["{goinfre}/proj"].action, {"type": "add", "target": f"repo:{self.project}"})
        self.assertIn("2 secret file(s): .env, dev.pem", found["{goinfre}/proj"].summary)
        self.assertFalse(found["{goinfre}/scratch"].automatic)
        self.assertEqual(installs.installs(self.paths, {}), [])  # a repo with bin/ is not an install
        self.cli("add", f"repo:{self.project}")
        (self.project / "prod.pem").write_text("KEY2\n")
        (candidate,) = [c for c in repo_scanner.repositories(self.paths, manifest.load_specs(self.paths))
                        if c.automatic]
        self.assertEqual(candidate.action["flags"], ["--secret", "prod.pem"])
        self.cli("scan")
        code, out = self.cli("review", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("prod.pem", manifest.read_spec_data(self.paths, "repos")["repos"]["proj"]["secrets"])

    def test_repos_command_shows_state(self) -> None:
        self.cli("add", f"repo:{self.project}")
        code, out = self.cli("repos")
        self.assertEqual(code, 0, out)
        self.assertIn("2 secret files", out)
        self.assertIn("✓ in place", out)
        (self.project / ".env").unlink()
        _code, out = self.cli("repos")
        self.assertIn("✗ secret files not linked: .env", out)

from __future__ import annotations

import contextlib
import io
import subprocess
import tomllib

from helpers import Sandbox

from space42 import cli
from space42.cli import parser
from space42.core import manifest
from space42.integrations import git


class CliTest(Sandbox):
    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def test_add_custom_archive_pins_checksum_and_installs(self) -> None:
        url, digest = self.make_tool_archive("hello", "1.2.3")
        code, out = self.cli("add", "hello@1.2.3", "--url", url.replace("{version}", "1.2.3"), "--bin", "bin/hello")
        self.assertEqual(code, 0, out)
        data = manifest.read_spec_data(self.paths, "hello")
        self.assertEqual(data["source"]["url"], url)  # version templated back
        self.assertIn(digest, data["source"]["sha256"].values())
        self.assertTrue((self.paths.bin / "hello").exists())
        self.assertIn("pinned on first use", out)

    def test_add_commits_to_env_repo(self) -> None:
        if not git.available():
            self.skipTest("git missing")
        url, _ = self.make_tool_archive("hello", "1.0.0")
        self.cli("add", "hello@1.0.0", "--url", url.replace("{version}", "1.0.0"), "--no-sync")
        log = subprocess.run(["git", "-C", str(self.paths.repo), "log", "--oneline"], capture_output=True, text=True, check=False)
        self.assertIn("add hello 1.0.0", log.stdout)

    def test_failed_commit_does_not_stop_the_change(self) -> None:
        from unittest import mock

        def broken(*args, **kwargs):
            raise RuntimeError("git commit failed: Please tell me who you are")

        with mock.patch.object(git, "commit", broken):
            code, out = self.cli("env", "set", "EDITOR=nvim")
        self.assertEqual(code, 0, out)
        self.assertIn("saved, but not committed", out)
        self.assertIn("export EDITOR='nvim'", self.paths.env_sh.read_text())

    def test_log_lists_env_repo_commits(self) -> None:
        if not git.available():
            self.skipTest("git missing")
        self.cli("env", "set", "EDITOR=nvim")
        self.cli("env", "set", "PAGER=less")
        code, out = self.cli("log", "-n", "1", "-p")
        self.assertEqual(code, 0, out)
        self.assertIn("42space: env set PAGER", out)
        self.assertNotIn("env set EDITOR", out)
        self.assertIn("PAGER", out.split("env set PAGER", 1)[1])

    def test_remote_status_lists_unpushed_and_uncommitted(self) -> None:
        if not git.available():
            self.skipTest("git missing")
        bare = self.home / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        self.cli("remote", "set", str(bare))
        self.cli("remote", "push")
        self.cli("env", "set", "EDITOR=nvim")
        (self.paths.tools_d / "hand.toml").write_text("# hand edit\n")
        code, out = self.cli("remote", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("1 commit(s) not pushed", out)
        self.assertIn("42space: env set EDITOR", out)
        self.assertIn("1 file(s) not committed", out)
        self.assertIn("tools.d/hand.toml", out)
        _code, out = self.cli("status")
        self.assertIn("1 commit not pushed, 1 file not committed", out)
        _code, out = self.cli("doctor")
        self.assertIn("other machines do not see them yet", out)
        (self.paths.tools_d / "hand.toml").unlink()
        self.cli("remote", "push")
        _code, out = self.cli("status")
        self.assertNotIn("not pushed", out)
        _code, out = self.cli("remote", "status")
        self.assertIn("everything is committed and pushed", out)

    def test_toggle_auto_commit_and_push(self) -> None:
        if not git.available():
            self.skipTest("git missing")
        self.cli("init")
        code, out = self.cli("remote", "auto-push", "on")
        self.assertEqual(code, 1)
        self.assertIn("remote set", out)
        bare = self.home / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        self.cli("remote", "set", str(bare))
        self.assertEqual(self.cli("remote", "auto-push", "on")[0], 0)
        text = self.paths.config_file.read_text()
        self.assertIn("# What a new or out-of-date machine does", text)  # comments kept
        self.assertEqual(tomllib.loads(text)["remote"], {"auto_push": True})
        self.assertIn("auto-push: on", self.cli("remote", "auto-push")[1])
        self.cli("env", "set", "EDITOR=nvim")  # pushed by itself
        self.assertIn("everything is committed and pushed", self.cli("remote", "status")[1])
        self.cli("remote", "auto-commit", "off")
        self.cli("env", "set", "PAGER=less")
        self.assertIn("env.toml", self.cli("remote", "status")[1])
        self.assertIn("already off", self.cli("remote", "auto-commit", "off")[1])
        self.assertEqual(self.cli("remote", "auto-commit", "maybe")[0], 1)

    def test_env_and_path_commands(self) -> None:
        self.assertEqual(self.cli("env", "set", "EDITOR=nvim")[0], 0)
        self.assertEqual(self.cli("path", "add", f"{self.home}/scripts")[0], 0)
        data = tomllib.loads(self.paths.env_file.read_text())
        self.assertEqual(data["vars"], {"EDITOR": "nvim"})
        self.assertEqual(data["path"], ["{home}/scripts"])
        env_sh = self.paths.env_sh.read_text()
        self.assertIn("export EDITOR='nvim'", env_sh)
        self.assertIn(f"{self.home}/scripts", env_sh)
        self.assertEqual(self.cli("env", "unset", "EDITOR")[0], 0)
        self.assertNotIn("EDITOR", self.paths.env_sh.read_text())

    def test_env_unset_errors_name_the_variable(self) -> None:
        self.assertIn("usage: 42space env unset KEY", self.cli("env", "unset")[1])
        self.cli("env", "set", "EDITOR=nvim")
        code, out = self.cli("env", "unset", "PAGER")
        self.assertEqual(code, 1)
        self.assertIn("PAGER is not a managed variable (managed: EDITOR)", out)

    def test_journal_rejects_non_positive_counts(self) -> None:
        code, out = self.cli("journal", "-n", "0")
        self.assertEqual(code, 1)
        self.assertIn("-n must be at least 1", out)

    def test_sync_without_goinfre_explains_itself(self) -> None:
        with self.env(SPACE42_GOINFRE=str(self.home / "missing")):
            self.paths = type(self.paths).detect()
            code, out = self.cli("sync")
        self.assertEqual(code, 1)
        self.assertIn("nothing can be installed on this machine", out)
        self.assertNotIn("0 ok", out)

    def test_package_add_and_remove(self) -> None:
        self.cli("add", "npm:typescript", "--no-sync")
        self.cli("add", "npm:eslint", "--no-sync")
        self.assertEqual(manifest.read_spec_data(self.paths, "npm-globals")["packages"], ["eslint", "typescript"])
        self.cli("remove", "npm:eslint")
        self.assertEqual(manifest.read_spec_data(self.paths, "npm-globals")["packages"], ["typescript"])

    def test_typo_suggests_the_closest_command(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer), self.assertRaises(SystemExit) as raised:
            cli.main(["stauts"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("did you mean 'status'?", buffer.getvalue())
        self.assertIn("42space --help", buffer.getvalue())

    def test_unexpected_errors_do_not_print_tracebacks(self) -> None:
        def boom(paths, args):
            raise KeyError("x")

        def closed(paths, args):
            raise EOFError

        original = dict(cli.HANDLERS)
        try:
            cli.HANDLERS["status"] = boom
            code, out = self.cli("status")
            self.assertEqual(code, 1)
            self.assertIn("unexpected KeyError", out)
            self.assertIn("SPACE42_DEBUG=1", out)
            self.assertNotIn("Traceback", out)
            cli.HANDLERS["status"] = closed
            code, out = self.cli("status")
            self.assertEqual((code, out.strip()), (130, "cancelled"))
        finally:
            cli.HANDLERS.update(original)

    def test_help_groups_every_command(self) -> None:
        text = cli.build_parser().format_help()
        grouped = {name for _title, names in parser.GROUPS for name in names}
        self.assertEqual(grouped, set(cli.HANDLERS))
        self.assertIn("examples:", text)

    def test_remove_rejects_paths_outside_tools_d(self) -> None:
        self.cli("init")
        outside = self.paths.repo / "keep.toml"
        outside.write_text("")
        code, out = self.cli("remove", "../keep")
        self.assertEqual(code, 1)
        self.assertIn("not managed", out)
        self.assertTrue(outside.exists())

    def test_shell_install_uninstall_round_trip(self) -> None:
        zshrc = self.home / ".zshrc"
        bashrc = self.home / ".bashrc"
        zshrc.write_text("alias a=b\n")
        bashrc.write_text("export X=1\n[[ $- == *i* ]] && exec zsh\n")
        self.assertEqual(self.cli("shell", "install")[0], 0)
        self.assertIn("42space", zshrc.read_text())
        self.assertLess(bashrc.read_text().index("42space"), bashrc.read_text().index("exec zsh"))
        self.assertEqual(self.cli("shell", "install")[1].strip(), "shell integration already installed")
        self.cli("disable")
        self.assertEqual(zshrc.read_text(), "alias a=b\n")
        self.assertEqual(bashrc.read_text(), "export X=1\n[[ $- == *i* ]] && exec zsh\n")
        self.assertTrue(list(self.paths.backups.glob(".zshrc.*")))

    def test_migrate_v1(self) -> None:
        self.paths.repo.mkdir(parents=True)
        self.paths.v1_state.write_text('{"machine_root": "/goinfre/student/42space", "enabled": true}')
        zshrc = self.home / ".zshrc"
        zshrc.write_text(
            "# 42space: npm global bin\n"
            f'export PATH="{self.goinfre}/42space/npm-global/bin:$PATH"\n'
            "# 42space: completion\n"
            'eval "$(42space --completion zsh)"\n'
        )
        code, out = self.cli("migrate", "--yes")
        self.assertEqual(code, 0, out)
        text = zshrc.read_text()
        self.assertEqual(text.count("# 42space-migrated: "), 4)
        self.assertIn("# >>> 42space >>>", text)
        self.assertFalse(self.paths.v1_state.exists())
        self.assertTrue((self.paths.state_dir / "state.v1.json").exists())

    def test_status_and_doctor_run(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        code, out = self.cli("status")
        self.assertEqual(code, 0, out)
        self.assertIn("missing", out)
        self.cli("sync")
        code, out = self.cli("status")
        self.assertIn("installed", out)
        code, out = self.cli("doctor")
        self.assertIn("manifest", out)

    def test_gc_removes_unused_versions(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.cli("sync")
        self.add_archive_spec("hello", "2.0.0")
        self.cli("sync")
        code, out = self.cli("gc")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.paths.tools / "hello" / "1.0.0").exists())
        self.assertTrue((self.paths.tools / "hello" / "2.0.0").exists())

    def test_legacy_completion_flag(self) -> None:
        code, out = self.cli("--completion", "zsh")
        self.assertEqual(code, 0)
        self.assertIn("compdef _42space 42space", out)

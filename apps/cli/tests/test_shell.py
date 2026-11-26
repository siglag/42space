"""Drive real bash and zsh against the generated shell files."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from helpers import Sandbox

from space42.cli.commands.common import ensure_initialized
from space42.core import manifest
from space42.engine import sync as syncmod
from space42.integrations import shell as shell_integration

SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]


class ShellTest(Sandbox):
    def run_shell(self, shell: str, script: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, HOME=str(self.home), PATH="/usr/bin:/bin")
        return subprocess.run([shell, "-f" if shell == "zsh" else "--norc", "-c", script],
                              capture_output=True, text=True, env=env, timeout=30, check=False)

    def init_line(self) -> str:
        return f'. "{self.paths.shell_dir}/init.sh"'

    def prepare(self, mode: str = "background") -> None:
        ensure_initialized(self.paths)
        shell_integration.write_shell_files(self.paths, {"restore": {"on_login": mode}, "observe": {"background_scan": False}})

    def test_fast_path_is_silent_and_sets_path(self) -> None:
        self.prepare()
        self.add_archive_spec("hello", "1.0.0")
        code, _ = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual(code, 0)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, self.init_line() + '; echo "$PATH"; hello; echo "$NPM_CONFIG_CACHE"')
                self.assertEqual(result.stderr, "")
                lines = result.stdout.splitlines()
                self.assertTrue(lines[0].startswith(str(self.paths.bin) + ":"), lines[0])
                self.assertEqual(lines[1], "hello v1.0.0")
                self.assertEqual(lines[2], str(self.paths.cache / "npm"))

    def test_lazy_function_loads_on_first_call(self) -> None:
        self.prepare()
        (self.home / "greet.sh").write_text('GREET_LOADED=1\ngreet() { echo "hello $*"; }\n')
        manifest.save_spec(self.paths, {"name": "greeter", "strategy": "env",
                                        "expose": {"lazy": {"greet": "{home}/greet.sh"}}})
        syncmod.run(self.paths, out=lambda m: None)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, self.init_line() + '; echo "loaded=${GREET_LOADED:-no}"; greet a b; greet c')
                self.assertEqual(result.stdout.splitlines(), ["loaded=no", "hello a b", "hello c"])

    def test_double_source_does_not_duplicate_path(self) -> None:
        self.prepare()
        syncmod.run(self.paths, out=lambda m: None)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                script = f'{self.init_line()}; unset _S42_LOADED; {self.init_line()}; echo "$PATH"'
                path = self.run_shell(shell, script).stdout.strip().split(":")
                self.assertEqual(path.count(str(self.paths.bin)), 1)

    def test_stale_machine_notifies(self) -> None:
        self.prepare("notify")
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, self.init_line())
                self.assertIn("not up to date", result.stderr)

    def test_stale_machine_off_is_silent(self) -> None:
        self.prepare("off")
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.assertEqual(self.run_shell(shell, self.init_line()).stderr, "")

    def test_no_goinfre_does_not_break_shell(self) -> None:
        self.prepare("notify")
        shutil.rmtree(self.goinfre)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, self.init_line() + "; echo alive")
                self.assertEqual(result.returncode, 0)
                self.assertIn("alive", result.stdout)

    def test_due_scan_runs_in_background(self) -> None:
        self.prepare()
        syncmod.run(self.paths, out=lambda m: None)
        launcher = self.paths.launcher
        launcher.parent.mkdir(parents=True, exist_ok=True)
        src = Path(__file__).resolve().parent.parent / "src"
        launcher.write_text(f'#!/bin/sh\nPYTHONPATH="{src}" exec python3 -m space42 "$@"\n')
        launcher.chmod(0o755)
        next_scan = self.paths.shell_dir / "next_scan"
        next_scan.write_text("0\n")
        for shell in SHELLS:
            with self.subTest(shell=shell):
                next_scan.write_text("0\n")
                self.assertEqual(self.run_shell(shell, self.init_line()).stderr, "")
                deadline = time.time() + 15
                while time.time() < deadline and next_scan.read_text().strip() == "0":
                    time.sleep(0.2)
                self.assertGreater(int(next_scan.read_text()), time.time())

    def test_notice_is_shown_once(self) -> None:
        self.prepare()
        syncmod.run(self.paths, out=lambda m: None)
        self.paths.notice.write_text("42space: hello\n")
        for shell in SHELLS[:1]:
            self.assertIn("42space: hello", self.run_shell(shell, self.init_line()).stderr)
            self.assertEqual(self.run_shell(shell, self.init_line()).stderr, "")

    def test_completion_scripts_parse(self) -> None:
        for shell, text in (("bash", shell_integration.completion_bash()), ("zsh", shell_integration.completion_zsh())):
            if shutil.which(shell):
                with self.subTest(shell=shell):
                    result = subprocess.run([shell, "-n"], input=text, capture_output=True, text=True, check=False)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_fast_path_timing(self) -> None:
        self.prepare()
        syncmod.run(self.paths, out=lambda m: None)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                loops = 20
                bare = self._time(shell, "true", loops)
                ours = self._time(shell, self.init_line(), loops)
                per_shell_ms = (ours - bare) / loops * 1000
                self.assertLess(per_shell_ms, 25, f"{shell}: init.sh adds {per_shell_ms:.1f} ms")

    def _time(self, shell: str, script: str, loops: int) -> float:
        start = time.perf_counter()
        for _ in range(loops):
            self.run_shell(shell, script)
        return time.perf_counter() - start


if __name__ == "__main__":
    unittest.main()

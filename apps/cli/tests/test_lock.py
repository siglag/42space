from __future__ import annotations

import os

from helpers import Sandbox

from space42.core import lockfile, machine, manifest
from space42.engine import sync as syncmod
from space42.integrations import git

FAKE_NPM = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
while [ "$1" != "--prefix" ]; do shift; done; prefix="$2"; shift 2
for p in "$@"; do case "$p" in --*) continue;; esac
  n="${p%@*}"; v="${p#"$n"}"; v="${v#@}"; [ -n "$v" ] || v="$FAKE_LATEST"
  mkdir -p "$prefix/lib/node_modules/$n" "$prefix/bin"
  printf '{"version": "%s"}' "$v" > "$prefix/lib/node_modules/$n/package.json"
  printf '#!/bin/sh\\n' > "$prefix/bin/$n"; chmod +x "$prefix/bin/$n"
done
"""

FAKE_UV = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
shift 3  # tool install --quiet
[ "$1" = "--upgrade" ] && shift
n="${1%%==*}"; v="${1#*==}"; [ "$v" = "$1" ] && v="$FAKE_LATEST"
site="$UV_TOOL_DIR/$n/lib/python3.12/site-packages"
rm -rf "$site"; mkdir -p "$site/$n-$v.dist-info" "$UV_TOOL_BIN_DIR"
printf '#!/bin/sh\\n' > "$UV_TOOL_BIN_DIR/$n"; chmod +x "$UV_TOOL_BIN_DIR/$n"
"""


class LockTest(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        fake_bin = self.home / "fakebin"
        fake_bin.mkdir()
        for name, script in (("npm", FAKE_NPM), ("uv", FAKE_UV)):
            (fake_bin / name).write_text(script)
            (fake_bin / name).chmod(0o755)
        self.log = self.home / "calls.log"
        self.log.touch()
        self._path = self.env(PATH=f"{fake_bin}:{os.environ['PATH']}", FAKE_LOG=str(self.log), FAKE_LATEST="1.0.0")
        self._path.__enter__()

    def tearDown(self) -> None:
        self._path.__exit__(None, None, None)
        super().tearDown()

    def sync(self):
        return syncmod.run(self.paths, out=lambda m: None)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def test_npm_versions_are_locked_and_machine_stays_current(self) -> None:
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript"]})
        code, _ = self.sync()
        self.assertEqual(code, 0)
        self.assertEqual(lockfile.get(self.paths, "npm-globals"), {"typescript": "1.0.0"})
        self.assertEqual(machine.applied_generation(self.paths), manifest.compute_generation(self.paths))
        _, report = self.sync()
        self.assertEqual([s.action for s in report.steps], ["skip"])

    def test_failed_lock_commit_still_builds_the_environment(self) -> None:
        from unittest import mock

        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript"]})
        with mock.patch.object(git, "commit", side_effect=RuntimeError("git commit failed")):
            code, report = self.sync()
        self.assertEqual(code, 0)
        self.assertTrue((self.paths.bin / "typescript").exists())
        self.assertIn("lock file saved but not committed: git commit failed", report.warnings)

    def test_lock_commit_is_pushed_with_auto_push(self) -> None:
        import subprocess

        from space42.core.config import set_value
        from space42.integrations import git

        if not git.available():
            self.skipTest("git missing")
        git.ensure_repo(self.paths)
        bare = self.home / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        git.set_remote(self.paths, str(bare))
        set_value(self.paths, "remote", "auto_push", True)
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript"]})
        git.push(self.paths)
        code, _ = self.sync()
        self.assertEqual(code, 0)
        self.assertEqual(git.unpushed(self.paths), [])

    def test_other_machine_converges_to_locked_version(self) -> None:
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript"]})
        self.sync()
        lockfile.update(self.paths, "npm-globals", {"typescript": "2.0.0"}, {"typescript"})  # as if pulled
        _, report = self.sync()
        self.assertEqual([s.action for s in report.steps], ["repair"])
        self.assertIn("typescript@2.0.0", self.calls()[-1])

    def test_explicit_versions_win_and_removed_packages_leave_the_lock(self) -> None:
        spec = {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript@5.1.0", "eslint"]}
        manifest.save_spec(self.paths, spec)
        self.sync()
        self.assertEqual(lockfile.get(self.paths, "npm-globals"), {"eslint": "1.0.0", "typescript": "5.1.0"})
        spec["packages"] = ["eslint"]
        manifest.save_spec(self.paths, spec)
        self.sync()
        self.assertEqual(lockfile.get(self.paths, "npm-globals"), {"eslint": "1.0.0"})

    def test_removed_package_set_is_pruned(self) -> None:
        manifest.save_spec(self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["eslint"]})
        self.sync()
        manifest.spec_file(self.paths, "npm-globals").unlink()
        self.sync()
        self.assertEqual(lockfile.load(self.paths), {})

    def test_uv_tools_are_locked(self) -> None:
        manifest.save_spec(self.paths, {"name": "uv-tools", "strategy": "uv-tool", "packages": ["ruff"]})
        self.sync()
        self.assertEqual(lockfile.get(self.paths, "uv-tools"), {"ruff": "1.0.0"})
        self.assertIn("--upgrade ruff", self.calls()[-1])
        lockfile.update(self.paths, "uv-tools", {"ruff": "0.9.0"}, {"ruff"})
        _, report = self.sync()
        self.assertEqual([s.action for s in report.steps], ["repair"])
        self.assertIn("ruff==0.9.0", self.calls()[-1])

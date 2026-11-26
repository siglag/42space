from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest

from helpers import Sandbox

from space42.core import machine, manifest
from space42.engine import sync as syncmod
from space42.engine.report import EXIT_OFFLINE, EXIT_OK, EXIT_PARTIAL


def quiet(_message: str) -> None:
    pass


class SyncTest(Sandbox):
    def sync(self, **kwargs):
        return syncmod.run(self.paths, out=quiet, **kwargs)

    def actions(self, report) -> dict[str, str]:
        return {step.name: step.action for step in report.steps}

    def test_install_expose_and_idempotent(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK, report.steps)
        self.assertEqual(self.actions(report), {"hello": "install"})

        link = self.paths.bin / "hello"
        output = subprocess.run([str(link)], capture_output=True, text=True, check=True).stdout
        self.assertEqual(output.strip(), "hello v1.0.0")
        current = self.paths.tools / "hello" / "current"
        self.assertEqual(os.readlink(current), "1.0.0")
        self.assertEqual(machine.applied_generation(self.paths), manifest.compute_generation(self.paths))
        self.assertIn(str(self.paths.bin), self.paths.env_sh.read_text())

        # second run: nothing to do (idempotency invariant)
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(self.actions(report), {"hello": "skip"})

    def test_repair_when_files_vanish(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        shutil.rmtree(self.paths.tools / "hello" / "1.0.0")
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(self.actions(report), {"hello": "repair"})
        self.assertTrue((self.paths.bin / "hello").exists())

    def test_upgrade_keeps_old_version_until_gc(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        self.add_archive_spec("hello", "2.0.0")
        code, _report = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(os.readlink(self.paths.tools / "hello" / "current"), "2.0.0")
        self.assertTrue((self.paths.tools / "hello" / "1.0.0").exists())

    def test_failed_upgrade_keeps_previous_version(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        data = self.add_archive_spec("hello", "2.0.0")
        data["source"]["sha256"] = "0" * 64
        manifest.save_spec(self.paths, data)
        code, report = self.sync()
        self.assertEqual(code, EXIT_PARTIAL)
        (step,) = report.steps
        self.assertEqual((step.action, step.kept), ("failed", "1.0.0"))
        output = subprocess.run([str(self.paths.bin / "hello")], capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "hello v1.0.0")

    def test_offline_upgrade_keeps_previous_and_unblocks_dependents(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        self.add_archive_spec("hello", "2.0.0")
        manifest.save_spec(self.paths, {"name": "after", "strategy": "env", "requires": ["hello"]})
        with self.env(SPACE42_OFFLINE="1"):
            code, report = self.sync()
        self.assertEqual(code, EXIT_OFFLINE)
        self.assertEqual(self.actions(report), {"hello": "offline", "after": "install"})
        self.assertTrue((self.paths.bin / "hello").exists())

    def test_checksum_mismatch_never_activates(self) -> None:
        data = self.add_archive_spec("hello", "1.0.0")
        data["source"]["sha256"] = "0" * 64
        manifest.save_spec(self.paths, data)
        code, report = self.sync()
        self.assertEqual(code, EXIT_PARTIAL)
        self.assertEqual(self.actions(report), {"hello": "failed"})
        self.assertFalse((self.paths.tools / "hello" / "current").exists())
        self.assertFalse((self.paths.receipts / "hello.json").exists())
        self.assertEqual(machine.applied_generation(self.paths), "")  # machine stays "out of date"

    def test_verify_failure_rolls_back(self) -> None:
        self.add_archive_spec("hello", "1.0.0", verify={"run": ["{prefix}/bin/hello"], "expect": "v9"})
        code, _report = self.sync()
        self.assertEqual(code, EXIT_PARTIAL)
        self.assertFalse((self.paths.tools / "hello" / "1.0.0").exists())

    def test_offline_defers(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        with self.env(SPACE42_OFFLINE="1"):
            code, report = self.sync()
        self.assertEqual(code, EXIT_OFFLINE)
        self.assertEqual(self.actions(report), {"hello": "offline"})
        self.assertTrue(self.paths.env_sh.exists())  # env still generated
        # back online: completes
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK)

    def test_offline_uses_download_cache(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        shutil.rmtree(self.paths.tools)
        with self.env(SPACE42_OFFLINE="1"):
            code, report = self.sync()
        self.assertEqual(code, EXIT_OK, report.steps)

    def test_interrupted_staging_is_cleaned(self) -> None:
        self.paths.ensure_layout()
        leftover = self.paths.tmp / "hello.abc123"
        (leftover / "bin").mkdir(parents=True)
        self.add_archive_spec("hello", "1.0.0")
        code, _ = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertFalse(leftover.exists())

    def test_failed_dependency_blocks_dependents(self) -> None:
        data = self.add_archive_spec("base", "1.0.0")
        data["source"]["sha256"] = "f" * 64
        manifest.save_spec(self.paths, data)
        self.add_archive_spec("top", "1.0.0", requires=["base"])
        code, report = self.sync()
        self.assertEqual(code, EXIT_PARTIAL)
        self.assertEqual(self.actions(report), {"base": "failed", "top": "blocked"})

    def test_unsupported_arch_is_skipped(self) -> None:
        self.add_archive_spec("hello", "1.0.0", when={"arch": "sparc64"})
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(self.actions(report), {"hello": "unsupported"})

    def test_new_machine_reinstalls_from_persistent_manifest(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        # Simulate logging into another machine: same HOME, empty goinfre.
        shutil.rmtree(self.goinfre)
        self.goinfre.mkdir()
        with self.env(SPACE42_MACHINE_ID="machine-b"):
            code, report = self.sync()
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(self.actions(report), {"hello": "install"})
            self.assertEqual(machine.read_marker(self.paths)["machine_id"], "machine-b")

    def test_npm_global_with_fake_npm(self) -> None:
        fake_bin = self.home / "fakebin"
        fake_bin.mkdir()
        npm = fake_bin / "npm"
        npm.write_text(
            "#!/bin/sh\n"
            'while [ "$1" != "--prefix" ]; do shift; done; prefix="$2"; shift 2\n'
            'mkdir -p "$prefix/bin" "$prefix/lib/node_modules"\n'
            'for p in "$@"; do case "$p" in --*) continue;; esac\n'
            '  n="${p%@*}"; v="${p#"$n"}"; v="${v#@}"; [ -n "$v" ] || v=1.0.0\n'
            '  mkdir -p "$prefix/lib/node_modules/$n"\n'
            '  printf \'{"version": "%s"}\' "$v" > "$prefix/lib/node_modules/$n/package.json"\n'
            '  printf "#!/bin/sh\\necho %s\\n" "$n" > "$prefix/bin/$n"; chmod +x "$prefix/bin/$n"; done\n'
        )
        npm.chmod(0o755)
        manifest.save_spec(
            self.paths, {"name": "npm-globals", "strategy": "npm-global", "packages": ["typescript@5"]}
        )
        with self.env(PATH=f"{fake_bin}:{os.environ['PATH']}"):
            code, report = self.sync()
        self.assertEqual(code, EXIT_OK, report.steps)
        self.assertTrue((self.paths.bin / "typescript").exists())
        code, report = self.sync()
        self.assertEqual(self.actions(report), {"npm-globals": "skip"})

    def test_auto_mode_backoff_and_notice(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        code, _ = self.sync(auto=True)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("environment ready", self.paths.notice.read_text())
        self.paths.applied.unlink()
        code, report = self.sync(auto=True)  # within retry window: does nothing
        self.assertEqual(report.steps, [])

    def test_link_spec_and_conflicts(self) -> None:
        mine = self.home / ".cache"
        theirs = self.home / ".config" / "app"
        theirs.mkdir(parents=True)
        manifest.save_spec(
            self.paths,
            {
                "name": "relocate",
                "strategy": "link",
                "create_target": True,
                "links": {"~/.cache": "{root}/relocated/cache", "~/.config/app": "{root}/relocated/app"},
            },
        )
        code, report = self.sync()
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(os.readlink(mine), str(self.paths.root / "relocated" / "cache"))
        self.assertTrue(theirs.is_dir() and not theirs.is_symlink())  # never clobbered
        self.assertTrue(any("not a symlink" in w for w in report.warnings))

    def test_env_sh_contents(self) -> None:
        manifest.save_spec(self.paths, {"name": "vars", "strategy": "env", "expose": {"env": {"FOO": "it's {cache}"}}})
        self.sync()
        text = self.paths.env_sh.read_text()
        self.assertIn("export FOO='it'\\''s " + str(self.paths.cache) + "'", text)
        self.assertIn("NPM_CONFIG_CACHE", text)

    def test_receipt_contents(self) -> None:
        self.add_archive_spec("hello", "1.0.0")
        self.sync()
        receipt = json.loads((self.paths.receipts / "hello.json").read_text())
        self.assertEqual(receipt["version"], "1.0.0")
        self.assertEqual(receipt["verify"], "ok")


if __name__ == "__main__":
    unittest.main()

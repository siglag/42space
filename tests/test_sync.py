from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest

from helpers import Sandbox

from space42 import machine, manifest
from space42 import sync as syncmod
from space42.sync import EXIT_OFFLINE, EXIT_OK, EXIT_PARTIAL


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


if __name__ == "__main__":
    unittest.main()

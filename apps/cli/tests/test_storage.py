from __future__ import annotations

import os
import shutil
import subprocess

from helpers import Sandbox

from space42.cli.commands.common import ensure_initialized
from space42.core import manifest
from space42.engine import sync as syncmod
from space42.integrations import shell
from space42.maintenance import storage


def quiet(_message: str) -> None:
    pass


class QuotaTest(Sandbox):
    def test_known_entries_are_classified(self) -> None:
        (self.home / ".cache" / "pip").mkdir(parents=True)
        (self.home / ".cache" / "pip" / "blob").write_bytes(b"x" * 4096)
        (self.home / ".local" / "share" / "Trash").mkdir(parents=True)
        big = self.home / ".local" / "bin" / "huge"
        big.parent.mkdir(parents=True)
        with open(big, "wb") as handle:
            handle.truncate(storage.LARGE_BINARY + 1)
        kinds = {e.path.name: e.kind for e in storage.known_entries(self.paths)}
        self.assertEqual(kinds[".cache"], storage.CACHE)
        self.assertEqual(kinds["Trash"], storage.CACHE)
        self.assertEqual(kinds["huge"], storage.REINSTALLABLE)


class RelocateTest(Sandbox):
    def make_cache(self):
        cache = self.home / ".cache"
        (cache / "sub").mkdir(parents=True)
        (cache / "sub" / "file").write_text("data")
        return cache

    def test_relocate_moves_links_and_records(self) -> None:
        cache = self.make_cache()
        destination = storage.relocate(self.paths, cache, "cache")
        self.assertTrue(cache.is_symlink())
        self.assertEqual((cache / "sub" / "file").read_text(), "data")
        self.assertEqual(destination, self.paths.root / "relocated" / ".cache")
        data = manifest.read_spec_data(self.paths, "relocations")
        self.assertEqual(data["links"], {"~/.cache": "{root}/relocated/.cache"})
        manifest.load_specs(self.paths)  # spec validates

    def test_drop_discards_cache_contents(self) -> None:
        cache = self.make_cache()
        storage.relocate(self.paths, cache, "cache", drop=True)
        self.assertEqual(list(cache.iterdir()), [])

    def test_refusals(self) -> None:
        data = self.home / "notes"
        data.mkdir()
        with self.assertRaisesRegex(storage.RelocateError, "accept-loss"):
            storage.relocate(self.paths, data, "data")
        with self.assertRaises(storage.RelocateError):
            storage.relocate(self.paths, self.goinfre, "cache")
        link = self.home / "link"
        link.symlink_to(data)
        with self.assertRaisesRegex(storage.RelocateError, "symlink"):
            storage.relocate(self.paths, link, "cache")
        with self.assertRaisesRegex(storage.RelocateError, "only allowed"):
            storage.relocate(self.paths, data, "data", accept_loss=True, drop=True)

    def test_new_machine_recreates_target(self) -> None:
        cache = self.make_cache()
        storage.relocate(self.paths, cache, "cache")
        syncmod.run(self.paths, out=quiet)
        shutil.rmtree(self.goinfre)
        self.goinfre.mkdir()
        self.assertFalse(cache.exists())  # dangling until restored
        code, report = syncmod.run(self.paths, out=quiet)
        self.assertEqual(code, 0, report.steps)
        self.assertTrue(cache.is_dir())

    def test_stale_shell_creates_targets_before_sync(self) -> None:
        ensure_initialized(self.paths)
        cache = self.make_cache()
        storage.relocate(self.paths, cache, "cache")
        syncmod.run(self.paths, out=quiet)
        shell.write_shell_files(self.paths, {"restore": {"on_login": "off"}, "observe": {"background_scan": False}})
        shutil.rmtree(self.goinfre)
        self.goinfre.mkdir()
        env = dict(os.environ, HOME=str(self.home), PATH="/usr/bin:/bin")
        subprocess.run(["bash", "--norc", "-c", f'. "{self.paths.shell_dir}/init.sh"'], env=env, check=True)
        self.assertTrue(cache.is_dir())

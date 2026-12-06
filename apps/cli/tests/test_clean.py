"""clean browsers: only caches go, a running browser is skipped, profile data always stays."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import Sandbox

from space42.maintenance import browsers


class BrowserCacheTest(Sandbox):
    def make_chrome(self) -> None:
        profile = self.home / ".config" / "google-chrome" / "Default"
        (profile / "Cache").mkdir(parents=True)
        (profile / "Cache" / "data_0").write_bytes(b"x" * 4096)
        (profile / "GPUCache").mkdir()
        (profile / "GPUCache" / "index").write_bytes(b"y" * 100)
        (profile / "Cookies").write_text("session")  # profile data: must survive
        (profile / "History").write_text("visited")
        (profile / "Bookmarks").write_text("kept")

    def test_closed_browser_loses_caches_but_keeps_profile_data(self) -> None:
        self.make_chrome()
        reports = browsers.clean(self.paths, running=set())
        chrome = next(r for r in reports if r.browser == "Chrome")
        self.assertFalse(chrome.running)
        self.assertGreater(chrome.freed, 4000)
        profile = self.home / ".config" / "google-chrome" / "Default"
        self.assertFalse((profile / "Cache").exists())
        self.assertFalse((profile / "GPUCache").exists())
        for name in ("Cookies", "History", "Bookmarks"):
            self.assertTrue((profile / name).exists(), name)

    def test_running_browser_is_skipped_untouched(self) -> None:
        self.make_chrome()
        reports = browsers.clean(self.paths, running={"chrome"})
        chrome = next(r for r in reports if r.browser == "Chrome")
        self.assertTrue(chrome.running)
        self.assertEqual(chrome.freed, 0)
        self.assertTrue((self.home / ".config" / "google-chrome" / "Default" / "Cache" / "data_0").exists())
        self.assertIn("running", chrome.skipped)

    def test_dry_run_changes_nothing(self) -> None:
        self.make_chrome()
        reports = browsers.clean(self.paths, running=set(), dry_run=True)
        self.assertGreater(sum(r.size for r in reports), 0)
        self.assertTrue((self.home / ".config" / "google-chrome" / "Default" / "Cache").exists())

    def test_flatpak_cache_children_are_cleared_and_the_folder_kept(self) -> None:
        cache = self.home / ".var" / "app" / "org.mozilla.firefox" / "cache"
        (cache / "profile-a").mkdir(parents=True)
        (cache / "profile-a" / "entry").write_bytes(b"z" * 10)
        browsers.clean(self.paths, running=set())
        self.assertTrue(cache.is_dir())
        self.assertEqual(list(cache.iterdir()), [])

    def test_only_locations_inside_home_are_targeted(self) -> None:
        outside = Path(tempfile.mkdtemp(prefix="outside-home-"))
        self.assertTrue(browsers._inside_home(self.paths, self.home / ".cache" / "x"))
        self.assertFalse(browsers._inside_home(self.paths, outside / "cache"))
        self.assertFalse(browsers._inside_home(self.paths, self.home / ".." / "elsewhere"))

    def test_running_processes_reads_proc(self) -> None:
        proc = Path(tempfile.mkdtemp(prefix="proc-"))
        for pid, name in (("123", "chrome\n"), ("456", "bash\n")):
            (proc / pid).mkdir()
            (proc / pid / "comm").write_text(name)
        (proc / "self").mkdir()  # not a pid: ignored
        self.assertEqual(browsers.running_processes(proc), {"chrome", "bash"})


if __name__ == "__main__":
    unittest.main()

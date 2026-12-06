"""Browser caches: find them, say what they hold, and clear them while the browser is closed.

Only cache folders are touched. Profiles, cookies, history, bookmarks and passwords live
next to the caches and are never listed here. A browser that is running is skipped, because
deleting files it has open can corrupt its state."""

from __future__ import annotations

import posixpath
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from space42.core.paths import Paths
from space42.lib.fs import dir_size

# Folders inside a Chromium-style profile that are caches and nothing else.
CHROMIUM_CACHES = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
                   "ShaderCache", "GrShaderCache")


@dataclass(frozen=True)
class Browser:
    name: str
    processes: frozenset[str]  # process names (/proc/<pid>/comm) while the browser runs
    flatpak_id: str | None
    native_cache: str | None  # under ~/.cache
    native_config: str | None  # under ~/.config (Chromium-style profiles)


BROWSERS: tuple[Browser, ...] = (
    Browser("Chrome", frozenset({"chrome", "google-chrome"}), "com.google.Chrome",
            "google-chrome", "google-chrome"),
    Browser("Chromium", frozenset({"chromium", "chromium-browse"}), "org.chromium.Chromium",
            "chromium", "chromium"),
    Browser("Brave", frozenset({"brave", "brave-browser"}), "com.brave.Browser",
            "BraveSoftware/Brave-Browser", "BraveSoftware/Brave-Browser"),
    Browser("Firefox", frozenset({"firefox", "firefox-bin"}), "org.mozilla.firefox",
            "mozilla/firefox", None),
    Browser("Zen", frozenset({"zen", "zen-bin"}), "app.zen_browser.zen", None, None),
)


@dataclass
class Target:
    path: Path
    mode: str  # "dir": remove the folder itself; "children": remove what is inside and keep the folder
    size: int = 0


@dataclass
class Report:
    browser: str
    running: bool
    targets: list[Target] = field(default_factory=list)
    freed: int = 0
    skipped: str = ""

    @property
    def size(self) -> int:
        return sum(target.size for target in self.targets)


def running_processes(proc: Path = Path("/proc")) -> set[str]:
    """Names of the processes that are running (Linux). Empty when /proc is not available."""
    names: set[str] = set()
    try:
        entries = list(proc.iterdir())
    except OSError:
        return names
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            names.add((entry / "comm").read_text().strip().lower())
        except OSError:
            continue  # the process ended while we looked
    return names


def _profile_caches(config_root: Path) -> list[Target]:
    """Chromium-style profile caches under a config root: <root>/<profile>/<cache folder>."""
    targets: list[Target] = []
    if not config_root.is_dir():
        return targets
    for profile in sorted(config_root.iterdir()):
        if not profile.is_dir() or profile.is_symlink():
            continue
        for name in CHROMIUM_CACHES:
            cache = profile / name
            if cache.is_dir() and not cache.is_symlink():
                targets.append(Target(cache, "dir"))
    return targets


def targets_for(paths: Paths, browser: Browser) -> list[Target]:
    """Every cache folder this browser has on this machine."""
    home = paths.home
    targets: list[Target] = []
    if browser.native_cache:
        root = home / ".cache" / browser.native_cache
        if root.exists():
            targets.append(Target(root, "children" if browser.name == "Firefox" else "dir"))
    if browser.native_config:
        targets += _profile_caches(home / ".config" / browser.native_config)
    if browser.flatpak_id:
        app = home / ".var" / "app" / browser.flatpak_id
        if (app / "cache").is_dir():
            targets.append(Target(app / "cache", "children"))
        if browser.native_config:
            targets += _profile_caches(app / "config" / browser.native_config)
    return [target for target in targets if _inside_home(paths, target.path)]


def _inside_home(paths: Paths, path: Path) -> bool:
    """True when the path is inside HOME as written. Links are not followed: ~/.cache may itself be a link
    into goinfre, and its caches are still caches. The check only rejects paths that leave HOME."""
    normal = posixpath.normpath(str(path))
    return normal == str(paths.home) or normal.startswith(str(paths.home) + "/")


def survey(paths: Paths, running: set[str] | None = None) -> list[Report]:
    """What each browser occupies, and whether it is running. Nothing is changed."""
    running = running_processes() if running is None else running
    reports = []
    for browser in BROWSERS:
        targets = targets_for(paths, browser)
        for target in targets:
            target.size = dir_size(target.path)
        report = Report(browser.name, bool(browser.processes & running), targets)
        if report.targets:
            reports.append(report)
    return reports


def clean(paths: Paths, running: set[str] | None = None, dry_run: bool = False) -> list[Report]:
    """Clear the caches of every browser that is closed. A running browser is reported, not touched."""
    reports = survey(paths, running)
    for report in reports:
        if report.running:
            report.skipped = "running: close it, then run this again"
            continue
        if dry_run:
            continue
        for target in report.targets:
            report.freed += _remove(target)
    return reports


def _remove(target: Target) -> int:
    """Remove one cache target and return the bytes it held. Never follows a link out of the target."""
    before = target.size
    if target.mode == "children":
        for child in target.path.iterdir():
            if child.is_symlink() or child.is_file():
                child.unlink(missing_ok=True)
            else:
                shutil.rmtree(child, ignore_errors=True)
        return before
    if target.path.is_symlink():
        target.path.unlink(missing_ok=True)
        return 0
    shutil.rmtree(target.path, ignore_errors=True)
    return before if not target.path.exists() else max(0, before - dir_size(target.path))


def describe(path: Path, home: Path) -> str:
    try:
        return "~/" + str(path.relative_to(home))
    except ValueError:
        return str(path)

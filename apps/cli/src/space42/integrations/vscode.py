"""VS Code extensions: move them out of HOME and describe them as a package set."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from space42.core import lockfile, manifest
from space42.core.paths import Paths
from space42.lib.fs import atomic_write, dir_size

SPEC_NAME = "vscode-extensions"
HOME_DIR = ".vscode/extensions"


def new_spec() -> dict:
    return {
        "name": SPEC_NAME,
        "kind": "packages",
        "strategy": "vscode-ext",
        "packages": [],
        "create_target": True,
        "links": {f"~/{HOME_DIR}": "{tools}/vscode-extensions"},
    }


def home_extensions(paths: Paths) -> dict[str, str] | None:
    """Extensions still stored in HOME (None when the directory is already a link)."""
    directory = paths.home / HOME_DIR
    if directory.is_symlink() or not directory.is_dir():
        return None
    return index(directory)


def home_size(paths: Paths) -> int:
    return dir_size(paths.home / HOME_DIR)


def adopt(paths: Paths) -> list[str]:
    """Move ~/.vscode/extensions into goinfre (no re-download), link it back and
    record every extension so other machines reinstall the same versions."""
    source = paths.home / HOME_DIR
    installed = home_extensions(paths)
    if installed is None:
        raise RuntimeError(f"~/{HOME_DIR} is not a plain directory (already managed?)")
    if not paths.goinfre_available():
        raise RuntimeError(f"{paths.goinfre_user} is not available")
    target = paths.tools / "vscode-extensions"
    target.mkdir(parents=True, exist_ok=True)
    for child in list(source.iterdir()):
        destination = target / child.name
        if destination.exists():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        else:
            shutil.move(str(child), str(destination))
    source.rmdir()
    source.symlink_to(target)

    data = manifest.read_spec_data(paths, SPEC_NAME) or new_spec()
    data["packages"] = sorted(set(data["packages"]) | set(installed))
    for name, entry in entries(target).items():
        if is_pre_release(entry):  # keep following the channel chosen in VS Code
            data.setdefault("package_options", {}).setdefault(name, {})["pre_release"] = True
    manifest.save_spec(paths, data)
    lockfile.update(paths, SPEC_NAME, installed, set(data["packages"]))
    return sorted(installed)


# VS Code's own records: the extension registry and profiles

def entries(prefix: Path) -> dict[str, dict[str, Any]]:
    """Read VS Code's extension registry, retaining release-channel metadata."""
    try:
        entries = json.loads((prefix / "extensions.json").read_text())
    except (OSError, ValueError):
        return {}
    return {
        entry["identifier"]["id"].lower(): entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("identifier"), dict)
        and isinstance(entry["identifier"].get("id"), str)
    }


def index(prefix: Path) -> dict[str, str]:
    """{extension id: version} from VS Code's own extensions.json."""
    return {name: entry.get("version", "") for name, entry in entries(prefix).items()}


def package_manifest(prefix: Path, name: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    relative = entry.get("relativeLocation")
    candidates = [prefix / relative] if isinstance(relative, str) else []
    candidates.extend(prefix.glob(f"{name}-{entry.get('version', '')}*"))
    for directory in candidates:
        try:
            package = json.loads((directory / "package.json").read_text())
        except (OSError, ValueError):
            continue
        extension_id = f"{package.get('publisher', '')}.{package.get('name', '')}".lower()
        if extension_id == name and package.get("version") == entry.get("version"):
            return package
    return None


PRODUCTS = ("Code", "VSCodium", "Code - OSS", "Code - Insiders")
DEFAULT_PROFILE = "Default"


def find_user_dir(home: Path) -> Path | None:
    """VS Code's per-user settings directory (the first product that has one)."""
    for product in PRODUCTS:
        user_dir = home / ".config" / product / "User"
        if (user_dir / "globalStorage" / "storage.json").is_file():
            return user_dir
    return None


def profiles(home: Path) -> dict[str, dict[str, Any]]:
    """Named VS Code profiles of this account: {name: record from storage.json}."""
    user_dir = find_user_dir(home)
    if user_dir is None:
        return {}
    try:
        records = json.loads((user_dir / "globalStorage" / "storage.json").read_text()).get("userDataProfiles", [])
    except (OSError, ValueError, AttributeError):
        return {}
    return {
        item["name"]: item
        for item in records if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def is_default_profile(profile: str | None) -> bool:
    return not profile or profile.lower() == DEFAULT_PROFILE.lower()


def target_profiles(options: dict[str, Any]) -> list[str | None]:
    """Profiles an extension is installed into; None stands for the default profile."""
    profiles = options.get("profiles", [])
    if isinstance(profiles, str):
        profiles = [profiles]
    if options.get("profile"):  # older single-profile form
        profiles = [options["profile"], *profiles]
    targets: list[str | None] = []
    for profile in profiles:
        target = None if is_default_profile(profile) else profile
        if target not in targets:
            targets.append(target)
    return targets or [None]


class MissingProfile(RuntimeError):
    pass


def profile_entries(home: Path, prefix: Path, profile: str | None) -> dict[str, dict[str, Any]]:
    """The extension registry a profile uses. Raises MissingProfile if it does not exist."""
    if is_default_profile(profile):
        return entries(prefix)
    record = profiles(home).get(profile)
    if record is None:
        known = ", ".join(sorted(profiles(home))) or "none yet"
        raise MissingProfile(
            f"VS Code profile {profile!r} does not exist (known: {known}); "
            "create it in VS Code (Manage › Profiles), then run `42space sync`"
        )
    if (record.get("useDefaultFlags") or {}).get("extensions"):
        return entries(prefix)  # the profile shares the default profile's extensions
    location = record.get("location")
    user_dir = find_user_dir(home)
    if not isinstance(location, str) or user_dir is None:
        return {}
    return entries(user_dir / "profiles" / location)


def registry_path(home: Path, prefix: Path, profile: str | None) -> Path | None:
    """The extensions.json that VS Code reads for this profile (None when the profile is unknown)."""
    if is_default_profile(profile):
        return prefix / "extensions.json"
    record = profiles(home).get(profile)
    if record is None:
        return None
    if (record.get("useDefaultFlags") or {}).get("extensions"):
        return prefix / "extensions.json"
    user_dir = find_user_dir(home)
    location = record.get("location")
    if user_dir is None or not isinstance(location, str):
        return None
    return user_dir / "profiles" / location / "extensions.json"


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def forget_stale(home: Path, prefix: Path, profile: str | None, extension_id: str, backups: Path) -> str | None:
    """Drop an extension whose registry entry points at files that are gone, so VS Code will reinstall it.

    The registry is backed up first and the broken folder (if any) is moved into ``backups``
    rather than deleted. Returns a short note of what changed, or None when there was nothing to do.
    """
    path = registry_path(home, prefix, profile)
    if path is None or not path.is_file():
        return None
    try:
        registry = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(registry, list):
        return None
    kept = [e for e in registry if not (isinstance(e, dict) and isinstance(e.get("identifier"), dict)
                                       and str(e["identifier"].get("id", "")).lower() == extension_id)]
    if len(kept) == len(registry):
        return None
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in f"{profile or 'default'}-{extension_id}")
    kept_copy = backups / "vscode-registry" / f"{safe}.{_stamp()}.json"
    kept_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, kept_copy)
    atomic_write(path, json.dumps(kept, indent=4) + "\n")
    return f"removed the stale registry entry for {extension_id} ({profile or 'Default'})"


def quarantine_folder(prefix: Path, extension_id: str, version: str, backups: Path) -> Path | None:
    """Move a broken extension folder out of the way (never deleted). Only folders inside ``prefix`` are touched."""
    candidates = [c for c in prefix.glob(f"{extension_id}-{version}*") if c.is_dir()]
    for folder in candidates:
        if folder.resolve().parent != prefix.resolve():
            continue
        target = backups / "vscode-corrupt" / f"{folder.name}.{_stamp()}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(target))
        return target
    return None


def is_pre_release(entry: dict[str, Any]) -> bool:
    """True when VS Code tracks the extension's pre-release channel."""
    metadata = entry.get("metadata") or {}
    return bool(metadata.get("preRelease") or metadata.get("isPreReleaseVersion"))

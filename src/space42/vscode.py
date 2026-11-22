"""VS Code extensions: move them out of HOME and describe them as a package set."""

from __future__ import annotations

import shutil

from . import lockfile, manifest
from .fsutil import dir_size
from .paths import Paths
from .strategies import _vscode_entries, _vscode_index, vscode_channel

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
    return _vscode_index(directory)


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
    for name, entry in _vscode_entries(target).items():
        if vscode_channel(entry):  # keep following the channel chosen in VS Code
            data.setdefault("package_options", {}).setdefault(name, {})["pre_release"] = True
    manifest.save_spec(paths, data)
    lockfile.update(paths, SPEC_NAME, installed, set(data["packages"]))
    return sorted(installed)

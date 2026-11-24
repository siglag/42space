"""Every filesystem location 42space touches, in one place.

All roots can be overridden through environment variables so tests (and
experiments) never touch the real HOME or goinfre:

    SPACE42_HOME      persistent home directory   (default: $HOME)
    SPACE42_USER      login name                  (default: $USER)
    SPACE42_GOINFRE   machine-local user storage  (default: /goinfre/$USER)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP = "42space"


@dataclass(frozen=True)
class Paths:
    home: Path
    user: str
    goinfre_user: Path

    @classmethod
    def detect(cls) -> Paths:
        home = Path(os.environ.get("SPACE42_HOME") or Path.home())
        user = os.environ.get("SPACE42_USER") or os.environ.get("USER") or home.name
        goinfre = os.environ.get("SPACE42_GOINFRE")
        goinfre_user = Path(goinfre) if goinfre else Path("/goinfre") / user
        return cls(home=home, user=user, goinfre_user=goinfre_user)

    # ---- persistent (HOME) -------------------------------------------------
    @property
    def repo(self) -> Path:
        """The environment repository: source of truth, optionally git-synced."""
        return self.home / ".config" / APP

    @property
    def tools_d(self) -> Path:
        return self.repo / "tools.d"

    @property
    def config_file(self) -> Path:
        return self.repo / "config.toml"

    @property
    def env_file(self) -> Path:
        return self.repo / "env.toml"

    @property
    def lock_file(self) -> Path:
        return self.repo / "42space.lock"

    @property
    def generation_file(self) -> Path:
        return self.repo / ".generation"

    @property
    def v1_state(self) -> Path:
        return self.repo / "state.json"

    @property
    def state_dir(self) -> Path:
        return self.home / ".local" / "state" / APP

    @property
    def secrets(self) -> Path:
        """Secret files of synced repos: in HOME (follows you), never in the env repo."""
        return self.state_dir / "secrets"

    @property
    def backups(self) -> Path:
        return self.state_dir / "backups"

    @property
    def log_file(self) -> Path:
        return self.state_dir / "42space.log"

    @property
    def share_dir(self) -> Path:
        return self.home / ".local" / "share" / APP

    @property
    def shell_dir(self) -> Path:
        return self.share_dir / "shell"

    @property
    def launcher(self) -> Path:
        return self.home / ".local" / "bin" / APP

    @property
    def rc_files(self) -> list[Path]:
        return [self.home / ".zshrc", self.home / ".bashrc"]

    # ---- machine-local (goinfre) -------------------------------------------
    @property
    def root(self) -> Path:
        return self.goinfre_user / APP

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def tools(self) -> Path:
        return self.root / "tools"

    @property
    def receipts(self) -> Path:
        return self.root / "receipts"

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def downloads(self) -> Path:
        return self.cache / "downloads"

    @property
    def tmp(self) -> Path:
        return self.root / "tmp"

    @property
    def locks(self) -> Path:
        return self.root / "locks"

    @property
    def env_sh(self) -> Path:
        return self.root / "env.sh"

    @property
    def applied(self) -> Path:
        return self.root / ".applied"

    @property
    def marker(self) -> Path:
        return self.root / "machine.json"

    @property
    def notice(self) -> Path:
        return self.root / ".notice"

    @property
    def last_auto(self) -> Path:
        return self.root / ".last-auto"

    def goinfre_available(self) -> bool:
        return self.goinfre_user.is_dir() and os.access(self.goinfre_user, os.W_OK)

    def ensure_layout(self) -> None:
        for directory in (self.tools, self.receipts, self.downloads, self.tmp, self.locks):
            directory.mkdir(parents=True, exist_ok=True)

    def templated(self, text: str) -> str:
        """Replace machine paths with placeholders so values stay portable."""
        for path, placeholder in ((self.root, "{root}"), (self.goinfre_user, "{goinfre}"), (self.home, "{home}")):
            text = text.replace(str(path), placeholder)
        return text

    def template_context(self) -> dict[str, str]:
        return {
            "home": str(self.home),
            "user": self.user,
            "goinfre": str(self.goinfre_user),
            "root": str(self.root),
            "cache": str(self.cache),
            "tools": str(self.tools),
            "bin": str(self.bin),
        }

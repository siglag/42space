"""Release archives and single executables, downloaded and checksummed."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from space42.core.manifest import ToolSpec, render
from space42.engine.strategies.base import RunEnv, Strategy
from space42.lib.archive import extract
from space42.lib.fs import atomic_symlink
from space42.lib.net import download


class ArchiveStrategy(Strategy):
    name = "archive"

    def artifacts(self, env: RunEnv, spec: ToolSpec) -> list[tuple[str, str | None]]:
        source = spec.source
        url = render(source["url"], env.context(spec))
        checksum = source.get("sha256")
        if isinstance(checksum, dict):
            checksum = checksum.get(env.facts.get("arch", ""))
        if not checksum:
            raise RuntimeError(
                f"no sha256 pinned for {spec.name} on {env.facts.get('arch')}; "
                f"re-run `42space add` or set source.sha256 in {spec.path}"
            )
        return [(url, checksum)]

    def _payload(self, env: RunEnv, spec: ToolSpec, staging: Path, archive: Path) -> None:
        extract(archive, staging, int(spec.source.get("strip", 0)))

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        (url, checksum), = self.artifacts(env, spec)
        archive = download(url, env.paths.downloads, checksum)
        final = self.prefix(env, spec)
        if final.exists():
            shutil.rmtree(final)  # no valid receipt: leftover from an older recipe
        final.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{spec.name}.", dir=env.paths.tmp))
        try:
            self._payload(env, spec, staging, archive)
            os.rename(staging, final)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return final

    def activate(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> None:
        atomic_symlink(prefix.name, prefix.parent / "current")


class BinaryStrategy(ArchiveStrategy):
    name = "binary"

    def _binary_name(self, env: RunEnv, spec: ToolSpec) -> str:
        if spec.source.get("rename"):
            return spec.source["rename"]
        url = render(spec.source["url"], env.context(spec))
        return url.rstrip("/").rsplit("/", 1)[-1]

    def _payload(self, env: RunEnv, spec: ToolSpec, staging: Path, archive: Path) -> None:
        target = staging / self._binary_name(env, spec)
        shutil.copyfile(archive, target)
        os.chmod(target, 0o755)

    def bins(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> dict[str, Path]:
        found = super().bins(env, spec, prefix)
        if not found:
            name = self._binary_name(env, spec)
            found[name] = prefix / name
        return found

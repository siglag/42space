"""Script recipes, run only once their exact content is approved."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from space42.core import approvals
from space42.core.manifest import ToolSpec
from space42.engine.strategies.base import RunEnv, Strategy
from space42.lib.fs import atomic_symlink
from space42.lib.net import OfflineError, offline_forced


class ScriptStrategy(Strategy):
    """A user-written shell script, run only if its exact content is approved.
    It gets $PREFIX (install target), $VERSION, $WORK (scratch dir) and $CACHE."""

    name = "script"

    def prefix(self, env: RunEnv, spec: ToolSpec) -> Path:
        # One directory per script revision: a failing edit never destroys the last good install.
        revision = f"{spec.version}-{spec.script_sha[:8]}" if spec.script_sha else spec.version
        return env.paths.tools / spec.name / revision

    def install(self, env: RunEnv, spec: ToolSpec) -> Path:
        content = (env.paths.repo / spec.data["script"]).read_text()
        if not approvals.is_approved(env.paths, spec.name, content):
            raise RuntimeError(f"script not approved: run `42space recipe approve {spec.name}`")
        if offline_forced():
            raise OfflineError("offline: script recipes may need the network")
        final = self.prefix(env, spec)
        if final.exists():
            shutil.rmtree(final)
        final.mkdir(parents=True)
        work = Path(tempfile.mkdtemp(prefix=f"{spec.name}.", dir=env.paths.tmp))
        try:
            script = work / "recipe.sh"
            script.write_text(content)  # run exactly what was checked
            extra = {"PREFIX": str(final), "VERSION": spec.version, "WORK": str(work),
                     "CACHE": str(env.paths.cache), "TMPDIR": str(work)}
            env.run(["/bin/sh", "-e", str(script)], extra, cwd=work)
        except BaseException:
            shutil.rmtree(final, ignore_errors=True)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return final

    def activate(self, env: RunEnv, spec: ToolSpec, prefix: Path) -> None:
        atomic_symlink(prefix.name, prefix.parent / "current")

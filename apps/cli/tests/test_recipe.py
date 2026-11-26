from __future__ import annotations

import contextlib
import io
import subprocess
import time

from helpers import Sandbox

from space42 import cli
from space42.core import approvals, manifest
from space42.engine import sync as syncmod
from space42.integrations.shell import journal

WORKING_SCRIPT = """\
#!/bin/sh
mkdir -p "$PREFIX/bin"
printf '#!/bin/sh\\necho mytool %s\\n' "$VERSION" > "$PREFIX/bin/mytool"
chmod +x "$PREFIX/bin/mytool"
"""


class RecipeTest(Sandbox):
    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def script(self):
        return self.paths.repo / "scripts" / "mytool.sh"

    def new_recipe(self, content: str = WORKING_SCRIPT) -> None:
        code, out = self.cli("recipe", "new", "mytool", "--version", "1.0")
        self.assertEqual(code, 0, out)
        self.script().write_text(content)

    def test_new_writes_template_with_observed_commands(self) -> None:
        journal.ensure_raw(self.paths)
        with open(journal.raw_file(self.paths), "a") as handle:
            handle.write(f"{int(time.time())}\t0\t/tmp\tcurl -fsSL https://get.mytool.dev | sh\n")
        self.cli("recipe", "new", "mytool", "--version", "1.0")
        text = self.script().read_text()
        self.assertIn("#     curl -fsSL https://get.mytool.dev | sh", text)
        self.assertIn('exit 1', text)  # unedited template refuses to run
        self.assertEqual(manifest.load_specs(self.paths)["mytool"].strategy, "script")

    def test_unapproved_recipe_is_held_back(self) -> None:
        self.new_recipe()
        code, report = syncmod.run(self.paths, out=lambda m: None, auto=True)
        self.assertEqual(code, 0)
        self.assertEqual([s.action for s in report.steps], ["approval"])
        self.assertFalse((self.paths.bin / "mytool").exists())
        self.assertIn("recipe approve mytool", self.paths.notice.read_text())

    def test_approve_runs_and_exposes(self) -> None:
        self.new_recipe()
        code, out = self.cli("recipe", "approve", "mytool", "--yes")
        self.assertEqual(code, 0, out)
        output = subprocess.run([str(self.paths.bin / "mytool")], capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "mytool 1.0")
        self.assertIn("approved", self.cli("recipe", "list")[1])

    def test_edit_requires_reapproval(self) -> None:
        self.new_recipe()
        self.cli("recipe", "approve", "mytool", "--yes")
        self.script().write_text(WORKING_SCRIPT + "echo extra\n")
        self.assertIn("changed", self.cli("recipe", "list")[1])
        _code, report = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual([s.action for s in report.steps], ["approval"])
        _code, out = self.cli("recipe", "approve", "mytool", "--yes")
        self.assertIn("+echo extra", out)  # shows a diff against what was approved before

    def test_pending_reapproval_keeps_old_version_on_path(self) -> None:
        self.new_recipe()
        self.cli("recipe", "approve", "mytool", "--yes")
        self.script().write_text(WORKING_SCRIPT.replace("mytool %s", "mytool %s-new"))
        manifest.save_spec(self.paths, {"name": "after", "strategy": "env", "requires": ["mytool"]})
        _code, report = syncmod.run(self.paths, out=lambda m: None)
        steps = {s.name: s for s in report.steps}
        self.assertEqual((steps["mytool"].action, steps["mytool"].kept), ("approval", "1.0"))
        self.assertEqual(steps["after"].action, "install")
        output = subprocess.run([str(self.paths.bin / "mytool")], capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "mytool 1.0")
        self.cli("recipe", "approve", "mytool", "--yes")
        output = subprocess.run([str(self.paths.bin / "mytool")], capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "mytool 1.0-new")

    def test_kept_install_is_exposed_with_its_own_recipe(self) -> None:
        self.new_recipe()
        data = manifest.read_spec_data(self.paths, "mytool")
        data["expose"] = {"bin_dirs": ["bin"], "env": {"MYTOOL_FLAVOR": "old"}}
        manifest.save_spec(self.paths, data)
        self.cli("recipe", "approve", "mytool", "--yes")
        self.script().write_text(WORKING_SCRIPT + "true\n")
        data["expose"]["env"]["MYTOOL_FLAVOR"] = "new"
        manifest.save_spec(self.paths, data)
        syncmod.run(self.paths, out=lambda m: None)
        self.assertIn("MYTOOL_FLAVOR='old'", self.paths.env_sh.read_text())  # pending: old recipe, old exposure
        self.cli("recipe", "approve", "mytool", "--yes")
        self.assertIn("MYTOOL_FLAVOR='new'", self.paths.env_sh.read_text())

    def test_failing_approved_edit_keeps_old_install(self) -> None:
        self.new_recipe()
        self.cli("recipe", "approve", "mytool", "--yes")
        self.script().write_text("#!/bin/sh\nexit 7\n")
        code, _out = self.cli("recipe", "approve", "mytool", "--yes")
        self.assertEqual(code, 10)  # partial: the new revision failed
        output = subprocess.run([str(self.paths.bin / "mytool")], capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "mytool 1.0")

    def test_privilege_escalation_is_refused(self) -> None:
        self.new_recipe(WORKING_SCRIPT + "sudo make install\n")
        code, out = self.cli("recipe", "approve", "mytool", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("escalates privileges", out)

    def test_failing_script_leaves_nothing_behind(self) -> None:
        self.new_recipe("#!/bin/sh\nmkdir -p \"$PREFIX/bin\"\nexit 3\n")
        self.cli("recipe", "approve", "mytool", "--yes")
        self.assertEqual(list((self.paths.tools / "mytool").iterdir()), [])
        self.assertFalse((self.paths.receipts / "mytool.json").exists())

    def test_approvals_live_outside_the_env_repo(self) -> None:
        self.new_recipe()
        self.cli("recipe", "approve", "mytool", "--yes")
        self.assertTrue(approvals.is_approved(self.paths, "mytool", self.script().read_text()))
        self.assertFalse(any("approv" in p.name for p in self.paths.repo.rglob("*")))

    def test_dependents_wait_for_approval(self) -> None:
        self.new_recipe()
        manifest.save_spec(self.paths, {"name": "after", "strategy": "env", "requires": ["mytool"]})
        _code, report = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual({s.name: s.action for s in report.steps}, {"mytool": "approval", "after": "blocked"})

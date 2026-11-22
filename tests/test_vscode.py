from __future__ import annotations

import contextlib
import io
import json
import os
import shutil

from helpers import Sandbox

from space42 import cli, lockfile, manifest
from space42 import sync as syncmod
from space42.scanners import vscode as vscode_scanner

FAKE_CODE = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
root = args[args.index("--extensions-dir") + 1]
ext, _, version = args[args.index("--install-extension") + 1].partition("@")
version = version or "9.9.9"
directory = os.path.join(root, f"{ext}-{version}")
os.makedirs(directory, exist_ok=True)
publisher, name = ext.split(".", 1)
json.dump({"publisher": publisher, "name": name, "version": version},
          open(os.path.join(directory, "package.json"), "w"))
index_file = os.path.join(root, "extensions.json")
index = json.load(open(index_file)) if os.path.exists(index_file) else []
metadata = {"isPreReleaseVersion": "--pre-release" in args}
index = [e for e in index if e["identifier"]["id"] != ext] + [
    {"identifier": {"id": ext}, "version": version,
     "relativeLocation": os.path.basename(directory), "metadata": metadata}
]
json.dump(index, open(index_file, "w"))
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
"""


def write_extensions(directory, extensions: dict[str, str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for ext, version in extensions.items():
        extension_dir = directory / f"{ext}-{version}"
        extension_dir.mkdir(exist_ok=True)
        publisher, name = ext.split(".", 1)
        (extension_dir / "package.json").write_text(json.dumps({
            "publisher": publisher, "name": name, "version": version,
        }))
    index = [
        {"identifier": {"id": ext}, "version": version,
         "relativeLocation": f"{ext}-{version}",
         "metadata": {"isPreReleaseVersion": False}}
        for ext, version in extensions.items()
    ]
    (directory / "extensions.json").write_text(json.dumps(index))


class VscodeTest(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        fake_bin = self.home / "fakebin"
        fake_bin.mkdir()
        (fake_bin / "code").write_text(FAKE_CODE)
        (fake_bin / "code").chmod(0o755)
        self.log = self.home / "code.log"
        self.log.touch()
        self._env = self.env(PATH=f"{fake_bin}:{os.environ['PATH']}", FAKE_LOG=str(self.log))
        self._env.__enter__()
        self.home_dir = self.home / ".vscode" / "extensions"
        write_extensions(self.home_dir, {"esbenp.prettier-vscode": "12.4.0", "humao.rest-client": "0.25.1"})

    def tearDown(self) -> None:
        self._env.__exit__(None, None, None)
        super().tearDown()

    def cli(self, *argv: str) -> tuple[int, str]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(list(argv))
        return code, buffer.getvalue()

    def test_scan_offers_adoption(self) -> None:
        (candidate,) = vscode_scanner.extensions(self.paths, {})
        self.assertEqual(candidate.action, {"type": "vscode_adopt"})
        self.assertIn("2 VS Code extensions stored in HOME", candidate.summary)

    def test_adopt_moves_without_downloading(self) -> None:
        self.cli("scan")
        code, out = self.cli("review", "--yes")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.home_dir.is_symlink())
        self.assertTrue((self.home_dir / "humao.rest-client-0.25.1" / "package.json").exists())
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["packages"], ["esbenp.prettier-vscode", "humao.rest-client"])
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions")["humao.rest-client"], "0.25.1")
        self.assertEqual(self.log.read_text(), "")  # nothing downloaded

    def test_new_machine_reinstalls_locked_versions(self) -> None:
        self.cli("scan")
        self.cli("review", "--yes")
        shutil.rmtree(self.goinfre)
        self.goinfre.mkdir()
        code, report = syncmod.run(self.paths, out=lambda m: None)
        self.assertEqual(code, 0, report.steps)
        calls = self.log.read_text()
        self.assertIn("esbenp.prettier-vscode@12.4.0", calls)
        self.assertIn("humao.rest-client@0.25.1", calls)
        self.assertTrue((self.home_dir / "humao.rest-client-0.25.1").is_dir())

    def test_untracked_extension_after_adoption(self) -> None:
        self.cli("scan")
        self.cli("review", "--yes")
        write_extensions(self.paths.tools / "vscode-extensions",
                         {"esbenp.prettier-vscode": "12.4.0", "humao.rest-client": "0.25.1", "ms-python.python": "1.0.0"})
        found = vscode_scanner.extensions(self.paths, manifest.load_specs(self.paths))
        self.assertEqual([c.action["target"] for c in found], ["vscode:ms-python.python"])


    def test_pre_release_profile_install(self) -> None:
        code, out = self.cli(
            "add", "vscode:ms-python.python", "--profile", "Python",
            "--pre-release",
        )
        self.assertEqual(code, 0, out)
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["package_options"]["ms-python.python"], {
            "profile": "Python", "pre_release": True,
        })
        calls = self.log.read_text()
        self.assertIn("--profile Python", calls)
        self.assertIn("--pre-release", calls)
        self.assertTrue(
            (self.paths.tools / "vscode-extensions" / "ms-python.python-9.9.9" / "package.json").is_file()
        )

    def test_pre_release_replaces_locked_stable_version(self) -> None:
        self.cli(
            "add", "vscode:ms-python.python", "--profile", "Python",
            "--pre-release", "--no-sync",
        )
        write_extensions(self.paths.tools / "vscode-extensions", {
            "ms-python.python": "2026.10.0",
        })
        lockfile.update(
            self.paths, "vscode-extensions",
            {"ms-python.python": "2026.10.0"}, {"ms-python.python"},
        )
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        calls = self.log.read_text()
        self.assertIn("--pre-release", calls)
        self.assertIn("--install-extension ms-python.python", calls)
        self.assertNotIn("ms-python.python@2026.10.0", calls)

    def test_corrupt_extension_is_repaired(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--no-sync")
        directory = self.paths.tools / "vscode-extensions" / "ms-python.python-9.9.9"
        directory.mkdir(parents=True)
        (directory / "package.json").write_text("{")
        index = [{"identifier": {"id": "ms-python.python"}, "version": "9.9.9",
                  "relativeLocation": directory.name}]
        (self.paths.tools / "vscode-extensions" / "extensions.json").write_text(json.dumps(index))
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        self.assertIn("ms-python.python", self.log.read_text())
        self.assertEqual(json.loads((directory / "package.json").read_text())["publisher"], "ms-python")

    def test_add_and_remove_extension(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--no-sync")
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["links"], {"~/.vscode/extensions": "{tools}/vscode-extensions"})
        self.cli("remove", "vscode:ms-python.python")
        self.assertEqual(manifest.read_spec_data(self.paths, "vscode-extensions")["packages"], [])

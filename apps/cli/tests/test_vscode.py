from __future__ import annotations

import contextlib
import io
import json
import os
import shutil

from helpers import Sandbox

from space42 import cli
from space42.core import lockfile, manifest
from space42.discovery.scanners import vscode as vscode_scanner
from space42.engine import sync as syncmod

FAKE_CODE = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
root = args[args.index("--extensions-dir") + 1]
ext, _, version = args[args.index("--install-extension") + 1].partition("@")
pre = "--pre-release" in args
has_pre = ext not in os.environ.get("FAKE_STABLE_ONLY", "").split(",")
version = version or ("10.0.0-pre" if pre and has_pre else "9.9.9")
index_file = os.path.join(root, "extensions.json")
if "--profile" in args:
    profile = args[args.index("--profile") + 1]
    user = os.path.join(os.environ["SPACE42_HOME"], ".config", "Code", "User")
    storage = json.load(open(os.path.join(user, "globalStorage", "storage.json")))
    record = next((p for p in storage["userDataProfiles"] if p["name"] == profile), None)
    if record is None:
        sys.exit(f"Profile '{profile}' not found.")
    index_file = os.path.join(user, "profiles", record["location"], "extensions.json")
directory = os.path.join(root, f"{ext}-{version}")
os.makedirs(directory, exist_ok=True)
publisher, name = ext.split(".", 1)
json.dump({"publisher": publisher, "name": name, "version": version},
          open(os.path.join(directory, "package.json"), "w"))
os.makedirs(os.path.dirname(index_file), exist_ok=True)
index = json.load(open(index_file)) if os.path.exists(index_file) else []
metadata = {"isPreReleaseVersion": pre and has_pre, "preRelease": pre}
index = [e for e in index if e["identifier"]["id"] != ext] + [
    {"identifier": {"id": ext}, "version": version,
     "relativeLocation": os.path.basename(directory), "metadata": metadata}
]
json.dump(index, open(index_file, "w"))
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
"""


def write_extensions(directory, extensions: dict[str, str], registry=None, pre_release: bool = False) -> None:
    """Unpack extensions into ``directory`` and register them in ``registry``
    (a profile's directory; default: the extensions directory itself)."""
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
         "metadata": {"isPreReleaseVersion": pre_release, "preRelease": pre_release}}
        for ext, version in extensions.items()
    ]
    registry = registry or directory
    registry.mkdir(parents=True, exist_ok=True)
    (registry / "extensions.json").write_text(json.dumps(index))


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
        self.extensions = self.paths.tools / "vscode-extensions"

    def make_profile(self, name: str, location: str, *, shared: bool = False):
        user = self.home / ".config" / "Code" / "User"
        storage_file = user / "globalStorage" / "storage.json"
        storage = json.loads(storage_file.read_text()) if storage_file.exists() else {"userDataProfiles": []}
        record = {"name": name, "location": location}
        if shared:
            record["useDefaultFlags"] = {"extensions": True}
        storage["userDataProfiles"].append(record)
        storage_file.parent.mkdir(parents=True, exist_ok=True)
        storage_file.write_text(json.dumps(storage))
        return user / "profiles" / location

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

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

    def test_adoption_keeps_the_pre_release_channel(self) -> None:
        write_extensions(self.home_dir, {"ms-python.python": "2026.11.0"}, pre_release=True)
        self.cli("scan")
        self.cli("review", "--yes")
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["package_options"], {"ms-python.python": {"pre_release": True}})
        write_extensions(self.extensions, {"ms-python.python": "2026.11.0", "a.b": "1.0.0"}, pre_release=True)
        (candidate,) = vscode_scanner.extensions(self.paths, manifest.load_specs(self.paths))
        self.assertEqual(candidate.action, {"type": "add", "target": "vscode:a.b", "flags": ["--pre-release"]})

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

    def test_upgrade_moves_extensions_to_their_newest_version(self) -> None:
        self.cli("scan")
        self.cli("review", "--yes")
        code, out = self.cli("upgrade", "vscode-extensions")
        self.assertEqual(code, 0, out)
        self.assertIn("--install-extension humao.rest-client --force", self.log.read_text())
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions")["humao.rest-client"], "9.9.9")

    def test_untracked_extension_after_adoption(self) -> None:
        self.cli("scan")
        self.cli("review", "--yes")
        write_extensions(self.paths.tools / "vscode-extensions",
                         {"esbenp.prettier-vscode": "12.4.0", "humao.rest-client": "0.25.1", "ms-python.python": "1.0.0"})
        found = vscode_scanner.extensions(self.paths, manifest.load_specs(self.paths))
        self.assertEqual([c.action["target"] for c in found], ["vscode:ms-python.python"])


    def test_pre_release_profile_install(self) -> None:
        registry = self.make_profile("Python", "-1a2b")
        code, out = self.cli(
            "add", "vscode:ms-python.python", "--profile", "Python",
            "--pre-release",
        )
        self.assertEqual(code, 0, out)
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["package_options"]["ms-python.python"], {
            "profiles": ["Python"], "pre_release": True,
        })
        (call,) = self.calls()
        self.assertIn("--profile Python", call)
        self.assertIn("--pre-release", call)
        self.assertTrue((self.extensions / "ms-python.python-10.0.0-pre" / "package.json").is_file())
        self.assertIn("ms-python.python", (registry / "extensions.json").read_text())
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions"), {"ms-python.python": "10.0.0-pre"})

    def test_profile_install_is_stable_across_syncs(self) -> None:
        # VS Code registers a profile install only in that profile, not in the default registry
        self.make_profile("Python", "-1a2b")
        self.cli("add", "vscode:ms-python.python", "--profile", "Python")
        self.cli("sync")
        self.cli("sync")
        self.assertEqual(len(self.calls()), 1)

    def test_extension_without_pre_releases_is_not_reinstalled(self) -> None:
        with self.env(FAKE_STABLE_ONLY="humao.rest-client"):
            self.cli("add", "vscode:humao.rest-client", "--pre-release")
            self.cli("sync")
        self.assertEqual(len(self.calls()), 1)

    def test_new_machine_installs_the_locked_pre_release(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--pre-release")
        shutil.rmtree(self.extensions)
        self.cli("sync")
        self.assertIn("--install-extension ms-python.python@10.0.0-pre --pre-release", self.calls()[-1])

    def test_extension_in_several_profiles(self) -> None:
        python = self.make_profile("Python", "-1a2b")
        web = self.make_profile("Web", "-3c4d")
        self.cli("add", "vscode:esbenp.prettier-vscode", "--profile", "Python", "--profile", "Web")
        self.cli("add", "vscode:esbenp.prettier-vscode", "--profile", "Default")
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["package_options"]["esbenp.prettier-vscode"]["profiles"], ["Default", "Python", "Web"])
        for registry in (python, web, self.extensions):
            self.assertIn("esbenp.prettier-vscode", (registry / "extensions.json").read_text())
        self.assertFalse(any("--profile Default" in call for call in self.calls()))
        count = len(self.calls())
        self.cli("sync")
        self.assertEqual(len(self.calls()), count)

    def test_switch_back_to_stable(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--pre-release")
        code, out = self.cli("add", "vscode:ms-python.python", "--stable")
        self.assertEqual(code, 0, out)
        self.assertNotIn("--pre-release", self.calls()[-1])
        self.assertIn("--install-extension ms-python.python ", self.calls()[-1])
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions"), {"ms-python.python": "9.9.9"})

    def test_rejects_invalid_extension_ids_and_mixed_channels(self) -> None:
        code, out = self.cli("add", "vscode:prettier", "--no-sync")
        self.assertEqual(code, 1)
        self.assertIn("publisher.name", out)
        code, out = self.cli("add", "vscode:a.b", "--pre-release", "--stable", "--no-sync")
        self.assertEqual(code, 1)
        self.assertIn("choose one release channel", out)

    def test_legacy_single_profile_option_still_works(self) -> None:
        self.make_profile("Python", "-1a2b")
        self.make_profile("Web", "-3c4d")
        self.cli("add", "vscode:humao.rest-client", "--no-sync")
        data = manifest.read_spec_data(self.paths, "vscode-extensions")
        data["package_options"] = {"humao.rest-client": {"profile": "Python"}}
        manifest.save_spec(self.paths, data)
        self.cli("add", "vscode:humao.rest-client", "--profile", "Web")
        options = manifest.read_spec_data(self.paths, "vscode-extensions")["package_options"]
        self.assertEqual(options, {"humao.rest-client": {"profiles": ["Python", "Web"]}})

    def test_remove_from_one_profile(self) -> None:
        self.make_profile("Python", "-1a2b")
        self.make_profile("Web", "-3c4d")
        self.cli("add", "vscode:esbenp.prettier-vscode", "--profile", "Python", "--profile", "Web")
        code, out = self.cli("remove", "vscode:esbenp.prettier-vscode", "--profile", "Web")
        self.assertEqual(code, 0, out)
        data = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(data["package_options"]["esbenp.prettier-vscode"], {"profiles": ["Python"]})
        code, out = self.cli("remove", "vscode:esbenp.prettier-vscode", "--profile", "Web")
        self.assertEqual(code, 1)
        self.assertIn("not installed in profile Web", out)
        self.cli("remove", "vscode:esbenp.prettier-vscode", "--profile", "Python")
        data = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual((data["packages"], data.get("package_options", {})), ([], {}))

    def test_vscode_list_and_profiles(self) -> None:
        self.make_profile("Python", "-1a2b")
        self.cli("add", "vscode:ms-python.python", "--profile", "Python", "--pre-release")
        self.cli("add", "vscode:humao.rest-client")
        code, out = self.cli("vscode")
        self.assertEqual(code, 0, out)
        self.assertIn("2 managed", out)
        python = next(line for line in out.splitlines() if "ms-python.python" in line)
        for text in ("10.0.0-pre  ", "pre-release", "Python", "✓ installed"):
            self.assertIn(text, python)
        data = manifest.read_spec_data(self.paths, "vscode-extensions")
        data["package_options"]["humao.rest-client"] = {"profiles": ["Gone"]}
        manifest.save_spec(self.paths, data)
        code, out = self.cli("vscode", "profiles")
        self.assertEqual(code, 1)
        self.assertIn("Python", out)
        self.assertIn("Gone", out)
        self.assertIn("does not exist", out)
        _code, out = self.cli("vscode", "list")
        self.assertIn("✗ profile does not exist (Gone)", out)

    def test_doctor_and_status_mention_vscode(self) -> None:
        self.cli("add", "vscode:humao.rest-client", "--profile", "Gone", "--no-sync")
        _code, out = self.cli("doctor")
        self.assertIn("profile(s) Gone do not exist", out)
        _code, out = self.cli("status")
        self.assertIn("42space vscode", out)

    def test_newer_version_from_vscode_updates_the_lock(self) -> None:
        # VS Code auto-updated the extension past the lock: not broken, and no downgrade
        registry = self.make_profile("Python", "-1a2b")
        self.cli("add", "vscode:ms-python.python", "--profile", "Python", "--pre-release", "--no-sync")
        lockfile.update(self.paths, "vscode-extensions", {"ms-python.python": "2026.10.0"}, {"ms-python.python"})
        write_extensions(self.extensions, {"ms-python.python": "2026.11.2026110601"}, registry, pre_release=True)
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls(), [])
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions"), {"ms-python.python": "2026.11.2026110601"})
        _code, out = self.cli("status")
        self.assertNotIn("broken", out)

    def test_version_older_than_the_lock_is_reinstalled(self) -> None:
        self.cli("add", "vscode:humao.rest-client", "--no-sync")
        lockfile.update(self.paths, "vscode-extensions", {"humao.rest-client": "0.26.0"}, {"humao.rest-client"})
        write_extensions(self.extensions, {"humao.rest-client": "0.25.1"})
        _code, out = self.cli("vscode")
        self.assertIn("0.25.1 installed, older than the locked 0.26.0 (Default)", out)
        self.cli("sync")
        self.assertIn("--install-extension humao.rest-client@0.26.0", self.calls()[-1])

    def test_profile_sharing_default_extensions(self) -> None:
        self.make_profile("Shared", "-5e6f", shared=True)
        self.cli("add", "vscode:humao.rest-client", "--profile", "Shared", "--no-sync")
        write_extensions(self.extensions, {"humao.rest-client": "0.25.1"})
        lockfile.update(self.paths, "vscode-extensions", {"humao.rest-client": "0.25.1"}, {"humao.rest-client"})
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls(), [])

    def test_missing_profile_is_reported(self) -> None:
        code, out = self.cli("add", "vscode:ms-python.python", "--profile", "Nope")
        self.assertNotEqual(code, 0)
        self.assertIn("VS Code profile 'Nope' does not exist", out)
        self.assertEqual(self.calls(), [])

    def test_pre_release_replaces_locked_stable_version(self) -> None:
        registry = self.make_profile("Python", "-1a2b")
        self.cli(
            "add", "vscode:ms-python.python", "--profile", "Python",
            "--pre-release", "--no-sync",
        )
        write_extensions(self.extensions, {"ms-python.python": "2026.10.0"}, registry)
        lockfile.update(
            self.paths, "vscode-extensions",
            {"ms-python.python": "2026.10.0"}, {"ms-python.python"},
        )
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        (call,) = self.calls()
        self.assertIn("--pre-release", call)
        self.assertIn("--install-extension ms-python.python ", call)
        self.assertEqual(lockfile.get(self.paths, "vscode-extensions"), {"ms-python.python": "10.0.0-pre"})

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

    def test_registered_but_missing_extension_is_reinstalled(self) -> None:
        # the state seen in the wild: VS Code's registry lists an extension whose folder is gone,
        # so `code --install-extension` answers "already installed" and nothing happens
        self.cli("add", "vscode:ms-python.python", "--no-sync")
        root = self.paths.tools / "vscode-extensions"
        root.mkdir(parents=True, exist_ok=True)
        index = [{"identifier": {"id": "ms-python.python"}, "version": "9.9.9", "relativeLocation": "gone-9.9.9"}]
        (root / "extensions.json").write_text(json.dumps(index))
        code, out = self.cli("sync")
        self.assertEqual(code, 0, out)
        self.assertIn("ms-python.python", self.log.read_text())
        registry = json.loads((root / "extensions.json").read_text())
        self.assertFalse(any(entry.get("relativeLocation") == "gone-9.9.9" for entry in registry))
        backups = list((self.paths.state_dir / "backups" / "vscode-registry").glob("*.json"))
        self.assertTrue(backups, "the registry is backed up before it is changed")

    def test_repair_dry_run_lists_broken_extensions_and_changes_nothing(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--no-sync")
        root = self.paths.tools / "vscode-extensions"
        root.mkdir(parents=True, exist_ok=True)
        index = [{"identifier": {"id": "ms-python.python"}, "version": "9.9.9", "relativeLocation": "gone-9.9.9"}]
        (root / "extensions.json").write_text(json.dumps(index))
        code, out = self.cli("vscode", "repair", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("ms-python.python", out)
        self.assertIn("dry run", out)
        self.assertFalse(self.log.exists() and "--install-extension" in self.log.read_text())
        self.assertEqual(json.loads((root / "extensions.json").read_text()), index)

    def test_add_and_remove_extension(self) -> None:
        self.cli("add", "vscode:ms-python.python", "--no-sync")
        spec = manifest.read_spec_data(self.paths, "vscode-extensions")
        self.assertEqual(spec["links"], {"~/.vscode/extensions": "{tools}/vscode-extensions"})
        self.cli("remove", "vscode:MS-Python.Python")
        self.assertEqual(manifest.read_spec_data(self.paths, "vscode-extensions")["packages"], [])

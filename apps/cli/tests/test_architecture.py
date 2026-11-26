"""The package is layered; each layer may only import from the layers below it.

    cli           parsing arguments and printing (the only layer that prints)
    maintenance   doctor, HOME quota, migration from v1
    discovery     scanners and the review inbox
    engine        sync planning and running, one strategy per kind of tool
    integrations  git, the shell, VS Code, project repos
    core          paths, settings, manifest, lock file, catalog, machine state
    lib           files, network, archives, TOML: nothing specific to 42space
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "space42"
LAYERS = ["lib", "core", "integrations", "engine", "discovery", "maintenance", "cli"]
RANK = {name: rank for rank, name in enumerate(LAYERS)}


def imports(path: Path) -> list[ast.ImportFrom]:
    return [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.ImportFrom)]


class ArchitectureTest(unittest.TestCase):
    def test_every_module_belongs_to_a_layer(self) -> None:
        loose = [p.name for p in PACKAGE.glob("*.py") if p.name not in ("__init__.py", "__main__.py")]
        self.assertEqual(loose, [], "modules belong in a layer package")
        self.assertEqual(sorted(p.name for p in PACKAGE.iterdir() if p.is_dir() and p.name != "__pycache__"),
                         sorted(LAYERS))

    def test_layers_only_import_downwards(self) -> None:
        upward = []
        for path in PACKAGE.rglob("*.py"):
            layer = path.relative_to(PACKAGE).parts[0]
            if layer not in RANK:
                continue
            for node in imports(path):
                parts = (node.module or "").split(".")
                if parts[0] == "space42" and len(parts) > 1 and RANK.get(parts[1], -1) > RANK[layer]:
                    upward.append(f"{path.relative_to(PACKAGE)}:{node.lineno} ({layer}) imports {node.module}")
        self.assertEqual(upward, [])

    def test_imports_are_absolute(self) -> None:
        relative = [f"{path.relative_to(PACKAGE)}:{node.lineno}"
                    for path in PACKAGE.rglob("*.py") for node in imports(path) if node.level]
        self.assertEqual(relative, [])

    def test_only_the_cli_prints(self) -> None:
        printing = []
        for path in PACKAGE.rglob("*.py"):
            layer = path.relative_to(PACKAGE).parts[0]
            if layer in ("cli",) or layer not in RANK:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print":
                    printing.append(f"{path.relative_to(PACKAGE)}:{node.lineno}")
        self.assertEqual(printing, [])


if __name__ == "__main__":
    unittest.main()

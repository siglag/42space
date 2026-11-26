from __future__ import annotations

import tomllib
import unittest

from space42.core import manifest
from space42.core.manifest import ToolSpec
from space42.engine.versions import satisfies
from space42.integrations import shell
from space42.lib import tomlw
from space42.maintenance import migration


class TomlWriterTest(unittest.TestCase):
    def test_round_trip(self) -> None:
        data = {
            "name": "node",
            "version": "22.1.0",
            "requires": [],
            "source": {"url": "https://x/{version}", "strip": 1, "sha256": {"x86_64": "abc"}},
            "expose": {"bin": ["bin/node"], "env": {"A B": 'quote"d'}},
            "flag": True,
        }
        self.assertEqual(tomllib.loads(tomlw.dumps(data, header="hi")), data)

    def test_empty_table(self) -> None:
        self.assertEqual(tomllib.loads(tomlw.dumps({"path": [], "vars": {}})), {"path": [], "vars": {}})


class ManifestTest(unittest.TestCase):
    def base(self, **extra) -> dict:
        data = {"name": "tool", "version": "1", "strategy": "archive", "source": {"url": "https://e/x"}}
        data.update(extra)
        return data

    def test_valid(self) -> None:
        self.assertEqual(manifest.validate(self.base()), [])

    def test_rejects_literal_goinfre(self) -> None:
        errors = manifest.validate(self.base(source={"url": "https://e/x", "dest": "/goinfre/me/x"}))
        self.assertTrue(any("goinfre" in e for e in errors))

    def test_rejects_sudo(self) -> None:
        errors = manifest.validate(self.base(verify={"run": ["sudo", "true"]}))
        self.assertTrue(any("privilege" in e for e in errors))

    def test_rejects_unknown_strategy(self) -> None:
        self.assertTrue(manifest.validate(self.base(strategy="curl-pipe-sh")))

    def test_rejects_bad_lazy_function_name(self) -> None:
        errors = manifest.validate(self.base(expose={"lazy": {"rm -rf": "x.sh"}}))
        self.assertTrue(any("expose.lazy" in e for e in errors))

    def test_topo_order_and_cycles(self) -> None:
        specs = {
            "a": ToolSpec({"name": "a", "strategy": "env", "requires": ["b"]}),
            "b": ToolSpec({"name": "b", "strategy": "env"}),
        }
        self.assertEqual(manifest.topo_order(specs), ["b", "a"])
        specs["b"].data["requires"] = ["a"]
        with self.assertRaises(manifest.ManifestError):
            manifest.topo_order(specs)

    def test_recipe_hash_ignores_meta(self) -> None:
        one = ToolSpec(self.base(meta={"added": "x"}))
        two = ToolSpec(self.base(meta={"added": "y"}))
        self.assertEqual(one.recipe_hash, two.recipe_hash)

    def test_unknown_placeholder(self) -> None:
        with self.assertRaises(manifest.ManifestError):
            manifest.render("{nope}", {})


class VersionTest(unittest.TestCase):
    def test_constraints(self) -> None:
        self.assertTrue(satisfies("22.23.1", ">=22"))
        self.assertFalse(satisfies("20.1.0", ">=22"))
        self.assertTrue(satisfies("22.23.1", "==22.23"))
        self.assertTrue(satisfies("22.0.0", "22"))
        self.assertFalse(satisfies("1.0", "garbage"))


class RcBlockTest(unittest.TestCase):
    block = "# >>> 42space >>>\nX\n# <<< 42space <<<\n"

    def test_append_and_idempotent(self) -> None:
        text = "alias a=b\n"
        once = shell.with_block(text, self.block)
        self.assertEqual(once, "alias a=b\n\n" + self.block)
        self.assertEqual(shell.with_block(once, self.block), once)

    def test_insert_before_exec_zsh(self) -> None:
        text = 'export PATH="$HOME/x:$PATH"\n[[ $- == *i* ]] && exec zsh\n\nsource foo\n'
        result = shell.with_block(text, self.block, shell.EXEC_ZSH)
        self.assertLess(result.index("42space"), result.index("exec zsh"))

    def test_replace_existing_block(self) -> None:
        text = "a\n\n# >>> 42space >>>\nOLD\n# <<< 42space <<<\nb\n"
        self.assertIn("X", shell.with_block(text, self.block))
        self.assertNotIn("OLD", shell.with_block(text, self.block))

    def test_remove_restores_original(self) -> None:
        original = "alias a=b\n"
        self.assertEqual(shell.without_block(shell.with_block(original, self.block)), original)

    def test_missing_trailing_newline(self) -> None:
        self.assertTrue(shell.with_block("a", self.block).startswith("a\n\n"))


class LegacyTest(unittest.TestCase):
    def test_comment_v1_lines(self) -> None:
        text = (
            'export COREPACK_HOME=/goinfre/u/corepack\n\n'
            "# 42space: npm global bin\n"
            'export PATH="/goinfre/u/42space/npm-global/bin:$PATH"\n\n'
            "# 42space: completion\n"
            'eval "$(42space --completion zsh)"\n'
            "alias x=y\n"
        )
        result = migration.comment_v1_lines(text)
        self.assertEqual(result.count(migration.MIGRATED), 4)
        self.assertIn("export COREPACK_HOME=/goinfre/u/corepack\n", result)
        self.assertIn("\nalias x=y\n", result)
        self.assertEqual(migration.comment_v1_lines(result), result)


if __name__ == "__main__":
    unittest.main()


class UiTest(unittest.TestCase):
    def test_pad_ignores_colour_codes(self) -> None:
        from space42.cli import ui

        self.assertEqual(ui.pad("\033[32mok\033[0m", 5), "\033[32mok\033[0m   ")
        self.assertEqual(ui.pad("toolong", 3), "toolong")

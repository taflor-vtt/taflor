"""``scripts/api_surface.py``: the API surface diff and its rules (§13.4, G8)."""

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "api_surface.py"
spec = importlib.util.spec_from_file_location("api_surface", SCRIPT)
api_surface = importlib.util.module_from_spec(spec)
sys.modules["api_surface"] = api_surface
spec.loader.exec_module(api_surface)


def param(name, kind="POSITIONAL_OR_KEYWORD", default=False, text=None):
    return [name, kind, default, text or name]


def function(*params, returns=""):
    text = f"def f({', '.join(p[3] for p in params)}){returns}"
    return {"text": text, "params": list(params)}


def schema(value):
    return {"text": api_surface.canonical(value)}


def surface(release="1.0.0", product=None, plugin="1.0.0", server="1.0.0", **parts):
    return {
        "release": release,
        "versions": {"product": product or release, "plugin": plugin, "server": server},
        "surface": {
            part: parts.get(part.replace("-", "_"), {})
            for part in api_surface.INTERFACES
        },
    }


class ParamsTests(unittest.TestCase):
    def compatible(self, old, new):
        return api_surface.params_compatible(old, new)

    def test_a_new_parameter_with_a_default_or_a_catch_all_adds(self):
        old = [param("table"), param("user")]
        self.assertTrue(
            self.compatible(old, [*old, param("note", default=True, text="note=None")])
        )
        self.assertTrue(
            self.compatible(
                old, [*old, param("options", "KEYWORD_ONLY", True, "*, options=None")]
            )
        )
        self.assertTrue(
            self.compatible(
                old, [*old, param("kwargs", "VAR_KEYWORD", text="**kwargs")]
            )
        )

    def test_a_keyword_only_parameter_may_become_positional_or_keyword(self):
        old = [param("table"), param("strict", "KEYWORD_ONLY", True, "strict=False")]
        new = [param("table"), param("strict", default=True, text="strict=False")]
        self.assertTrue(self.compatible(old, new))

    def test_what_breaks_a_call(self):
        old = [
            param("table"),
            param("user"),
            param("kind", default=True, text="kind='note'"),
        ]
        cases = {
            "a new required parameter": [*old, param("values")],
            "a parameter removed": old[:2],
            "a parameter renamed": [old[0], param("member"), old[2]],
            "positional parameters reordered": [old[1], old[0], old[2]],
            "a default changed": [
                *old[:2],
                param("kind", default=True, text="kind='image'"),
            ],
            "a default dropped": [*old[:2], param("kind")],
            "an annotation changed": [param("table", text="table: int"), *old[1:]],
            "positional or keyword made keyword-only": [
                old[0],
                param("user", "KEYWORD_ONLY", text="*, user"),
                old[2],
            ],
        }
        for case, new in cases.items():
            with self.subTest(case):
                self.assertFalse(self.compatible(old, new))

    def test_without_a_signature_nothing_is_compatible(self):
        self.assertFalse(self.compatible(None, [param("a")]))


class JsonExtendsTests(unittest.TestCase):
    OLD = {
        "type": "object",
        "required": ["type"],
        "properties": {"type": {"enum": ["a", "b"]}, "x": {"type": "number"}},
        "allOf": [
            {
                "if": {"properties": {"type": {"const": "a"}}},
                "then": {"required": ["x"]},
            }
        ],
    }

    def extends(self, change):
        new = json.loads(json.dumps(self.OLD))
        change(new)
        return api_surface.json_extends(self.OLD, new)

    def test_additions(self):
        additions = {
            "a new property": lambda s: s["properties"].update(y={"type": "string"}),
            "a new enum value": lambda s: s["properties"]["type"]["enum"].append("c"),
            "a new if/then branch": lambda s: s["allOf"].append(
                {
                    "if": {"properties": {"type": {"const": "b"}}},
                    "then": {"required": ["y"]},
                }
            ),
            "nothing": lambda s: None,
        }
        for case, change in additions.items():
            with self.subTest(case):
                self.assertTrue(self.extends(change))

    def test_breaks(self):
        breaks = {
            "a new required field": lambda s: s["required"].append("x"),
            "a required field dropped": lambda s: s["required"].clear(),
            "an enum value removed": lambda s: s["properties"]["type"]["enum"].remove(
                "b"
            ),
            "a property removed": lambda s: s["properties"].pop("x"),
            "a property's type changed": lambda s: s["properties"]["x"].update(
                type="string"
            ),
            "a new constraint": lambda s: s["properties"]["x"].update(maximum=10),
            "a new top-level keyword": lambda s: s.update(additionalProperties=False),
            "a new branch for an old condition": lambda s: s["allOf"].append(
                {
                    "if": {"properties": {"type": {"const": "a"}}},
                    "then": {"required": ["y"]},
                }
            ),
            "a new branch that is no if/then": lambda s: s["allOf"].append(
                {"required": ["x"]}
            ),
            "a branch removed": lambda s: s["allOf"].clear(),
        }
        for case, change in breaks.items():
            with self.subTest(case):
                self.assertFalse(self.extends(change))

    def test_a_property_named_like_a_keyword_is_a_property(self):
        old = {"properties": {"properties": {"type": "object"}}}
        new = {"properties": {"properties": {"type": "object", "minProperties": 1}}}
        self.assertFalse(api_surface.json_extends(old, new))


class SuccessorTests(unittest.TestCase):
    def test_a_later_version_of_the_same_schema(self):
        paths = {"content/v2/trails.json", "manifest/v3.json", "protocol/v4/state.json"}
        self.assertTrue(api_surface.schema_successor("content/v1/trails.json", paths))
        self.assertTrue(api_surface.schema_successor("manifest/v2.json", paths))
        self.assertTrue(api_surface.schema_successor("protocol/v3/state.json", paths))
        self.assertFalse(api_surface.schema_successor("content/v1/skins.json", paths))
        self.assertFalse(api_surface.schema_successor("content/v3/trails.json", paths))
        self.assertFalse(api_surface.schema_successor("common.json", paths))


class ChangesTests(unittest.TestCase):
    def kinds(self, base, current, reviewed=()):
        return {
            f"{c['part']}:{c['key']}": (c["what"], c["effect"], c["experimental"])
            for c in api_surface.changes(base, current, reviewed)
        }

    def test_what_changed_and_what_it_means(self):
        old_fn = function(param("table"))
        base = surface(
            server_api={
                "create_object": old_fn,
                "delete_object": function(param("obj")),
                "SourceRef": {"text": "class SourceRef()", "params": None},
            },
            plugin_api={
                "Emitter": {"text": "class Emitter {}", "experimental": False},
                "effects.draw": {"text": "function draw(): void", "experimental": True},
            },
            schemas={"protocol/v3/state.json": schema({"properties": {"a": {}}})},
        )
        current = surface(
            server_api={
                "create_object": function(
                    param("table"), param("z", default=True, text="z=1")
                ),
                "update_object": function(param("obj")),
                "SourceRef": {"text": "class SourceRef()", "params": None},
                "SourceRef.label": {
                    "text": "label: str",
                    "params": [["label", "FIELD", False, "str"]],
                },
            },
            plugin_api={
                "Emitter": {
                    "text": "class Emitter { on(): void }",
                    "experimental": False,
                },
                "effects.draw": {
                    "text": "function draw(x: number): void",
                    "experimental": True,
                },
                "kinds.path": {"text": "const path: Kind", "experimental": True},
            },
            schemas={
                "protocol/v3/state.json": schema({"properties": {"a": {}, "b": {}}})
            },
        )
        self.assertEqual(
            self.kinds(base, current),
            {
                "server-api:create_object": ("changed", "addition", False),
                "server-api:delete_object": ("removed", "break", False),
                "server-api:update_object": ("added", "addition", False),
                "server-api:SourceRef.label": ("added", "break", False),
                "plugin-api:Emitter": ("changed", "break", False),
                "plugin-api:effects.draw": ("changed", "break", True),
                "plugin-api:kinds.path": ("added", "addition", True),
                "schemas:protocol/v3/state.json": ("changed", "addition", False),
            },
        )

    def test_a_new_interface_version_is_no_change(self):
        # The versions are compared on their own: raising API_VERSION breaks nothing.
        base = surface(
            server_api={
                "API_VERSION": {"text": "API_VERSION = '1.0.0'", "params": None}
            },
            plugin_api={
                "API_VERSION": {
                    "text": 'export const API_VERSION: "1.0.0";',
                    "experimental": True,
                }
            },
        )
        current = surface(
            server="1.1.0",
            plugin="1.1.0",
            server_api={
                "API_VERSION": {"text": "API_VERSION = '1.1.0'", "params": None}
            },
            plugin_api={
                "API_VERSION": {
                    "text": 'export const API_VERSION: "1.1.0";',
                    "experimental": True,
                }
            },
        )
        self.assertEqual(api_surface.changes(base, current), [])

    def test_a_stable_name_that_turns_experimental_is_checked(self):
        base = surface(plugin_api={"cssId": {"text": "a", "experimental": False}})
        current = surface(plugin_api={"cssId": {"text": "b", "experimental": True}})
        self.assertEqual(
            self.kinds(base, current)["plugin-api:cssId"], ("changed", "break", False)
        )

    def test_a_reviewed_change_counts_as_an_addition_until_it_changes_again(self):
        base = surface(plugin_api={"Emitter": {"text": "a", "experimental": False}})
        current = surface(plugin_api={"Emitter": {"text": "b", "experimental": False}})
        [found] = api_surface.changes(base, current)
        reviewed = [
            {"entry": "plugin-api:Emitter", "digest": found["digest"], "reason": "r"}
        ]
        self.assertEqual(
            self.kinds(base, current, reviewed)["plugin-api:Emitter"][1], "addition"
        )
        again = surface(plugin_api={"Emitter": {"text": "c", "experimental": False}})
        self.assertEqual(
            self.kinds(base, again, reviewed)["plugin-api:Emitter"][1], "break"
        )

    def test_a_schema_with_a_successor_may_go(self):
        base = surface(schemas={"manifest/v2.json": schema({"a": 1})})
        current = surface(schemas={"manifest/v3.json": schema({"b": 1})})
        self.assertEqual(
            self.kinds(base, current),
            {
                "schemas:manifest/v2.json": ("removed", "addition", False),
                "schemas:manifest/v3.json": ("added", "addition", False),
            },
        )


class RulesTests(unittest.TestCase):
    def refused(self, current, changes, fragments=("added", "changed")):
        base = surface(release="1.2.0", plugin="1.4.0", server="1.1.0")
        return api_surface.problems(base, current, changes, set(fragments))

    def change(self, interface, effect, experimental=False, part=None, key="x"):
        part = (
            part
            or {"plugin": "plugin-api", "server": "server-api", "schemas": "schemas"}[
                interface
            ]
        )
        return {
            "part": part,
            "interface": interface,
            "key": key,
            "what": "changed",
            "effect": effect,
            "experimental": experimental,
            "digest": "d",
        }

    def test_additions_need_a_new_minor_of_their_interface(self):
        addition = [self.change("plugin", "addition")]
        self.assertEqual(
            self.refused(
                surface(release=None, product="1.3.0.dev0", plugin="1.5.0"), addition
            ),
            [],
        )
        [problem] = self.refused(
            surface(release=None, product="1.3.0.dev0", plugin="1.4.0"), addition
        )
        self.assertIn("plugin API", problem)
        self.assertIn("new MINOR", problem)

    def test_a_break_needs_a_major_of_the_interface_and_of_taflor(self):
        brk = [self.change("server", "break")]
        ok = surface(release=None, product="2.0.0.dev0", server="2.0.0")
        self.assertEqual(self.refused(ok, brk), [])
        minor_only = self.refused(
            surface(release=None, product="1.3.0.dev0", server="2.0.0"), brk
        )
        self.assertEqual(len(minor_only), 1)
        self.assertIn("MAJOR release of Taflor", minor_only[0])
        both = self.refused(
            surface(release=None, product="1.3.0.dev0", server="1.2.0"), brk
        )
        self.assertEqual(len(both), 2)

    def test_a_patch_release_changes_no_interface(self):
        problems = self.refused(
            surface(release=None, product="1.2.1.dev0", plugin="1.5.0"),
            [self.change("plugin", "addition")],
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("PATCH", problems[0])

    def test_a_published_schema_doesnt_break(self):
        problems = self.refused(
            surface(release=None, product="2.0.0.dev0"),
            [self.change("schemas", "break", key="dice/v1.json")],
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("dice/v1.json", problems[0])

    def test_changes_need_their_changelog_fragment(self):
        current = surface(release=None, product="2.0.0.dev0", plugin="2.0.0")
        addition = [self.change("plugin", "addition")]
        brk = [self.change("plugin", "break")]
        self.assertIn(
            "`added`", self.refused(current, addition, fragments=("fixed",))[0]
        )
        self.assertIn(
            "`removed` or `changed`",
            self.refused(current, brk, fragments=("added",))[0],
        )
        self.assertEqual(self.refused(current, brk, fragments=("removed",)), [])

    def test_experimental_changes_are_reported_only(self):
        current = surface(release=None, product="1.2.1.dev0")
        self.assertEqual(
            self.refused(
                current, [self.change("plugin", "break", experimental=True)], ()
            ),
            [],
        )

    def test_the_rules_hold_from_one_point_oh(self):
        self.assertFalse(api_surface.enforced(surface(release="0.12.2")))
        self.assertTrue(api_surface.enforced(surface(release="1.0.0")))


class CommandTests(unittest.TestCase):
    def test_fragment_types(self):
        root = Path(tempfile.mkdtemp(prefix="taflor-surface-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / "changes").mkdir()
        for name in ("README.md", "+a.added.md", "12.removed.md", "+b.fixed.md"):
            (root / "changes" / name).write_text("x")
        self.assertEqual(
            api_surface.fragment_types(root), {"added", "removed", "fixed"}
        )

    def test_the_reviewed_file_needs_a_reason(self):
        folder = Path(tempfile.mkdtemp(prefix="taflor-surface-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = folder / "reviewed.toml"
        path.write_text(
            api_surface.REVIEWED_HEADER + '[[reviewed]]\nentry = "a"\ndigest = "b"\n'
        )
        with self.assertRaises(SystemExit):
            api_surface.read_reviewed(path)
        path.write_text(api_surface.REVIEWED_HEADER)
        self.assertEqual(api_surface.read_reviewed(path), [])

    def test_the_committed_baseline_is_a_release(self):
        base = json.loads(api_surface.BASELINE.read_text())
        self.assertRegex(base["release"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(base["versions"]["product"], base["release"])
        self.assertEqual(set(base["surface"]), set(api_surface.INTERFACES))


if __name__ == "__main__":
    unittest.main()

"""The checks of a system plugin's parts at install (``validate.system_problems``, SPEC
§5.5, §7.3, §8.2), and the refusal of document types in a bundled plugin."""

import json
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from taflor_server import bundled
from taflor_server.installs import validate
from taflor_server.installs.tests.archives import plugin
from taflor_server.installs.validate import InvalidPlugin

HERO = {
    "type": "object",
    "properties": {
        "hp": {"type": "object", "properties": {"value": {"type": "integer"}}},
        "dex": {"type": "integer"},
        "look": {"type": "string", "x-taflor-limited": True},
    },
}


def system(types=None, schema=HERO, **fields):
    types = types or {
        "actor": {"hero": {"schema": "schemas/hero.json", "schemaVersion": 1}}
    }
    fields.setdefault("kind", "system")
    fields.setdefault("api", "^1.0")
    return plugin(
        {"schemas/hero.json": schema}, id="saga", version="1.0.0", types=types, **fields
    )


def hero(schema_version=1, token=None):
    declared = {"schema": "schemas/hero.json", "schemaVersion": schema_version}
    if token:
        declared["token"] = token
    return {"actor": {"hero": declared}}


def migration(to, steps=()):
    return {"type": "actor", "subtype": "hero", "to": to, "steps": list(steps)}


def clock(schema_version=1, **fields):
    files = plugin(
        {"s.json": {"type": "object"}},
        id="clock",
        version="1.0.0",
        kind="client",
        api="^1.0",
        entry="main.js",
        types={
            "plugin-state": {
                "clock": {"schema": "s.json", "schemaVersion": schema_version}
            }
        },
        **fields,
    )
    files["main.js"] = b"export default {};"
    return files


def clock_migration(to, steps=()):
    return {"type": "plugin-state", "subtype": "clock", "to": to, "steps": list(steps)}


class SystemProblemsTest(SimpleTestCase):
    def refused(self, files, *fragments):
        with self.assertRaises(InvalidPlugin) as caught:
            validate.check(files)
        text = "\n".join(caught.exception.errors)
        for fragment in fragments:
            self.assertIn(fragment, text)
        return text

    def test_a_good_system_passes(self):
        files = system(
            hero(
                3,
                token={
                    "health": {"value": "/hp/value", "max": "/hp/value"},
                    "initiative": "1d20+@{/dex}",
                },
            ),
            migrations=[migration(2, [{"op": "delete", "path": "/old"}]), migration(3)],
        )
        self.assertEqual(validate.check(files).kind, "system")

    def test_only_a_system_declares_types_dice_migrations_and_extends(self):
        files = system(
            kind="client",
            migrations=[migration(2)],
            extends={"id": "base", "version": "^1"},
        )
        self.refused(
            files,
            "'dice' and 'extends' are for kind system only",
            "a client plugin's are for its 'plugin-state' documents only",
            "a client plugin may declare only 'plugin-state' types",
        )
        self.assertEqual(validate.check(clock()).kind, "client")

    def test_a_client_plugin_migrates_its_plugin_state(self):
        steps = [{"op": "rename", "path": "/tick", "name": "ticks"}]
        files = clock(2, migrations=[clock_migration(2, steps)])
        self.assertEqual(validate.check(files).kind, "client")
        self.refused(
            clock(2),
            "plugin-state/clock is at schema version 2, but no entry leads to 2",
        )
        self.refused(
            plugin(
                {"s.json": {"type": "object"}},
                id="dice-tray",
                version="1.0.0",
                kind="skin",
                migrations=[clock_migration(2)],
            ),
            "'migrations' are for kind system and client",
        )

    def test_the_schema_is_a_file_within_the_limits(self):
        self.refused(
            system({"actor": {"hero": {"schema": "nowhere.json", "schemaVersion": 1}}}),
            "'nowhere.json' is no file of the plugin",
        )
        self.refused(
            system(schema={"type": "object", "$ref": "http://x/y"}), "schemas/hero.json"
        )
        huge = {
            "type": "object",
            "properties": {f"p{i}": {"type": "string"} for i in range(10_000)},
        }
        self.refused(system(schema=huge), "schemas/hero.json")

    def test_token_pointers_name_places_of_the_schema(self):
        self.refused(
            system(
                hero(
                    token={
                        "health": {"value": "/hp/value", "max": "/hp/max"},
                        "initiative": "1d20+@{/agility}",
                    }
                )
            ),
            "token.health.max in table-plugin.json: '/hp/max'",
            "token.initiative in table-plugin.json: '/agility'",
        )

    def test_initial_data_fits_the_schema(self):
        def with_initial(initial):
            types = hero()
            types["actor"]["hero"]["initialData"] = initial
            types["actor"]["hero"]["title"] = {"en": "Hero", "de": "Held"}
            return system(types)

        validate.check(with_initial({"dex": 2, "hp": {"value": 5}}))
        self.refused(
            with_initial({"dex": "quick"}),
            "types.actor.hero.initialData in table-plugin.json",
            "/dex",
        )
        # A key the schema requires names its path, also inside an object.
        required = {
            "type": "object",
            "properties": {"hp": {"type": "object", "required": ["max"]}},
            "required": ["notes"],
        }
        types = hero()
        types["actor"]["hero"]["initialData"] = {"hp": {"max": 5}}
        self.refused(
            system(types, schema=required),
            "initialData in table-plugin.json: it lacks /notes, which the schema requires",
        )
        types["actor"]["hero"]["initialData"] = {"hp": {"value": 5}, "notes": ""}
        self.refused(
            system(types, schema=required),
            "it lacks /hp/max, which the schema requires",
        )

    def test_migrations_one_per_version_in_order(self):
        text = self.refused(
            system(hero(4), migrations=[migration(3), migration(2), migration(5)]),
            "migrations[0]",
            "it leads past schema version 4",
            "no entry leads to 4",
        )
        self.assertIn("one entry per version, in order", text)
        self.refused(
            system(hero(2), migrations=[]),
            "actor/hero is at schema version 2, but no entry leads to 2",
        )
        self.refused(
            system(
                hero(2),
                migrations=[
                    migration(2),
                    {"type": "actor", "subtype": "villain", "to": 2, "steps": []},
                ],
            ),
            "actor/villain is no declared type",
        )


class BundledTypesTest(SimpleTestCase):
    def test_a_bundled_plugin_declares_no_types(self):
        manifest = json.loads(system()["table-plugin.json"])
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "saga"
            (folder / "schemas").mkdir(parents=True)
            (folder / "table-plugin.json").write_text(json.dumps(manifest))
            (folder / "schemas" / "hero.json").write_text(json.dumps(HERO))
            with self.assertRaises(bundled.BundledPluginError) as raised:
                bundled.discover(Path(directory))
        self.assertIn(
            "types: a bundled plugin declares no document types", str(raised.exception)
        )

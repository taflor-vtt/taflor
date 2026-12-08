"""What a new document starts with (SPEC §5.5): the subtype's ``initialData``, else the
schema's defaults, under the data its creator sends; and the subtypes a role may create
(``schemas.creatable``, the table's "New …" entries)."""

import copy

from django.test import SimpleTestCase

from taflor_server.documents import schemas
from taflor_server.documents.errors import DOC_INVALID
from taflor_server.documents.tests.helpers import (
    CLOCKS,
    GM,
    PBTA,
    PLAYER,
    VIEWER,
    DocumentTestCase,
    character,
    member,
    write_plugin,
)
from taflor_server.locks import Lock

PET = {
    "type": "object",
    "required": ["name", "loyalty"],
    "$defs": {"level": {"type": "integer", "default": 1}},
    "properties": {
        "name": {"type": "string", "default": "Rex"},
        "loyalty": {"$ref": "#/$defs/level"},
        "senses": {
            "type": "object",
            "properties": {
                "smell": {"type": "integer", "default": 3},
                "sight": {"type": "integer"},
            },
        },
        "tricks": {"type": "array"},
    },
}


class SchemaDefaultsTest(SimpleTestCase):
    def test_defaults_of_properties_nested_and_referenced(self):
        self.assertEqual(
            schemas.schema_defaults(PET),
            {"name": "Rex", "loyalty": 1, "senses": {"smell": 3}},
        )

    def test_the_roots_default_and_nothing(self):
        self.assertEqual(
            schemas.schema_defaults({"type": "object", "default": {"a": 1}}), {"a": 1}
        )
        self.assertEqual(schemas.schema_defaults({"type": "object"}), {})
        self.assertEqual(schemas.schema_defaults({"$ref": "#/nowhere"}), {})
        # A reference to itself ends.
        looped = {"$defs": {"me": {"$ref": "#/$defs/me"}}, "$ref": "#/$defs/me"}
        self.assertEqual(schemas.schema_defaults(looped), {})


class StartingDataTest(DocumentTestCase):
    def declare(self, **character_fields):
        """``pbta`` with ``character_fields`` on its character subtype and a ``pet``."""
        manifest = copy.deepcopy(PBTA)
        manifest["types"]["actor"]["character"].update(character_fields)
        manifest["types"]["actor"]["pet"] = {
            "schema": "schemas/pet.json",
            "schemaVersion": 1,
            "playerCreatable": True,
            "title": {"en": "Pet", "de": "Tier"},
        }
        folder = write_plugin(self.root, manifest, {"schemas/pet.json": PET})
        self.locks[self.game.pk] = Lock(
            members=[member(manifest, folder), member(CLOCKS, self.folders["clocks"])],
            game_pk=self.game.pk,
        )
        schemas.forget()

    def test_initial_data_under_what_the_creator_sends(self):
        self.declare(initialData=character(look="grim", harm=1))
        document = self.create(self.alice, PLAYER, data={"harm": 3, "notes": "x"})
        self.assertEqual(
            document.data,
            {**character(look="grim"), "harm": 3, "notes": "x"},
        )
        # Its own copy: the next one starts from the manifest's again.
        document.data["stats"]["cool"] = 3
        again = self.create(self.alice, PLAYER, data={})
        self.assertEqual(again.data["stats"]["cool"], 1)

    def test_the_schemas_defaults_without_initial_data(self):
        self.declare()
        document = self.create(subtype="pet", data={})
        self.assertEqual(
            document.data, {"name": "Rex", "loyalty": 1, "senses": {"smell": 3}}
        )

    def test_starting_data_that_doesnt_fit_names_the_system(self):
        self.declare(initialData={"harm": 99})
        refused = self.assertRefused(DOC_INVALID, self.create, data={})
        self.assertIn("starting data of actor/character in pbta", str(refused))
        refused = self.assertRefused(
            DOC_INVALID, self.create, data={"stats": character()["stats"]}
        )
        self.assertIn("starting data of actor/character in pbta", str(refused))
        self.assertEqual(refused.fields["path"], "/data/harm")
        # A value the creator sent is theirs.
        self.declare(initialData=character())
        refused = self.assertRefused(DOC_INVALID, self.create, data={"harm": 99})
        self.assertNotIn("starting data", str(refused))

    def test_without_initial_data_or_defaults_a_create_names_the_system(self):
        # The character schema has no defaults: an empty create misses what it requires.
        refused = self.assertRefused(DOC_INVALID, self.create, data={})
        self.assertIn("in pbta", str(refused))

    def test_who_may_create_what(self):
        self.declare()
        lock = self.locks[self.game.pk]

        def names(role):
            return [
                (entry.type, entry.subtype)
                for entry in schemas.creatable(self.game, lock, role)
            ]

        self.assertEqual(
            names(GM),
            [
                ("actor", "character"),
                ("actor", "npc"),
                ("actor", "pet"),
                ("item", "move"),
            ],
        )
        self.assertEqual(names(PLAYER), [("actor", "character"), ("actor", "pet")])
        self.assertEqual(names(VIEWER), [])
        self.assertEqual(names(None), [])
        pet = schemas.creatable(self.game, lock, PLAYER)[1]
        self.assertEqual(pet.title, {"en": "Pet", "de": "Tier"})
        # A game without its system's plugin creates nothing.
        self.assertEqual(
            schemas.creatable(self.other_game, self.locks[self.other_game.pk], GM), []
        )

    def test_the_page_lists_them(self):
        from taflor_server.views import doc_creatable

        self.declare()
        self.assertEqual(
            doc_creatable(self.game, self.locks[self.game.pk], PLAYER),
            [
                {"system": "pbta", "type": "actor", "subtype": "character"},
                {
                    "system": "pbta",
                    "type": "actor",
                    "subtype": "pet",
                    "title": {"en": "Pet", "de": "Tier"},
                },
            ],
        )


class ExampleSystemTest(DocumentTestCase):
    """The PbtA example system of the systems guide (docs/examples/plugins/pbta-system): a
    player creates a character, as the Add menu's "New Character" does (doc.create with no
    data), and gets the manifest's starting data."""

    def test_a_player_creates_a_character(self):
        import json
        from pathlib import Path

        from taflor_server.documents import store
        from taflor_server.models import Game
        from taflor_server.views import doc_creatable

        folder = (
            Path(__file__).resolve().parents[4]
            / "docs"
            / "examples"
            / "plugins"
            / "pbta-system"
        )
        manifest = json.loads((folder / "table-plugin.json").read_text())
        Game.objects.filter(pk=self.game.pk).update(system="pbta-system")
        self.game.refresh_from_db()
        self.locks[self.game.pk] = Lock(
            members=[member(manifest, folder)], game_pk=self.game.pk
        )
        self.assertEqual(
            doc_creatable(self.game, self.locks[self.game.pk], PLAYER),
            [
                {
                    "system": "pbta-system",
                    "type": "actor",
                    "subtype": "character",
                    "title": {"en": "Character", "de": "Charakter"},
                }
            ],
        )
        document = store.create(
            self.game,
            self.alice,
            PLAYER,
            system="pbta-system",
            type="actor",
            subtype="character",
            name="Character (new)",
            data={},
        )
        self.assertEqual(document.owner_id, self.alice.pk)
        self.assertEqual(
            document.data,
            {
                "stats": {"cool": 0, "hard": 0, "hot": 0, "sharp": 0},
                "harm": {"left": 6, "max": 6},
            },
        )

"""The core data model without game models (SPEC §5.1, §5.2, §5.4)."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import translation

from taflor_server.host import DataKeyPolicy, SourceRef
from taflor_server.models import Game, Table, TableObject, TableProp
from taflor_server.testing.fixtures import make_game, make_object, make_table, make_user

FAKE_HOST = "taflor_server.testing.fakehost.FakeHost"
FOE = SourceRef("fake", "foe", "7")

#: The database tables of the app: the ones PhaseSix's migration 0034 left,
#: minus ``table_tableprop_extensions`` (props no longer belong to rules
#: extensions), plus ``table_game``, the install records of SPEC §10.2 and §11.1 and the
#: document store of §5.5.
TABLES = {
    "table_auditentry",
    "table_extensionrecord",
    "table_combat",
    "table_combatant",
    "table_document",
    "table_documentaccess",
    "table_documentmigration",
    "table_game",
    "table_gameimportjob",
    "table_plugininstalljob",
    "table_pluginrecord",
    "table_cataloguestate",
    "table_removedpluginversion",
    "table_rollrecord",
    "table_savedview",
    "table_table",
    "table_tableobject",
    "table_tableobject_controlled_by",
    "table_tableprop",
    "table_userprefs",
}


class SchemaTests(TestCase):
    def test_table_names(self):
        from django.apps import apps

        names = {
            model._meta.db_table for model in apps.get_app_config("table").get_models()
        }
        self.assertEqual(names, TABLES)

    def test_no_foreign_key_leaves_the_app(self):
        """Game content is never referenced from core models (§5.1); only
        users are. A host's own links to the core (the stand-in's
        ``ScopeLink``, ``TokenLink``) are reverse relations and don't count."""
        from django.apps import apps
        from django.conf import settings

        allowed = {"table", settings.AUTH_USER_MODEL.split(".")[0]}
        for model in apps.get_app_config("table").get_models():
            for field in model._meta.get_fields():
                if field.auto_created and not field.concrete:
                    continue
                if field.is_relation and field.related_model is not None:
                    with self.subTest(model=model.__name__, field=field.name):
                        self.assertIn(field.related_model._meta.app_label, allowed)


class GameTests(TestCase):
    def test_key_is_unique(self):
        make_game(key="ruins")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Game.objects.create(key="ruins", name="Again")

    def test_system_is_a_plugin_id(self):
        game = Game(key="g", name="G", system="Not A Plugin")
        with self.assertRaises(ValidationError):
            game.full_clean()
        game.system = "pbta"
        game.full_clean()

    def test_table_needs_a_game(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Table.objects.create(name="Lost")

    def test_deleting_the_game_deletes_its_tables(self):
        fixture = make_table(objects=[{"kind": "image"}])
        fixture.game.delete()
        self.assertFalse(Table.objects.exists())
        self.assertFalse(TableObject.objects.exists())


@override_settings(TABLE_HOST=FAKE_HOST)
class TableObjectTests(TestCase):
    def setUp(self):
        self.table = make_table().table

    def test_kind_is_an_open_string(self):
        kind = f"{'a' * 32}.{'b' * 32}"
        obj = make_object(self.table, kind=kind)
        obj.full_clean()
        obj.refresh_from_db()
        self.assertEqual(obj.kind, kind)
        obj.kind = "x" * 81
        with self.assertRaises(ValidationError):
            obj.full_clean()

    def test_source_must_be_a_reference(self):
        # Exactly provider, kind and id, each a non-empty string.
        for source in (
            {"provider": "fake"},
            {"provider": "fake", "kind": "foe"},
            {"provider": "fake", "kind": "foe", "id": 7},
            {"provider": "fake", "kind": "foe", "id": ""},
            {"provider": "fake", "kind": None, "id": "7"},
            {"provider": "fake", "kind": "foe", "id": "7", "extra": "x"},
            ["fake", "foe", "7"],
            "fake:foe:7",
            7,
        ):
            with (
                self.subTest(source=source),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                TableObject.objects.create(
                    table=self.table, kind="token", source=source
                )
        make_object(self.table, kind="token", source=None)
        obj = make_object(self.table, kind="token", source=FOE)
        obj.refresh_from_db()
        self.assertEqual(obj.source, FOE.as_dict())
        self.assertEqual(obj.source_ref, FOE)

    def test_source_ref_setter(self):
        obj = make_object(self.table, kind="token")
        self.assertIsNone(obj.source_ref)
        obj.source_ref = FOE
        self.assertEqual(obj.source, {"provider": "fake", "kind": "foe", "id": "7"})
        obj.source_ref = None
        self.assertIsNone(obj.source)

    def test_with_source(self):
        token = make_object(self.table, kind="token", source=FOE)
        make_object(self.table, kind="token", source=SourceRef("fake", "foe", "8"))
        make_object(self.table, kind="token")
        self.assertEqual(list(TableObject.objects.with_source(FOE)), [token])

    def test_controlled_by(self):
        ann, bob = make_user("ann"), make_user("bob")
        obj = make_object(self.table, kind="token", controlled_by=[ann])
        self.assertTrue(obj.is_controlled_by(ann))
        self.assertFalse(obj.is_controlled_by(bob))
        obj.controlled_by.add(bob)
        self.assertEqual(obj.controller_ids(), sorted([ann.pk, bob.pk]))
        self.assertEqual(list(ann.controlled_table_objects.all()), [obj])

    def test_as_dict_is_version_2(self):
        obj = make_object(
            self.table,
            kind="token",
            name="Mira",
            source=FOE,
            data={"health": {"value": 3, "max": 5}},
        )
        owner = {"user_ids": [5], "frame_user_id": 5}
        shape = obj.as_dict(
            for_gm=True,
            owner=owner,
            meta={"fake": {"note": 1}},
            url="/portrait.webp",
        )
        for v1 in (
            "character_id",
            "foe_id",
            "character_foe_id",
            "character_vehicle_id",
            "owner_character_id",
            "plot_item",
        ):
            self.assertNotIn(v1, shape)
        self.assertEqual(shape["source"], FOE.as_dict())
        self.assertEqual(shape["owner"], owner)
        self.assertEqual(shape["meta"], {"fake": {"note": 1}})
        self.assertEqual(shape["url"], "/portrait.webp")
        self.assertEqual(shape["data"], {"health": {"value": 3, "max": 5}})
        self.assertEqual(make_object(self.table).as_dict()["meta"], {})

    def test_policies_shape_players_data(self):
        policies = [
            DataKeyPolicy(
                "token",
                "protection_used",
                writable_by="server",
                visible_to="gm",
                when={"source.kind": "foe"},
            ),
            DataKeyPolicy("token", "conditions", hidden_by="hide_conditions"),
            DataKeyPolicy(
                "token", "hide_conditions", writable_by="gm", visible_to="gm"
            ),
        ]
        data = {
            "health": 4,
            "protection_used": 2,
            "conditions": ["bleeding"],
            "hide_conditions": True,
        }
        foe = make_object(self.table, kind="token", source=FOE, data=dict(data))
        self.assertEqual(foe.as_dict(policies=policies)["data"], {"health": 4})
        self.assertEqual(foe.as_dict(True, policies=policies)["data"], data)
        pet = make_object(
            self.table,
            kind="token",
            source=SourceRef("fake", "pet", "1"),
            data={**data, "hide_conditions": False},
        )
        self.assertEqual(
            pet.as_dict(policies=policies)["data"],
            {"health": 4, "protection_used": 2, "conditions": ["bleeding"]},
        )


class TablePropTests(TestCase):
    def test_name_follows_the_language(self):
        prop = TableProp.objects.create(
            identifier="candle",
            names={"en": "Candle", "de": "Kerze"},
            procedural=TableProp.PROCEDURAL_CANDLE,
        )
        with translation.override("de"):
            self.assertEqual(prop.name, "Kerze")
        with translation.override("de-at"):
            self.assertEqual(prop.name, "Kerze")
        with translation.override("fr"):
            self.assertEqual(prop.name, "Candle")
        prop.names = {"de": "Kerze"}
        with translation.override("fr"):
            self.assertEqual(prop.name, "Kerze")
        prop.names = {}
        self.assertEqual(prop.name, "candle")

    def test_names_must_be_texts_per_language(self):
        prop = TableProp(
            identifier="lamp", names={"en": 3}, procedural=TableProp.PROCEDURAL_LAMP
        )
        with self.assertRaises(ValidationError):
            prop.full_clean()
        prop.names = {"en": "Lamp"}
        prop.full_clean()

    def test_model_file_or_procedural(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TableProp.objects.create(identifier="nothing", names={"en": "Nothing"})

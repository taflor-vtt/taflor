"""Migration 0016: props-basic's candle and lamp become 3D objects where none builds them."""

import importlib

from django.apps import apps
from django.test import TestCase

from taflor_server.models import TableProp

migration = importlib.import_module("taflor_server.migrations.0016_builtin_props")


class BuiltinPropsTests(TestCase):
    def run_it(self):
        migration.add_builtin_props(apps, None)

    def test_a_new_instance_gets_both_switched_on(self):
        self.run_it()
        props = {p.procedural: p for p in TableProp.objects.all()}
        self.assertEqual(sorted(props), ["props-basic:candle", "props-basic:lamp"])
        candle = props["props-basic:candle"]
        self.assertTrue(candle.is_active and candle.light_flicker)
        self.assertEqual(candle.names, {"en": "Candle", "de": "Kerze"})
        # They pass the model's own checks (a known builder, no file).
        for prop in props.values():
            prop.full_clean()

    def test_an_own_candle_stays_the_only_one(self):
        TableProp.objects.create(
            identifier="my-candle",
            names={"en": "Mine"},
            procedural="props-basic:candle",
        )
        self.run_it()
        self.assertEqual(
            TableProp.objects.filter(procedural="props-basic:candle").count(), 1
        )
        self.assertTrue(
            TableProp.objects.filter(procedural="props-basic:lamp").exists()
        )

    def test_a_taken_identifier_is_left_alone(self):
        TableProp.objects.create(
            identifier="table-lamp",
            names={"en": "Other"},
            procedural="props-basic:candle",
        )
        self.run_it()
        self.assertFalse(
            TableProp.objects.filter(procedural="props-basic:lamp").exists()
        )

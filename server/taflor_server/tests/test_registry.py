"""The server extensions' registries, part 1 (SPEC §9.3, ``api.registry``): object kinds,
object shapes, data-key policies, capabilities and document kinds. Each entry belongs to an
extension, only an active one registers, and a conflict fails the extension that registers
it. The test extension (``taflor_server.testing.extension``) registers one entry in each."""

from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from taflor_server import (
    api,
    capabilities,
    docs,
    extensions,
    locks,
    protocol,
    registry,
    shaping,
)
from taflor_server.host import DataKeyPolicy
from taflor_server.models import TableObject
from taflor_server.testing.extension.apps import COUNTER
from taflor_server.tests.utils import add_extension, create_table_world

SCHEMA = {"type": "object", "properties": {"segments": {"type": "integer"}}}


def lock_with(*plugins, game_pk=None):
    """A stand-in for a game's ``Lock`` with the plugins ``plugins``."""
    return SimpleNamespace(ids=lambda: plugins, kinds=lambda: {}, game_pk=game_pk)


class RegistrationTests(SimpleTestCase):
    def test_api_exports_the_registries(self):
        self.assertIn("registry", api.__all__)
        self.assertIs(api.registry, registry)
        for name in registry.__all__:
            with self.subTest(name=name):
                self.assertTrue(hasattr(registry, name))

    def test_an_inactive_extension_registers_nothing(self):
        add_extension(self, "pbta", status=extensions.INCOMPATIBLE)
        with self.assertLogs("taflor_server.registry", "INFO") as logs:
            found = registry.object_kinds.register(
                "pbta:clock", schema=SCHEMA, extension="pbta"
            )
        self.assertIsNone(found)
        self.assertNotIn("pbta:clock", registry.object_kinds.entries())
        self.assertIn("incompatible", logs.output[0])

    def test_an_unknown_extension_raises(self):
        with self.assertRaises(LookupError):
            registry.capabilities.register(
                capabilities.Capability("nobody.moves"), extension="nobody"
            )

    def test_a_conflict_fails_the_extension_and_takes_back_its_entries(self):
        first = add_extension(self, "pbta")
        second = add_extension(self, "pbta-extra", plugin="pbta")
        registry.object_kinds.register("pbta:clock", schema=SCHEMA, extension="pbta")
        registry.data_policies.register(
            DataKeyPolicy("token", "mood"), extension="pbta-extra"
        )
        with self.assertLogs("taflor_server.registry", "ERROR"):
            found = registry.object_kinds.register(
                "pbta:clock", schema=SCHEMA, extension="pbta-extra"
            )
        self.assertIsNone(found)
        self.assertEqual(
            (first.status, second.status), (extensions.ACTIVE, extensions.FAILED)
        )
        self.assertEqual(
            second.reasons, ["object_kinds: pbta:clock is registered by pbta already"]
        )
        self.assertEqual(registry.object_kinds.owner("pbta:clock"), "pbta")
        self.assertEqual(registry.data_policies.policies({"pbta-extra"}), ())
        # It registers nothing more.
        with self.assertLogs("taflor_server.registry", "INFO"):
            registry.object_shape.register(
                lambda obj, for_gm: {}, extension="pbta-extra"
            )
        self.assertNotIn("pbta-extra", registry.object_shape.entries())

    def refused(self, register, reason, extension="pbta", plugin=None, ext=None):
        """``register()`` fails ``extension`` (or ``ext``) with a reason that holds
        ``reason``."""
        if ext is None:
            ext = add_extension(self, extension, plugin=plugin)
        with self.assertLogs("taflor_server.registry", "ERROR"):
            self.assertIsNone(register())
        self.assertEqual(ext.status, extensions.FAILED)
        self.assertIn(reason, ext.reasons[0])

    def test_object_kinds_are_checked(self):
        cases = {
            "another id": (lambda: ("dnd:clock", {}, SCHEMA), "pbta:<name>"),
            "no colon": (lambda: ("clock", {}, SCHEMA), "no kind of its own"),
            "a bad name": (lambda: ("pbta:Clock", {}, SCHEMA), "no kind of its own"),
            "an unknown field": (
                lambda: ("pbta:clock", {"colour": 1}, SCHEMA),
                "colour",
            ),
            "a bad layer": (lambda: ("pbta:clock", {"layer": "sky"}, SCHEMA), "layer"),
            "dataSchema": (
                lambda: ("pbta:clock", {"dataSchema": "x.json"}, SCHEMA),
                "as schema",
            ),
            "a slow schema": (
                lambda: ("pbta:clock", {}, {"type": "string", "pattern": "(a+)+$"}),
                "its schema",
            ),
        }
        for name, (values, reason) in cases.items():
            with self.subTest(name):
                kind, spec, schema = values()
                self.refused(
                    lambda kind=kind, spec=spec, schema=schema: (
                        registry.object_kinds.register(
                            kind, spec, schema=schema, extension="pbta"
                        )
                    ),
                    reason,
                )
                self.doCleanups()

    def test_a_kind_of_the_extensions_plugin_is_its_own(self):
        add_extension(self, "pbta-server", plugin="pbta")
        spec = registry.object_kinds.register(
            "pbta:clock",
            {
                "layer": "tokens",
                "carriedByMaps": True,
                "playerFields": {"create": True},
            },
            schema=SCHEMA,
            extension="pbta-server",
        )
        self.assertEqual(
            (spec.kind, spec.plugin, spec.layer, spec.carried, spec.player_create),
            ("pbta:clock", "pbta", "tokens", "token", True),
        )

    def test_a_base_plugins_kind_stays_the_cores(self):
        self.refused(
            lambda: registry.object_kinds.register(
                "dice:die", schema=SCHEMA, extension="dice-rules"
            ),
            "a base plugin's kind",
            extension="dice-rules",
            plugin="dice",
        )

    def test_data_policies_are_checked(self):
        cases = {
            "a core key": (DataKeyPolicy("token", "shape"),),
            "ext": (DataKeyPolicy("token", "ext"),),
            "twice": (DataKeyPolicy("token", "mood"), DataKeyPolicy("token", "mood")),
            "no policy": ({"kind": "token", "key": "mood"},),
        }
        reasons = {
            "a core key": "registered by the core",
            "ext": "data.ext belongs to the plugins",
            "twice": "given twice",
            "no policy": "not a DataKeyPolicy",
        }
        for name, policies in cases.items():
            with self.subTest(name):
                self.refused(
                    lambda policies=policies: registry.data_policies.register(
                        *policies, extension="pbta"
                    ),
                    reasons[name],
                )
                self.doCleanups()

    def test_capabilities_join_the_catalogue(self):
        add_extension(self, "pbta")
        capability = capabilities.Capability("pbta.moves", gates=("x.pbta.move",))
        registry.capabilities.register(capability, extension="pbta")
        self.assertEqual(capabilities.for_message("x.pbta.move"), "pbta.moves")
        # A failed extension's capability leaves the catalogue again.
        registry.drop("pbta")
        self.assertNotIn(capability, capabilities.known())
        self.assertIsNone(capabilities.for_message("x.pbta.move"))
        self.assertIn(
            "test-extension.counting", {each.name for each in capabilities.known()}
        )

    def test_capabilities_are_checked(self):
        for name, reason in (
            ("moves", "no capability of its own"),
            ("dnd.moves", "pbta.<name>"),
            ("test-extension.counting", "no capability of its own"),
        ):
            with self.subTest(name):
                self.refused(
                    lambda name=name: registry.capabilities.register(
                        capabilities.Capability(name), extension="pbta"
                    ),
                    reason,
                )
                self.doCleanups()

    def test_doc_kinds_register_their_kind_and_creator(self):
        add_extension(self, "pbta")

        class ClockCreator(docs.Creator):
            kind = "pbta:clock"

        entry = docs.KindDoc("pbta:clock", "Clocks")
        registry.doc_kinds.register(entry, creator=ClockCreator, extension="pbta")
        self.assertIs(docs.kind_doc("pbta:clock"), entry)
        self.assertIsInstance(docs.creator("pbta:clock"), ClockCreator)
        registry.drop("pbta")
        self.assertIsNone(docs.kind_doc("pbta:clock"))
        self.assertIsNone(docs.creator("pbta:clock"))

    def test_doc_kinds_are_checked(self):
        class OtherCreator(docs.Creator):
            kind = "pbta:other"

        for name, (entry, creator, reason) in {
            "another id": (
                docs.KindDoc("dnd:clock", "Clocks"),
                None,
                "no kind of its own",
            ),
            "the core's": (
                docs.KindDoc("dice:die", "Dice"),
                None,
                "registered by the core",
            ),
            "a creator of another kind": (
                docs.KindDoc("pbta:clock", "Clocks"),
                OtherCreator,
                "no Creator of the kind",
            ),
        }.items():
            with self.subTest(name):
                self.refused(
                    lambda entry=entry, creator=creator: registry.doc_kinds.register(
                        entry, creator=creator, extension="pbta-dice"
                    ),
                    reason,
                    extension="pbta-dice",
                    plugin="dice" if name == "the core's" else "pbta",
                )
                self.doCleanups()

    def test_one_shape_per_extension(self):
        ext = add_extension(self, "pbta")
        registry.object_shape.register(lambda obj, for_gm: {}, extension="pbta")
        self.refused(
            lambda: registry.object_shape.register(
                lambda obj, for_gm: {}, extension="pbta"
            ),
            "pbta is registered by pbta already",
            ext=ext,
        )


class LoadTests(SimpleTestCase):
    """A failure a registry sets outlives the next ``load()``, and the core's ``ready`` doesn't
    load again: an extension listed before ``taflor_server`` in ``INSTALLED_APPS`` has its
    ``ready`` run first, and loads the descriptors through the registry it calls."""

    def setUp(self):
        self.addCleanup(extensions.load)
        self.addCleanup(registry.drop, "pbta-extra")
        failures = mock.patch.dict(extensions._later_failures)
        failures.start()
        self.addCleanup(failures.stop)

    def config(self, label, **descriptor):
        return SimpleNamespace(
            label=label,
            name=label,
            table_extension={
                "version": "1.0.0",
                "api": ">=1.0,<2",
                "protocol": [3],
                **descriptor,
            },
        )

    def test_a_registry_failure_outlives_a_new_load(self):
        configs = [
            self.config("pbta_table", id="pbta"),
            self.config("pbta_extra", id="pbta-extra", plugin="pbta"),
        ]
        extensions.load(configs)
        self.addCleanup(registry.drop, "pbta")
        registry.object_kinds.register("pbta:clock", schema=SCHEMA, extension="pbta")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.object_kinds.register(
                "pbta:clock", schema=SCHEMA, extension="pbta-extra"
            )
        with self.assertLogs("taflor_server.extensions", "WARNING"):
            loaded = extensions.load(configs)
        self.assertEqual(
            [(ext.id, ext.status) for ext in loaded],
            [("pbta", "active"), ("pbta-extra", "failed")],
        )
        self.assertEqual(
            loaded[1].reasons,
            ["object_kinds: pbta:clock is registered by pbta already"],
        )
        self.assertNotIn("pbta-extra", extensions.enabled(lock_with("pbta")))

    def test_the_cores_ready_keeps_what_is_loaded(self):
        from django.apps import apps

        before = extensions.all_extensions()
        with mock.patch.object(extensions, "load") as load:
            apps.get_app_config("table").ready()
        load.assert_not_called()
        self.assertEqual(
            [id(ext) for ext in extensions.all_extensions()],
            [id(ext) for ext in before],
        )


class EnabledTests(SimpleTestCase):
    def test_an_extension_of_a_plugin_counts_where_the_game_has_it(self):
        add_extension(self, "pbta", plugin="pbta")
        registry.object_kinds.register("pbta:clock", schema=SCHEMA, extension="pbta")
        self.assertIsNotNone(
            registry.object_kinds.spec("pbta:clock", lock_with("pbta"))
        )
        self.assertIsNone(registry.object_kinds.spec("pbta:clock", lock_with("dice")))
        # Without a game's lock, the bundled plugins stand in: pbta isn't one.
        self.assertIsNone(registry.object_kinds.spec("pbta:clock", None))
        with locks.using(lock_with("pbta")):
            self.assertEqual(protocol.kind_spec("pbta:clock").kind, "pbta:clock")
            self.assertIn("pbta:clock", protocol.kind_specs())
        with locks.using(lock_with()):
            self.assertIsNone(protocol.kind_spec("pbta:clock"))
            self.assertFalse(protocol.kind_available("pbta:clock"))
            self.assertFalse(protocol.kind_creatable("pbta:clock"))

    def test_api_extension_enabled_asks_for_a_tables_game(self):
        add_extension(self, "pbta", plugin="pbta")
        add_extension(self, "broken", status=extensions.INCOMPATIBLE)
        table = SimpleNamespace(game_id=7, game="game 7")
        with locks.using(lock_with("pbta", game_pk=7)):
            self.assertTrue(api.extension_enabled(table, "pbta"))
            self.assertTrue(api.extension_enabled(table, "test-extension"))
            self.assertFalse(api.extension_enabled(table, "broken"))
            self.assertFalse(api.extension_enabled(table, "nothing"))
        # Another game's lock is no answer: the table's own game's is resolved.
        with (
            locks.using(lock_with("pbta", game_pk=8)),
            mock.patch.object(locks, "resolve", return_value=lock_with()) as resolve,
        ):
            self.assertFalse(api.extension_enabled(table, "pbta"))
        resolve.assert_called_once_with("game 7")

    def test_the_test_extension_counts_everywhere(self):
        self.assertEqual(extensions.enabled_ids(lock_with()), {"test-extension"})
        with locks.using(lock_with()):
            self.assertTrue(protocol.kind_creatable(COUNTER))

    def test_failed_url_modules_take_the_entries_back(self):
        ext = add_extension(self, "pbta")
        ext.descriptor["urls"] = "no_such_module.urls"
        registry.object_kinds.register("pbta:clock", schema=SCHEMA, extension="pbta")
        with (
            mock.patch.object(extensions, "_extensions", [ext]),
            mock.patch.dict(extensions._later_failures),
            self.assertLogs("taflor_server.extensions", "ERROR"),
        ):
            extensions.url_patterns()
        self.assertNotIn("pbta:clock", registry.object_kinds.entries())


class CounterTests(TestCase):
    """The test extension's kind on a table: its defaults, its clean, its schema, its data
    policy and its shape."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def create(self, **values):
        return api.create_object(
            self.table, self.gm, COUNTER, {"x": 100, "y": 100, **values}
        )

    def test_a_counter_takes_its_kinds_rules(self):
        counter = self.create(data={"secret": "a trap"})
        self.assertEqual(
            (counter.layer, counter.width, counter.data),
            ("objects", 64, {"count": 0, "step": 1, "secret": "a trap"}),
        )
        api.update_object(self.table, counter.pk, {"data": {"step": 3, "count": 9}})
        with self.assertRaisesMessage(api.ProtocolError, "steps of 3"):
            api.update_object(self.table, counter.pk, {"data": {"count": 10}})
        with self.assertRaises(api.ProtocolError):
            api.update_object(self.table, counter.pk, {"data": {"count": 102}})
        with self.assertRaises(api.ProtocolError):
            api.update_object(self.table, counter.pk, {"width": 10, "layer": "map"})

    def test_its_clean_gets_only_data_that_matches_the_schema(self):
        # clean_counter computes ``count % step``: a text there would be a TypeError, an
        # internal error, before the schema check ran first.
        for data in ({"count": "ten"}, {"step": "3", "count": 9}, {"count": None}):
            with self.subTest(data=data):
                with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                    self.create(data=data)
        counter = self.create()
        for data in ({"count": "ten"}, {"step": "3", "count": 9}):
            with self.subTest(data=data):
                with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                    api.update_object(self.table, counter.pk, {"data": data})

    def test_data_its_clean_changes_is_checked_again(self):
        spec = registry.object_kinds.entries()[COUNTER]
        overflow = mock.patch.object(
            spec, "clean", lambda patch, obj: {**patch, "data": {"count": 1000}}
        )
        counter = self.create()
        with overflow:
            with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                self.create()
            with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                api.update_object(self.table, counter.pk, {"data": {"count": 1}})
        self.assertEqual(api.get_object(self.table, counter.pk).data["count"], 0)

    def test_data_its_clean_changes_in_place_is_checked_again(self):
        def in_place(patch, obj):
            patch["data"]["count"] = 1000
            return patch

        spec = registry.object_kinds.entries()[COUNTER]
        before = TableObject.objects.filter(table=self.table).count()
        with mock.patch.object(spec, "clean", in_place):
            with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                self.create(data={"count": 1})
        self.assertEqual(TableObject.objects.filter(table=self.table).count(), before)

    def test_a_nested_change_its_clean_makes_in_place_is_checked_again(self):
        # A kind with nested data, whose cleaner changes a value deep inside the patch.
        add_extension(self, "pbta")
        schema = {
            "type": "object",
            "properties": {
                "track": {
                    "type": "object",
                    "properties": {"mark": {"type": "integer"}},
                }
            },
        }

        def deep(patch, obj):
            if obj is not None:
                patch["data"]["track"]["mark"] = "bad"
            return patch

        registry.object_kinds.register(
            "pbta:track", schema=schema, clean=deep, extension="pbta"
        )
        track = api.create_object(
            self.table,
            self.gm,
            "pbta:track",
            {"x": 0, "y": 0, "data": {"track": {"mark": 1}}},
        )
        with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
            api.update_object(self.table, track.pk, {"data": {"track": {"mark": 2}}})
        self.assertEqual(
            api.get_object(self.table, track.pk).data["track"], {"mark": 1}
        )

    def test_its_shape_and_policy(self):
        counter = self.create(data={"count": 99, "secret": "a trap"})
        shaper = shaping.Shaper(self.table)
        for_gm = shaper.shape(counter, True)
        for_players = shaper.shape(counter, False)
        self.assertEqual(for_gm["meta"], {"test-extension": {"full": True}})
        self.assertEqual(for_gm["data"]["secret"], "a trap")
        self.assertNotIn("secret", for_players["data"])
        self.assertEqual(for_players["meta"], {"test-extension": {"full": True}})
        # Other kinds get no meta from it.
        note = api.create_object(self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0})
        self.assertEqual(shaper.shape(note, True)["meta"], {})

    def test_a_shape_that_raises_is_left_out(self):
        add_extension(self, "pbta")
        registry.object_shape.register(lambda obj, for_gm: 1 / 0, extension="pbta")
        counter = self.create()
        with self.assertLogs("taflor_server.registry", "ERROR"):
            shape = shaping.Shaper(self.table).shape(counter, True)
        self.assertEqual(shape["meta"], {"test-extension": {"full": False}})

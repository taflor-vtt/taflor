"""The server extensions' registries, part 2 (SPEC §9.3): token source and library providers
after the host's, the Python dice of a system plugin and the slot for authentication methods."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, TestCase

from taflor_server import bundled, dice, extensions, locks, registry
from taflor_server.host import DataKeyPolicy, DefaultHost, RollResult, get_host
from taflor_server.testing.fakehost import FakeProvider
from taflor_server.tests.utils import add_extension, create_table_world, fresh_host

#: A bundled plugin a game may switch off: the plugin of the extensions below.
PLUGIN = "sea-pack"


class NpcProvider(FakeProvider):
    """A token source provider of an extension."""

    id = "pbta-npcs"

    def policies(self):
        return [DataKeyPolicy("token", "harm", visible_to="gm")]


class Library:
    """A library provider of an extension."""

    id = "pbta-moves"
    label = "Moves"

    def browse(self, table, user, query, path):
        return {"entries": []}

    def add(self, table, user, entry_id, at):
        return []

    def keep_as(self, table, user, kind, objects):
        return None

    def kept(self, table, object_ids):
        return {}


class Dice:
    """A dice system of an extension: every roll is a 6."""

    id = "pbta"
    spec = {}

    def parse(self, expression):
        return expression

    def evaluate(self, plan, context, rng):
        return RollResult(expression=plan, dice=[], total=6, detail={})

    def initiative(self, record, token):
        return None


class ProviderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_an_extensions_providers_follow_the_hosts(self):
        add_extension(self, "pbta")
        registry.token_providers.register(NpcProvider(), extension="pbta")
        registry.library_providers.register(Library(), extension="pbta")
        self.assertEqual(
            [p.id for p in registry.token_providers_for(self.table)],
            ["fake", "pbta-npcs"],
        )
        self.assertEqual(
            [p.id for p in registry.library_providers_for(self.table)], ["pbta-moves"]
        )
        host = get_host()
        self.assertIsInstance(host.token_provider(self.table, "pbta-npcs"), NpcProvider)
        self.assertIn(
            DataKeyPolicy("token", "harm", visible_to="gm"), host.policies(self.table)
        )

    def test_a_host_that_overrides_the_lookup_merges_through_the_api(self):
        # A host's own token_provider (and so resolve) and library list, with the public
        # helpers of api.registry: the extensions' providers stay in.
        from taflor_server import api

        add_extension(self, "pbta")
        registry.token_providers.register(NpcProvider(), extension="pbta")
        registry.library_providers.register(Library(), extension="pbta")
        self.assertIn("token_providers_for", api.registry.__all__)
        self.assertIn("library_providers_for", api.registry.__all__)

        class HouseLibrary(Library):
            id = "house"

        class Host(type(get_host())):
            def library_providers(self, table):
                return [HouseLibrary()]

            def token_provider(self, table, provider_id):
                return next(
                    (
                        p
                        for p in api.registry.token_providers_for(table, self)
                        if p.id == provider_id
                    ),
                    None,
                )

        host = Host()
        self.assertIsInstance(host.token_provider(self.table, "pbta-npcs"), NpcProvider)
        self.assertEqual(
            [p.id for p in api.registry.library_providers_for(self.table, host)],
            ["house", "pbta-moves"],
        )

    def test_the_hosts_provider_keeps_its_id(self):
        add_extension(self, "pbta")
        shadowed = NpcProvider()
        shadowed.id = "fake"
        registry.token_providers.register(shadowed, extension="pbta")
        self.addCleanup(registry.token_providers._shadowed.discard, "fake")
        with self.assertLogs("taflor_server.registry", "WARNING") as logs:
            providers = registry.token_providers_for(self.table)
        self.assertEqual(
            [p for p in providers if p.id == "fake"], [get_host().provider]
        )
        self.assertIn("pbta's is left out", logs.output[0])

    def test_an_extension_of_a_plugin_provides_where_the_game_has_it(self):
        add_extension(self, "pbta", plugin=PLUGIN)
        registry.token_providers.register(NpcProvider(), extension="pbta")
        self.assertIn(
            "pbta-npcs", [p.id for p in registry.token_providers_for(self.table)]
        )
        locks.disable(self.game, PLUGIN)
        self.table.game.refresh_from_db()
        self.assertNotIn(
            "pbta-npcs", [p.id for p in registry.token_providers_for(self.table)]
        )

    def test_providers_are_checked(self):
        ext = add_extension(self, "pbta")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.library_providers.register(object(), extension="pbta")
        self.assertIn("has no id", ext.reasons[0])
        other = add_extension(self, "pbta-more")
        registry.token_providers.register(NpcProvider(), extension="pbta-more")
        twice = add_extension(self, "pbta-twice")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.token_providers.register(NpcProvider(), extension="pbta-twice")
        self.assertEqual(other.status, extensions.ACTIVE)
        self.assertIn("registered by pbta-more", twice.reasons[0])


def system_plugin(plugin_id, kind="system"):
    return SimpleNamespace(
        id=plugin_id,
        version="1.0.0",
        kind=kind,
        manifest={"id": plugin_id, "kind": kind, "dice": {}},
    )


class DiceSystemTests(TestCase):
    """An extension's ``DiceSystem`` is the Python form of its system plugin's dice (§8.5)."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        self.host = fresh_host()
        add_extension(self, "pbta", plugin="pbta")
        self.system = registry.dice_systems.register(Dice(), extension="pbta")
        self.table.game.system = "pbta"
        plugins = mock.patch.object(
            bundled,
            "plugins",
            return_value=[system_plugin("standard"), system_plugin("pbta")],
        )
        plugins.start()
        self.addCleanup(plugins.stop)

    def test_it_takes_the_place_of_the_plugins_spec(self):
        self.assertIs(DefaultHost().dice_system(self.table), self.system)
        self.assertEqual(dice.roll_expression(self.table, "2d6").total, 6)

    def test_only_in_a_game_of_that_system(self):
        self.table.game.system = "standard"
        self.assertEqual(DefaultHost().dice_system(self.table).id, "standard")

    def test_a_host_with_its_own_system_keeps_it(self):
        own = Dice()
        self.host.dice_system = lambda table: own
        self.assertIs(get_host().dice_system(self.table), own)

    def test_a_plugin_of_another_kind_is_never_the_games_system(self):
        with mock.patch.object(
            bundled, "plugins", return_value=[system_plugin("pbta", "client")]
        ):
            self.assertIsNone(DefaultHost().dice_system(self.table))


class DiceRegistrationTests(SimpleTestCase):
    def test_a_dice_system_needs_a_system_plugin(self):
        ext = add_extension(self, "loose")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(Dice(), extension="loose")
        self.assertIn("belongs to a system plugin", ext.reasons[0])
        ext = add_extension(self, "sea-dice", plugin=PLUGIN)
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(Dice(), extension="sea-dice")
        self.assertIn(f"{PLUGIN} is of kind client", ext.reasons[0])
        ext = add_extension(self, "standard-dice", plugin="standard")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(object(), extension="standard-dice")
        self.assertIn("no DiceSystem", ext.reasons[0])

    def test_one_per_plugin(self):
        add_extension(self, "pbta", plugin="pbta")
        twice = add_extension(self, "pbta-more", plugin="pbta")
        registry.dice_systems.register(Dice(), extension="pbta")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(Dice(), extension="pbta-more")
        self.assertIn("registered by pbta", twice.reasons[0])


class AuthMethodTests(SimpleTestCase):
    def test_the_slot_takes_methods_of_the_extension(self):
        add_extension(self, "pbta")
        method = SimpleNamespace(id="pbta:forum", label="Log in with the forum")
        registry.auth_methods.register(method, extension="pbta")
        self.assertEqual(registry.auth_methods.methods(), {"pbta:forum": method})

    def test_the_hosts_prefixes_are_reserved(self):
        for prefix in ("oidc", "password"):
            with self.subTest(prefix=prefix):
                ext = add_extension(self, prefix)
                with self.assertLogs("taflor_server.registry", "ERROR"):
                    registry.auth_methods.register(
                        SimpleNamespace(id=f"{prefix}:forum", label="Forum"),
                        extension=prefix,
                    )
                self.assertIn("no method id of its own", ext.reasons[0])
                self.assertEqual(registry.auth_methods.methods(), {})
                self.doCleanups()

    def test_methods_are_checked(self):
        for method, reason in (
            (SimpleNamespace(id="forum", label="Forum"), "no method id of its own"),
            (
                SimpleNamespace(id="oidc:forum", label="Forum"),
                "no method id of its own",
            ),
            (SimpleNamespace(id="pbta:forum"), "has no label"),
        ):
            with self.subTest(method=method):
                ext = add_extension(self, "pbta")
                with self.assertLogs("taflor_server.registry", "ERROR"):
                    registry.auth_methods.register(method, extension="pbta")
                self.assertIn(reason, ext.reasons[0])
                self.doCleanups()

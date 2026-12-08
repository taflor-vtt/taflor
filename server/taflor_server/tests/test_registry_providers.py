"""The server extensions' registries, part 2 (SPEC §9.3): token source and library providers
after the host's, the dice system slot of a game and the slot for authentication methods."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, TestCase

from taflor_server import dice, extensions, locks, registry
from taflor_server.host import DataKeyPolicy, RollResult, get_host
from taflor_server.testing.fakehost import FakeProvider
from taflor_server.tests.utils import add_extension, create_table_world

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


class DiceSystemTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_an_extensions_dice_system_rolls_in_its_plugins_games(self):
        add_extension(self, "pbta", plugin=PLUGIN)
        system = Dice()
        registry.dice_systems.register(system, extension="pbta")
        self.assertIs(registry.dice_system_for(self.table), system)
        self.assertEqual(dice.roll_expression(self.table, "2d6").total, 6)
        locks.disable(self.game, PLUGIN)
        self.table.game.refresh_from_db()
        self.assertIsNot(registry.dice_system_for(self.table), system)

    def test_a_dice_system_needs_a_plugin(self):
        ext = add_extension(self, "pbta")
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(Dice(), extension="pbta")
        self.assertIn("belongs to a plugin", ext.reasons[0])
        ext = add_extension(self, "pbta-other", plugin=PLUGIN)
        with self.assertLogs("taflor_server.registry", "ERROR"):
            registry.dice_systems.register(object(), extension="pbta-other")
        self.assertIn("no DiceSystem", ext.reasons[0])


class DiceSlotTests(SimpleTestCase):
    """Two plugins whose extensions both bring a dice system don't fit in one game."""

    def member(self, plugin_id):
        return SimpleNamespace(
            id=plugin_id, version="1.0.0", manifest={}, bundled=False
        )

    def test_the_later_plugin_is_the_conflict(self):
        add_extension(self, "pbta-dice", plugin="pbta")
        add_extension(self, "dnd-dice", plugin="dnd")
        registry.dice_systems.register(Dice(), extension="pbta-dice")
        registry.dice_systems.register(Dice(), extension="dnd-dice")
        members = {"dnd": self.member("dnd"), "pbta": self.member("pbta")}
        self.assertIsNone(locks._fit_problem(members["dnd"], members))
        code, message = locks._fit_problem(members["pbta"], members)
        self.assertEqual(code, locks.CONFLICT)
        self.assertIn("pbta and dnd both bring a dice system", message)
        # Without the other, it fits.
        self.assertIsNone(
            locks._fit_problem(members["pbta"], {"pbta": members["pbta"]})
        )

    def test_without_extensions_nothing_changes(self):
        members = {"dnd": self.member("dnd"), "pbta": self.member("pbta")}
        with mock.patch.object(registry, "dice_systems", registry.DiceSystems()):
            self.assertIsNone(locks._fit_problem(members["pbta"], members))


class AuthMethodTests(SimpleTestCase):
    def test_the_slot_takes_methods_of_the_extension(self):
        add_extension(self, "pbta")
        method = SimpleNamespace(id="pbta:forum", label="Log in with the forum")
        registry.auth_methods.register(method, extension="pbta")
        self.assertEqual(registry.auth_methods.methods(), {"pbta:forum": method})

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

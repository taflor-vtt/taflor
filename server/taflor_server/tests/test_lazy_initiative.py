"""A source's initiative is asked for only when the combat needs it
(``TokenSourceProvider.initiative``, since 0.8.0), never for a table's state.

A host whose ``SourceRecord.initiative`` reads its database (a character's
attributes and gear) paid for it on every cold ``resolve``. A provider that
leaves it None and answers ``initiative(table, ref)`` pays when a token joins
the combat (its tiebreak) and when its initiative is rolled."""

from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import api, combat
from taflor_server.host import InitiativeSpec
from taflor_server.models import Combatant, TableObject
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_combat import fixed_dice, ids
from taflor_server.tests.utils import add_source, create_table_world

SOURCES = 10
TOKENS_PER_SOURCE = 5
#: The query the provider's ``initiative`` runs, to find it among a state's.
MARKER = "SELECT 'lazy-initiative'"


class LazyInitiativeTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        provider = self.host.provider
        # Foes whose records leave initiative None; the provider knows it.
        self.refs = [add_source(self, "foe", f"Ghoul {n}") for n in range(SOURCES)]
        self.lazy = {ref: InitiativeSpec("1d20", (2, 1)) for ref in self.refs}
        self.asked = []

        def initiative(table, ref):
            self.asked.append(ref)
            with connection.cursor() as cursor:
                cursor.execute(MARKER)
            if ref not in self.lazy:
                raise LookupError(ref)
            return self.lazy[ref]

        self.enterContext(
            mock.patch.object(provider, "initiative", initiative, create=True)
        )

    def token(self, ref, **fields):
        return make_object(
            self.table, kind=TableObject.KIND_TOKEN, source=ref.as_dict(), **fields
        )

    def drain_combat(self, socket):
        return receive_until(
            socket, lambda messages: any(m["type"] == "combat" for m in messages)
        )

    def test_a_cold_state_never_asks_for_initiative(self):
        tokens = [
            self.token(self.refs[n % SOURCES], x=n * 10)
            for n in range(SOURCES * TOKENS_PER_SOURCE)
        ]
        # A running combat with rolled combatants is part of the state too.
        api.add_combatant(self.table, tokens[0].pk, initiative=12)
        self.asked.clear()
        cache.clear()
        with CaptureQueriesContext(connection) as queries:
            gm = self.join(self.gm)
            player = self.join(self.player)
        self.assertEqual(self.asked, [])
        self.assertEqual([q for q in queries if MARKER in q["sql"]], [])
        self.assertEqual(api.initiative_of(self.table, tokens[0].pk), 12)
        self.assertEqual(self.asked, [])
        gm.disconnect()
        player.disconnect()

    def test_joining_and_rolling_ask_and_roll_what_the_provider_answers(self):
        wolf = self.token(self.refs[0])
        gm = self.join(self.gm)
        self.assertEqual(self.asked, [])
        gm.send_json_to({"type": "combat.add", "token_ids": ids(wolf)})
        self.drain_combat(gm)
        # Joining asks once, for the tiebreak values.
        self.assertEqual(self.asked, [self.refs[0]])
        # The provider's tiebreak values (2, 1), then chance.
        self.assertEqual(Combatant.objects.get(token=wolf).tiebreak // 1000, 2001)
        with fixed_dice(15):
            gm.send_json_to({"type": "combat.roll", "token_ids": ids(wolf)})
            messages = self.drain_combat(gm)
        self.assertEqual(self.asked, [self.refs[0], self.refs[0]])
        (rolled,) = [m for m in messages if m["type"] == "dice.rolled"]
        self.assertEqual((rolled["roll_string"], rolled["total"]), ("1d20", 15))
        self.assertEqual(Combatant.objects.get(token=wolf).initiative, 15)
        # Entering one and reading it ask nothing.
        api.set_initiative(self.table, wolf.pk, 9)
        self.assertEqual(api.initiative_of(self.table, wolf.pk), 9)
        self.assertEqual(len(self.asked), 2)
        gm.disconnect()

    def test_the_dice_system_gets_the_completed_record(self):
        wolf = self.token(self.refs[0])
        seen = []

        class System:
            def initiative(self, record, token):
                seen.append(record.initiative)
                return None

        with mock.patch.object(self.host, "dice_system", lambda table: System()):
            self.assertEqual(combat.initiative_spec(wolf), self.lazy[self.refs[0]])
        self.assertEqual(seen, [self.lazy[self.refs[0]]])
        # The cached record keeps initiative None.
        self.assertIsNone(
            self.host.provider.resolve(self.table, self.refs[0]).initiative
        )

    def test_a_record_with_an_initiative_wins_and_is_not_asked(self):
        own = InitiativeSpec("2d6")
        self.host.provider.change(self.refs[0], initiative=own)
        wolf = self.token(self.refs[0])
        self.assertEqual(combat.initiative_spec(wolf), own)
        self.assertEqual(self.asked, [])

    def test_none_or_lookup_error_means_no_initiative(self):
        self.lazy[self.refs[0]] = None
        del self.lazy[self.refs[1]]
        for ref in self.refs[:2]:
            self.assertIsNone(combat.initiative_spec(self.token(ref)))
        self.assertEqual(self.asked, self.refs[:2])

    def test_an_answer_that_is_no_spec_is_ignored(self):
        self.lazy[self.refs[0]] = "1d20"
        with self.assertLogs("taflor_server.combat", "WARNING"):
            self.assertIsNone(combat.initiative_spec(self.token(self.refs[0])))


class WithoutTheMethodTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_a_provider_without_it_keeps_the_records_initiative(self):
        self.assertFalse(hasattr(self.host.provider, "initiative"))
        spec = InitiativeSpec("1d6")
        foe = add_source(self, "foe", "Wolf", initiative=spec)
        bare = add_source(self, "foe", "Bat")
        token = make_object(
            self.table, kind=TableObject.KIND_TOKEN, source=foe.as_dict()
        )
        other = make_object(
            self.table, kind=TableObject.KIND_TOKEN, source=bare.as_dict()
        )
        self.assertEqual(combat.initiative_spec(token), spec)
        self.assertIsNone(combat.initiative_spec(other))

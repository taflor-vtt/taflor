"""The core's ``docs`` token provider on the characters host (Q5): the actors of a document
system next to the characters, nothing more for a game without one, and a roll for an actor
in the core's log."""

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from taflor_server import dice
from taflor_server.documents import tokens
from taflor_server.documents.tests.helpers import DocumentsMixin
from taflor_server.documents.tests.test_tokens import MAPPED, hero
from taflor_server.host import RollResult
from taflor_server.models import RollRecord, Table
from taflor_server.testing.fixtures import make_game


@override_settings(TABLE_HOST="taflor_server.standalone.characters.host.CharactersHost")
class CharactersHostTest(DocumentsMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_people()

    def setUp(self):
        from taflor_server.host import get_host

        super().setUp()
        self.manifests["pbta"] = MAPPED
        self.locks[self.game.pk] = self.lock_with("pbta", "clocks")
        get_host.cache_clear()
        self.addCleanup(get_host.cache_clear)
        self.host = get_host()

    def test_actors_next_to_the_characters_for_a_document_system_only(self):
        from taflor_server.standalone.characters.provider import PROVIDER

        table = Table.objects.create(game=self.game, name="Harbour")
        self.assertEqual(
            [p.id for p in self.host.token_providers(table)], [PROVIDER.id, "docs"]
        )
        for system in ("", "standard"):
            with self.subTest(system=system):
                plain = Table.objects.create(game=make_game(system=system), name="Bay")
                with CaptureQueriesContext(connection) as queries:
                    providers = self.host.token_providers(plain)
                self.assertEqual([p.id for p in providers], [PROVIDER.id])
                self.assertEqual(len(queries), 0)

    def test_a_roll_for_a_docs_actor_lands_in_the_log(self):
        table = Table.objects.create(game=self.game, name="Harbour")
        rook = self.create(name="Rook", data=hero())
        ref = tokens.ref_of(rook)
        record = self.host.resolve(table, ref)
        result = RollResult(expression="1d20", dice=[], total=12)
        message = dice.roll_message(
            result, self.alice, actor=ref, color_user_id=dice.owner_color(record)
        )
        dice.record_roll(table, self.alice, ref, result, message)
        stored = RollRecord.objects.get()
        self.assertEqual(stored.actor, ref.as_dict())
        self.assertEqual(stored.entry["actor"], ref.as_dict())

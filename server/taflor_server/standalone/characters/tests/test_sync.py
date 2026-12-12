"""Deleting characters, games and owners."""

import threading
from unittest import mock

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory, TestCase, TransactionTestCase

from taflor_server import api
from taflor_server.models import Game, Table, TableObject
from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.admin import CharacterAdmin
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_game, make_object


@on_characters_host
class SyncTests(CharactersWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.admin = CharacterAdmin(Character, AdminSite())
        self.request = RequestFactory().post("/")

    def test_deleting_in_the_admin_unlinks_the_tokens(self):
        token = make_object(self.table, kind="token", source=self.goblin.ref)
        ref = self.goblin.ref
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_model(self.request, self.goblin)
        token.refresh_from_db()
        self.assertIsNone(token.source)
        self.assertNotEqual(ref.id, "None")

    def test_deleting_several_in_the_admin(self):
        tokens = [
            make_object(self.table, kind="token", source=c.ref)
            for c in (self.anna, self.bert)
        ]
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_queryset(
                self.request,
                Character.objects.filter(pk__in=[self.anna.pk, self.bert.pk]),
            )
        for token in tokens:
            token.refresh_from_db()
            self.assertIsNone(token.source)

    def test_saving_in_the_admin_reaches_the_tokens(self):
        token = make_object(
            self.table,
            kind="token",
            source=self.bert.ref,
            data={"health": {"value": 4, "max": 12}},
        )
        self.bert.health = 99
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(self.request, self.bert, None, True)
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 12, "max": 12})

    def test_renaming_in_the_admin_renames_the_tokens(self):
        token = make_object(self.table, kind="token", source=self.bert.ref, name="Bert")
        form = self.admin.get_form(self.request, self.bert)(
            {
                "name": "Bertram",
                "game": self.bert.game_id,
                "owner": self.bert.owner_id or "",
                "health": self.bert.health,
                "health_max": self.bert.health_max,
                "initiative_bonus": self.bert.initiative_bonus,
                "condition": self.bert.condition,
            },
            instance=self.bert,
        )
        self.assertTrue(form.is_valid(), form.errors)
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(self.request, form.save(commit=False), form, True)
        token.refresh_from_db()
        self.assertEqual(token.name, "Bertram")

    def test_deleting_a_game_with_placed_characters(self):
        for character in (self.anna, self.goblin):
            make_object(self.table, kind="token", source=character.ref)
        with mock.patch("taflor_server.api.source_removed") as removed:
            Game.objects.get(pk=self.game.pk).delete()
        removed.assert_not_called()
        self.assertFalse(Character.objects.filter(game_id=self.game.pk).exists())
        self.assertFalse(TableObject.objects.filter(table_id=self.table.pk).exists())

    def test_deleting_an_owner_sends_their_tokens_again(self):
        token = make_object(self.table, kind="token", source=self.anna.ref)

        def owner():
            (shape,) = [
                o
                for o in api.snapshot(self.table, "gm")["objects"]
                if o["id"] == str(token.pk)
            ]
            return shape["owner"]

        # The record is cached now, with the player as the owner.
        self.assertEqual(owner()["user_ids"], [self.player.pk])
        with self.captureOnCommitCallbacks(execute=True):
            get_user_model().objects.get(pk=self.player.pk).delete()
        self.assertIsNone(owner())
        self.anna.refresh_from_db()
        self.assertIsNone(self.anna.owner)


@on_characters_host
class SyncOrderTests(TransactionTestCase):
    """Two changes of one character that commit close together: the tokens
    end with the later one, whatever order the syncs run in."""

    def test_the_sync_that_writes_last_read_the_later_values(self):
        game = make_game()
        table = Table.objects.create(game=game, name="Harbour")
        character = Character.objects.create(game=game, name="Anna", health=5)
        token = make_object(
            table,
            kind="token",
            source=character.ref,
            data={"health": {"value": 5, "max": 10}},
        )
        real = sync.values_changed
        read, go = threading.Event(), threading.Event()

        def write_late(found):
            # A has read the row and waits before it writes.
            if threading.current_thread().name == "A":
                read.set()
                go.wait(10)
            return real(found)

        def run():
            try:
                sync.sync_stored(character.pk)
            finally:
                connection.close()

        first = threading.Thread(target=run, name="A")
        second = threading.Thread(target=run, name="B")
        with mock.patch.object(sync, "values_changed", write_late):
            first.start()
            self.assertTrue(read.wait(10))
            # B's change commits after A read, and B syncs it: B waits for
            # A's table locks, then reads 6. Read outside the locks, B would
            # write 6 now and A would write its 5 over it.
            Character.objects.filter(pk=character.pk).update(health=6)
            second.start()
            second.join(1)
            go.set()
            first.join(10)
            second.join(10)
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 6, "max": 10})

"""Deleting characters, games and owners (design-ex §5)."""

from unittest import mock

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from taflor_server import api
from taflor_server.models import Game, TableObject
from taflor_server.standalone.characters.admin import CharacterAdmin
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object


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

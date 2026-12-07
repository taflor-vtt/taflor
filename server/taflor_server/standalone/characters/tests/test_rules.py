"""Who sees, creates and gives characters (design-ex §7)."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from taflor_server.standalone.characters import rules, sync
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object


@on_characters_host
class RuleTests(CharactersWorld, TestCase):
    def names(self, user):
        return sorted(rules.visible(self.game, user).values_list("name", flat=True))

    def test_npcs_are_the_gms(self):
        self.assertEqual(self.names(self.gm), ["Anna", "Bert", "Goblin"])
        self.assertEqual(self.names(self.player), ["Anna", "Bert"])
        self.assertEqual(self.names(self.account.user), ["Anna", "Bert"])
        for user in (self.viewer, self.stranger, self.other_gm):
            with self.subTest(user=user):
                self.assertEqual(self.names(user), [])

    def test_who_may_change_a_character(self):
        self.assertTrue(rules.may_change(self.anna, self.gm))
        self.assertTrue(rules.may_change(self.anna, self.player))
        self.assertFalse(rules.may_change(self.anna, self.account.user))
        self.assertTrue(rules.may_change(self.goblin, self.gm))
        for user in (self.player, self.viewer, self.stranger, self.other_gm):
            with self.subTest(user=user):
                self.assertFalse(rules.may_change(self.goblin, user))

    def test_a_player_creates_their_own(self):
        character = rules.create(self.game, self.player, owner=self.player, name="Cora")
        self.assertEqual(character.owner, self.player)
        for owner in (None, self.account.user, self.gm):
            with self.subTest(owner=owner), self.assertRaises(PermissionDenied):
                rules.create(self.game, self.player, owner=owner, name="Dora")

    def test_the_gm_creates_npcs_and_characters_for_players(self):
        npc = rules.create(
            self.game, self.gm, owner=None, name="Troll", health=30, health_max=20
        )
        self.assertTrue(npc.is_npc)
        self.assertEqual(npc.health, 20)
        given = rules.create(self.game, self.gm, owner=self.account.user, name="Ede")
        self.assertEqual(given.owner, self.account.user)
        for owner in (self.viewer, self.gm, self.stranger, self.other_gm):
            with self.subTest(owner=owner), self.assertRaises(ValidationError):
                rules.create(self.game, self.gm, owner=owner, name="Fritz")

    def test_nobody_else_creates(self):
        for user in (self.viewer, self.stranger, self.other_gm):
            with self.subTest(user=user), self.assertRaises(PermissionDenied):
                rules.create(self.game, user, owner=None, name="X")
        self.assertFalse(Character.objects.filter(name="X").exists())

    def test_invalid_values_are_refused(self):
        with self.assertRaises(ValidationError):
            rules.create(self.game, self.gm, owner=None, name="", initiative_bonus=3)
        with self.assertRaises(ValidationError):
            rules.create(self.game, self.gm, owner=None, name="Y", initiative_bonus=30)

    def test_a_new_npc_is_marked_for_the_gm(self):
        sync.npc_ids(self.table.pk)
        with self.captureOnCommitCallbacks(execute=True):
            troll = rules.create(self.game, self.gm, owner=None, name="Troll")
        self.assertIn(str(troll.pk), sync.npc_ids(self.table.pk))

    def test_only_the_gm_gives_a_character_away(self):
        token = make_object(self.table, kind="token", source=self.goblin.ref)
        with self.assertRaises(PermissionDenied):
            rules.give(self.goblin, self.player, self.player)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            rules.give(self.goblin, self.gm, self.player)
        self.assertTrue(callbacks)
        self.goblin.refresh_from_db()
        self.assertEqual(self.goblin.owner, self.player)
        token.refresh_from_db()
        with self.assertRaises(ValidationError):
            rules.give(self.goblin, self.gm, self.viewer)

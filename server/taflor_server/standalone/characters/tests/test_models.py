from django.db import IntegrityError, transaction
from django.test import TestCase

from taflor_server.host import SourceRef
from taflor_server.standalone.characters.models import Character, character_image_path
from taflor_server.testing.fixtures import make_game


class CharacterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = make_game()

    def refused(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Character.objects.create(game=self.game, name="X", **fields)

    def test_the_database_keeps_the_values_in_range(self):
        self.refused(health=11, health_max=10)
        self.refused(health=0, health_max=0)
        self.refused(health=1, health_max=1000)
        self.refused(initiative_bonus=21)
        self.refused(initiative_bonus=-21)

    def test_an_object_is_kept_once_per_game(self):
        Character.objects.create(game=self.game, name="A", kept_from="obj-1")
        Character.objects.create(game=self.game, name="B")
        Character.objects.create(game=self.game, name="C")
        Character.objects.create(game=make_game(), name="D", kept_from="obj-1")
        self.refused(kept_from="obj-1")

    def test_clamp(self):
        character = Character(
            game=self.game, name="A", health=50, health_max=12, condition="  x" * 30
        )
        character.clamp()
        self.assertEqual(character.health, 12)
        self.assertEqual(len(character.condition), 40)
        self.assertFalse(character.condition.startswith(" "))

    def test_reference_and_npc(self):
        character = Character.objects.create(game=self.game, name="A")
        self.assertEqual(
            character.ref, SourceRef("characters", "character", str(character.pk))
        )
        self.assertTrue(character.is_npc)
        self.assertIsNone(character.image_url)

    def test_pictures_go_to_a_folder_nobody_can_guess(self):
        first = character_image_path(None, "../../anna.png")
        second = character_image_path(None, "anna.png")
        self.assertRegex(first, r"^characters/[0-9a-f]{32}/anna\.png$")
        self.assertNotEqual(first, second)

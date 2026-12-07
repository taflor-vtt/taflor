"""A game with characters on the characters host, for the app's tests."""

from django.core.cache import cache
from django.test import override_settings

from taflor_server.models import Table
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.models import GameAccount, Membership
from taflor_server.testing.fixtures import make_game, make_user

GAME_BACKEND = "taflor_server.standalone.accounts.backends.GameAccountBackend"

# --8<-- [start:host]
HOST = "taflor_server.standalone.characters.host.CharactersHost"
on_characters_host = override_settings(TABLE_HOST=HOST)
# --8<-- [end:host]


class CharactersWorld:
    """``game`` with a GM, two players (one a game account), a viewer and
    their characters: ``anna`` (the player's), ``bert`` (the account's) and
    the NPC ``goblin``. ``other_game`` has its own GM and NPC."""

    @classmethod
    def setUpTestData(cls):
        cls.game = make_game(key="nordlicht", name="Nordlicht")
        cls.table = Table.objects.create(game=cls.game, name="Harbour")
        cls.gm = make_user("gm")
        cls.player = make_user("player")
        cls.viewer = make_user("viewer")
        cls.stranger = make_user("stranger")
        cls.account = GameAccount.create_account(cls.game, "Bea", "a-long-password-1")
        for user, role in (
            (cls.gm, "gm"),
            (cls.player, "player"),
            (cls.viewer, "viewer"),
            (cls.account.user, "player"),
        ):
            Membership.objects.create(game=cls.game, user=user, role=role)
        cls.anna = Character.objects.create(
            game=cls.game, owner=cls.player, name="Anna", initiative_bonus=2
        )
        cls.bert = Character.objects.create(
            game=cls.game,
            owner=cls.account.user,
            name="Bert",
            health=4,
            health_max=12,
            initiative_bonus=-1,
        )
        cls.goblin = Character.objects.create(
            game=cls.game, name="Goblin", condition="Poisoned"
        )
        cls.other_game = make_game(key="suedwind", name="Südwind")
        cls.other_table = Table.objects.create(game=cls.other_game, name="Bay")
        cls.other_gm = make_user("other-gm")
        Membership.objects.create(game=cls.other_game, user=cls.other_gm, role="gm")
        cls.other_npc = Character.objects.create(game=cls.other_game, name="Kraken")

    def setUp(self):
        super().setUp()
        cache.clear()

    def log_in(self, user):
        backend = GAME_BACKEND if user.pk == self.account.user_id else None
        self.client.force_login(user, backend=backend)

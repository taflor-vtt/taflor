"""``CharactersHost``: the standalone host with characters, the standalone
default ``TABLE_HOST`` (design-ex).

It is the example of a host for integrators: it subclasses ``StandaloneHost``
(roles from game membership, the way back) and adds one thing per seam:

- ``token_providers``: the game's characters (``provider.py``).
- ``extend_object``: the GM's NPC mark under ``meta.standalone``, players get
  nothing, at no query per token (design-ex §4.1).
- ``dice_system``: ``D20System`` (``dice.py``).
- ``roll_log``: every roll of a game, kept (``rolls.py``).
- ``page_config``: the user's own characters (``myActors``), the link to the
  character list and the sheet in the table's panel (``host.sheets``).
- ``table_created``: a new table starts with the players' characters.
"""

from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.translation import gettext as _

from taflor_server import api
from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.standalone.characters import rules, sync
from taflor_server.standalone.characters.dice import DICE
from taflor_server.standalone.characters.models import PROVIDER_ID, Character
from taflor_server.standalone.characters.provider import PROVIDER
from taflor_server.standalone.characters.rolls import CharacterRollLog
from taflor_server.standalone.host import StandaloneHost

ROLL_LOG = CharacterRollLog()
#: The gap between the tokens ``table_created`` lays out, in table pixels.
TOKEN_SPACING = 120


class CharactersHost(StandaloneHost):
    def token_providers(self, table):
        return [PROVIDER]

    def dice_system(self, table):
        return DICE

    def roll_log(self, table):
        return ROLL_LOG

    def extend_object(self, obj, for_gm):
        """``{"npc": True}`` on an NPC's token, for the GM only. Players get
        ``{}`` before any query, the GM one query per table (``npc_ids``)."""
        if not for_gm:
            return {}
        source = obj.source
        if not isinstance(source, dict) or source.get("provider") != PROVIDER_ID:
            return {}
        if source.get("id") in sync.npc_ids(obj.table_id):
            return {"npc": True}
        return {}

    def page_config(self, request, table):
        """The standalone's way back, and for the GM and players: their own
        characters, the link to the game's character list and the sheet
        the table opens in its panel (``host.sheets``)."""
        config = super().page_config(request, table)
        user = getattr(request, "user", None)
        if rules.role_in(table.game_id, user) not in (ROLE_GM, ROLE_PLAYER):
            return config
        characters = reverse("characters:list", args=[table.game.key])
        own = Character.objects.filter(game_id=table.game_id, owner=user).order_by(
            Lower("name"), "pk"
        )
        actors = [
            {
                "id": str(character.pk),
                "name": character.name,
                "image_url": character.image_url,
                "full_image_url": character.image_url,
            }
            for character in own
        ]
        identity = config.setdefault("identity", {})
        identity["myActors"] = actors
        identity["links"] = [
            *identity.get("links", []),
            {"url": characters, "label": _("Characters")},
        ]
        # The table puts the character's id in for {id}. Same origin, so no
        # origins: the core allows 'self' in the page's frame-src.
        config.setdefault("host", {})["sheets"] = {
            "character": characters + "{id}/sheet/",
            "origins": [],
        }
        return config

    def table_created(self, table, user):
        """A new table starts with a token of each player character, in a row
        through the middle. NPCs stay with the GM's preparation."""
        characters = list(
            Character.objects.filter(
                game_id=table.game_id, owner__in=rules.players(table.game_id)
            ).order_by(Lower("name"), "pk")
        )
        if not characters:
            return
        first = -(len(characters) - 1) * TOKEN_SPACING / 2
        api.create_objects(
            table,
            [
                {
                    "kind": api.KIND_TOKEN,
                    "source": character.ref.as_dict(),
                    "x": first + index * TOKEN_SPACING,
                    "y": 0,
                }
                for index, character in enumerate(characters)
            ],
        )

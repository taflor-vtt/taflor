"""``CharactersHost``: the standalone host with characters, the standalone
default ``TABLE_HOST``.

It subclasses ``StandaloneHost`` (roles from game membership, the way back)
and adds the characters of a game to the table:

- ``token_providers``: the game's characters (``provider.py``), and for a game
  whose system declares document types its actors next to them (the ``docs``
  provider, ``StandaloneHost.token_providers``).
- ``extend_object``: the GM's NPC mark under ``meta.standalone``, players get
  nothing, at no query per token.
- ``dice_system``: the ``standard`` system's declarative dice with the
  characters' marks and initiative (``dice.py``) for a game without a system
  or with ``standard``, a system plugin's dice for any other.
- ``roll_log``: none of its own: ``StandaloneHost`` keeps every roll in the
  core's log (``api.rolls.record_log``).
- ``library_providers``: the game's NPCs, and "Keep as character" for a
  picture on the table (``library.py``).
- ``page_config``: the user's own characters (``myActors``), the link to the
  character list and the sheet in the table's panel (``host.sheets``).
- ``table_created``: a new table starts with the players' characters, and the welcome notes
  next to them (``StandaloneHost.table_created``).
"""

from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.translation import gettext as _

from taflor_server import api
from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.standalone.characters import dice, rules, sync
from taflor_server.standalone.characters.library import LIBRARY
from taflor_server.standalone.characters.models import PROVIDER_ID, Character
from taflor_server.standalone.characters.provider import PROVIDER
from taflor_server.standalone.host import StandaloneHost

#: The gap between the tokens ``table_created`` lays out, in table pixels.
TOKEN_SPACING = 120
#: The side of a new token, the core's default for one grid cell.
TOKEN_SIZE = 64


# --8<-- [start:seams]
class CharactersHost(StandaloneHost):
    def token_providers(self, table):
        # The characters stay next to the actors of a document system (Q5).
        return [PROVIDER, *super().token_providers(table)]

    def dice_system(self, table):
        # No system and the standard system roll by the standard spec with the
        # characters' rules; a game of another system rolls by that plugin's
        # dice, and the standard ones where it has none.
        system = super().dice_system(table)
        if table.game.system in ("", dice.STANDARD) or system is None:
            return dice.standard(system)
        return system

    def library_providers(self, table):
        return [LIBRARY]

    # --8<-- [end:seams]

    # --8<-- [start:extend_object]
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

    # --8<-- [end:extend_object]

    # --8<-- [start:page_config]
    def page_config(self, request, table):
        """The standalone's way back, and for the GM and players: their own
        characters, the link to the game's character list (unless the game's
        system has actors: the table's "Characters" drawer lists those) and
        the sheet the table opens in its panel (``host.sheets``)."""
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
        # A game whose system has actors gets the table's "Characters" drawer
        # instead of the link (``StandaloneHost``): one "Characters" in the bar.
        if not config.get("host", {}).get("docs", {}).get("characters"):
            identity["links"] = [
                *identity.get("links", []),
                {"url": characters, "label": _("Characters")},
            ]
        # The table puts the character's id in for {id}. Same origin, so no
        # origins: the core allows 'self' in the page's frame-src.
        # --8<-- [start:sheets]
        config.setdefault("host", {})["sheets"] = {
            "character": characters + "{id}/sheet/",
            "origins": [],
        }
        # --8<-- [end:sheets]
        return config

    # --8<-- [end:page_config]

    # --8<-- [start:table_created]
    def table_created(self, table, user):
        """A new table starts with a token of each player character, in a row
        through the middle. NPCs stay with the GM's preparation.

        It runs inside the core's transaction that creates the table
        (``api.create_table``). The row goes to the free spot nearest the
        middle (``api.place_free``, one box for the whole row), so it keeps
        clear of whatever the table already holds. The welcome notes follow
        (``StandaloneHost``), beside the row."""
        characters = list(
            Character.objects.filter(
                game_id=table.game_id, owner__in=rules.players(table.game_id)
            ).order_by(Lower("name"), "pk")
        )
        if characters:
            self._lay_out_tokens(table, characters)
        super().table_created(table, user)

    def _lay_out_tokens(self, table, characters):
        width = (len(characters) - 1) * TOKEN_SPACING + TOKEN_SIZE
        left, top = api.place_free(
            table, -width / 2, -TOKEN_SIZE / 2, width, TOKEN_SIZE, layers=["tokens"]
        )
        api.create_objects(
            table,
            [
                {
                    "kind": api.KIND_TOKEN,
                    "source": character.ref.as_dict(),
                    # Tokens are centred on x/y, place_free gives the corner.
                    "x": left + TOKEN_SIZE / 2 + index * TOKEN_SPACING,
                    "y": top + TOKEN_SIZE / 2,
                }
                for index, character in enumerate(characters)
            ],
        )

    # --8<-- [end:table_created]

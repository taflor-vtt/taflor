"""The characters as token sources (``TokenSourceProvider``, SPEC §8.4).

Each method shows one part of the seam, and each costs at most one query:

- ``kinds`` and ``list``: the GM's token picker, with badges.
- ``resolve``: the record the core caches per table and reference. It leaves
  ``data`` empty and ``initiative`` None, because ``initial_data`` and
  ``initiative`` answer those only when a token is created or rolls.
- ``apply_token_patch``: a token's health or condition, changed at the table,
  goes back to the character, and its other tokens follow.
- ``policies``: who writes those keys, and the GM's switch that hides the
  condition from players.
"""

from django.db.models import Subquery
from django.db.models.functions import Lower
from django.utils.translation import gettext as _

from taflor_server.host import (
    BADGE_TEXT_MAX,
    DataKeyPolicy,
    InitiativeSpec,
    SourceBadge,
    SourceEntry,
    SourceFilter,
    SourceKind,
    SourceRecord,
)
from taflor_server.models import Table
from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.models import KIND, PROVIDER_ID, Character
from taflor_server.standalone.host import member_name

#: The token keys kept equal to the character.
MIRRORED_KEYS = ("health", "condition")
#: The GM's switch that hides the condition from players (an overlay's hiddenBy).
HIDE_CONDITION = "hide_condition"
#: The most lines the picker gets.
LIST_LIMIT = 200
#: Initiative bonuses that the picker draws as a meter.
METER_MAX = 5

_OURS = {"source.provider": PROVIDER_ID}
POLICIES = (
    DataKeyPolicy("token", "health", writable_by="controller", when=_OURS),
    DataKeyPolicy(
        "token",
        "condition",
        writable_by="controller",
        hidden_by=HIDE_CONDITION,
        when=_OURS,
    ),
    DataKeyPolicy(
        "token", HIDE_CONDITION, writable_by="gm", visible_to="gm", when=_OURS
    ),
)


def _short(text):
    return text if len(text) <= BADGE_TEXT_MAX else text[: BADGE_TEXT_MAX - 1] + "…"


def initiative_spec(character):
    """1d20 plus the character's bonus, which also breaks ties."""
    bonus = character.initiative_bonus
    return InitiativeSpec(
        f"1d20{bonus:+d}",
        tiebreak=(bonus,),
        label=_("Initiative (1d20%(bonus)s)") % {"bonus": f"{bonus:+d}"},
    )


class CharacterProvider:
    id = PROVIDER_ID

    def kinds(self, table):
        return [
            SourceKind(
                KIND,
                _("Characters"),
                filters=(
                    SourceFilter(
                        "played_by",
                        _("Played by"),
                        (("players", _("Players")), ("gm", _("Game master"))),
                    ),
                ),
            )
        ]

    def list(self, table, user, query, kind, filters):
        if kind not in (None, KIND):
            return []
        characters = Character.objects.filter(game_id=table.game_id).select_related(
            "owner__game_account"
        )
        if query:
            characters = characters.filter(name__icontains=query)
        played_by = (filters or {}).get("played_by")
        if played_by in ("players", "gm"):
            characters = characters.filter(owner__isnull=played_by == "gm")
        return [
            self.entry(character)
            for character in characters.order_by(Lower("name"), "pk")[:LIST_LIMIT]
        ]

    def entry(self, character):
        if character.owner is None:
            badges = [SourceBadge(_("NPC"), title=_("Played by the game master"))]
        else:
            name = member_name(character.owner)
            badges = [
                SourceBadge(
                    _short(name), title=_short(_("Played by %(name)s") % {"name": name})
                )
            ]
        bonus = character.initiative_bonus
        if 0 <= bonus <= METER_MAX:
            badges.append(
                SourceBadge(
                    _("Init %(bonus)s") % {"bonus": f"{bonus:+d}"},
                    title=_("Initiative bonus %(bonus)s") % {"bonus": f"{bonus:+d}"},
                    meter=(bonus, METER_MAX),
                )
            )
        return SourceEntry(
            ref=character.ref,
            name=character.name,
            image_url=character.image_url,
            group=KIND,
            health=(character.health, character.health_max),
            badges=tuple(badges),
        )

    def character(self, table, ref, *, lock=False):
        """The character of ``ref`` in ``table``'s game, LookupError without
        one. One query."""
        if ref.provider != PROVIDER_ID or ref.kind != KIND or not ref.id.isdigit():
            raise LookupError(f"no character {ref}")
        characters = Character.objects.filter(pk=int(ref.id))
        if isinstance(table, Table):
            characters = characters.filter(game_id=table.game_id)
        else:
            # A token's table id: its game in the same query.
            game = Table.objects.filter(pk=table).values("game_id")[:1]
            characters = characters.filter(game_id=Subquery(game))
        if lock:
            characters = characters.select_for_update()
        character = characters.first()
        if character is None or str(character.pk) != ref.id:
            raise LookupError(f"no character {ref}")
        return character

    def resolve(self, table, ref):
        character = self.character(table, ref)
        owners = (character.owner_id,) if character.owner_id is not None else ()
        return SourceRecord(
            ref=ref,
            name=character.name,
            image_url=character.image_url,
            mirrored_keys=MIRRORED_KEYS,
            owner_user_ids=owners,
            frame_user_id=character.owner_id,
        )

    def initial_data(self, table, ref):
        values = sync.mirrored(self.character(table, ref))
        return {key: value for key, value in values.items() if value is not None}

    def initiative(self, table, ref):
        return initiative_spec(self.character(table, ref))

    def image(self, table, ref, user, size):
        """The picture for anyone who sees the token. It is under MEDIA_URL
        like every table upload. A private portrait would need a view of the
        host's own that checks ``user``."""
        try:
            return self.character(table, ref).image_url
        except LookupError:
            return None

    def apply_token_patch(self, token, patch):
        """Health and condition from the table go back to the character,
        clamped, and are stored as clamped. The character's other tokens
        follow once the core's transaction commits."""
        data = patch.get("data")
        ref = token.source_ref
        if not isinstance(data, dict) or ref is None:
            return patch
        touched = [key for key in MIRRORED_KEYS if key in data]
        if not touched:
            return patch
        try:
            character = self.character(token.table_id, ref, lock=True)
        except LookupError:
            return {
                **patch,
                "data": {k: v for k, v in data.items() if k not in touched},
            }
        kept = dict(data)
        if "health" in data:
            value = (
                data["health"].get("value")
                if isinstance(data["health"], dict)
                else None
            )
            if isinstance(value, int) and not isinstance(value, bool):
                character.health = value
            character.clamp()
            kept["health"] = {"value": character.health, "max": character.health_max}
        if "condition" in data:
            condition = data["condition"]
            character.condition = condition if isinstance(condition, str) else ""
            character.clamp()
            # Cleared is None, as ``sync.mirrored`` sends it to the other tokens.
            kept["condition"] = character.condition or None
        character.save(update_fields=["health", "condition"])
        sync.values_changed_on_commit(character.pk)
        return {**patch, "data": kept}

    def policies(self):
        return list(POLICIES)


#: The one instance the host hands out.
PROVIDER = CharacterProvider()

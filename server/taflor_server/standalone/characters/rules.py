"""Who may see, create and change characters (design-ex §7).

The roles are the standalone host's game membership. The GM sees every
character. A player sees the game's player characters, never the NPCs, which
are the GM's preparation. A player creates characters for themselves, the GM
creates NPCs and may give a character to a player of the game.

The pages (EX-3) call these, and so would any other way in.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from taflor_server import api
from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.models import Membership


def role_in(game, user):
    """``user``'s role in ``game`` ("gm", "player", "viewer"), or None."""
    if user is None or not user.is_authenticated:
        return None
    return (
        Membership.objects.filter(game=game, user=user)
        .values_list("role", flat=True)
        .first()
    )


def visible(game, user, role=None):
    """The characters of ``game`` that ``user`` sees: all for the GM, the
    player characters for a player, none for anyone else."""
    role = role if role is not None else role_in(game, user)
    characters = Character.objects.filter(game=game)
    if role == ROLE_GM:
        return characters
    if role == ROLE_PLAYER:
        return characters.filter(owner__isnull=False)
    return characters.none()


def may_change(character, user, role=None):
    """Whether ``user`` may edit, delete, open the sheet of and roll for
    ``character``: the GM, and the player who plays it."""
    role = role if role is not None else role_in(character.game_id, user)
    if role == ROLE_GM:
        return True
    return (
        role == ROLE_PLAYER
        and character.owner_id is not None
        and character.owner_id == user.pk
    )


def players(game):
    """The users who play ``game``: who may be given a character."""
    return Membership.objects.filter(game=game, role=ROLE_PLAYER).values("user")


def check_owner(game, user, owner, role):
    """Raise unless ``user`` (with ``role``) may let ``owner`` play a
    character of ``game``: a player only themselves, the GM a player of the
    game or nobody (an NPC)."""
    if role == ROLE_PLAYER:
        if owner is None or owner.pk != user.pk:
            raise PermissionDenied(_("You can only create your own characters."))
        return
    if role != ROLE_GM:
        raise PermissionDenied(
            _("Only the game's players and game masters have characters.")
        )
    if owner is not None and not players(game).filter(user=owner).exists():
        raise ValidationError(
            {"owner": _("Only a player of this game can play a character.")}
        )


def create(game, user, *, owner, picture=None, **values):
    """A new character of ``game``, created by ``user``: for a player always
    their own (``owner`` must be them), for the GM an NPC (``owner`` None) or
    a player's. ``picture`` is an uploaded file its form has checked.
    ``PermissionDenied`` or ``ValidationError`` otherwise."""
    role = role_in(game, user)
    check_owner(game, user, owner, role)
    character = Character(game=game, owner=owner, **values)
    character.clamp()
    character.full_clean()
    # The picture is stored first and goes again if the row isn't saved.
    with api.remove_files_on_error(), transaction.atomic():
        if picture is not None:
            api.save_file(character.image, picture.name, picture, save=False)
        character.save()
        if character.is_npc:
            sync.forget_npcs(game.pk)
    return character


def give(character, user, owner):
    """The GM lets ``owner`` (a player of the game, or None for the GM)
    play ``character``. The tokens follow."""
    role = role_in(character.game_id, user)
    if role != ROLE_GM:
        raise PermissionDenied(_("Only a game master can give a character away."))
    check_owner(character.game_id, user, owner, role)
    with transaction.atomic():
        character.owner = owner
        character.save(update_fields=["owner"])
        sync.shown_changed(character)
    return character

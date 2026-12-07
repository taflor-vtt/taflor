"""The games' pages of the standalone host (SPEC §4.3, §4.5).

- ``home``: the user's games, and "New game" for those who may create one.
- ``game``: a game's tables and members, for its members only (404 for
  everyone else, so a stranger learns nothing about it). Its GMs add tables
  and remove members.
- ``new_game``: the creator becomes the game's GM.
- ``new_table``: for the game's GMs.
"""

import functools

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from taflor_server import api
from taflor_server.host import ROLE_GM
from taflor_server.installs import services
from taflor_server.installs.services import DEFAULT_SYSTEM
from taflor_server.models import Game
from taflor_server.standalone.games.forms import GameForm, TableForm
from taflor_server.standalone.host import member_name
from taflor_server.standalone.models import Membership, instance_setting

# Who may create games (SPEC §4.3): "users", any instance user (the default),
# or "admins", superusers only. Game accounts never may.
GAME_CREATORS = "games.creators"
KEY_MAX_LENGTH = Game._meta.get_field("key").max_length


def game_account_of(user):
    return getattr(user, "game_account", None)


def may_create_games(user):
    if not user.is_authenticated or game_account_of(user) is not None:
        return False
    if instance_setting(GAME_CREATORS, "users") == "admins":
        return user.is_superuser
    return True


def membership_or_404(user, key):
    """``user``'s membership in the game ``key``: 404 for a stranger, as for
    a game that doesn't exist."""
    membership = (
        Membership.objects.filter(game__key=key, user=user)
        .select_related("game")
        .first()
    )
    if membership is None:
        raise Http404
    return membership


def gm_membership(user, key):
    """``user``'s membership as a GM of the game ``key``: 404 for a stranger,
    403 for a member who doesn't lead it."""
    membership = membership_or_404(user, key)
    if membership.role != ROLE_GM:
        raise PermissionDenied
    return membership


def new_key(name):
    """A key for a new game: its name as a slug, made unique with -2, -3, ..."""
    base = slugify(name)[: KEY_MAX_LENGTH - 4].strip("-") or "game"
    key, number = base, 1
    while Game.objects.filter(key=key).exists():
        number += 1
        key = f"{base}-{number}"
    return key


def create_game(name, system=DEFAULT_SYSTEM):
    """A new game named ``name`` of the system ``system`` (``standard`` unless the creator
    picks another, §8.1) with a key of its own. A key someone took since ``new_key`` looked
    is looked for again. A system plugin installed but off is switched on for it."""
    for _attempt in range(5):
        try:
            game = api.create_game(new_key(name), name, system=system)
            services.switch_on_system(game)
            return game
        except ValidationError as error:
            if "key" not in getattr(error, "error_dict", {}):
                raise
    raise ValidationError(_("No free key for this game. Try again."))


def game_login_url(key):
    """Where an anonymous visitor of the game ``key``'s pages logs in: the
    game's own login page (``accounts:login``)."""
    return reverse("accounts:login", kwargs={"game": key})


def game_login_required(view):
    """``login_required`` for the pages of one game: anonymous visitors log
    in on that game's login page and come back."""

    @functools.wraps(view)
    def wrapped(request, game, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), game_login_url(game))
        return view(request, game, *args, **kwargs)

    return wrapped


@login_required
def home(request):
    account = game_account_of(request.user)
    if account is not None:
        # A game account belongs to one game.
        return redirect("games:game", account.game.key)
    # An archived game drops out here. Its page and the games screen still have it.
    memberships = (
        Membership.objects.filter(user=request.user, game__archived_at=None)
        .select_related("game")
        .order_by("game__name", "game__key")
    )
    return render(
        request,
        "taflor_standalone/home.html",
        {
            "memberships": memberships,
            "may_create": may_create_games(request.user),
        },
    )


@game_login_required
def game(request, game):
    # Here: the invite views use this module's helpers.
    from taflor_server.standalone.invites.forms import InviteForm
    from taflor_server.standalone.invites.views import game_invites

    membership = membership_or_404(request.user, game)
    game = membership.game
    is_gm = membership.role == ROLE_GM
    members = Membership.objects.filter(game=game).select_related("user__game_account")
    gm_count = sum(1 for m in members if m.role == ROLE_GM)
    rows = sorted(
        (
            {
                "user_id": m.user_id,
                "name": member_name(m.user),
                "role": m.get_role_display(),
                "is_me": m.user_id == request.user.pk,
                # The last GM stays: a game always has someone to lead it.
                "removable": is_gm and not (m.role == ROLE_GM and gm_count == 1),
            }
            for m in members
        ),
        key=lambda row: (row["name"].lower(), row["user_id"]),
    )
    return render(
        request,
        "taflor_standalone/game.html",
        {
            "game": game,
            "membership": membership,
            "is_gm": is_gm,
            "tables": game.tables.order_by("name", "pk"),
            "members": rows,
            "invites": game_invites(game) if is_gm else (),
            "invite_form": InviteForm() if is_gm else None,
        },
    )


@login_required
def new_game(request):
    if not may_create_games(request.user):
        raise PermissionDenied
    form = GameForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["name"]
        try:
            with transaction.atomic():
                game = create_game(name, form.cleaned_data["system"])
                Membership.objects.create(game=game, user=request.user, role=ROLE_GM)
        except ValidationError as error:
            form.add_error(None, error.messages)
        except services.Refused as error:
            form.add_error("system", error.message)
        else:
            return redirect("games:game", game.key)
    return render(request, "taflor_standalone/new_game.html", {"form": form})


@game_login_required
def new_table(request, game):
    game = gm_membership(request.user, game).game
    form = TableForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        table = api.create_table(game, form.cleaned_data["name"], request.user)
        return redirect("table:detail", table.pk)
    return render(
        request, "taflor_standalone/new_table.html", {"game": game, "form": form}
    )


@game_login_required
@require_POST
def remove_member(request, game, user_id):
    game = gm_membership(request.user, game).game
    with transaction.atomic():
        # Locked, so two GMs removing each other can't leave the game without
        # one. The requester's own role is read again under the lock: a GM
        # removed meanwhile removes nobody.
        members = list(
            Membership.objects.select_for_update(of=("self",))
            .filter(game=game)
            .select_related("user__game_account")
        )
        mine = next((m for m in members if m.user_id == request.user.pk), None)
        if mine is None or mine.role != ROLE_GM:
            raise PermissionDenied
        removed = next((m for m in members if m.user_id == user_id), None)
        if removed is None:
            raise Http404
        gms = [m for m in members if m.role == ROLE_GM]
        if removed.role == ROLE_GM and len(gms) == 1:
            messages.error(request, _("A game needs a game master."))
            return redirect("games:game", game.key)
        removed.delete()
        # Open tables get fresh looks; the removed member's sockets close at
        # their next role check (``recheck_role``).
        for table in game.tables.all():
            api.members_changed(table)
    messages.success(
        request,
        _("%(name)s is no longer a member.") % {"name": member_name(removed.user)},
    )
    if removed.user_id == request.user.pk:
        return redirect("games:home")
    return redirect("games:game", game.key)

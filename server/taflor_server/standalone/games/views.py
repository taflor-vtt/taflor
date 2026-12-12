"""The games' pages of the standalone host (SPEC §4.3, §4.5).

- ``home``: the user's games, and "New game" for those who may create one.
- ``game``: the game's dashboard, for its members only (404 for everyone
  else, so a stranger learns nothing about it): its tables, characters and
  members. Its GMs add and delete tables, invite people, change members'
  roles, remove members and set a new password for a game account that plays
  in the game. For its GMs and the instance admins its "Manage" cards link
  the sections of the game's management screens at ``g/<game>/manage/``
  (plugins, system and documents, skin, export, archive), which stay the
  core's (``manage.games``).
- ``new_game``: the creator becomes the game's GM.
- ``new_table``, ``delete_table``: for the game's GMs.

Deleting a table, changing a role, removing a member and a GM's new password
for a game account each write an audit row of the game, which its GMs read
in the management UI's audit log.
"""

import functools

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from taflor_server import api, covers
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.installs import audit, services
from taflor_server.installs.policy import is_instance_admin
from taflor_server.installs.services import DEFAULT_SYSTEM
from taflor_server.manage.access import access_of
from taflor_server.manage.games.links import screen_url
from taflor_server.models import Game, Table
from taflor_server.standalone.accounts.sessions import end_sessions
from taflor_server.standalone.games import cockpit
from taflor_server.standalone.games.forms import GameForm, RoleForm, TableForm
from taflor_server.standalone.host import member_name
from taflor_server.standalone.models import Membership, instance_setting
from taflor_server.uploads import UploadError

# Who may create games (SPEC §4.3): "users", any instance user (the default),
# or "admins", the instance admins only. Game accounts never may.
GAME_CREATORS = "games.creators"
KEY_MAX_LENGTH = Game._meta.get_field("key").max_length

#: The audit actions of the game page.
TABLE_DELETE = "table.delete"
MEMBER_ROLE = "member.role"
MEMBER_REMOVE = "member.remove"
GAME_ACCOUNT_PASSWORD = "game_account.password"
#: The management UI's action for a new game, also written here: one way to start a game.
GAME_CREATE = "game.create"


def game_account_of(user):
    return getattr(user, "game_account", None)


def may_create_games(user):
    """Whether ``user`` may start a game: an instance admin, and with ``games.creators`` at
    ``users`` (the default) every account of the site. Game accounts never."""
    if not user.is_authenticated or game_account_of(user) is not None:
        return False
    if is_instance_admin(user):
        return True
    return instance_setting(GAME_CREATORS, "users") != "admins"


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
    rows = []
    for m in members:
        # The last GM stays: a game always has someone to lead it.
        last_gm = m.role == ROLE_GM and gm_count == 1
        rows.append(
            {
                "user_id": m.user_id,
                "name": member_name(m.user),
                "role": m.get_role_display(),
                "is_me": m.user_id == request.user.pk,
                "removable": is_gm and not last_gm,
                "role_form": RoleForm(initial={"role": m.role}, auto_id=False)
                if is_gm and not last_gm
                else None,
                "password_settable": is_gm and may_set_password(m, request.user),
            }
        )
    rows.sort(key=lambda row: (row["name"].lower(), row["user_id"]))
    manages = may_manage(request.user, game)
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
            "may_manage": manages,
            "settings": game_settings(game) if manages else None,
            "cover_url": covers.url(game),
            "system_title": game.system
            and cockpit.system_titles().get(game.system, game.system),
            **(cover_context() if is_gm else {}),
            **characters_card(membership),
        },
    )


def cover_context():
    """What the cover dialog needs (``_cover_dialog.html``, ``_cover_picker.html``)."""
    from taflor_server.standalone.games.cockpit_forms import CoverForm

    return {
        "covers": [(name, covers.art_url(name)) for name in covers.DEFAULT_COVERS],
        "cover_form": CoverForm(auto_id="cover-%s"),
    }


def characters_card(membership):
    """The dashboard's characters card: ``{"characters": ...}`` from the characters app's
    ``dashboard_context`` (``taflor_characters/dashboard_card.html``), nothing for a viewer.
    ``{"characters_link": True}``, a plain link card, while the app has no card of its own."""
    from taflor_server.standalone.characters import views as characters

    dashboard = getattr(characters, "dashboard_context", None)
    if dashboard is None:
        return {"characters_link": True}
    return dashboard(membership) or {}


# The message after a role change, one sentence per role so each reads well in every language.
ROLE_CHANGED = {
    ROLE_GM: gettext_lazy("%(name)s is now a game master."),
    ROLE_PLAYER: gettext_lazy("%(name)s is now a player."),
    ROLE_VIEWER: gettext_lazy("%(name)s is now a viewer."),
}


def game_settings(game):
    """What the dashboard's "Manage" cards show of the management screens of ``game``
    (``manage.games.links.screen_url``), whose sections they link. Only for whoever may open
    them (``may_manage``)."""
    from taflor_server.host import get_host
    from taflor_server.models import Document

    return {
        "url": screen_url(game),
        "documents": Document.objects.filter(game=game).count(),
        "offers_export": get_host().offers_export(),
    }


def may_manage(user, game):
    """Whether the game page links the management screens of ``game``: for its GMs and the
    instance admins, never for a game account (they stay inside their game)."""
    if game_account_of(user) is not None:
        return False
    return access_of(user).sees_game(game.pk)


def may_set_password(membership, user):
    """Whether a GM ``user`` may set a new password for the member of ``membership``: a game
    account of the game that isn't a GM itself, and not ``user``, who changes their own on
    their password page. A fellow GM's account stays theirs."""
    account = game_account_of(membership.user)
    return (
        account is not None
        and account.game_id == membership.game_id
        and membership.role != ROLE_GM
        and membership.user_id != user.pk
    )


@login_required
def new_game(request):
    """A new game with its system and its cover, the cover dialog's (``cockpit_forms``): one
    of the default covers, a picture, or neither, and then a default cover."""
    from taflor_server.standalone.games import cockpit_forms

    if not may_create_games(request.user):
        raise PermissionDenied
    posted = request.method == "POST"
    form = GameForm(request.POST if posted else None)
    cover_form = cockpit_forms.NewGameCoverForm(
        request.POST if posted else None,
        request.FILES if posted else None,
        auto_id="cover-%s",
    )
    if posted and form.is_valid() and cover_form.is_valid():
        name = form.cleaned_data["name"]
        try:
            with transaction.atomic():
                game = create_game(name, form.cleaned_data["system"])
                Membership.objects.create(game=game, user=request.user, role=ROLE_GM)
                audit.record(
                    GAME_CREATE, actor=request.user, target=game.key, game=game
                )
                # Last, so a picture that isn't one leaves no game behind.
                cockpit_forms.apply(game, cover_form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error.messages)
        except services.Refused as error:
            form.add_error("system", error.message)
        except UploadError as error:
            cover_form.add_error("picture", str(error))
        else:
            return redirect("games:game", game.key)
    return render(
        request,
        "taflor_standalone/new_game.html",
        {
            **cover_context(),
            "form": form,
            "cover_form": cover_form,
            "cover_chosen": cover_form.data.get("art", "") if posted else "",
        },
    )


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
def delete_table(request, game, table_id):
    """A GM deletes a table of their game, after a page that asks (GET) and names what goes
    with it."""
    game = gm_membership(request.user, game).game
    table = get_object_or_404(Table, pk=table_id, game=game)
    if request.method == "POST":
        with transaction.atomic():
            audit.record(
                TABLE_DELETE,
                actor=request.user,
                target=table.name,
                game=game,
                detail={"table": table.pk},
            )
            api.delete_table(table)
        messages.success(
            request, _("The table %(name)s is deleted.") % {"name": table.name}
        )
        return redirect("games:game", game.key)
    return render(
        request,
        "taflor_standalone/delete_table.html",
        {"game": game, "table": table, "objects": table.tableobject_set.count()},
    )


def locked_members(game, user):
    """The members of ``game``, locked, for a GM's change: two GMs changing each other can't
    leave the game without one. ``user``'s own role is read again under the lock, so a GM
    removed or demoted meanwhile changes nothing (403)."""
    members = list(
        Membership.objects.select_for_update(of=("self",))
        .filter(game=game)
        .select_related("user__game_account")
        # One order for every change, so two of them can't wait on each other.
        .order_by("pk")
    )
    mine = next((m for m in members if m.user_id == user.pk), None)
    if mine is None or mine.role != ROLE_GM:
        raise PermissionDenied
    return members


@game_login_required
@require_POST
def change_role(request, game, user_id):
    """A GM gives a member another role: game master, player or viewer. The last GM keeps
    the role. The member's open tables get fresh looks, and their sockets reconnect with the
    new role at their next check (``recheck_role``)."""
    game = gm_membership(request.user, game).game
    form = RoleForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("That role isn't one a member can have."))
        return redirect("games:game", game.key)
    role = form.cleaned_data["role"]
    with transaction.atomic():
        members = locked_members(game, request.user)
        changed = next((m for m in members if m.user_id == user_id), None)
        if changed is None:
            raise Http404
        before = changed.role
        if (
            before == ROLE_GM
            and role != ROLE_GM
            and sum(m.role == ROLE_GM for m in members) == 1
        ):
            messages.error(request, _("A game needs a game master."))
            return redirect("games:game", game.key)
        if role == before:
            return redirect("games:game", game.key)
        changed.role = role
        changed.save(update_fields=["role", "modified_at"])
        audit.record(
            MEMBER_ROLE,
            actor=request.user,
            target=member_name(changed.user),
            game=game,
            detail={"user": changed.user_id, "from": before, "to": role},
        )
        for table in game.tables.all():
            api.members_changed(table)
    messages.success(
        request,
        ROLE_CHANGED[changed.role] % {"name": member_name(changed.user)},
    )
    return redirect("games:game", game.key)


@sensitive_post_parameters()
@never_cache
@game_login_required
def account_password(request, game, user_id):
    """A GM sets a new password for a game account that plays in their game (``may_set_password``),
    for a player who forgot theirs: game accounts have no e-mail for a reset. The password
    validators run, the account's sessions end, and the GM passes the password on."""
    game = gm_membership(request.user, game).game
    membership = get_object_or_404(
        Membership.objects.select_related("user__game_account"),
        game=game,
        user_id=user_id,
    )
    if not may_set_password(membership, request.user):
        raise Http404
    account = membership.user.game_account
    form = SetPasswordForm(membership.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            # Again under the lock: still a GM, the account still a member who isn't one.
            members = locked_members(game, request.user)
            membership = next((m for m in members if m.user_id == user_id), None)
            if membership is None or not may_set_password(membership, request.user):
                raise Http404
            form.save()
            audit.record(
                GAME_ACCOUNT_PASSWORD,
                actor=request.user,
                target=account.username,
                game=game,
                detail={"user": membership.user_id},
            )
        end_sessions(membership.user)
        messages.success(
            request,
            _(
                "%(name)s has a new password. Their open sessions have ended. Tell them the "
                "new password yourself: Taflor sends it nowhere."
            )
            % {"name": account.username},
        )
        return redirect("games:game", game.key)
    return render(
        request,
        "taflor_standalone/account_password.html",
        {"game": game, "account": account, "form": form},
    )


@game_login_required
@require_POST
def remove_member(request, game, user_id):
    game = gm_membership(request.user, game).game
    with transaction.atomic():
        # Locked, so two GMs removing each other can't leave the game without
        # one. The requester's own role is read again under the lock: a GM
        # removed meanwhile removes nobody.
        members = locked_members(game, request.user)
        removed = next((m for m in members if m.user_id == user_id), None)
        if removed is None:
            raise Http404
        gms = [m for m in members if m.role == ROLE_GM]
        if removed.role == ROLE_GM and len(gms) == 1:
            messages.error(request, _("A game needs a game master."))
            return redirect("games:game", game.key)
        removed.delete()
        audit.record(
            MEMBER_REMOVE,
            actor=request.user,
            target=member_name(removed.user),
            game=game,
            detail={"user": removed.user_id, "role": removed.role},
        )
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

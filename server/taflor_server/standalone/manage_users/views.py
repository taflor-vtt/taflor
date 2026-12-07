"""The Users screen of the management UI (SPEC §11.1, §4).

- An instance admin sees every account with its roles (instance admin, its
  games' roles), can end all of an account's sessions, and switches the auth
  methods (``auth.methods``) unless the operator set them.
- A GM sees the game accounts and the open invites of the games they lead,
  and nothing of other games. Making accounts and invites stays on the game
  page (M1-4, M1-6), which the screen links to.

Every change writes an audit row. Ending sessions deletes the sessions the
index lists (``accounts.sessions``), and the table sockets of those sessions
close at their next recheck.
"""

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from taflor_server.installs import audit
from taflor_server.manage.access import manage_view
from taflor_server.manage.views import render_page
from taflor_server.models import Game
from taflor_server.standalone.accounts import sessions
from taflor_server.standalone.manage_users.forms import AUTH_METHODS, AuthMethodsForm
from taflor_server.standalone.models import (
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
    UserSession,
    instance_setting,
    instance_setting_lock,
)

#: Accounts per page of the admin's list.
USERS_PAGE_SIZE = 50
DEFAULT_METHODS = ["password", "game-account"]
SESSIONS_END = "sessions.end"
SETTING_CHANGE = "setting.change"


def admin_ids(user_ids):
    """Which of ``user_ids`` are instance admins (``is_instance_admin``), in one query: active
    superusers and the holders of ``table.manage_instance``, by themselves or by a group."""
    held = Q(
        user_permissions__codename="manage_instance",
        user_permissions__content_type__app_label="table",
    ) | Q(
        groups__permissions__codename="manage_instance",
        groups__permissions__content_type__app_label="table",
    )
    return set(
        get_user_model()
        .objects.filter(Q(is_superuser=True) | held, pk__in=user_ids, is_active=True)
        .values_list("pk", flat=True)
    )


def users_page(request):
    """The admin's page of accounts, each with its memberships, its game account, whether
    it is an instance admin and its indexed sessions."""
    users = (
        get_user_model()
        .objects.select_related("game_account__game")
        .prefetch_related(
            Prefetch(
                "game_memberships",
                queryset=Membership.objects.select_related("game").order_by(
                    "game__name"
                ),
            )
        )
        .order_by("username", "pk")
    )
    page = Paginator(users, USERS_PAGE_SIZE).get_page(request.GET.get("page"))
    ids = [user.pk for user in page.object_list]
    admins = admin_ids(ids)
    counts = dict(
        UserSession.objects.filter(user_id__in=ids)
        .values("user_id")
        .annotate(n=Count("pk"))
        .values_list("user_id", "n")
    )
    for user in page.object_list:
        user.manage_admin = user.pk in admins
        user.manage_sessions = counts.get(user.pk, 0)
        user.manage_account = getattr(user, "game_account", None)
    return page


def games_with_people(access):
    """The games ``access`` sees (an admin all, a GM the ones they lead), each with its game
    accounts and its invites that aren't revoked."""
    games = Game.objects.order_by("name", "pk")
    if not access.is_admin:
        games = games.filter(pk__in=access.led_game_ids)
    games = list(games)
    ids = [game.pk for game in games]
    accounts, invites = {}, {}
    for account in GameAccount.objects.filter(game_id__in=ids).select_related("user"):
        accounts.setdefault(account.game_id, []).append(account)
    now = timezone.now()
    for invite in Invite.objects.filter(game_id__in=ids, revoked_at=None):
        invite.works = invite.usable(now)
        invites.setdefault(invite.game_id, []).append(invite)
    for game in games:
        game.manage_accounts = accounts.get(game.pk, [])
        game.manage_invites = invites.get(game.pk, [])
        # The game page, where accounts and invites are made, is for its GMs.
        game.manage_led = game.pk in access.led_game_ids
    return games


def auth_form(data=None):
    return AuthMethodsForm(
        data,
        methods=instance_setting(AUTH_METHODS, DEFAULT_METHODS) or [],
        lock=instance_setting_lock(AUTH_METHODS),
    )


def render_users(request, form=None, status=200):
    access = request.manage
    context = {
        "section": "users",
        "games": games_with_people(access),
        "sessions_kept": sessions.sessions_kept(),
        "ended": request.GET.get("ended", ""),
        "saved": request.GET.get("saved") == "1",
    }
    if access.is_admin:
        context["page"] = users_page(request)
        context["auth_form"] = form or auth_form()
    return render_page(
        request, "taflor_manage_users/users.html", context, status=status
    )


@require_safe
@manage_view(gm=True)
def users(request):
    return render_users(request)


@require_POST
@manage_view()
def end_sessions(request, user_id):
    """End every indexed session of the account: an admin only."""
    if not sessions.sessions_kept():
        raise Http404
    user = get_object_or_404(get_user_model(), pk=user_id)
    ended = sessions.end_sessions(user)
    account = GameAccount.objects.select_related("game").filter(user=user).first()
    audit.record(
        SESSIONS_END,
        actor=request.user,
        target=account.username if account else user.get_username(),
        game=account.game if account else None,
        detail={"sessions": ended},
    )
    return redirect(f"{reverse('standalone_users:list')}?ended={user.pk}")


@require_POST
@manage_view()
def auth_methods(request):
    """Switch game accounts on or off, unless the operator set ``auth.methods``."""
    form = auth_form(request.POST)
    if not form.is_valid():
        return render_users(request, form, status=400)
    if form.lock is None:
        old = instance_setting(AUTH_METHODS, DEFAULT_METHODS) or []
        new = form.methods()
        if list(old) != new:
            InstanceSetting.objects.update_or_create(
                key=AUTH_METHODS, defaults={"value": new}
            )
            audit.record(
                SETTING_CHANGE,
                actor=request.user,
                target=AUTH_METHODS,
                detail={"from": list(old), "to": new},
            )
    return redirect(f"{reverse('standalone_users:list')}?saved=1")

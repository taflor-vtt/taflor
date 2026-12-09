"""The Users screen of the management UI (SPEC §11.1, §4).

- An instance admin adds instance accounts (``account_new``: name, password, no admin
  rights) and sees every account with its roles (instance admin, its
  games' roles) and its logins at OIDC providers, can end all of an account's
  sessions and remove a linked login, and switches the auth methods
  (``auth.methods``) unless the operator set them.
- The admin adds, changes and removes the OIDC providers kept in the database
  (``auth.oidc``, ``providers``) on a page per provider, which shows the
  redirect URI to register at the provider. The operator file's providers are
  shown there and keep their fields. No page takes a client secret: it comes
  only from the environment or ``taflor.toml`` (SPEC §4.2).
- A GM sees the game accounts and the open invites of the games they lead,
  and nothing of other games. Making accounts and invites stays on the game
  page (M1-4, M1-6), which the screen links to.

Every change writes an audit row. Ending sessions deletes the sessions the
index lists (``accounts.sessions``), and the table sockets of those sessions
close at their next recheck.
"""

import os

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from taflor_server.installs import audit
from taflor_server.manage.access import manage_view
from taflor_server.manage.views import render_page
from taflor_server.models import Game
from taflor_server.standalone.accounts import providers as provider_config
from taflor_server.standalone.accounts import sessions
from taflor_server.standalone.accounts.logins import IDENTITY_UNLINK
from taflor_server.standalone.accounts.methods import (
    DEFAULT_METHODS,
    extension_methods,
    switch,
)
from taflor_server.standalone.accounts.oidc_views import redirect_uri
from taflor_server.standalone.environment import FILE_SUFFIX
from taflor_server.standalone.manage_users.forms import (
    AUTH_METHODS,
    AccountForm,
    AuthMethodsForm,
    ProviderForm,
)
from taflor_server.standalone.models import (
    ExternalIdentity,
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
    instance_setting,
    instance_setting_lock,
)

#: Accounts per page of the admin's list.
USERS_PAGE_SIZE = 50
SESSIONS_END = "sessions.end"
ACCOUNT_CREATE = "account.create"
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
    """The admin's page of accounts, each with its memberships, its game account and whether
    it is an instance admin."""
    users = (
        get_user_model()
        .objects.select_related("game_account__game")
        .prefetch_related(
            Prefetch(
                "game_memberships",
                queryset=Membership.objects.select_related("game").order_by(
                    "game__name"
                ),
            ),
            Prefetch(
                "external_identities",
                queryset=ExternalIdentity.objects.order_by("created_at"),
            ),
        )
        .order_by("username", "pk")
    )
    page = Paginator(users, USERS_PAGE_SIZE).get_page(request.GET.get("page"))
    ids = [user.pk for user in page.object_list]
    admins = admin_ids(ids)
    labels = {name: found.label for name, found in provider_config.providers().items()}
    for user in page.object_list:
        user.manage_admin = user.pk in admins
        user.manage_account = getattr(user, "game_account", None)
        user.manage_logins = list(user.external_identities.all())
        for identity in user.manage_logins:
            identity.label = labels.get(identity.provider, identity.provider)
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
        extension_methods=extension_methods(),
    )


def secret_origin(provider):
    """Where the provider's client secret comes from: ``"env"`` (its variable, or the file the
    variable with ``_FILE`` names), ``"file"`` (taflor.toml), or ``""`` for a public client."""
    variable = provider_config.secret_env(provider.name)
    if os.environ.get(variable) or os.environ.get(variable + FILE_SUFFIX):
        return "env"
    return "file" if provider.client_secret else ""


def provider_rows():
    """The providers for the Users screen, each with whether ``auth.methods`` offers it."""
    listed = instance_setting(AUTH_METHODS, DEFAULT_METHODS) or []
    return [
        {
            "provider": provider,
            "offered": provider.method_id in listed,
            "secret": secret_origin(provider),
        }
        for provider in provider_config.providers().values()
    ]


def stored_providers():
    """The providers kept in the database (``auth.oidc``), as stored."""
    row = InstanceSetting.objects.filter(key=provider_config.SETTING).first()
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def _save_providers(request, name, old, new, value):
    InstanceSetting.objects.update_or_create(
        key=provider_config.SETTING, defaults={"value": value}
    )
    audit.record(
        SETTING_CHANGE,
        actor=request.user,
        target=provider_config.SETTING,
        detail={"provider": name, "from": old, "to": new},
    )


def _offer(request, method_id, on):
    """Switch ``method_id`` in ``auth.methods`` unless the operator set it, with its audit
    row."""
    if instance_setting_lock(AUTH_METHODS):
        return
    old = list(instance_setting(AUTH_METHODS, DEFAULT_METHODS) or [])
    new = switch(old, method_id, on)
    if old != new:
        InstanceSetting.objects.update_or_create(
            key=AUTH_METHODS, defaults={"value": new}
        )
        audit.record(
            SETTING_CHANGE,
            actor=request.user,
            target=AUTH_METHODS,
            detail={"from": old, "to": new},
        )


def render_users(request, form=None, status=200):
    access = request.manage
    context = {
        "section": "users",
        "games": games_with_people(access),
        "sessions_kept": sessions.sessions_kept(),
        "sessions_listed": sessions.sessions_listed(),
        "ended": request.GET.get("ended", ""),
        "saved": request.GET.get("saved") == "1",
    }
    if access.is_admin:
        context["page"] = users_page(request)
        context["auth_form"] = form or auth_form()
        context["providers"] = provider_rows()
        context["unlinked"] = request.GET.get("unlinked") == "1"
    return render_page(
        request, "taflor_manage_users/users.html", context, status=status
    )


@require_safe
@manage_view(gm=True)
def users(request):
    return render_users(request)


@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters("password1", "password2")
@manage_view()
def account_new(request):
    """A new instance account: an admin only. Its owner logs in with the name and password
    the admin passes on, and can change the password on their account page."""
    form = AccountForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            audit.record(
                ACCOUNT_CREATE,
                actor=request.user,
                target=user.get_username(),
                detail={"method": "password"},
            )
        messages.success(
            request,
            _(
                "The account %(name)s is ready. Pass its name and password on to its owner."
            )
            % {"name": user.get_username()},
        )
        return redirect("standalone_users:list")
    return render_page(
        request,
        "taflor_manage_users/account_new.html",
        {"section": "users", "form": form},
        status=400 if form.is_bound else 200,
    )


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


def _provider_page(request, form, provider, *, status=200):
    name = provider.name if provider is not None else None
    context = {
        "section": "users",
        "form": form,
        "provider": provider,
        "secret": secret_origin(provider) if provider is not None else "",
        "secret_env": provider_config.secret_env(name or "<name>"),
        "redirect_uri": redirect_uri(request, provider) if provider is not None else "",
        "public_url": instance_setting("instance.public_url", ""),
        "saved": request.GET.get("saved") == "1",
    }
    return render_page(
        request, "taflor_manage_users/provider.html", context, status=status
    )


@manage_view()
def provider(request, name=None):
    """A provider's page: a new one without ``name``. Saving writes the database's provider
    and switches ``auth.methods``, each where the operator didn't set it."""
    found = provider_config.providers().get(name) if name is not None else None
    if name is not None and found is None:
        raise Http404
    listed = instance_setting(AUTH_METHODS, DEFAULT_METHODS) or []
    form = ProviderForm(
        request.POST if request.method == "POST" else None,
        provider=found,
        offered=found is not None and found.method_id in listed,
        methods_lock=instance_setting_lock(AUTH_METHODS),
    )
    if request.method != "POST":
        return _provider_page(request, form, found)
    if not form.editable or not form.is_valid():
        return _provider_page(request, form, found, status=400)
    name = form.cleaned_data["name"]
    if found is None or not found.locked:
        try:
            data = form.stored()
        except ValueError as error:
            form.add_error(None, str(error))
            return _provider_page(request, form, found, status=400)
        stored = stored_providers()
        old = stored.get(name)
        if old != data:
            stored[name] = data
            _save_providers(request, name, old, data, stored)
    _offer(request, provider_config.METHOD_PREFIX + name, form.cleaned_data["offered"])
    return redirect(f"{reverse('standalone_users:provider', args=[name])}?saved=1")


@require_POST
@manage_view()
def provider_delete(request, name):
    """Remove a provider of the database, and its entry in ``auth.methods``. The logins
    linked to it stay, so adding it again with the same issuer brings them back."""
    stored = stored_providers()
    found = provider_config.providers().get(name)
    if name not in stored or (found is not None and found.locked):
        raise Http404
    old = stored.pop(name)
    _save_providers(request, name, old, None, stored)
    _offer(request, provider_config.METHOD_PREFIX + name, False)
    return redirect(f"{reverse('standalone_users:list')}?saved=1")


@require_POST
@manage_view()
def identity_unlink(request, pk):
    """Remove a login at a provider from an account: an admin only."""
    identity = get_object_or_404(ExternalIdentity.objects.select_related("user"), pk=pk)
    identity.delete()
    audit.record(
        IDENTITY_UNLINK,
        actor=request.user,
        target=identity.user.get_username(),
        detail={"method": provider_config.METHOD_PREFIX + identity.provider},
    )
    return redirect(f"{reverse('standalone_users:list')}?unlinked=1")

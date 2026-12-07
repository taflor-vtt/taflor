"""The game-account pages: a game's login and the password change."""

from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters

from taflor_server.models import Game
from taflor_server.standalone.accounts import sessions
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.accounts.forms import GameLoginForm
from taflor_server.standalone.models import instance_setting

#: The auth methods an instance offers unless ``auth.methods`` says otherwise
#: (SPEC §4.2; the setup wizard sets it).
DEFAULT_METHODS = ["password", "game-account"]


def game_page(game):
    return f"/g/{game.key}/"


def game_accounts_on():
    """Whether the instance offers game accounts (``auth.methods``)."""
    return "game-account" in (instance_setting("auth.methods", DEFAULT_METHODS) or [])


@sensitive_post_parameters("password")
@csrf_protect
@never_cache
def login_view(request, game):
    """``g/<game>/login/``: a game account of this game logs in here and
    nowhere else (SPEC §4.1)."""
    if not game_accounts_on():
        raise Http404
    game = get_object_or_404(Game, key=game)
    target = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = ""
    form = GameLoginForm(request, game, request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(
            request,
            form.user,
            backend="taflor_server.standalone.accounts.backends.GameAccountBackend",
        )
        return redirect(target or game_page(game))
    return render(
        request,
        "standalone/accounts/login.html",
        {"form": form, "game": game, "next": target},
    )


@sensitive_post_parameters()
@csrf_protect
@never_cache
@login_required
def password_change_view(request, game):
    """``g/<game>/password/``: a game account changes its own password. The
    password validators run (``PasswordChangeForm``)."""
    game = get_object_or_404(Game, key=game)
    if not is_game_account(request.user) or (
        request.user._taflor_game_account.game_id != game.pk
    ):
        raise Http404
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)
        # A new session key: indexed, so "end all sessions" finds it.
        sessions.index(request, form.user)
        messages.success(request, _("Your password is changed."))
        return redirect(game_page(game))
    return render(
        request,
        "standalone/accounts/password_change.html",
        {"form": form, "game": game},
    )

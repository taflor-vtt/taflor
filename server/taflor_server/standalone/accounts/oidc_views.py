"""The pages of the ``oidc:<name>`` methods, under ``auth/oidc:<name>/`` (SPEC §4.2).

- ``start/``: the login starts. ``next`` says where to go afterwards, ``invite`` the token of
  the invite the login follows. The browser goes on to the provider.
- ``callback/``: the provider sends the browser back here. The redirect URI an admin registers
  at the provider is this page's address under ``instance.public_url``.

After the callback the person is logged in when a user has this identity ``(issuer, sub)``. A
login nobody has yet makes an account when the provider allows it (``create_accounts``) or when
it follows an invite, which admits the person. It is never linked to an existing account by its
e-mail address: linking is a step the user starts while logged in (§4.2). Following an invite
joins its game.

Both pages are rate limited with the password login's limits per client address
(``limits``), and every failed callback counts. A logged-in user who opens ``start/`` goes
straight on to ``next``.
"""

import logging
import re
import unicodedata

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from taflor_server.installs import audit
from taflor_server.standalone.accounts import limits, methods, oidc
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.models import ExternalIdentity, Invite, instance_setting

logger = logging.getLogger(__name__)

BACKEND = "taflor_server.standalone.accounts.backends.OidcBackend"
#: The audit action of an account an OIDC login made.
ACCOUNT_CREATE = "account.create"
#: A made-up username: Django's username characters without ``+``, so it never looks like a
#: game account's ``ga+<game>+<name>``.
USERNAME_DROP = re.compile(r"[^\w.@-]")
MAX_USERNAME = 40


def _provider(name):
    provider = methods.oidc_provider(name)
    if provider is None:
        raise Http404
    return provider


def _safe_next(request, target):
    if isinstance(target, str) and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


def redirect_uri(request, provider):
    """The callback's address: under ``instance.public_url`` when the instance knows it, as the
    admin registers it at the provider, else under the host the request named."""
    callback = reverse("oidc:callback", args=[provider.name])
    public = (instance_setting("instance.public_url", "") or "").rstrip("/")
    return f"{public}{callback}" if public else request.build_absolute_uri(callback)


def _failed(request, provider, message, status=400):
    return render(
        request,
        "taflor_standalone/accounts/oidc_failed.html",
        {"provider": provider, "message": message},
        status=status,
    )


def _too_many(request, provider):
    return _failed(
        request,
        provider,
        _("Too many failed logins from here. Please wait a quarter of an hour."),
        status=429,
    )


@never_cache
def start(request, provider):
    provider = _provider(provider)
    target = _safe_next(request, request.GET.get("next"))
    if request.user.is_authenticated:
        return redirect(target or "/")
    if limits.blocked(request, None):
        return _too_many(request, provider)
    invite = None
    token = request.GET.get("invite")
    if token:
        invite = Invite.objects.for_token(token)
        if invite is None or not invite.usable():
            return render(request, "taflor_standalone/invite_gone.html", status=404)
    try:
        url = oidc.begin(
            request,
            provider,
            redirect_uri=redirect_uri(request, provider),
            next=target,
            invite=invite.pk if invite else None,
        )
    except oidc.OidcError as error:
        return _failed(request, provider, error.message, status=502)
    return HttpResponseRedirect(url)


@never_cache
def callback(request, provider):
    provider = _provider(provider)
    if limits.blocked(request, None):
        return _too_many(request, provider)
    try:
        claims, flow = oidc.finish(request, provider, request.GET)
    except oidc.OidcError as error:
        if error.counts:
            limits.failed(request, None)
        return _failed(request, provider, error.message)
    invite = (
        Invite.objects.filter(pk=flow["invite"]).first() if flow["invite"] else None
    )
    identity = (
        ExternalIdentity.objects.select_related("user")
        .filter(issuer=provider.issuer, subject=claims["sub"])
        .first()
    )
    joined = None
    if identity is not None:
        user = identity.user
        if not user.is_active or is_game_account(user):
            return _failed(
                request, provider, _("This account can't log in here."), status=403
            )
    elif provider.create_accounts or (invite is not None and invite.usable()):
        try:
            user, joined = _create(provider, claims, invite)
        except _InviteGone:
            return render(request, "taflor_standalone/invite_gone.html", status=404)
    elif flow["invite"]:
        # The invite that would have admitted the person stopped working meanwhile.
        return render(request, "taflor_standalone/invite_gone.html", status=404)
    else:
        return _failed(
            request,
            provider,
            _(
                "No account here belongs to this %(provider)s login. Ask a game master for "
                "an invite."
            )
            % {"provider": provider.label},
            status=403,
        )
    # The login's audit row names the method (sessions.logged_in).
    request.taflor_auth_method = provider.method_id
    login(request, user, backend=BACKEND)
    ExternalIdentity.objects.filter(
        issuer=provider.issuer, subject=claims["sub"]
    ).update(last_login_at=timezone.now())
    if invite is not None and joined is None:
        joined = _join(request, invite, user)
    if joined is not None:
        messages.success(
            request, _("You joined %(game)s.") % {"game": joined.game.name}
        )
        return redirect("games:game", joined.game.key)
    return redirect(flow["next"] or "/")


class _InviteGone(Exception):
    pass


def _join(request, invite, user):
    """Join ``invite``'s game after a login with an identity the user had. The membership, or
    None when the invite stopped working meanwhile or the user is a member already."""
    from taflor_server.standalone.invites.views import InviteGone, join
    from taflor_server.standalone.models import Membership

    if Membership.objects.filter(game_id=invite.game_id, user=user).exists():
        return None
    try:
        return join(invite.pk, user)
    except InviteGone:
        messages.error(request, _("The invite no longer works."))
        return None


def username_for(claims, provider):
    """A free username from the claims: ``preferred_username``, else ``name``, else the
    provider's name. Only Django's username characters without ``+``, numbered while taken."""
    User = get_user_model()
    wanted = ""
    for field in ("preferred_username", "name"):
        value = claims.get(field)
        if isinstance(value, str) and value.strip():
            wanted = value
            break
    wanted = USERNAME_DROP.sub("-", unicodedata.normalize("NFKC", wanted).strip())
    wanted = wanted.strip("-.")[:MAX_USERNAME] or provider.name
    candidate, number = wanted, 1
    while User.objects.filter(username__iexact=candidate).exists():
        number += 1
        candidate = f"{wanted[: MAX_USERNAME - 6]}-{number}"
    return candidate


def _email(claims):
    """The address the provider vouches for (``email_verified``), else none: the password reset
    sends to it, and a login never links by it."""
    email = claims.get("email")
    if claims.get("email_verified") is not True or not isinstance(email, str):
        return ""
    try:
        validate_email(email)
    except ValidationError:
        return ""
    return email if len(email) <= 254 else ""


def _create(provider, claims, invite):
    """A new account with this identity, and its membership when ``invite`` admits it, all or
    nothing. ``_InviteGone`` when the account needed the invite and it stopped working."""
    from taflor_server.standalone.invites.views import InviteGone, join

    User = get_user_model()
    needs_invite = not provider.create_accounts
    for _attempt in range(3):
        try:
            with transaction.atomic():
                user = User(
                    username=username_for(claims, provider), email=_email(claims)
                )
                user.set_unusable_password()
                user.save()
                ExternalIdentity.objects.create(
                    user=user,
                    issuer=provider.issuer,
                    subject=claims["sub"],
                    provider=provider.name,
                )
                joined = None
                if invite is not None:
                    try:
                        joined = join(invite.pk, user)
                    except InviteGone:
                        if needs_invite:
                            raise _InviteGone from None
                audit.record(
                    ACCOUNT_CREATE,
                    actor=user,
                    target=user.get_username(),
                    detail={"method": provider.method_id},
                )
                return user, joined
        except IntegrityError:
            # The name was taken meanwhile, or the same login made its account in another
            # request: then that account logs in.
            identity = (
                ExternalIdentity.objects.select_related("user")
                .filter(issuer=provider.issuer, subject=claims["sub"])
                .first()
            )
            if identity is not None:
                return identity.user, None
    raise IntegrityError("no free username")


urlpatterns = [
    path("start/", start, name="start"),
    path("callback/", callback, name="callback"),
]

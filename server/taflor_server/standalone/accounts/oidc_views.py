"""The pages of the ``oidc:<name>`` methods, under ``auth/oidc:<name>/`` (SPEC §4.2).

- ``start/``: the login starts. ``next`` says where to go afterwards, ``invite`` the token of
  the invite the login follows. The browser goes on to the provider.
- ``connect/``: a logged-in user links a login at the provider to their account (a POST from
  the account page, ``accounts.logins``).
- ``callback/``: the provider sends the browser back here. The redirect URI an admin registers
  at the provider is this page's address under ``instance.public_url``.

After the callback the person is logged in when a user has this identity ``(issuer, sub)``. A
login nobody has yet makes an account when the provider allows it (``create_accounts``) or when
it follows an invite, which admits the person. It is never linked to an existing account by its
e-mail address: linking is the step ``connect/`` starts while the user is logged in (§4.2).
Following an invite joins its game. A connect ends with the identity linked to the user who
started it, unless another account has it.

The pages are rate limited with the password login's limits per client address (``limits``),
and every failed callback counts. A logged-in user who opens ``start/`` goes straight on to
``next``. Every failure is logged at INFO with the provider and the reason, never with a token
or a code, so an admin sees why a provider refuses.
"""

import logging
import re
import unicodedata

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponseForbidden, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from taflor_server.installs import audit
from taflor_server.standalone.accounts import limits, methods, oidc
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.models import ExternalIdentity, Invite, instance_setting

logger = logging.getLogger(__name__)

BACKEND = "taflor_server.standalone.accounts.backends.OidcBackend"
#: The audit actions of an account an OIDC login made and of a login a user linked.
ACCOUNT_CREATE = "account.create"
IDENTITY_LINK = "identity.link"
#: A made-up username: ASCII letters, digits and ``.@_-``. Without ``+``, so it never looks
#: like a game account's ``ga+<game>+<name>``, and without other scripts, so a name such as
#: "аdmin" with a Cyrillic "а" can't pass for "admin" in a member list.
USERNAME_DROP = re.compile(r"[^A-Za-z0-9_.@-]+")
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


def _failed(request, provider, message, status=400, reason=None):
    if reason:
        logger.info("OIDC %s: %s", provider.method_id, reason)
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
        reason="too many failed logins from this address",
    )


def _begin(request, provider, **flow):
    """The redirect to the provider with the flow cookie, or the failure page."""
    try:
        url, browser = oidc.begin(
            request, provider, redirect_uri=redirect_uri(request, provider), **flow
        )
    except oidc.OidcError as error:
        return _failed(
            request, provider, error.message, status=502, reason=error.reason
        )
    response = HttpResponseRedirect(url)
    oidc.set_cookie(response, browser)
    return response


@never_cache
def start(request, provider):
    provider = _provider(provider)
    target = _safe_next(request, request.GET.get("next"))
    if request.user.is_authenticated:
        # Exactly the checked path: ``redirect()`` would read a URL name as one.
        return HttpResponseRedirect(target or "/")
    if limits.blocked(request, None):
        return _too_many(request, provider)
    invite = None
    token = request.GET.get("invite")
    if token:
        invite = Invite.objects.for_token(token)
        if invite is None or not invite.usable():
            return render(request, "taflor_standalone/invite_gone.html", status=404)
    return _begin(request, provider, next=target, invite=invite.pk if invite else None)


@require_POST
@never_cache
def connect(request, provider):
    """A logged-in instance account links a login at the provider (§4.2). A POST from the
    account page, so another site can't start it."""
    from taflor_server.standalone.accounts.logins import LOGINS

    provider = _provider(provider)
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse(LOGINS)}")
    if is_game_account(request.user):
        return HttpResponseForbidden()
    if limits.blocked(request, None):
        return _too_many(request, provider)
    return _begin(request, provider, next=reverse(LOGINS), connect=request.user.pk)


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
        return _failed(request, provider, error.message, reason=error.reason)
    if flow.get("connect") is not None:
        return _connected(request, provider, claims, flow)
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
                request,
                provider,
                _("This account can't log in here."),
                status=403,
                reason=f"the linked account {user.pk} is inactive or a game account",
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
                "No account here belongs to this %(provider)s login. If you have one, log in "
                "with it and connect this login on your account page. Otherwise ask a game "
                "master for an invite."
            )
            % {"provider": provider.label},
            status=403,
            reason="no account has this login, and the provider makes none",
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
    return HttpResponseRedirect(flow["next"] or "/")


def _connected(request, provider, claims, flow):
    """The end of a connect: the identity linked to the user who started it."""
    user = request.user
    if not user.is_authenticated or user.pk != flow["connect"]:
        # The session changed since the connect started: another login, or none.
        limits.failed(request, None)
        return _failed(
            request,
            provider,
            _(
                "You are no longer logged in as the account that started this. Please start again."
            ),
            reason="the connect ended in another session",
        )
    try:
        with transaction.atomic():
            identity, made = ExternalIdentity.objects.get_or_create(
                issuer=provider.issuer,
                subject=claims["sub"],
                defaults={"user": user, "provider": provider.name},
            )
    except IntegrityError:
        identity, made = (
            ExternalIdentity.objects.get(issuer=provider.issuer, subject=claims["sub"]),
            False,
        )
    if identity.user_id != user.pk:
        return _failed(
            request,
            provider,
            _(
                "This %(provider)s login belongs to another account here. Log in with it, or "
                "ask the instance's admin to remove it there."
            )
            % {"provider": provider.label},
            status=409,
            reason=f"the login is linked to account {identity.user_id} already",
        )
    if made:
        audit.record(
            IDENTITY_LINK,
            actor=user,
            target=user.get_username(),
            detail={"method": provider.method_id},
        )
        messages.success(
            request,
            _("Your %(provider)s login is connected. You can log in with it now.")
            % {"provider": provider.label},
        )
    else:
        messages.info(
            request,
            _("This %(provider)s login was connected already.")
            % {"provider": provider.label},
        )
    return HttpResponseRedirect(flow["next"] or "/")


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
    provider's name. ASCII only (``USERNAME_DROP``): accents fall away ("Jörg" is "Jorg"), and
    other letters too, numbered while taken (case ignored)."""
    User = get_user_model()
    wanted = ""
    for field in ("preferred_username", "name"):
        value = claims.get(field)
        if isinstance(value, str) and value.strip():
            wanted = value
            break
    ascii_name = (
        unicodedata.normalize("NFKD", wanted).encode("ascii", "ignore").decode()
    )
    wanted = USERNAME_DROP.sub("-", ascii_name.strip())
    wanted = wanted.strip("-.")[:MAX_USERNAME] or provider.name
    candidate, number = wanted, 1
    while User.objects.filter(username__iexact=candidate).exists():
        number += 1
        candidate = f"{wanted[: MAX_USERNAME - 6]}-{number}"
    return candidate


def _email(claims):
    """The address the provider vouches for (``email_verified``), else none. It is for the
    admins to see: the password reset skips an account without a password, and a login never
    links by it."""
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
    path("connect/", connect, name="connect"),
    path("callback/", callback, name="callback"),
]

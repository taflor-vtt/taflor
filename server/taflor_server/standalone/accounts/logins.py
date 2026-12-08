"""The account page of an instance account, ``accounts/logins/`` (SPEC §4.2): how the user logs
in, the logins at OIDC providers linked to the account, and the buttons that connect another.

- Connecting is the flow ``auth/oidc:<name>/connect/`` (``oidc_views.connect``). It is the only
  way a login at a provider joins an existing account: a login never links by e-mail address.
- Disconnecting removes a linked login. The user keeps at least one way in: their password, or
  another linked login that works, at a provider that is on (the login finds an identity by its
  issuer). A login that doesn't work can always go. An admin can remove any of them on the
  Users screen.

Game accounts have neither: the middleware refuses them on these pages.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from taflor_server.installs import audit
from taflor_server.standalone.accounts import methods
from taflor_server.standalone.accounts.backends import is_game_account
from taflor_server.standalone.models import ExternalIdentity

#: The page's URL name.
LOGINS = "account_logins"
IDENTITY_UNLINK = "identity.unlink"


def method_label(identity, by_name):
    """The label of the identity's provider, or its stored name for one that is gone."""
    provider = by_name.get(identity.provider)
    return provider.label if provider is not None else identity.provider


def working_issuers():
    """The issuers of the providers that are on: a linked login with one of them works."""
    return {method.provider.issuer for method in methods.oidc_methods()}


def may_go(user, identity, issuers):
    """Whether removing ``identity`` leaves ``user`` a way to log in: it doesn't work anyway,
    or the user has a usable password or another linked login that works."""
    if identity.issuer not in issuers or user.has_usable_password():
        return True
    return (
        ExternalIdentity.objects.filter(user=user, issuer__in=issuers)
        .exclude(pk=identity.pk)
        .exists()
    )


def _account(request):
    if is_game_account(request.user):
        raise Http404
    return request.user


@login_required
def logins(request):
    user = _account(request)
    enabled = methods.oidc_methods()
    by_name = {method.provider.name: method.provider for method in enabled}
    identities = list(ExternalIdentity.objects.filter(user=user).order_by("created_at"))
    linked_issuers = {identity.issuer for identity in identities}
    issuers = working_issuers()
    for identity in identities:
        identity.label = method_label(identity, by_name)
        identity.works = identity.issuer in issuers
        identity.removable = may_go(user, identity, issuers)
    return render(
        request,
        "taflor_standalone/accounts/logins.html",
        {
            "identities": identities,
            "has_password": user.has_usable_password(),
            "connectable": [
                method
                for method in enabled
                if method.provider.issuer not in linked_issuers
            ],
        },
    )


@require_POST
@login_required
def disconnect(request, pk):
    user = _account(request)
    identity = get_object_or_404(ExternalIdentity, pk=pk, user=user)
    by_name = {
        method.provider.name: method.provider for method in methods.oidc_methods()
    }
    label = method_label(identity, by_name)
    with transaction.atomic():
        # One disconnect at a time per account, on the locked user row: two at once could each
        # see the other's login as the way that stays, and remove both.
        locked = get_user_model().objects.select_for_update().get(pk=user.pk)
        allowed = may_go(locked, identity, working_issuers())
        # A disconnect of the same login that ran first has deleted it already: nothing to audit.
        if allowed and ExternalIdentity.objects.filter(pk=identity.pk).delete()[0]:
            audit.record(
                IDENTITY_UNLINK,
                actor=user,
                target=user.get_username(),
                detail={"method": f"oidc:{identity.provider}"},
            )
    if not allowed:
        messages.error(
            request,
            _(
                "Your %(provider)s login stays: without it you couldn't log in any more. "
                "Connect another login first."
            )
            % {"provider": label},
        )
        return redirect(LOGINS)
    messages.success(
        request, _("Your %(provider)s login is disconnected.") % {"provider": label}
    )
    return redirect(LOGINS)

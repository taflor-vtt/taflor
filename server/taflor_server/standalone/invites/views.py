"""Invites (SPEC §4.5): a game's GMs create, list and revoke them on the game
page, and ``i/<token>/`` lets the link's follower join.

The follower joins as a member with the invite's role, by logging in (any
account of the instance, ``LOGIN_URL``), by creating a game account for the
game, or by logging in at an OIDC provider that is on. Only that last way
makes an instance account, since the invite admits the person
(``accounts.oidc_views``). An unknown, expired, revoked
or used up token gets one neutral page. Tokens are 32 random bytes, so
nobody guesses one, and the page needs no rate limit.

Joining counts a use under a lock on the invite (``select_for_update``) and
checks it again there, so two followers can't both take its last use. A
member who follows it again stays as they are and uses nothing.
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from taflor_server.standalone.accounts import methods
from taflor_server.standalone.accounts.views import game_accounts_on
from taflor_server.standalone.games.views import game_login_required, gm_membership
from taflor_server.standalone.invites.forms import GameAccountForm, InviteForm
from taflor_server.standalone.models import GameAccount, Invite, Membership

GAME_BACKEND = "taflor_server.standalone.accounts.backends.GameAccountBackend"


class InviteGone(Exception):
    """The invite stopped working since the page was shown."""


def join(invite_id, user):
    """Make ``user`` a member through the invite ``invite_id``: under a lock
    on the invite, which must still work. A member stays as they are and
    uses nothing. Returns the membership. ``InviteGone`` otherwise."""
    with transaction.atomic():
        invite = Invite.objects.select_for_update().filter(pk=invite_id).first()
        if invite is None or not invite.usable():
            raise InviteGone
        membership = Membership.objects.filter(
            game_id=invite.game_id, user=user
        ).first()
        if membership is not None:
            return membership
        try:
            with transaction.atomic():
                membership = Membership.objects.create(
                    game_id=invite.game_id, user=user, role=invite.role
                )
        except IntegrityError:
            # Joined meanwhile by another request of the same user.
            return Membership.objects.get(game_id=invite.game_id, user=user)
        Invite.objects.filter(pk=invite.pk).update(uses=F("uses") + 1)
        return membership


def gone(request):
    return render(request, "taflor_standalone/invite_gone.html", status=404)


def follow(request, token):
    """``i/<token>/``: the game's name, and a way in."""
    invite = Invite.objects.select_related("game").for_token(token)
    if invite is None or not invite.usable():
        return gone(request)
    game = invite.game
    user = request.user
    account = getattr(user, "game_account", None) if user.is_authenticated else None
    if (
        user.is_authenticated
        and Membership.objects.filter(game=game, user=user).exists()
    ):
        return redirect("games:game", game.key)
    form = None
    if request.method == "POST" and user.is_authenticated and account is None:
        try:
            join(invite.pk, user)
        except InviteGone:
            return gone(request)
        messages.success(request, _("You joined %(game)s.") % {"game": game.name})
        return redirect("games:game", game.key)
    if not user.is_authenticated and game_accounts_on():
        form = GameAccountForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            try:
                user = create_and_join(invite, form)
            except InviteGone:
                return gone(request)
            except ValidationError as error:
                for field, errors in error.message_dict.items():
                    field = {"password": "password1"}.get(field, field)
                    form.add_error(field if field in form.fields else None, errors)
            else:
                login(request, user, backend=GAME_BACKEND)
                messages.success(
                    request, _("You joined %(game)s.") % {"game": game.name}
                )
                return redirect("games:game", game.key)
    back = urlencode({"next": request.get_full_path()})
    # An OIDC login that follows the invite joins at once and may make the account (§4.2).
    other_logins = (
        [
            (method.label, method.login_url(request, invite=token))
            for method in methods.oidc_methods()
        ]
        if not user.is_authenticated
        else []
    )
    return render(
        request,
        "taflor_standalone/invite.html",
        {
            "invite": invite,
            "game": game,
            "form": form,
            "game_account": account,
            # A game account of this game whose membership a GM removed.
            "own_game_account": account is not None and account.game_id == game.pk,
            "login_url": f"{resolve_url(settings.LOGIN_URL)}?{back}",
            "other_logins": other_logins,
            "game_login_url": f"{reverse('accounts:login', args=[game.key])}?{back}"
            if form is not None
            else None,
        },
    )


def create_and_join(invite, form):
    """A new game account from ``form`` that joins through ``invite``, all or
    nothing. ``ValidationError`` for a name or password ``create_account``
    refuses."""
    with transaction.atomic():
        account = GameAccount.create_account(
            invite.game,
            form.cleaned_data["username"],
            form.cleaned_data["password1"],
            created_by=invite.created_by,
        )
        join(invite.pk, account.user)
    return account.user


@never_cache
@game_login_required
@require_POST
def create(request, game):
    """A GM's new invite. Its link is on the answer page and nowhere else,
    which no cache keeps, so the browser's history doesn't show it again."""
    game = gm_membership(request.user, game).game
    form = InviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("The invite wasn't created: check its fields."))
        return redirect("games:game", game.key)
    invite, token = Invite.create(
        game,
        role=form.cleaned_data["role"],
        expires_at=form.expires_at(),
        max_uses=form.cleaned_data["max_uses"],
        created_by=request.user,
    )
    link = request.build_absolute_uri(reverse("invites:follow", args=[token]))
    return render(
        request,
        "taflor_standalone/invite_created.html",
        {"game": game, "invite": invite, "link": link},
    )


@game_login_required
@require_POST
def revoke(request, game, invite_id):
    """A GM ends an invite of their game at once."""
    game = gm_membership(request.user, game).game
    invite = get_object_or_404(Invite, pk=invite_id, game=game)
    if invite.revoked_at is None:
        invite.revoked_at = timezone.now()
        invite.save(update_fields=["revoked_at", "modified_at"])
    messages.success(request, _("The invite no longer works."))
    return redirect("games:game", game.key)


def game_invites(game):
    """The invites of ``game`` its GMs see: the ones not revoked, newest
    first, each with whether it still works."""
    now = timezone.now()
    invites = list(
        Invite.objects.filter(game=game, revoked_at=None).select_related("created_by")
    )
    for invite in invites:
        invite.works = invite.usable(now)
    return invites

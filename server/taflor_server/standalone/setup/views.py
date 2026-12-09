"""The setup wizard (SPEC §2.4): ``/setup/`` while setup is open, 404 once it is complete.

The steps, in order:

1. ``token``: the setup token from the log or ``<TABLE_DATA_DIR>/setup-token``. Wrong tokens
   are counted per client address (``limits``), and answered with 429 once the count is full.
   The right token always passes. The session keeps the token's digest, so a new
   token (``taflor setup reset``) ends every earlier wizard session.
2. ``checks``: ``standalone.checks``; a failing check holds the wizard here.
3. ``admin``: the first administrator, or a sign-in with an existing one (``taflor
   createadmin``, or a wizard reopened by ``taflor setup reset``). The rest of the wizard runs
   as that superuser.
4. ``instance``: name, public address, default language, time zone (instance settings).
5. ``auth``: the sign-in methods (``auth.methods``).
6. ``plugins``: the base plugins, shown as included.
7. ``game``: the first game and its first table, or none.
8. ``invite``: an invite link to the first game, as its game page makes one.
9. ``finish``: locks the wizard (``state.complete``).

A step opens once every step before it is done. The values land in ``InstanceSetting``.
"""

import functools
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters

from taflor_server import api, bundled
from taflor_server.manage import health
from taflor_server.manage.csp import strict_policy
from taflor_server.models import Game, localized
from taflor_server.standalone import checks, language, time_zone
from taflor_server.standalone.accounts.methods import DEFAULT_METHODS
from taflor_server.standalone.games.views import create_game
from taflor_server.standalone.invites.forms import InviteForm
from taflor_server.standalone.models import (
    ROLE_GM,
    InstanceSetting,
    Invite,
    Membership,
    instance_setting,
)
from taflor_server.standalone.setup import forms, limits, state

logger = logging.getLogger(__name__)

STEPS = (
    "token",
    "checks",
    "admin",
    "instance",
    "auth",
    "plugins",
    "game",
    "invite",
    "finish",
)
#: The steps' titles, for the step list and the page titles.
TITLES = {
    "token": gettext_lazy("Setup token"),
    "checks": gettext_lazy("Checks"),
    "admin": gettext_lazy("Administrator"),
    "instance": gettext_lazy("Instance"),
    "auth": gettext_lazy("Sign-in"),
    "plugins": gettext_lazy("Plugins"),
    "game": gettext_lazy("First game"),
    "invite": gettext_lazy("Invite"),
    "finish": gettext_lazy("Finish"),
}

#: What each step is about, in a line below its title.
INTROS = {
    "token": gettext_lazy("The token shows that you run this server."),
    "checks": gettext_lazy(
        "Taflor checks the database, the data directory, the disk and Redis."
    ),
    "admin": gettext_lazy("The account that manages this instance."),
    "instance": gettext_lazy(
        "The name and address of this instance, and its defaults."
    ),
    "auth": gettext_lazy("How people sign in to this instance."),
    "plugins": gettext_lazy("The plugins that come with Taflor."),
    "game": gettext_lazy("A game with its first table, so you can play right away."),
    "invite": gettext_lazy("A link that brings your players into the game."),
    "finish": gettext_lazy("Check what you set and lock the wizard."),
}

#: Session keys: the digest of the entered token, the steps done, the first game's pk.
SESSION_TOKEN = "taflor-setup-token"
SESSION_DONE = "taflor-setup-done"
SESSION_GAME = "taflor-setup-game"
#: The invite the wizard made, ``{"pk"}``, until setup finishes, and its ``link`` until the
#: invite step has shown it once.
SESSION_INVITE = "taflor-setup-invite"


def _done(request):
    return set(request.session.get(SESSION_DONE, ()))


def mark_done(request, step):
    done = _done(request)
    done.add(step)
    request.session[SESSION_DONE] = sorted(done)


def is_done(request, step):
    if step == "token":
        return state.token_matches(request.session.get(SESSION_TOKEN))
    if step == "admin":
        return request.user.is_active and request.user.is_superuser
    return step in _done(request)


def first_open_step(request):
    for step in STEPS[:-1]:
        if not is_done(request, step):
            return step
    return STEPS[-1]


def posted(request):
    """The form data of a POST (even an empty one, an unticked checkbox), else None."""
    return request.POST if request.method == "POST" else None


def step_url(step):
    return reverse(f"setup:{step}")


def wizard_step(step):
    """A wizard step's view: 404 once setup is complete, a redirect to the first open step for
    a step whose predecessors aren't all done."""

    def decorate(view):
        @functools.wraps(view)
        @strict_policy
        @never_cache
        @csrf_protect
        def wrapped(request):
            if state.is_complete():
                raise Http404
            open_step = first_open_step(request)
            if STEPS.index(step) > STEPS.index(open_step):
                return redirect(step_url(open_step))
            return view(request)

        return wrapped

    return decorate


def page(request, step, template, context=None, status=200):
    done = {name for name in STEPS if is_done(request, name)}
    open_index = STEPS.index(first_open_step(request))
    steps = [
        {
            "name": name,
            "title": TITLES[name],
            "url": step_url(name),
            "current": name == step,
            "done": name in done,
            # A step before the first open one can be visited again.
            "reachable": STEPS.index(name) <= open_index,
        }
        for name in STEPS
    ]
    return render(
        request,
        f"taflor_standalone/setup/{template}.html",
        {
            "step": step,
            "title": TITLES[step],
            "intro": INTROS[step],
            "steps": steps,
            "step_number": STEPS.index(step) + 1,
            "step_count": len(STEPS),
            "done_count": len(done),
            # The step before, to go back to (not the token: it is entered once).
            "previous": (
                step_url(STEPS[STEPS.index(step) - 1])
                if STEPS.index(step) > 1
                else None
            ),
            **(context or {}),
        },
        status=status,
    )


def plain_http_with_secure_cookies(request):
    """Whether the browser came over plain HTTP while the cookies are HTTPS-only: the session
    and the CSRF cookie never come back, so no form here can work."""
    return not request.is_secure() and (
        settings.SESSION_COOKIE_SECURE or settings.CSRF_COOKIE_SECURE
    )


@strict_policy
@never_cache
def start(request):
    if state.is_complete():
        raise Http404
    return redirect(step_url(first_open_step(request)))


@sensitive_post_parameters("token")
@wizard_step("token")
def token(request):
    form = forms.TokenForm(posted(request))
    status = 200
    issued = state.token_issued()
    if request.method == "POST" and issued:
        # The right token always passes: behind a proxy that hides the browsers' addresses all
        # share one count, and a stranger's guesses mustn't lock the operator out.
        if form.is_valid() and state.check_token(form.cleaned_data["token"]):
            limits.succeeded(request)
            request.session.cycle_key()
            request.session[SESSION_TOKEN] = state.digest(form.cleaned_data["token"])
            request.session[SESSION_DONE] = []
            logger.info("setup: the setup token was entered")
            return redirect(step_url("checks"))
        limits.failed(request)
        if limits.blocked(request):
            form.add_error(
                None,
                _("Too many wrong tokens. Wait a quarter of an hour and try again."),
            )
            status = 429
        else:
            logger.warning("setup: a wrong setup token")
            form.add_error("token", _("This isn't the setup token."))
    return page(
        request,
        "token",
        "token",
        {
            "form": form,
            "issued": issued,
            "insecure_cookies": plain_http_with_secure_cookies(request),
        },
        status=status,
    )


@wizard_step("checks")
def checks_step(request):
    results = checks.run(checks.ALL)
    failing = not checks.healthy(results)
    if request.method == "POST" and not failing:
        mark_done(request, "checks")
        return redirect(step_url("admin"))
    return page(
        request,
        "checks",
        "checks",
        {
            # The names and labels the dashboard shows (manage.health).
            "results": [
                {
                    "title": health.TITLES.get(result.name, result.name),
                    "status": result.status,
                    "status_label": health.STATUS_LABELS.get(
                        result.status, result.status
                    ),
                    "detail": health.detail_text(result),
                    "hint": result.hint,
                }
                for result in results
            ],
            "failing": failing,
            "insecure_cookies": plain_http_with_secure_cookies(request),
        },
    )


class SuperuserLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_superuser:
            raise self.get_invalid_login_error()


@sensitive_post_parameters("password", "password1", "password2")
@wizard_step("admin")
def admin(request):
    if request.user.is_authenticated and request.user.is_superuser:
        if request.method == "POST":
            return redirect(step_url("instance"))
        return page(request, "admin", "admin", {"signed_in": True})
    existing = (
        get_user_model().objects.filter(is_superuser=True, is_active=True).exists()
    )
    if existing:
        form = SuperuserLoginForm(request, data=posted(request))
    else:
        form = forms.AdminForm(posted(request))
    if request.method == "POST" and form.is_valid():
        user = form.get_user() if existing else form.save()
        login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
        logger.info(
            "setup: administrator %s %s",
            user.get_username(),
            "signed in" if existing else "created",
        )
        return redirect(step_url("instance"))
    return page(
        request,
        "admin",
        "admin",
        {"form": form, "existing": existing},
    )


def save_settings(values):
    with transaction.atomic():
        for key, value in values.items():
            InstanceSetting.objects.update_or_create(key=key, defaults={"value": value})
    time_zone.forget()
    language.forget()


@wizard_step("instance")
def instance(request):
    values = {
        "name": instance_setting("instance.name", "Taflor"),
        "public_url": instance_setting("instance.public_url")
        or request.build_absolute_uri("/").rstrip("/"),
        "language": instance_setting("instance.language", settings.LANGUAGE_CODE),
        "time_zone": instance_setting("instance.time_zone", settings.TIME_ZONE),
    }
    form = forms.InstanceForm(posted(request), values=values)
    if request.method == "POST" and form.is_valid():
        save_settings(form.changed_settings())
        mark_done(request, "instance")
        return redirect(step_url("auth"))
    return page(request, "instance", "form", {"form": form})


@wizard_step("auth")
def auth(request):
    methods = instance_setting(forms.AUTH_METHODS, DEFAULT_METHODS) or []
    form = forms.AuthForm(
        posted(request), values={"game_accounts": "game-account" in methods}
    )
    if request.method == "POST" and form.is_valid():
        save_settings(form.changed_settings())
        mark_done(request, "auth")
        return redirect(step_url("plugins"))
    return page(request, "auth", "auth", {"form": form})


def base_plugins():
    """The base plugins Taflor brings (SPEC §2.3): ``[{id, title, description}]``."""
    return [
        {
            "id": plugin.id,
            "title": localized(plugin.manifest.get("title"), plugin.id),
            "description": localized(plugin.manifest.get("description")),
        }
        for plugin in bundled.plugins()
        if plugin.folder.parent == bundled.PLUGINS_DIR
    ]


@wizard_step("plugins")
def plugins(request):
    if request.method == "POST":
        mark_done(request, "plugins")
        return redirect(step_url("game"))
    return page(request, "plugins", "plugins", {"plugins": base_plugins()})


def first_game(request):
    """The game the wizard created in this session, or None."""
    pk = request.session.get(SESSION_GAME)
    return Game.objects.filter(pk=pk).first() if pk else None


@wizard_step("game")
def game(request):
    created = first_game(request)
    form = forms.FirstGameForm(None if created else posted(request))
    if request.method == "POST":
        if created or "skip" in request.POST:
            mark_done(request, "game")
            return redirect(step_url("invite"))
        if form.is_valid():
            with transaction.atomic():
                new_game = create_game(form.cleaned_data["game"])
                Membership.objects.create(
                    game=new_game, user=request.user, role=ROLE_GM
                )
                api.create_table(new_game, form.cleaned_data["table"], request.user)
            request.session[SESSION_GAME] = new_game.pk
            mark_done(request, "game")
            logger.info("setup: first game %s created", new_game.key)
            return redirect(step_url("invite"))
    return page(request, "game", "game", {"form": form, "game": created})


def invite_link(request, invite_token):
    """The invite's link, on the public address the instance step stored, else on the address
    the browser uses."""
    path = reverse("invites:follow", args=[invite_token])
    base = instance_setting("instance.public_url")
    return base.rstrip("/") + path if base else request.build_absolute_uri(path)


def wizard_invite(request):
    """The invite the wizard made in this session and its link, ``(invite, link)``, or
    ``(None, None)``: none made, or revoked since."""
    stored = request.session.get(SESSION_INVITE) or {}
    invite = Invite.objects.filter(pk=stored.get("pk"), revoked_at=None).first()
    if invite is None:
        return None, None
    return invite, stored.get("link")


@wizard_step("invite")
def invite(request):
    """An invite link to the first game, made as on the game's page (``invites.forms``). The
    step is done once the link exists. The session keeps the link until the step has shown it
    once, and the invite until setup finishes, so a reload, or a way back from a later step,
    makes no second invite."""
    game = first_game(request)
    invite, link = wizard_invite(request)
    if link and request.method == "GET":
        # Shown now, then forgotten: the session keeps no token longer than it must.
        request.session[SESSION_INVITE] = {"pk": invite.pk}
    creating = "create" in request.POST and invite is None
    form = InviteForm(request.POST if creating else None)
    if request.method == "POST":
        if not creating or game is None:
            mark_done(request, "invite")
            return redirect(step_url("finish"))
        if form.is_valid():
            invite, invite_token = Invite.create(
                game,
                role=form.cleaned_data["role"],
                expires_at=form.expires_at(),
                max_uses=form.cleaned_data["max_uses"],
                created_by=request.user,
            )
            request.session[SESSION_INVITE] = {
                "pk": invite.pk,
                "link": invite_link(request, invite_token),
            }
            mark_done(request, "invite")
            logger.info("setup: invite to %s created", game.key)
            return redirect(step_url("invite"))
    return page(
        request,
        "invite",
        "invite",
        {"game": game, "form": form, "link": link, "invite": invite},
    )


@wizard_step("finish")
def finish(request):
    if request.method == "POST":
        state.complete()
        for key in (SESSION_TOKEN, SESSION_DONE, SESSION_GAME, SESSION_INVITE):
            request.session.pop(key, None)
        logger.info("setup: completed by %s", request.user.get_username())
        messages.success(request, _("Setup is complete."))
        return redirect("/")
    methods = instance_setting(forms.AUTH_METHODS, DEFAULT_METHODS) or []
    return page(
        request,
        "finish",
        "finish",
        {
            "name": instance_setting("instance.name", "Taflor"),
            "public_url": instance_setting("instance.public_url"),
            "game_accounts": "game-account" in methods,
            "game": first_game(request),
        },
    )

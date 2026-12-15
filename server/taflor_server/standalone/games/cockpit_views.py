"""The cockpit's views: the home page (``cockpit``) and a game's cover."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from taflor_server import covers
from taflor_server.manage import status
from taflor_server.manage.access import access_of
from taflor_server.standalone.games import cockpit, cockpit_forms
from taflor_server.standalone.games.cockpit_forms import CoverForm
from taflor_server.standalone.games.views import (
    game_account_of,
    game_login_required,
    gm_membership,
    may_create_games,
)
from taflor_server.uploads import UploadError


@login_required
def home(request):
    """The cockpit: the user's games as cards. An instance admin also sees the systems, the
    plugins, the instance's status and "What's new" (``cockpit``)."""
    account = game_account_of(request.user)
    if account is not None:
        # A game account belongs to one game.
        return redirect("games:game", account.game.key)
    access = access_of(request.user)
    query = request.GET.get("q", "").strip()[:100]
    # An archived game drops out here. Its page and the games screen still have it.
    games = cockpit.cards(request.user, query, access)
    context = {
        "cards": games,
        "query": query,
        "filtered": bool(query),
        "may_create": may_create_games(request.user),
        # The release notes are for whoever runs the instance (UX-2).
        "news": cockpit.news() if access.is_admin else None,
        # The icon bar's status (taflor_ui), for an admin only.
        "status": status.for_request(request),
        "is_admin": access.is_admin,
        "covers": [(name, covers.art_url(name)) for name in covers.DEFAULT_COVERS],
        "cover_form": CoverForm(auto_id="cover-%s"),
    }
    if access.is_admin:
        installed = cockpit.installed_plugins()
        context.update(
            {
                "systems": cockpit.systems(installed),
                "plugins": cockpit.plugins(installed),
                "instance": cockpit.instance(),
            }
        )
    return render(request, "taflor_standalone/home.html", context)


@game_login_required
@require_POST
def change_cover(request, game):
    """A GM gives their game a cover: a picture of their own or one of the default ones
    (``covers``). Back to the cockpit, or with ``back=game`` to the game page, where the
    dialog is too."""
    game = gm_membership(request.user, game).game
    form = CoverForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            cockpit_forms.apply(game, form.cleaned_data)
        except UploadError as error:
            messages.error(request, str(error))
        else:
            messages.success(
                request, _("%(name)s has a new cover.") % {"name": game.name}
            )
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    if request.POST.get("back") == "game":
        return redirect("games:game", game.key)
    return redirect("games:home")

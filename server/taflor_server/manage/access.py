"""Who may open the management UI (SPEC §11.1).

An instance admin (``installs.policy.is_instance_admin``: a superuser or the permission
``table.manage_instance``) opens every screen. A GM opens the screens §11.1 opens to GMs, for
the games they lead (``DefaultHost.led_game_ids``). Whoever the host lets import a game
(``offers_import`` and ``may_import_game``, §11.4) opens the screens that take an import, the
Games list among them, even when they lead no game yet. Everyone else gets a 403 page, and a
visitor who isn't logged in goes to the login.
"""

from dataclasses import dataclass, field
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from taflor_server.host import get_host
from taflor_server.installs.policy import is_instance_admin
from taflor_server.manage import sections
from taflor_server.manage.csp import strict_policy


@dataclass(frozen=True)
class Access:
    """What the request's user may see: ``is_admin``, the games they lead, and whether they
    may import a game (``may_import``)."""

    is_admin: bool
    led_game_ids: tuple = field(default=())
    may_import: bool = False

    def sees_game(self, game_id):
        return self.is_admin or game_id in self.led_game_ids


def access_of(user):
    if user is None or not user.is_authenticated or not user.is_active:
        return Access(False)
    host = get_host()
    return Access(
        is_instance_admin(user),
        tuple(host.led_game_ids(user)),
        host.offers_import() and host.may_import_game(user),
    )


def manage_view(*, gm=False, importer=False):
    """A management screen: the strict policy, never cached, the login for an anonymous
    visitor, 403 unless the user is an instance admin, with ``gm`` leads a game, or with
    ``importer`` may import one. The view finds the ``Access`` at ``request.manage``. Nothing
    here reads the request's body."""

    def decorate(view):
        @wraps(view)
        @strict_policy
        @never_cache
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            access = access_of(request.user)
            if not (
                access.is_admin
                or (gm and access.led_game_ids)
                or (importer and access.may_import)
            ):
                # A page of its own, so the 403 carries the strict policy too.
                return render(
                    request,
                    "taflor_manage/denied.html",
                    {"sections": sections.visible(access), "access": access},
                    status=403,
                )
            request.manage = access
            return view(request, *args, **kwargs)

        return wrapped

    return decorate

"""Who may open the management UI (SPEC §11.1).

An instance admin (``installs.policy.is_instance_admin``: a superuser or the permission
``table.manage_instance``) opens every screen. A GM opens the screens §11.1 opens to GMs, for
the games they lead (``DefaultHost.led_game_ids``). Everyone else gets a 403 page, and a visitor
who isn't logged in goes to the login.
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
    """What the request's user may see: ``is_admin``, and the games they lead."""

    is_admin: bool
    led_game_ids: tuple = field(default=())

    def sees_game(self, game_id):
        return self.is_admin or game_id in self.led_game_ids


def access_of(user):
    if user is None or not user.is_authenticated or not user.is_active:
        return Access(False)
    return Access(is_instance_admin(user), tuple(get_host().led_game_ids(user)))


def manage_view(*, gm=False):
    """A management screen: the strict policy, never cached, the login for an anonymous
    visitor, 403 unless the user is an instance admin, or with ``gm`` leads a game. The view
    finds the ``Access`` at ``request.manage``."""

    def decorate(view):
        @wraps(view)
        @strict_policy
        @never_cache
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            access = access_of(request.user)
            if not (access.is_admin or (gm and access.led_game_ids)):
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

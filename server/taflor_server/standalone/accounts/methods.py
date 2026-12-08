"""The login methods of the standalone host (SPEC §4.2).

Each method is an ``AuthMethod``: an ``id``, a ``label`` to show, the URL its login starts at
(``login_url``) and its own pages (``urls``), which ``urls`` here mounts under ``auth/<id>/``.
The instance setting ``auth.methods`` says which are on. ``password`` is always on, since
without it nobody could manage the instance.

- ``password``: the login of instance accounts at ``accounts/login/`` (``LOGIN_URL``).
- ``game-account``: a game's own login, ``g/<game>/login/``. It has no instance-wide login.
- ``oidc:<name>``: the login at an OIDC provider of ``accounts.providers``, under
  ``auth/oidc:<name>/`` (``oidc_views``). Providers can change while the server runs, so one
  pattern serves them all.

The list lives here until the extension registry's ``auth_methods`` entry (§9.3) takes it over:
then extensions add their methods there.
"""

from typing import Protocol
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import resolve_url
from django.urls import include, path, reverse
from django.utils.translation import gettext_lazy as _

from taflor_server.standalone.accounts import providers as provider_config
from taflor_server.standalone.models import instance_setting

SETTING = "auth.methods"
PASSWORD = "password"
GAME_ACCOUNT = "game-account"
#: The methods an instance offers unless ``auth.methods`` says otherwise (the setup wizard sets
#: it).
DEFAULT_METHODS = [PASSWORD, GAME_ACCOUNT]


class AuthMethod(Protocol):
    """A way to log in (SPEC §4.2). A successful login ends in
    ``django.contrib.auth.login(request, user, backend=…)``."""

    id: str
    label: str

    def login_url(self, request, next="", game=None):
        """Where the login starts, back to ``next`` afterwards, or None when the method has no
        login for this place (a game account outside its game)."""

    def urls(self):
        """The method's pages, mounted under ``auth/<id>/``."""


def _with_next(url, next):
    return f"{url}?{urlencode({'next': next})}" if next else url


class PasswordMethod:
    id = PASSWORD
    label = _("Password")

    def login_url(self, request, next="", game=None):
        return _with_next(resolve_url(settings.LOGIN_URL), next)

    def urls(self):
        # The login and the password pages stay at accounts/ (auth_urls), where Django and the
        # admin expect them.
        return []


class GameAccountMethod:
    id = GAME_ACCOUNT
    label = _("Game account")

    def login_url(self, request, next="", game=None):
        if game is None:
            return None
        return _with_next(reverse("accounts:login", args=[game.key]), next)

    def urls(self):
        # g/<game>/login/ (accounts.urls): the login belongs to the game.
        return []


class OidcMethod:
    """``oidc:<name>``: a login at ``provider``. ``login_url`` may carry an invite token, so the
    login can join the game and make the account the invite admits (``oidc_views.start``)."""

    def __init__(self, provider):
        self.provider = provider
        self.id = provider.method_id
        self.label = provider.label

    def login_url(self, request, next="", game=None, invite=None):
        query = {
            key: value for key, value in (("next", next), ("invite", invite)) if value
        }
        url = reverse("oidc:start", args=[self.provider.name])
        return f"{url}?{urlencode(query)}" if query else url

    def urls(self):
        from taflor_server.standalone.accounts import oidc_views

        return oidc_views.urlpatterns


def configured():
    """The ids ``auth.methods`` lists, ``password`` always first."""
    listed = instance_setting(SETTING, DEFAULT_METHODS) or []
    return [PASSWORD] + [method for method in listed if method != PASSWORD]


def switch(current, method_id, on):
    """``auth.methods`` after switching ``method_id`` on or off: ``password`` first, the other
    entries of ``current`` (an OIDC provider's, too) kept in their order."""
    kept = [method for method in current if method not in (PASSWORD, method_id)]
    return [PASSWORD] + kept + ([method_id] if on else [])


def enabled_methods():
    """The methods that are on, in the order ``auth.methods`` lists them: an ``oidc:<name>``
    only while its provider exists. Unknown ids are left out."""
    known = {PASSWORD: PasswordMethod(), GAME_ACCOUNT: GameAccountMethod()}
    listed = configured()
    if any(method.startswith(provider_config.METHOD_PREFIX) for method in listed):
        for provider in provider_config.providers().values():
            known[provider.method_id] = OidcMethod(provider)
    return [known[method] for method in dict.fromkeys(listed) if method in known]


def enabled(method_id):
    """Whether the method ``method_id`` is on."""
    return any(method.id == method_id for method in enabled_methods())


def oidc_methods():
    """The OIDC methods that are on, for the login and invite pages."""
    return [method for method in enabled_methods() if isinstance(method, OidcMethod)]


def oidc_provider(name):
    """The provider ``name`` while its method is on, else None."""
    for method in oidc_methods():
        if method.provider.name == name:
            return method.provider
    return None


#: Mounted at ``auth/`` (``standalone.urls``): each method's pages under ``auth/<id>/``. The OIDC
#: providers share one pattern.
urlpatterns = [
    path(
        f"{provider_config.METHOD_PREFIX}<slug:provider>/",
        include(("taflor_server.standalone.accounts.oidc_views", "oidc")),
    ),
]
for _method in (PasswordMethod(), GameAccountMethod()):
    if _method.urls():
        urlpatterns.append(path(f"{_method.id}/", include(_method.urls())))

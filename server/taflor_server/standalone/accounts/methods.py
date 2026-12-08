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
- ``<extension>:<name>``: a method an active server extension registered in
  ``api.registry.auth_methods`` (§9.3). Its ``urls()`` are mounted under ``auth/<id>/`` once, at
  the start, as the extensions' own URLs are. It is on while ``auth.methods`` lists it, which the
  Users screen switches, and its pages answer 404 while it is off (``_guarded``).

The login and invite pages offer the methods that are on besides the password and game accounts
(``other_logins``).
"""

import functools
import logging
from typing import Protocol
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404
from django.shortcuts import resolve_url
from django.urls import URLPattern, URLResolver, include, path, reverse
from django.utils.translation import gettext_lazy as _

from taflor_server import registry
from taflor_server.standalone.accounts import providers as provider_config
from taflor_server.standalone.models import instance_setting

logger = logging.getLogger(__name__)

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
    entries of ``current`` (an OIDC provider's, too) kept in their order, a new one last."""
    kept = [
        method
        for method in dict.fromkeys(current)
        if method != PASSWORD and (on or method != method_id)
    ]
    if on and method_id not in kept and method_id != PASSWORD:
        kept.append(method_id)
    return [PASSWORD] + kept


def extension_methods():
    """``{id: method}`` of the active server extensions' methods (``registry.auth_methods``)."""
    return registry.auth_methods.methods()


def enabled_methods():
    """The methods that are on, in the order ``auth.methods`` lists them: an ``oidc:<name>``
    only while its provider exists, an extension's only while the extension is active. Unknown
    ids are left out."""
    known = {PASSWORD: PasswordMethod(), GAME_ACCOUNT: GameAccountMethod()}
    listed = configured()
    if any(method.startswith(provider_config.METHOD_PREFIX) for method in listed):
        for provider in provider_config.providers().values():
            known[provider.method_id] = OidcMethod(provider)
    for method_id, method in extension_methods().items():
        known.setdefault(method_id, method)
    return [known[method] for method in dict.fromkeys(listed) if method in known]


def enabled(method_id):
    """Whether the method ``method_id`` is on."""
    return any(method.id == method_id for method in enabled_methods())


def oidc_methods():
    """The OIDC methods that are on, for the login and invite pages."""
    return [method for method in enabled_methods() if isinstance(method, OidcMethod)]


def other_logins(request, next="", *, invite=None, back=None):
    """``(label, url)`` of the methods that are on besides the password and game accounts, for
    the login and invite pages. An OIDC login goes on to ``next`` and takes the invite token,
    so it can make the account the invite admits. An extension's method knows no invites: it
    comes back to ``back`` (the invite page) or ``next``."""
    buttons = []
    for method in enabled_methods():
        if method.id in (PASSWORD, GAME_ACCOUNT):
            continue
        try:
            if isinstance(method, OidcMethod):
                url = method.login_url(request, next, invite=invite)
            else:
                url = method.login_url(request, back or next)
        except Exception:  # noqa: BLE001 - an extension's method fails alone
            logger.exception("The login method %s has no login URL", method.id)
            continue
        if url:
            buttons.append((str(method.label), url))
    return buttons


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


def _only_while_on(view, method_id):
    @functools.wraps(view)
    def guarded(request, *args, **kwargs):
        if not enabled(method_id):
            raise Http404
        return view(request, *args, **kwargs)

    return guarded


def _guarded(patterns, method_id):
    """``patterns`` with every view wrapped so it answers 404 while ``method_id`` is off: an
    extension's method that isn't switched on can't log anyone in through its own pages."""
    guarded = []
    for entry in patterns:
        if isinstance(entry, URLResolver):
            guarded.append(
                URLResolver(
                    entry.pattern,
                    _guarded(entry.url_patterns, method_id),
                    entry.default_kwargs,
                    entry.app_name,
                    entry.namespace,
                )
            )
        else:
            guarded.append(
                URLPattern(
                    entry.pattern,
                    _only_while_on(entry.callback, method_id),
                    entry.default_args,
                    entry.name,
                )
            )
    return guarded


def _extension_patterns():
    """``auth/<id>/`` of each active extension's method that has pages, which answer only while
    the method is on. A method whose ``urls()`` fails takes its extension down, as a failed
    ``urls`` module does (§9.2)."""
    from taflor_server import extensions

    patterns = []
    for method_id, method in extension_methods().items():
        try:
            urls = list(method.urls() or [])
            if urls:
                patterns.append(
                    path(f"{method_id}/", include(_guarded(urls, method_id)))
                )
        except Exception as error:  # noqa: BLE001 - a third party's code
            owner = registry.auth_methods.owner(method_id)
            logger.exception("The login method %s's pages can't be mounted", method_id)
            extension = extensions.get(owner) if owner else None
            if extension is not None:
                extensions.fail_later(
                    extension, f"the login method {method_id}'s urls fail: {error!r}"
                )
            if owner:
                registry.drop(owner)
    return patterns


urlpatterns += _extension_patterns()

"""The table's pages and endpoints: the table page, uploads, the table
cloth, the token and prop pickers, the libraries, portraits, the dice log and
the user's preferences.

Who may do what is the host's (``TableHost.role_for``); what a table
offers its capabilities (``TableHost.table_capabilities``). Host pages
(campaign pages, panels, previews) live in the host.
"""

import json
import logging
import posixpath
import unicodedata
import uuid
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import transaction
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import NoReverseMatch, reverse
from django.utils.decorators import method_decorator
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.generic import TemplateView, View

from taflor_server import (
    archived,
    bundled,
    conf,
    csp,
    dice,
    dice_spec,
    locks,
    operations,
    preferences,
    props,
    protocol,
    registry,
    shaping,
    table_settings,
)
from taflor_server.host import (
    HINT_LINKS_MAX,
    HINT_TEXT_MAX,
    LIBRARY_ICONS,
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    SourceBadge,
    display_name,
    get_host,
)
from taflor_server.installs.validate import frames_prefix
from taflor_server.labels import table_labels
from taflor_server.manage.games.links import screen_url
from taflor_server.markup import websocket_url
from taflor_server.models import Table, TableObject, localized
from taflor_server.uploads import (
    UploadError,
    prepare_image,
    remove_files_on_error,
    save_file,
)

logger = logging.getLogger(__name__)

#: How many token sources one picker request lists at most.
MAX_SOURCES = 200
#: The size of the portraits the private viewer asks for.
PORTRAIT_SIZE = 1024


def get_table(pk):
    return get_object_or_404(Table.objects.select_related("game"), pk=pk)


def role_at(table, user):
    """The role every table endpoint goes by (``archived.role_at``)."""
    return archived.role_at(table, user)


def require_gm(table, user):
    role = role_at(table, user)
    if role != ROLE_GM:
        raise Refusal.for_role(role)


# -- refusals of the JSON endpoints (SPEC §6.9) ------------------------------


class Refusal(Exception):
    """A refused request of the HTTP API: ``{"error", "code"}`` with a code
    of the protocol's set (SPEC §6.3) and an HTTP status."""

    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    @classmethod
    def for_role(cls, role):
        """A request the sender's ``role`` may not make: 403 ``role.viewer``
        for a viewer, ``role.denied`` for everyone else."""
        return cls(
            protocol.ROLE_VIEWER if role == ROLE_VIEWER else protocol.ROLE_DENIED,
            _("only the game master may do this")
            if role in (ROLE_PLAYER, ROLE_VIEWER)
            else _("You may not open this table."),
            403,
        )

    def response(self):
        return refusal_response(self.code, self.message, self.status)


def refusal_response(code, message, status):
    return JsonResponse({"error": message, "code": code}, status=status)


class JsonRefusalsMixin:
    """Every refusal of the view as ``{"error", "code"}`` (SPEC §6.9):
    ``Refusal``; ``PermissionDenied`` (a login the view needs) as
    ``role.denied``; ``Http404`` (an unknown table) as ``object.unknown``; a
    method the view doesn't take as ``type.unknown``. First in the bases, so
    it also answers for ``LoginRequiredMixin``."""

    def dispatch(self, request, *args, **kwargs):
        try:
            return super().dispatch(request, *args, **kwargs)
        except Refusal as refusal:
            return refusal.response()
        except PermissionDenied:
            return refusal_response(protocol.ROLE_DENIED, _("Log in to do this."), 403)
        except Http404:
            return refusal_response(protocol.OBJECT_UNKNOWN, _("No such table."), 404)

    def http_method_not_allowed(self, request, *args, **kwargs):
        return refusal_response(protocol.TYPE_UNKNOWN, _("Unknown request."), 405)


def read_json_object(request):
    """The request's JSON body, an object: ``json.invalid`` for no JSON,
    ``payload.invalid`` for another JSON value (as on the socket, §6.3)."""
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        # RecursionError: deeply nested JSON.
        raise Refusal(protocol.JSON_INVALID, _("Invalid JSON."), 400) from None
    if not isinstance(data, dict):
        raise Refusal(protocol.PAYLOAD_INVALID, _("Invalid request."), 400)
    return data


def object_url(name, table):
    """The URL of ``name`` for an object of ``table``, with ``{id}`` for the object."""
    return reverse(
        name, kwargs={"pk": table.pk, "object_id": uuid.UUID(int=0)}
    ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/")


#: What ``TableHost.page_config`` may fill (§3.5, §5.8): a fragment of the page
#: config with only these keys. ``identity.me`` takes only ``locked``.
HOST_PAGE_CONFIG_KEYS = {
    "identity": {"me", "backUrl", "backLabel", "links", "myActors"},
    "host": {"sheets", "theme", "dice", "docs"},
}

#: The parts of the host's fragment only participants (GM, players) get.
PARTICIPANT_ONLY = {"identity": {"myActors"}, "host": {"sheets", "dice", "docs"}}

#: What a host's ``host.dice`` may say (since 0.12.0): whether the dice log
#: has the roll field. The core fills the rest of ``host.dice``.
HOST_DICE_KEYS = {"roller"}

#: What a host's ``host.docs`` may say (since 1.4.0): whether the table has the
#: "Characters" button and drawer, the actors of the game's system. The core
#: fills the rest of ``host.docs``.
HOST_DOCS_KEYS = {"characters"}


#: The schemes a host's link may have (``identity.backUrl``, ``identity.links``,
#: ``page_head``): none (a path) or http(s), so no ``javascript:`` or ``data:``.
HOST_URL_SCHEMES = {"", "http", "https"}


def host_url_ok(url):
    """Whether ``url``, a link of the host's, is a non-empty text that is a
    path or an http(s) URL. Control characters and spaces at its ends are
    refused too, since browsers drop them before they read the scheme."""
    if not isinstance(url, str) or not url or url != url.strip():
        return False
    if any(unicodedata.category(char) == "Cc" for char in url):
        return False
    try:
        return urlsplit(url).scheme.lower() in HOST_URL_SCHEMES
    except ValueError:
        return False


def source_badges(provider, entry):
    """The badges of a picker ``entry`` on the wire. A badge the picker can't
    draw, or anything in ``badges`` that is no ``SourceBadge``, is left out
    and logged as a warning, so the line and the rest of the list still
    show."""
    badges = entry.badges
    where = f"{type(provider).__name__} entry {entry.ref.kind} {entry.ref.id}"
    if not isinstance(badges, tuple):
        logger.warning(
            "%s: badges is a %s, not a list or tuple of SourceBadge, left out",
            where,
            type(badges).__name__,
        )
        return []
    shown = []
    for badge in badges:
        problem = (
            badge.problem() if isinstance(badge, SourceBadge) else "no SourceBadge"
        )
        if problem:
            logger.warning("%s: badge %r left out: %s", where, badge, problem)
            continue
        shown.append(badge.as_dict())
    return shown


def host_page_config(host, request, table, participant):
    """The host's fragment of the page config (``page_config``), checked:
    a key outside ``HOST_PAGE_CONFIG_KEYS`` is a host bug."""
    fragment = host.page_config(request, table) or {}
    name = f"{type(host).__name__}.page_config"
    for part, value in fragment.items():
        allowed = HOST_PAGE_CONFIG_KEYS.get(part)
        if allowed is None or not isinstance(value, dict):
            raise ImproperlyConfigured(f"{name}: unknown part {part!r}")
        if set(value) - allowed:
            raise ImproperlyConfigured(
                f"{name}: {part} takes only {sorted(allowed)}, not {sorted(value)}"
            )
    if set(fragment.get("identity", {}).get("me", {})) - {"locked"}:
        raise ImproperlyConfigured(f"{name}: identity.me takes only 'locked'")
    host_dice = fragment.get("host", {}).get("dice", {})
    if (
        not isinstance(host_dice, dict)
        or set(host_dice) - HOST_DICE_KEYS
        or not all(isinstance(value, bool) for value in host_dice.values())
    ):
        raise ImproperlyConfigured(
            f"{name}: host.dice takes only 'roller', a boolean, not {host_dice!r}"
        )
    host_docs = fragment.get("host", {}).get("docs", {})
    if (
        not isinstance(host_docs, dict)
        or set(host_docs) - HOST_DOCS_KEYS
        or not all(isinstance(value, bool) for value in host_docs.values())
    ):
        raise ImproperlyConfigured(
            f"{name}: host.docs takes only 'characters', a boolean, not {host_docs!r}"
        )
    identity = fragment.get("identity", {})
    if "backUrl" in identity and not host_url_ok(identity["backUrl"]):
        raise ImproperlyConfigured(
            f"{name}: identity.backUrl is no path or http(s) URL: "
            f"{identity['backUrl']!r}"
        )
    links = identity.get("links", [])
    if not isinstance(links, list) or not all(
        isinstance(link, dict)
        and set(link) == {"url", "label"}
        and isinstance(link["label"], str)
        and link["label"]
        and host_url_ok(link["url"])
        for link in links
    ):
        raise ImproperlyConfigured(
            f"{name}: identity.links takes a list of {{'url', 'label'}} texts, "
            "each url a path or an http(s) URL"
        )
    if participant:
        return fragment
    return {
        part: {
            key: value
            for key, value in values.items()
            if key not in PARTICIPANT_ONLY.get(part, ())
        }
        for part, values in fragment.items()
    }


#: The places of ``TableHost.empty_hints`` that take one hint, and those that take a hint by id.
HINT_PLACES = {"tokens", "library", "props"}
HINT_PLACES_BY_ID = {"tokenKinds", "libraries"}


def host_empty_hints(host, request, table, role):
    """The host's hints for empty pickers (``TableHost.empty_hints``), checked: only
    ``HINT_PLACES`` and ``HINT_PLACES_BY_ID``, each hint ``{"text", "links"?}`` with a text of
    at most ``HINT_TEXT_MAX`` characters and at most ``HINT_LINKS_MAX`` links, each url a path or
    an http(s) URL. Anything else is a host bug."""
    hints = host.empty_hints(request, table, role) or {}
    name = f"{type(host).__name__}.empty_hints"
    if not isinstance(hints, dict) or set(hints) - HINT_PLACES - HINT_PLACES_BY_ID:
        raise ImproperlyConfigured(
            f"{name}: takes only {sorted(HINT_PLACES | HINT_PLACES_BY_ID)}, not {hints!r}"
        )
    for place, value in hints.items():
        if place in HINT_PLACES:
            check_hint(name, place, value)
            continue
        if not isinstance(value, dict) or not all(
            isinstance(key, str) and key for key in value
        ):
            raise ImproperlyConfigured(f"{name}: {place} is no dict of hints by id")
        for key, hint in value.items():
            check_hint(name, f"{place}[{key!r}]", hint)
    return hints


def check_hint(name, where, hint):
    """``ImproperlyConfigured`` unless ``hint`` is ``{"text", "links"?}`` as
    ``host_empty_hints`` says."""
    if (
        not isinstance(hint, dict)
        or "text" not in hint
        or set(hint) - {"text", "links"}
        or not isinstance(hint["text"], str)
        or not hint["text"].strip()
        or len(hint["text"]) > HINT_TEXT_MAX
    ):
        raise ImproperlyConfigured(
            f"{name}: {where} takes {{'text', 'links'?}} with a text of 1 to "
            f"{HINT_TEXT_MAX} characters, not {hint!r}"
        )
    links = hint.get("links", [])
    if (
        not isinstance(links, list)
        or len(links) > HINT_LINKS_MAX
        or not all(
            isinstance(link, dict)
            and set(link) == {"url", "label"}
            and isinstance(link["label"], str)
            and link["label"].strip()
            and host_url_ok(link["url"])
            for link in links
        )
    ):
        raise ImproperlyConfigured(
            f"{name}: {where}.links takes at most {HINT_LINKS_MAX} {{'url', 'label'}} "
            "texts, each url a path or an http(s) URL"
        )


#: What ``TableHost.denied_links`` may give a denied visitor.
DENIED_LINK_KEYS = {"backUrl", "backLabel"}


def host_denied_links(host, request, table):
    """The host's way back for a denied visitor (``TableHost.denied_links``),
    checked: only ``DENIED_LINK_KEYS``, ``backUrl`` a path or an http(s) URL,
    ``backLabel`` a text. Anything else is a host bug."""
    links = host.denied_links(request, table) or {}
    name = f"{type(host).__name__}.denied_links"
    if not isinstance(links, dict) or set(links) - DENIED_LINK_KEYS:
        raise ImproperlyConfigured(
            f"{name}: takes only {sorted(DENIED_LINK_KEYS)}, not {links!r}"
        )
    if "backUrl" in links and not host_url_ok(links["backUrl"]):
        raise ImproperlyConfigured(
            f"{name}: backUrl is no path or http(s) URL: {links['backUrl']!r}"
        )
    if not isinstance(links.get("backLabel", ""), str):
        raise ImproperlyConfigured(f"{name}: backLabel is no text")
    return links


#: What a host's ``page_head`` entries may be (``TableHost.page_head``).
PAGE_HEAD_RELS = {"stylesheet", "icon", "apple-touch-icon"}
PAGE_HEAD_KEYS = {"rel", "href", "type", "sizes"}


def host_page_head(host, request, table):
    """The host's ``<head>`` links (``TableHost.page_head``), checked: a
    ``rel`` outside ``PAGE_HEAD_RELS``, a key outside ``PAGE_HEAD_KEYS``, a
    value that is no text or an ``href`` that is no path or http(s) URL is a
    host bug."""
    links = host.page_head(request, table) or []
    name = f"{type(host).__name__}.page_head"
    if not isinstance(links, list):
        raise ImproperlyConfigured(f"{name}: not a list")
    for link in links:
        if (
            not isinstance(link, dict)
            or set(link) - PAGE_HEAD_KEYS
            or link.get("rel") not in PAGE_HEAD_RELS
            or not host_url_ok(link.get("href"))
            or not all(isinstance(value, str) for value in link.values())
        ):
            raise ImproperlyConfigured(f"{name}: unknown link {link!r}")
    return links


def manage_link(table, role):
    """``host.manage`` for the GM: the game's page of the management screens (§11.2), where
    the host mounts them (``manage.games.links.screen_url``)."""
    if role != ROLE_GM:
        return {}
    try:
        url = screen_url(table.game)
    except NoReverseMatch:
        return {}
    return {"manage": {"url": url}}


def archived_page(request, host, table):
    """The page of a table whose game is archived (``api.archive_game``): no table, only the
    way back. It names neither the table nor the game, as the denied page doesn't."""
    links = host.denied_links(request, table) or {}
    return render(
        request,
        "table/archived.html",
        {"back_url": links.get("backUrl"), "back_label": links.get("backLabel")},
        status=410,
    )


@method_decorator(csp.table_page_policy, name="dispatch")
# The page holds the CSRF token, the user's page config and the CSP nonce.
@method_decorator(never_cache, name="dispatch")
class TableDetailView(TemplateView):
    """The table page.

    It renders the page config (``#table-config``, SPEC §3.5): the
    ClientHost's configuration, of the shape ``page-config/v1.json`` in
    ``@taflor/protocol``. The core fills identity and the providers it
    serves; the host fills its own parts (``page_config``: the way back, the
    user's actors, sheets, the theme). Denied users get the page with a 403
    status and no table details: the client shows why.

    The page sends its Content Security Policy (``csp``, §10.9), enforced
    unless ``TABLE_CSP`` says otherwise: the import map and the entry script
    carry ``csp_nonce``, the sheet pages it frames are allowed in
    ``frame-src``, and the game's plugins add their origins.

    A host serves the page at an address of its own with
    ``TableDetailView.as_view(table_kwarg=..., host_redirect=False)`` in its
    URLconf: ``table_kwarg`` names the URL's table id, and the page at the
    host's address doesn't ask ``TableHost.table_page_redirect``. A host
    that checks more of its URL (the table belongs to the page's plot, say)
    subclasses the view and overrides ``get_table``. The page's socket and
    endpoints stay the core's.
    """

    template_name = "table/table_detail.html"
    #: The URL keyword argument that holds the table's id.
    table_kwarg = "pk"
    #: Whether the host may send this address elsewhere
    #: (``TableHost.table_page_redirect``): the core's address only.
    host_redirect = True

    def get_table(self):
        """The table of this page, 404 for an unknown one."""
        return get_table(self.kwargs[self.table_kwarg])

    def dispatch(self, request, *args, **kwargs):
        # With DEBUG the page renders here, inside one look at the plugin and
        # core files for its config, import map and preloads.
        with bundled.render_snapshot():
            self.table = self.get_table()
            self.host = get_host()
            self.role = self.host.role_for(self.table, request.user)
            # Only someone the host lets in learns that the game is archived.
            if self.role != ROLE_DENIED and archived.is_archived(self.table):
                return archived_page(request, self.host, self.table)
            if self.host_redirect:
                elsewhere = self.host.table_page_redirect(
                    request, self.table, self.role
                )
                if elsewhere:
                    return redirect(elsewhere)
            response = super().dispatch(request, *args, **kwargs)
            if settings.DEBUG and hasattr(response, "render"):
                response.render()
            return response

    def render_to_response(self, context, **response_kwargs):
        if self.role == ROLE_DENIED:
            response_kwargs.setdefault("status", 403)
        response = super().render_to_response(context, **response_kwargs)
        response.csp_frame_sources = sheet_frame_sources(
            context["config"].get("host", {}).get("sheets")
        )
        response.csp_plugin_lock = context.get("plugin_lock")
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["table"] = self.table
        context["role"] = self.role
        # A str: Django's LazyNonce is falsy until read, and the tags test it.
        context["csp_nonce"] = str(csp.request_nonce(self.request))
        context["config"] = (
            self.denied_config() if self.role == ROLE_DENIED else self.page_config()
        )
        context["plugin_lock"] = getattr(self, "plugin_lock", None)
        identity = context["config"]["identity"]
        context["back_url"] = identity.get("backUrl")
        context["back_label"] = identity.get("backLabel")
        context["back_links"] = identity.get("links", [])
        # The "Characters" button beside them, for the drawer (``host.docs.characters``).
        context["characters_button"] = bool(
            context["config"].get("host", {}).get("docs", {}).get("characters")
        )
        # A denied visitor gets no head links: an href can name what the
        # visitor may not know (a campaign's slug), and the access dialog
        # needs none of the host's styles.
        context["head_links"] = (
            []
            if self.role == ROLE_DENIED
            else host_page_head(self.host, self.request, self.table)
        )
        return context

    def denied_config(self):
        """Who the user is, where they log in and the host's way back
        (``TableHost.denied_links``): nothing of the table. ``page_config``
        is not asked, since what it gives is meant for the table's people."""
        return {
            "table_id": self.table.pk,
            "identity": {
                **self.identity_base([]),
                **host_denied_links(self.host, self.request, self.table),
            },
            "labels": table_labels(),
            "debug": settings.DEBUG,
        }

    def page_config(self):
        table, host, user = self.table, self.host, self.request.user
        # The game's lock, which the import map and the preloads read too.
        self.plugin_lock = locks.resolve(table.game)
        participant = self.role in (ROLE_GM, ROLE_PLAYER)
        members = host.members(table) if participant else []
        fragment = host_page_config(host, self.request, table, participant)
        identity = {
            **self.identity_base(members),
            "members": [
                {"userId": m.user_id, "name": m.name, "role": m.role} for m in members
            ],
            # Whose markers the saved views popup lists as the GM's.
            "gmIds": host.gm_user_ids(table) if participant else [],
            "myActors": [],
            **{k: v for k, v in fragment.get("identity", {}).items() if k != "me"},
        }
        identity["me"].update(fragment.get("identity", {}).get("me", {}))
        csrf_token = get_token(self.request)
        providers = {}
        if registry.token_providers_for(table, host):
            providers["tokens"] = {
                "sourcesUrl": reverse("table:sources", kwargs={"pk": table.pk}),
                "portraitUrl": object_url("table:portrait", table),
            }
        # The host's libraries (§6.9): the GM browses them, adds from them and
        # keeps table objects as what ``keep`` lists.
        libraries = (
            registry.library_providers_for(table, host) if self.role == ROLE_GM else []
        )
        if libraries:
            # What each library kept of the table's objects (``kept``): the
            # ids are read once, for the libraries that answer it.
            object_ids = None
            entries = []
            for provider in libraries:
                entry = {
                    "id": provider.id,
                    "label": str(provider.label),
                    "keep": library_keep_kinds(provider),
                }
                if callable(getattr(provider, "kept", None)):
                    if object_ids is None:
                        object_ids = [
                            str(pk)
                            for pk in table.tableobject_set.values_list("pk", flat=True)
                        ]
                    entry["kept"] = library_kept(provider, table, object_ids)
                entries.append(entry)
            providers["library"] = {
                "url": reverse(
                    "table:library", kwargs={"pk": table.pk, "provider": "provider"}
                ).replace("/provider/", "/{provider}/"),
                "providers": entries,
            }
        capabilities = host.table_capabilities(table)
        if "rolls" in capabilities:
            providers["rolls"] = {
                "url": reverse("table:dice_log", kwargs={"pk": table.pk})
            }
        # On tables with docs (§5.5): the subtypes the user may create (the "New …" entries
        # of the Add menu), and the GM's access dialog of documents.
        # The dice log's roll field (since 0.12.0): for the GM and the
        # players of a table with dice, where the host switches it on. A
        # host that leaves it off gets no ``host.dice`` and no call of its
        # dice system for the page, as before.
        host_part = fragment.get("host", {})
        roller = host_part.get("dice", {}).get("roller", False)
        if roller and "dice" in capabilities and participant:
            providers["dice"] = dice_page_config(table, host)
        if "docs" in capabilities and participant:
            docs = {"creatable": doc_creatable(table.game, self.plugin_lock, self.role)}
            if self.role == ROLE_GM:
                docs["accessUrl"] = doc_access_url(table)
            # The "Characters" drawer (since 1.4.0), where the host switches it on.
            if host_part.get("docs", {}).get("characters", False):
                docs["characters"] = True
                docs["system"] = table.game.system
            providers["docs"] = docs
        return {
            "table_id": table.pk,
            "ws_url": websocket_url(self.request, f"/ws/table/{table.pk}/"),
            "csrf_token": csrf_token,
            "debug": settings.DEBUG,
            "labels": table_labels(),
            # The key of the host's additions in object shapes (``meta``).
            "host_id": getattr(host, "id", "host"),
            "identity": identity,
            "host": {
                **providers,
                "props": {"url": reverse("table:props", kwargs={"pk": table.pk})},
                "prefs": {
                    "url": reverse("table:prefs"),
                    "initial": preferences.preferences(user),
                    "dice": {
                        "url": reverse("table:dice_prefs"),
                        "initial": dice.dice_preferences(user),
                    },
                },
                "files": {
                    "uploadUrl": reverse("table:upload", kwargs={"pk": table.pk}),
                    "clothUrl": reverse("table:cloth", kwargs={"pk": table.pk}),
                    "replaceUrl": object_url("table:object_file", table),
                    "maxUploadMb": conf.setting("TABLE_MAX_UPLOAD_MB"),
                },
                # The game's skin (the Games screen), unless the host names one.
                "theme": {"skin": table.game.skin},
                "i18n": {"lang": get_language() or settings.LANGUAGE_CODE},
                **manage_link(table, self.role),
                # What the pickers say when they list nothing (since 1.1.0), for the GM and
                # the players: the host's hints, by place.
                **self.empty_hints(participant),
                **{
                    key: value
                    for key, value in host_part.items()
                    if key not in ("dice", "docs")
                },
            },
            # The game's plugin lock (§7.4, §10.6) as ``state.plugins`` has
            # it, with the manifest fields the client's loader needs.
            "plugins": plugin_entries(self.plugin_lock, self.table.game),
        }

    def empty_hints(self, participant):
        """``host.hints`` for a participant whose host gives any, else nothing."""
        if not participant:
            return {}
        hints = host_empty_hints(self.host, self.request, self.table, self.role)
        return {"hints": hints} if hints else {}

    def identity_base(self, members):
        """Who the user is at this table, and where an anonymous viewer logs in."""
        user = self.request.user
        authenticated = user.is_authenticated
        name = ""
        if authenticated:
            name = next(
                (m.name for m in members if m.user_id == user.pk),
                None,
            ) or display_name(user, self.table)
        identity = {
            "me": {
                "userId": user.pk if authenticated else None,
                "role": self.role,
                "name": name,
            }
        }
        if not authenticated:
            next_url = urlencode({"next": self.request.get_full_path()})
            identity["loginUrl"] = f"{resolve_url(settings.LOGIN_URL)}?{next_url}"
        return identity


def sheet_frame_sources(sheets):
    """The ``frame-src`` sources of a page config's ``host.sheets``: its
    ``origins``, the origins of absolute sheet URLs, and ``'self'`` for sheet
    URLs on the table's own host. The URLs are those of the four keys and
    of the sheets by provider and kind (``kinds``)."""
    if not sheets:
        return []
    sources = list(sheets.get("origins", ()))
    urls = [sheets.get(kind) for kind in ("character", "foe", "pet", "vehicle")]
    urls += [entry.get("url") for entry in sheets.get("kinds", ())]
    for url in urls:
        if url:
            sources.append(csp.url_origin(url) or "'self'")
    return list(dict.fromkeys(sources))


def doc_access_url(table):
    """The access route of a document of ``table`` (§6.9), with ``{id}`` for
    the document."""
    return reverse(
        "table:doc_access", kwargs={"pk": table.pk, "doc": uuid.UUID(int=0)}
    ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/")


def doc_creatable(game, lock, role):
    """``host.docs.creatable``: ``[{system, type, subtype, title?}]`` of the subtypes of
    ``game``'s system ``role`` may create (``schemas.creatable``)."""
    from taflor_server.documents import schemas

    found = []
    for entry in schemas.creatable(game, lock, role):
        item = {"system": entry.system, "type": entry.type, "subtype": entry.subtype}
        if entry.title:
            item["title"] = entry.title
        found.append(item)
    return found


def frames_url(member):
    """An installed plugin's folder on the frames route (§10.8), ending in
    ``/``: on ``TABLE_FRAMES_ORIGIN`` where one is set, which this server
    answers on the same paths, else on the table's own host."""
    path = reverse(
        "table:plugin_frame",
        kwargs={"plugin_id": member.id, "version": member.version, "path": ""},
    )
    origin = csp.url_origin(getattr(settings, "TABLE_FRAMES_ORIGIN", None) or "")
    return f"{origin}{path}" if origin else path


def dice_page_config(table, host):
    """The page config's ``host.dice`` (since 0.12.0), for a host that
    switches the roll field on: ``roller``, always true (a host without the
    field gets no ``host.dice``); ``manualRolls``, which rolls the game makes with real dice
    (``dice.manual_rolls``); and ``notation``, how the server reads a roll,
    so the field can check one before it is sent: ``spec`` by the game's
    declarative spec (then ``spec``: its ``explode``, ``success`` and named
    ``rolls``), ``standard`` the core's ``NdS±M``, ``host`` the host's own
    dice system, which the browser can't read. ``game`` names the table's
    game, under which the browser keeps the user's last rolls."""
    config = {
        "roller": True,
        "manualRolls": dice.manual_rolls(table),
        "game": str(table.game_id),
    }
    system = host.dice_system(table)
    if system is None:
        config["notation"] = "standard"
    elif isinstance(system, dice_spec.SpecSystem):
        config["notation"] = "spec"
        config["spec"] = {
            key: system.spec[key]
            for key in ("explode", "success", "rolls")
            if key in system.spec
        }
    else:
        config["notation"] = "host"
    return config


def plugin_entries(lock, game):
    """The page config's ``plugins`` (``Lock.page_entries``), and for the
    game's system plugin, installed for the whole instance with a ``frames``
    directory, its ``frames_url``: where the table loads its sheets from
    (§7.14). Only the system's sheets open the game's documents (§8.3), so
    no other plugin gets one, and game plugins have no frames route.

    With such a system, the installed content plugins whose ``systems`` name
    it get ``content: {title}``, the title in the page's language: the
    table's sheets may read their files through the table (§7.14
    ``content.get``).

    The system itself gets ``documents: true`` when its manifest has that
    permission: its sheets may then use the other documents of the system,
    as the user may (§7.14 ``doc.list``)."""
    entries = lock.page_entries()
    framed = {
        member.id: frames_url(member)
        for member in lock.members or ()
        if member.id == game.system
        and member.kind == "system"
        and member.scope == locks.SCOPE_INSTANCE
        and frames_prefix(member.manifest)
    }
    if not framed:
        return entries
    documents = {
        member.id
        for member in lock.members
        if member.id in framed and asks_for_documents(member.manifest)
    }
    packs = {
        member.id: {"title": localized(member.manifest.get("title"), member.id)}
        for member in lock.members
        if not member.bundled
        and member.kind == "content"
        and any(
            system.get("id") == game.system
            for system in member.manifest.get("systems", ())
        )
    }
    return [
        {
            **entry,
            **({"frames_url": framed[entry["id"]]} if entry["id"] in framed else {}),
            **({"content": packs[entry["id"]]} if entry["id"] in packs else {}),
            **({"documents": True} if entry["id"] in documents else {}),
        }
        for entry in entries
    ]


def asks_for_documents(manifest):
    """Whether the manifest has the permission ``documents`` (§7.3)."""
    return any(
        item.get("name") == "documents" for item in manifest.get("permissions") or ()
    )


class TableDiceLogView(JsonRefusalsMixin, View):
    """Read-only dice history of the table's game, for whoever may open the
    table, from the host's ``RollLog`` (the ``rolls`` capability).

    GET ?cursor=<cursor> returns ``RollLog.history``: a page of rolls and
    the cursor of the next one.
    """

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_table(pk)
        role = role_at(table, request.user)
        if role == ROLE_DENIED:
            raise Refusal.for_role(role)
        cursor = request.GET.get("cursor")
        if cursor is not None and (len(cursor) > 200 or not cursor.isprintable()):
            raise Refusal(protocol.PAYLOAD_INVALID, _("Invalid roll cursor."), 400)
        history = dice.roll_history(table, request.user, cursor)
        if history is None:
            # The table lacks the rolls capability (§6.4).
            raise Refusal(
                protocol.CAPABILITY_MISSING, _("This table keeps no rolls."), 404
            )
        return JsonResponse(history, safe=False)


class TablePortraitView(JsonRefusalsMixin, View):
    """The whole picture of a linked token's source, for the private viewer.

    GET returns ``{image_url: url|null}`` from the provider
    (``TokenSourceProvider.image``, which checks who may see it). Only who
    may see the token asks: the GM every token, players and viewers only
    tokens that are neither hidden nor fogged, as in the table state.
    """

    http_method_names = ["get"]

    def get(self, request, pk, object_id):
        table = get_table(pk)
        host = get_host()
        role = archived.role_at(table, request.user, host)
        if role == ROLE_DENIED:
            raise Refusal.for_role(role)
        tokens = table.tableobject_set.filter(
            kind=TableObject.KIND_TOKEN, source__isnull=False
        )
        if role != ROLE_GM:
            tokens = tokens.visible_to_players()
        token = tokens.filter(pk=object_id).first()
        if token is None:
            raise Refusal(protocol.OBJECT_UNKNOWN, _("Token not found."), 404)
        ref = token.source_ref
        provider = host.token_provider(table, ref.provider)
        url = (
            provider.image(table, ref, request.user, PORTRAIT_SIZE)
            if provider
            else None
        )
        return JsonResponse({"image_url": url})


class TableSourcesView(JsonRefusalsMixin, View):
    """The GM's token picker: the kinds of the host's token source providers
    (``kinds``) and their sources (``sources``; ``?q=``, ``?kind=`` and the
    kind's filters as ``?filter.<id>=``).

    With ``?kind=``, only the providers that list that kind are asked for
    sources. A kind no provider lists gives no sources, whatever a provider
    would do with a kind it doesn't know."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_table(pk)
        host = get_host()
        role = archived.role_at(table, request.user, host)
        if role != ROLE_GM:
            raise Refusal.for_role(role)
        query = request.GET.get("q", "")[:100]
        kind = request.GET.get("kind") or None
        filters = {
            key.removeprefix("filter."): value[:100]
            for key, value in request.GET.items()
            if key.startswith("filter.")
        }
        kinds, entries = [], []
        for provider in registry.token_providers_for(table, host):
            provider_kinds = provider.kinds(table)
            for source_kind in provider_kinds:
                kinds.append(
                    {
                        "provider": provider.id,
                        "kind": source_kind.id,
                        "label": source_kind.label,
                        "group": source_kind.group,
                        "filters": [
                            {
                                "id": source_filter.id,
                                "label": source_filter.label,
                                "choices": [list(c) for c in source_filter.choices],
                            }
                            for source_filter in source_kind.filters
                        ],
                    }
                )
            if kind is not None and all(k.id != kind for k in provider_kinds):
                continue
            for entry in provider.list(table, request.user, query, kind, filters):
                # The reference's fields, flat: the client sends them back
                # as the token's ``source``.
                entries.append(
                    {
                        **entry.ref.as_dict(),
                        "name": entry.name,
                        "image_url": entry.image_url,
                        "group": entry.group,
                        "detail": entry.detail,
                        "type": entry.type,
                        "badges": source_badges(provider, entry),
                        "health": (
                            {"value": entry.health[0], "max": entry.health[1]}
                            if entry.health is not None
                            else None
                        ),
                    }
                )
                if len(entries) >= MAX_SOURCES:
                    break
        return JsonResponse({"kinds": kinds, "sources": entries[:MAX_SOURCES]})


class TablePropsView(JsonRefusalsMixin, View):
    """The props the GM's prop picker offers, in library order."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_table(pk)
        require_gm(table, request.user)
        return JsonResponse({"props": props.library(table)})


class DicePreferencesView(JsonRefusalsMixin, LoginRequiredMixin, View):
    """The current user's dice skin and effects as JSON.

    GET returns them (defaults when nothing is stored). POST takes a JSON
    object with ``skin`` and/or ``effects`` (``{event: effect}``, only the
    events to change) and returns the result. The CSRF middleware checks
    the POST (the table sends ``X-CSRFToken``).
    """

    http_method_names = ["get", "post"]
    raise_exception = True

    def get(self, request):
        return JsonResponse(dice.dice_preferences(request.user))

    def post(self, request):
        data = read_json_object(request)
        try:
            prefs = dice.save_preferences(request.user, data)
        except dice.PreferencesError as error:
            raise Refusal(protocol.PAYLOAD_INVALID, str(error), 400) from None
        return JsonResponse(prefs)


class TablePreferencesView(JsonRefusalsMixin, LoginRequiredMixin, View):
    """The current user's table preferences (token frame, ping style) as JSON.

    GET returns them (defaults when nothing is stored). POST takes a JSON
    object with the fields to change and returns the result; a new token
    frame reaches the open tables where the user is a member.
    """

    http_method_names = ["get", "post"]
    raise_exception = True

    def get(self, request):
        return JsonResponse(preferences.preferences(request.user))

    def post(self, request):
        data = read_json_object(request)
        try:
            prefs = preferences.save_preferences(request.user, data)
        except preferences.PreferencesError as error:
            raise Refusal(protocol.PAYLOAD_INVALID, str(error), 400) from None
        return JsonResponse(prefs)


# Room for the multipart boundaries and the x/y fields next to the file.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


@method_decorator(csrf_exempt, name="dispatch")
class TableUploadView(JsonRefusalsMixin, View):
    """GM upload of an image, video or audio file as a new table object.

    The CSRF middleware would parse the whole body (and spool the file to
    disk) before the view runs, so the view is exempt from it: permission
    and the declared Content-Length are checked first, then the CSRF check
    runs through ``csrf_protect`` before the body is read.
    """

    http_method_names = ["post"]

    def post(self, request, pk, **kwargs):
        table = get_table(pk)
        require_gm(table, request.user)
        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            content_length = 0
        if content_length > self.max_bytes() + MULTIPART_OVERHEAD_BYTES:
            return self.too_large()
        # The names the new object may give are those of the game's plugins.
        with locks.using_game(table.game):
            return csrf_protect(self.upload)(request, table)

    @staticmethod
    def max_bytes():
        return operations.max_upload_bytes()

    def too_large(self):
        return self.error(
            _("The file is larger than %(size)s MB.")
            % {"size": conf.setting("TABLE_MAX_UPLOAD_MB")},
            status=413,
            code=protocol.PAYLOAD_TOO_LARGE,
        )

    def upload(self, request, table):
        """One file: ``file``, ``x``/``y`` and optionally ``name`` (the
        object's name, else the file name without its extension), ``hidden``
        (``true``: hidden from players from the start, so they never get the
        object or its file's URL; ``false``, empty or absent: visible), and
        ``keep_library`` with ``keep_as``: a library of the table
        (``LibraryProvider.id``) and one of its ``keep_kinds`` that keeps the
        new object in the same transaction (``keep_as`` empty or ``none``:
        keep nothing). Answers 201 with the GM's shape of the object, plus
        ``kept`` (what the library kept) or ``notice`` when the kind doesn't
        take the file's kind (audio, video): it is on the table without
        being kept. The keep's refusals (``keep_refusal``) leave no object."""
        upload = request.FILES.get("file")
        if upload is None:
            return self.error(_("No file uploaded."))
        if upload.size > self.max_bytes():
            return self.too_large()
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        # Anything else is refused: a file meant to be hidden must never
        # reach the players because its flag was misspelt.
        hidden = (request.POST.get("hidden") or "false").strip()
        if hidden not in ("true", "false"):
            return self.error(_("hidden must be true or false."))
        name = (request.POST.get("name") or "").strip()
        if not name:
            name = posixpath.splitext(upload.name)[0]
        try:
            # An upload has neither kind nor fields, so it lands on the model's
            # default layer, never the map layer.
            layer = TableObject._meta.get_field("layer").default
            keep, notice = upload_keep(request, table, upload.content_type, layer)
        except LibraryError as error:
            return self.error(error.message, status=error.status, code=error.code)
        try:
            obj = operations.create_file_object(
                table,
                request.user,
                upload,
                upload.content_type,
                x,
                y,
                name=name,
                hidden=hidden == "true",
                keep=keep,
            )
        except operations.KeepRefused as error:
            return keep_refusal(error)
        except UploadError as error:
            return self.error(str(error), code=error.code)
        shape = shaping.shape(obj, True)
        if keep is not None:
            shape["kept"] = obj.kept
        if notice:
            shape["notice"] = notice
        return JsonResponse(shape, status=201)

    @staticmethod
    def error(message, status=400, code=protocol.PAYLOAD_INVALID):
        return refusal_response(code, message, status)


def upload_keep(request, table, content_type, layer):
    """What an upload asks to keep (``keep_library``, ``keep_as``), as
    ``(keep, notice)``: ``keep`` is ``(provider, kind)`` for
    ``create_file_object`` or None, ``notice`` the text for a file the kind
    doesn't take. ``layer`` is the layer the new object gets. ``LibraryError``:
    ``keep_as`` without ``keep_library``, a kind the library doesn't keep, or
    one that doesn't keep battlemaps for an object on the map layer
    (``payload.invalid``), a library the table doesn't have
    (``object.unknown``)."""
    kind = (request.POST.get("keep_as") or "").strip()
    if not kind or kind == KEEP_NOTHING:
        return None, None
    library_id = (request.POST.get("keep_library") or "").strip()
    if not library_id:
        raise LibraryError(INVALID_CODE, _("Choose the library to keep it in."), 400)
    provider = next(
        (p for p in registry.library_providers_for(table) if p.id == library_id), None
    )
    if provider is None:
        raise LibraryError(UNKNOWN_CODE, _("No such library."), 404)
    entry = next((k for k in library_keep_kinds(provider) if k["kind"] == kind), None)
    if entry is None:
        raise LibraryError(INVALID_CODE, _("The library doesn't keep this."), 400)
    refuse_battlemap_keep(entry, layer)
    content_type = (content_type or "").split(";")[0].strip().lower()
    prefix = content_type.split("/")[0]
    object_kind = TableObject.KIND_IMAGE if prefix == "image" else f"media:{prefix}"
    if "objects" in entry and object_kind not in entry["objects"]:
        return None, _(
            "Files of this kind can't be kept as %(label)s. This one is on the "
            "table without being kept."
        ) % {"label": entry["label"]}
    return (provider, kind), None


def refuse_battlemap_keep(entry, layer):
    """``LibraryError`` (``payload.invalid``) when the keep kind ``entry`` says
    ``"battlemaps": false`` and the object is on the map layer (``layer``)."""
    if entry.get("battlemaps") is False and layer == TableObject.LAYER_MAP:
        raise LibraryError(
            INVALID_CODE, _("The library doesn't keep battlemaps as this."), 400
        )


def keep_refusal(error):
    """The answer to a ``KeepRefused``: ``{"error", "code"}`` with its status,
    and for ``AlreadyKept`` (409) ``kept``, what the library kept before."""
    answer = {"error": str(error), "code": error.code}
    if isinstance(error, operations.AlreadyKept):
        answer["kept"] = error.kept
    return JsonResponse(answer, status=error.status)


class TableClothView(TableUploadView):
    """GM: set the table cloth's image (multipart ``file``) or remove it (``clear=1``).

    The image runs through the same checks as image uploads and becomes the
    table's own file; the old one is deleted. Answers with the table dict,
    which everyone gets as ``table.updated``.
    """

    def upload(self, request, table):
        content = extension = None
        if not request.POST.get("clear"):
            upload = request.FILES.get("file")
            if upload is None:
                return self.error(_("No file uploaded."))
            if upload.size > self.max_bytes():
                return self.too_large()
            content_type = (upload.content_type or "").split(";")[0].strip().lower()
            if not content_type.startswith("image/"):
                return self.error(_("Only images can be a table cloth."))
            try:
                extension, _width, _height, content = prepare_image(upload)
            except UploadError as error:
                return self.error(str(error), code=error.code)
        with remove_files_on_error(), transaction.atomic():
            # Locked, so a concurrent table.update can't save the old file name back.
            table = Table.objects.select_for_update().get(pk=table.pk)
            old_file = table.cloth_image.name
            if content is None:
                table.cloth_image = ""
                table.save(update_fields=["cloth_image", "modified_at"])
            else:
                save_file(
                    table.cloth_image,
                    f"cloth-{uuid.uuid4().hex}.{extension}",
                    content,
                )
        if old_file:
            table.cloth_image.storage.delete(old_file)
        table_settings.broadcast_table(table)
        return JsonResponse(table.as_dict())


class TableObjectFileView(TableUploadView):
    """GM: a new version of the file of an image or map (multipart ``file``).

    Checked like an upload. Answers with the GM's shape of the object, which
    keeps everything but its file (``operations.replace_file``).
    """

    def upload(self, request, table):
        upload = request.FILES.get("file")
        if upload is None:
            return self.error(_("No file uploaded."))
        if upload.size > self.max_bytes():
            return self.too_large()
        try:
            obj = operations.replace_file(
                table, self.kwargs["object_id"], upload, upload.content_type
            )
        except UploadError as error:
            return self.error(str(error), code=error.code)
        except operations.FileBusy as error:
            return self.error(str(error), status=409, code=error.code)
        except protocol.ProtocolError as error:
            unknown = error.code == protocol.OBJECT_UNKNOWN
            return self.error(
                str(error), status=404 if unknown else 400, code=error.code
            )
        return JsonResponse(shaping.shape(obj, True))


#: The entry kind a library lists for a level of its own: the client browses
#: it with its ``path`` and never adds it (§8.6).
LIBRARY_FOLDER = "folder"


def library_entry(entry):
    """A listed entry as the client gets it: an ``icon`` outside
    ``LIBRARY_ICONS`` and a ``label`` that is not text or blank are left
    out, a label loses its surrounding spaces and is cut to 100 characters."""
    if not isinstance(entry, dict):
        return entry
    entry = dict(entry)
    if entry.get("icon") not in LIBRARY_ICONS:
        entry.pop("icon", None)
    label = entry.get("label")
    label = label.strip() if isinstance(label, str) else ""
    if label:
        entry["label"] = label[:100]
    else:
        entry.pop("label", None)
    return entry


def _is_count(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= operations.MAX_LIBRARY_COUNT
    )


def library_count(entry, asked):
    """How many tokens a library add places: ``asked`` (the GM's, 1 to
    ``MAX_LIBRARY_COUNT``) or the entry's ``count`` for an entry that offers
    one, None (the provider's objects as they are) for any other entry.
    ``LibraryError`` for a count the entry doesn't take."""
    offered = entry.get("count")
    if asked is None:
        return offered if _is_count(offered) else None
    if not _is_count(offered):
        raise LibraryError(
            INVALID_CODE, _("This library entry cannot be placed several times."), 400
        )
    if not _is_count(asked):
        raise LibraryError(
            INVALID_CODE,
            _("Place 1 to %(max)d at a time.") % {"max": operations.MAX_LIBRARY_COUNT},
            400,
        )
    return asked


def library_keep_kinds(provider):
    """A library's ``keep_kinds`` (``LibraryProvider``) for the page config:
    ``[{"kind", "label", "objects"?, "preselect"?, "battlemaps"?}]``, empty
    without them. ``preselect`` and ``battlemaps`` are passed on only when
    False (the default is True).

    A malformed entry (not a dict, no ``kind`` text, a ``label`` that is not text,
    ``objects`` that are not a list of texts, ``preselect`` or ``battlemaps``
    that are not booleans) is left out and logged, so that a host's mistake
    costs its keep action, not the table page."""
    declared = getattr(provider, "keep_kinds", None) or ()
    if not isinstance(declared, (list, tuple)):
        logger.warning(
            "Library %r: keep_kinds is not a list, ignored: %r",
            getattr(provider, "id", provider),
            declared,
        )
        return []
    kinds = []
    for entry in declared:
        kind = _keep_kind(entry)
        if kind is None:
            logger.warning(
                "Library %r: malformed keep_kinds entry left out: %r",
                getattr(provider, "id", provider),
                entry,
            )
            continue
        kinds.append(kind)
    return kinds


def _keep_kind(entry):
    """One ``keep_kinds`` entry for the page config, or None when it is malformed."""
    if not isinstance(entry, dict):
        return None
    name = entry.get("kind")
    label = entry.get("label")
    objects = entry.get("objects")
    if not isinstance(name, str) or not name:
        return None
    if label is not None and not isinstance(label, str):
        return None
    if objects is not None and (
        not isinstance(objects, (list, tuple))
        or not all(isinstance(item, str) and item for item in objects)
    ):
        return None
    flags = {key: entry.get(key, True) for key in KEEP_KIND_FLAGS}
    if not all(isinstance(value, bool) for value in flags.values()):
        return None
    kind = {"kind": name, "label": label or name}
    if objects:
        kind["objects"] = list(objects)
    kind.update({key: False for key, value in flags.items() if not value})
    return kind


#: A keep kind's optional switches, True by default (since 0.12.0):
#: ``preselect``, the upload dialog starts with the kind; ``battlemaps``, an
#: object of the map layer (a battlemap) can be kept as it.
KEEP_KIND_FLAGS = ("preselect", "battlemaps")


def library_kept(provider, table, object_ids):
    """What a library kept of the table's objects (``LibraryProvider.kept``),
    for the GM's page config: ``{object id: {"name", "url"?}}``.

    Asked once per page load with the ids of all the table's objects. Only
    those ids are kept, and of each answer its text ``name`` and its ``url``
    when that is a path or an http(s) URL (``host_url_ok``). A malformed
    answer or entry is left out and logged, like ``keep_kinds``, and so is
    an error ``kept`` raises: a host's mistake costs the "Kept as" line, not
    the table page."""
    library = getattr(provider, "id", provider)
    try:
        answer = provider.kept(table, list(object_ids))
    except Exception:
        logger.exception(
            "Library %r: kept failed, the table shows nothing kept", library
        )
        return {}
    if not isinstance(answer, dict):
        if answer is not None:
            logger.warning(
                "Library %r: kept is not a dict, ignored: %r", library, answer
            )
        return {}
    known = set(object_ids)
    kept = {}
    for key, value in answer.items():
        object_id = str(key)
        if object_id not in known:
            continue
        name = value.get("name", "") if isinstance(value, dict) else None
        url = value.get("url") if isinstance(value, dict) else None
        if not isinstance(name, str) or not (url is None or isinstance(url, str)):
            logger.warning(
                "Library %r: malformed kept entry left out: %r: %r",
                library,
                key,
                value,
            )
            continue
        if url and not host_url_ok(url):
            logger.warning(
                "Library %r: kept url of %s left out, not a path or http(s) URL: %r",
                library,
                object_id,
                url,
            )
            url = None
        kept[object_id] = {"name": name, **({"url": url} if url else {})}
    return kept


#: ``keep_as`` of an upload that keeps nothing, as an empty one.
KEEP_NOTHING = "none"

#: The refusal codes of the library endpoints, from the protocol's set
#: (``protocol/v3/error.json``, SPEC §6.3).
ROLE_DENIED_CODE = "role.denied"
ROLE_VIEWER_CODE = "role.viewer"
UNKNOWN_CODE = "object.unknown"
INVALID_CODE = "payload.invalid"
JSON_INVALID_CODE = "json.invalid"
TYPE_UNKNOWN_CODE = "type.unknown"


class LibraryError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class TableLibraryView(View):
    """The GM's libraries of a table (§6.9, §8.6), JSON:

    - ``GET …/library/<provider>/?q=&path=``: ``{"entries": [...]}``, the
      provider's ``browse``.
    - ``POST …/library/<provider>/add/`` ``{entry, x, y, q?, path?, hidden?,
      count?}``: adds the entry near x/y (``operations.add_from_library``);
      201 ``{"objects": [GM shapes]}``. The entry must be one the same browse
      (``q``, ``path``) lists; the client names it, the provider makes the
      objects, so no URL or file comes from the client. An entry with a
      ``count`` (1 to 99) places that many tokens, or ``count`` of them if
      the GM gives one (1 to 99, only for such an entry).
    - ``POST …/library/<provider>/keep/`` ``{object, kind, name?}``: keeps a
      table object as library content (``LibraryProvider.keep_as``);
      ``{"kept": ..., "object": GM shape}``. Its refusals as ``keep_refusal``:
      409 ``keep.already`` with ``kept`` for an object the library kept before.

    Only the table's GM, as for uploads and the token picker. Refusals are
    ``{"error", "code"}`` with the protocol's codes (§6.3): ``role.denied``
    or ``role.viewer`` (403), ``object.unknown`` (404: the table, library,
    entry or object), ``payload.invalid`` or ``json.invalid`` (400),
    ``type.unknown`` (405).
    """

    http_method_names = ["get", "post"]

    def dispatch(self, request, pk, provider, action=None):
        try:
            table = Table.objects.select_related("game").filter(pk=pk).first()
            if table is None:
                raise LibraryError(UNKNOWN_CODE, _("No such table."), 404)
            host = get_host()
            role = archived.role_at(table, request.user, host)
            if role != ROLE_GM:
                raise LibraryError(
                    ROLE_VIEWER_CODE if role == ROLE_VIEWER else ROLE_DENIED_CODE,
                    _("only the game master may do this"),
                    403,
                )
            library = next(
                (
                    p
                    for p in registry.library_providers_for(table, host)
                    if p.id == provider
                ),
                None,
            )
            if library is None:
                raise LibraryError(UNKNOWN_CODE, _("No such library."), 404)
            self.table, self.library = table, library
            if action is None and request.method == "GET":
                return self.browse(request)
            if action == "add" and request.method == "POST":
                with locks.using_game(table.game):
                    return self.add(request, self.body(request))
            if action == "keep" and request.method == "POST":
                with locks.using_game(table.game):
                    return self.keep(request, self.body(request))
            raise LibraryError(TYPE_UNKNOWN_CODE, _("Unknown request."), 405)
        except LibraryError as error:
            return JsonResponse(
                {"error": error.message, "code": error.code}, status=error.status
            )

    @staticmethod
    def body(request):
        try:
            body = json.loads(request.body or b"{}")
        except ValueError:
            raise LibraryError(JSON_INVALID_CODE, _("Invalid request."), 400) from None
        if not isinstance(body, dict):
            raise LibraryError(INVALID_CODE, _("Invalid request."), 400)
        return body

    @staticmethod
    def text(value, limit=100):
        return value[:limit] if isinstance(value, str) else ""

    def entries(self, request, query, path):
        entries = self.library.browse(self.table, request.user, query, path or None)
        return (
            [library_entry(entry) for entry in entries]
            if isinstance(entries, list)
            else []
        )

    def browse(self, request):
        query = request.GET.get("q", "")[:100]
        path = request.GET.get("path", "")[:200]
        return JsonResponse({"entries": self.entries(request, query, path)})

    def add(self, request, body):
        entry_id = body.get("entry")
        if not isinstance(entry_id, str) or not entry_id:
            raise LibraryError(INVALID_CODE, _("Invalid request."), 400)
        listed = self.entries(
            request, self.text(body.get("q")), self.text(body.get("path"), 200)
        )
        entry = next(
            (
                entry
                for entry in listed
                if isinstance(entry, dict) and entry.get("id") == entry_id
            ),
            None,
        )
        if entry is None:
            raise LibraryError(UNKNOWN_CODE, _("No such library entry."), 404)
        # A folder is browsed, never added (§8.6).
        if entry.get("kind") == LIBRARY_FOLDER:
            raise LibraryError(
                INVALID_CODE, _("A folder can be opened, not added."), 400
            )
        try:
            position = protocol.clean_patch(
                self.table, {"x": body.get("x"), "y": body.get("y")}, ("x", "y")
            )
        except protocol.ProtocolError:
            raise LibraryError(INVALID_CODE, _("Invalid position."), 400) from None
        if not isinstance(body.get("hidden", False), bool):
            raise LibraryError(INVALID_CODE, _("Invalid request."), 400)
        count = library_count(entry, body.get("count"))
        try:
            objects = operations.add_from_library(
                self.table,
                request.user,
                self.library,
                entry_id,
                position["x"],
                position["y"],
                hidden=body.get("hidden", False),
                count=count,
            )
        except LookupError:
            raise LibraryError(UNKNOWN_CODE, _("No such library entry."), 404) from None
        except (protocol.ProtocolError, UploadError) as error:
            raise LibraryError(
                getattr(error, "code", None) or INVALID_CODE, str(error), 400
            ) from None
        return JsonResponse(
            {"objects": [shaping.shape(obj, True) for obj in objects]}, status=201
        )

    def keep(self, request, body):
        try:
            object_id = uuid.UUID(str(body.get("object")))
        except ValueError:
            raise LibraryError(INVALID_CODE, _("Invalid request."), 400) from None
        kind = body.get("kind")
        if not isinstance(kind, str) or not kind:
            raise LibraryError(INVALID_CODE, _("Invalid request."), 400)
        obj = TableObject.objects.filter(table=self.table, pk=object_id).first()
        if obj is None:
            raise LibraryError(UNKNOWN_CODE, _("No such object."), 404)
        entry = next(
            (k for k in library_keep_kinds(self.library) if k["kind"] == kind), None
        )
        if entry is not None:
            refuse_battlemap_keep(entry, obj.layer)
        try:
            kept = operations.keep_from_table(
                self.table,
                request.user,
                self.library,
                obj,
                kind,
                self.text(body.get("name"), 120).strip(),
            )
        except operations.KeepRefused as error:
            return keep_refusal(error)
        except (protocol.ProtocolError, UploadError) as error:
            raise LibraryError(
                getattr(error, "code", None) or INVALID_CODE, str(error), 400
            ) from None
        return JsonResponse({"kept": kept, "object": shaping.shape(obj, True)})

"""The cockpit, the standalone host's home page (``/``): the user's games as cards, and for an
instance admin the systems, the plugins and the instance's status beside them.

Everything here reads this server only: the status from the management UI's health checks and
banners (``manage.status``), "What's new" from the packaged changelog (``whatsnew``).
"""

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone
from django.utils.timesince import timesince

from taflor_server import bundled, covers, extensions
from taflor_server.host import ROLE_GM
from taflor_server.installs import services
from taflor_server.manage import health
from taflor_server.manage.games.links import screen_url
from taflor_server.models import Game, PluginRecord, localized
from taflor_server.standalone import whatsnew
from taflor_server.standalone.models import Membership


@dataclass
class Card:
    game: Game
    role: str
    role_label: str
    cover_url: str
    system: str
    tables: int
    #: The game's management screens, for whoever may open them, else "".
    manage_url: str = ""

    @property
    def is_gm(self):
        return self.role == ROLE_GM

    @property
    def played_at(self):
        return self.game.played_at

    @property
    def played_ago(self):
        """How long ago, in its largest unit ("3 hours"), or "" when not played or under a
        minute ago (``timesince`` would say "0 minutes")."""
        if not self.played_at or timezone.now() - self.played_at < timedelta(minutes=1):
            return ""
        return timesince(self.played_at, depth=1)


def system_titles():
    """``{system id: title}`` of the bundled systems and the installed ones."""
    titles = {
        plugin.id: localized(plugin.manifest.get("title"), plugin.id)
        for plugin in bundled.plugins()
        if plugin.kind == "system"
    }
    for plugin_id, manifest in PluginRecord.objects.filter(kind="system").values_list(
        "plugin_id", "manifest"
    ):
        titles.setdefault(
            plugin_id, localized((manifest or {}).get("title"), plugin_id)
        )
    return titles


def cards(user, query="", access=None):
    """The cards of ``user``'s games that aren't archived, the last played first, then by
    name. ``query`` keeps the games whose name has it. With the user's ``access``
    (``manage.access.Access``), a card of a game they may manage links its management
    screens."""
    memberships = (
        Membership.objects.filter(user=user, game__archived_at=None)
        .select_related("game")
        .annotate(table_count=Count("game__tables", distinct=True))
    )
    if query:
        memberships = memberships.filter(game__name__icontains=query)
    titles = system_titles()
    found = [
        Card(
            game=membership.game,
            role=membership.role,
            role_label=membership.get_role_display(),
            cover_url=covers.url(membership.game),
            system=titles.get(membership.game.system, membership.game.system),
            tables=membership.table_count,
            manage_url=screen_url(membership.game)
            if access is not None and access.sees_game(membership.game_id)
            else "",
        )
        for membership in memberships
    ]
    found.sort(
        key=lambda card: (
            -(card.played_at.timestamp() if card.played_at else 0),
            card.game.name.lower(),
            card.game.key,
        )
    )
    return found


def installed_plugins():
    return services.installed(game_ids=None)


def systems(installed):
    """The systems for the admin's tab: the bundled ones and the instance's installed ones
    (``installed``, ``services.installed()``), with how many games use each."""
    in_use = dict(
        Game.objects.filter(archived_at=None)
        .exclude(system="")
        .values_list("system")
        .annotate(count=Count("pk"))
    )
    rows = {
        plugin.id: {
            "id": plugin.id,
            "title": localized(plugin.manifest.get("title"), plugin.id),
            "version": plugin.version,
            "bundled": True,
        }
        for plugin in bundled.plugins()
        if plugin.kind == "system"
    }
    for plugin in installed:
        if plugin["kind"] == "system" and plugin["id"] not in rows:
            rows[plugin["id"]] = {
                "id": plugin["id"],
                "title": plugin["title"],
                "version": plugin["versions"][0]["version"]
                if plugin["versions"]
                else "",
                "bundled": False,
            }
    for row in rows.values():
        row["games"] = in_use.get(row["id"], 0)
    return sorted(rows.values(), key=lambda row: row["title"].lower())


def plugins(installed):
    """The plugins for the admin's tab: the instance's installed ones but its systems, and how
    many are bundled."""
    rows = [
        {
            "id": plugin["id"],
            "title": plugin["title"],
            "kind": plugin["kind"],
            "version": plugin["versions"][0]["version"] if plugin["versions"] else "",
            "games": sum(len(v["games"]) for v in plugin["versions"]),
        }
        for plugin in installed
        if plugin["kind"] != "system"
    ]
    return {
        "installed": rows,
        "bundled": sum(1 for plugin in bundled.plugins() if plugin.kind != "system"),
    }


def instance():
    """The facts of the side panel: the versions and the server extensions by status."""
    found = extensions.all_extensions()
    return {
        "versions": health.versions(),
        "extensions": len(found),
        "extensions_inactive": sum(1 for extension in found if not extension.active),
        "games": Game.objects.filter(archived_at=None).count(),
    }


def news():
    return whatsnew.current()

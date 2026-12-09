"""The Systems screen (SPEC §11.1): the installed game systems with their entity types and
schema versions, and per game its system, the documents it has and where their migration
stands (§5.5, §8). The admin sees every game and install, a GM the games they lead and the
installs those games can use. Nothing here changes anything: a game's system is set on its
own page."""

from django.db.models import Count, Q
from django.views.decorators.http import require_safe

from taflor_server import bundled, locks
from taflor_server.documents import migrations
from taflor_server.manage.access import manage_view
from taflor_server.manage.games.views import visible_games
from taflor_server.manage.views import render_page
from taflor_server.models import Document, DocumentMigration, PluginRecord, localized

SECTION = "systems"


def declared_types(manifest):
    """``[(type, subtype, schemaVersion)]`` of a system manifest, sorted."""
    found = []
    for type_, subtypes in (manifest.get("types") or {}).items():
        for subtype, declared in (subtypes or {}).items():
            found.append((type_, subtype, declared.get("schemaVersion")))
    return sorted(found)


def installed_systems(access):
    """The system plugins the user may see: bundled, installed for the instance, and (for
    the admin every, for a GM their games') installed for one game."""
    rows = [
        {
            "id": plugin.id,
            "title": localized(plugin.manifest.get("title"), plugin.id),
            "version": plugin.version,
            "scope": "bundled",
            "game": None,
            "types": declared_types(plugin.manifest),
        }
        for plugin in bundled.plugins()
        if plugin.kind == "system"
    ]
    records = PluginRecord.objects.filter(kind="system", bundled=False).select_related(
        "game"
    )
    if not access.is_admin:
        records = records.filter(Q(game=None) | Q(game__in=access.led_game_ids))
    for record in records.order_by("plugin_id", "game__name", "pk"):
        rows.append(
            {
                "id": record.plugin_id,
                "title": localized(
                    (record.manifest or {}).get("title"), record.plugin_id
                ),
                "version": record.version,
                "scope": "game" if record.game_id else "instance",
                "game": record.game,
                "types": declared_types(record.manifest or {}),
            }
        )
    return rows


def game_rows(games):
    """Per game: its system, the version its lock uses (None for a host system), its
    documents of the system, those still below their type's schema version, and the last
    migration."""
    games = list(games)
    counts = dict(
        Document.objects.filter(game__in=games)
        .values_list("game")
        .annotate(count=Count("pk"))
        .values_list("game", "count")
    )
    last = {}
    for run in DocumentMigration.objects.filter(game__in=games).order_by("ran_at"):
        last[(run.game_id, run.system)] = run
    rows = []
    for game in games:
        plugin = migrations.system_plugin(locks.resolve(game), game.system)
        behind = None
        of_system = 0
        if game.system:
            levels = (
                Document.objects.filter(game=game, system=game.system)
                .values_list("type", "subtype", "schema_version")
                .annotate(count=Count("pk"))
            )
            targets = (
                {(t, s): v for t, s, v in declared_types(plugin[1])} if plugin else {}
            )
            behind = 0
            for type_, subtype, version, count in levels:
                of_system += count
                target = targets.get((type_, subtype))
                if plugin and (target is None or version < target):
                    behind += count
        rows.append(
            {
                "game": game,
                "system": game.system,
                "version": plugin[0] if plugin else None,
                "documents": counts.get(game.pk, 0),
                "of_system": of_system,
                "behind": behind if plugin else None,
                "last": last.get((game.pk, game.system)),
            }
        )
    return rows


@require_safe
@manage_view(gm=True)
def systems(request):
    installed = installed_systems(request.manage)
    games = game_rows(visible_games(request.manage))
    # A game's system by its title, as the cockpit and the game page name it.
    titles = {row["id"]: row["title"] for row in installed}
    for row in games:
        row["system_title"] = titles.get(row["system"], row["system"])
    return render_page(
        request,
        "taflor_manage/systems.html",
        {"section": SECTION, "installed": installed, "games": games},
    )

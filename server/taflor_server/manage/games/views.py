"""The Games screen (SPEC §11.1): the games, each game's plugin lock and skin.

- The list: an instance admin sees every game, a GM the games they lead, as cards that a
  search by name or key narrows (``?q=``). Archived games are listed apart, with "Restore".
  "New game" leads to the host's own page where it names one (``TableHost.new_game_url``),
  else it is a form here when the host creates games from here (``manage_create_game``, a
  host hook the core's ``DefaultHost`` leaves out). The admin's "update all games" moves
  every game that enables an instance plugin to one version.
- A game: its plugins, bundled and installed, with their versions, what the lock left out and
  why (``locks``), its own installs (§10.5) with the quota they use and "Remove", the skin of
  its table pages, archive and restore, and the key conflicts its tables reported (§7.8).
  Installing into the game is the plugins screen's (``manage:plugin_install``), which the page
  links to. The conflicts are listed, not resolved. The game of someone who
  may not see it answers 404, so its key says nothing.

A game's screens have a layout of their own (``taflor_manage/game_base.html``): the game's name,
the way back to the host's own page of the game (``TableHost.game_url``, else the list) and the
game's tabs, in place of the management UI's. A host mounts them under the game's address
(``manage.games.urls``, ``links.screen_url``).

- The game's system (§8.1, Q9): chosen from ``services.system_choices``, changed only while
  the game has no documents of the current one. A host's own value (``phasesix``) shows as it
  is and stays until someone picks another.
- Its real dice (§8.5): ``Game.settings["manual_rolls"]``, "none", "initiative" or "all", where
  the host reads them from there (``sets_real_dice``). A dice system that asks for more still
  wins (``dice.manual_rolls``), and the page says so.
- Export (§11.4): the game as ``<key>.taflor.zip`` for its GMs and the admins, when the host
  offers it (``TableHost.game_transfer``).
- Import (§11.4): on the list, for whoever the host lets import (``may_import_game``), when it
  offers import, also a user who leads no game yet (``manage_view(importer=True)``, as for
  "New game"). Nothing reads the upload before the user, a running import of theirs and the
  declared length are checked. Then it streams into the data directory and stops at the
  import limit (``transfer.uploads``), the CSRF check runs, and the import runs as a
  ``GameImportJob`` whose page polls it, one per user at a time.
- Its documents (Q12): the top-level documents of the game with their owner and access,
  where the GM sets the owner, ``default_access`` and a level per member of the game
  through ``documents.set_access``, the path ``doc.access`` takes. Embedded documents have
  their parent's access.

Every change is a POST that calls the install services (``installs.services``), the same as
the CLI, or writes its own audit row. A refusal shows its message, which names only what the
user may see.
"""

import json
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from django.core.exceptions import (
    ImproperlyConfigured,
    PermissionDenied,
    ValidationError,
)
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST, require_safe

from taflor_server import api, bundled, dice, locks
from taflor_server import documents as documents_api
from taflor_server.documents import migrations
from taflor_server.host import MANUAL_ROLLS, ROLE_GM, DefaultHost, get_host
from taflor_server.installs import audit, game_scope, semver, services
from taflor_server.installs.policy import is_instance_admin, policy
from taflor_server.manage import plugin_errors
from taflor_server.manage.access import manage_view
from taflor_server.manage.games import forms
from taflor_server.manage.games.links import screen_url
from taflor_server.manage.views import render_page
from taflor_server.models import (
    Document,
    DocumentAccess,
    Game,
    GameImportJob,
    PluginRecord,
)
from taflor_server.responses import StreamingFileResponse
from taflor_server.transfer import export as transfer_export
from taflor_server.transfer import jobs as transfer_jobs
from taflor_server.transfer.limits import import_limits
from taflor_server.transfer.uploads import ArchiveUploadHandler
from taflor_server.views import MULTIPART_OVERHEAD_BYTES, host_url_ok

SECTION = "games"
#: The audit actions of this screen. The plugin changes write the services' own.
GAME_CREATE = "game.create"
GAME_ARCHIVE = "game.archive"
GAME_RESTORE = "game.restore"
GAME_EXPORT = "game.export"
SETTING_CHANGE = "setting.change"
DOCUMENT_ACCESS = "document.access"
#: How often the import job's page asks for news, in seconds.
POLL_SECONDS = 2
#: Documents per page of the documents list.
DOCUMENTS_PAGE = 50
#: Where a ``plugin.error`` of a key conflict comes from (the client's tool chain, §7.8).
KEY_CONFLICT_WHERE = "tool"
SCOPE_BUNDLED = "bundled"
SCOPE_INSTANCE = "instance"
SCOPE_GAME = "game"
#: The longest search on the list that counts.
QUERY_MAX_LENGTH = 100
#: The key of ``Game.settings`` that holds the game's real dice (``DefaultHost.manual_rolls``).
MANUAL_ROLLS_KEY = "manual_rolls"


def creates_games(host):
    return callable(getattr(host, "manage_create_game", None))


def host_link(name, url):
    """A link of the host's (``new_game_url``, ``game_url``): None, or a path or an http(s)
    URL. Anything else is a configuration error, as for the table page's links."""
    if url is None:
        return None
    if not host_url_ok(url):
        raise ImproperlyConfigured(f"{name}: {url!r} is no path or http(s) URL")
    return url


def visible_games(access):
    games = Game.objects.annotate(table_count=Count("tables")).order_by("name", "pk")
    if not access.is_admin:
        games = games.filter(pk__in=access.led_game_ids)
    return games


def game_or_404(request, key):
    """The game ``key``, 404 unless the user may see it: a stranger learns nothing of it."""
    game = get_object_or_404(Game, key=key)
    if not request.manage.sees_game(game.pk):
        raise Http404
    return game


# -- the list ----------------------------------------------------------------------------------


def update_targets():
    """The choices of "update all games": every version of every instance plugin."""
    records = PluginRecord.objects.filter(game=None, bundled=False)
    targets = sorted(
        {(record.plugin_id, record.version) for record in records},
        key=lambda item: (item[0], _version_key(item[1])),
    )
    return [
        (f"{plugin_id}@{version}", f"{plugin_id} {version}")
        for plugin_id, version in targets
    ]


def _version_key(version):
    try:
        return (1, semver.Version.parse(version))
    except ValueError:
        return (0, version)


def render_list(
    request,
    *,
    new_form=None,
    update_form=None,
    import_form=None,
    result=None,
    refused=None,
    status=200,
):
    access = request.manage
    games = visible_games(access)
    query = request.GET.get("q", "").strip()[:QUERY_MAX_LENGTH]
    if query:
        games = games.filter(Q(name__icontains=query) | Q(key__icontains=query))
    games = list(games)
    host = get_host()
    new_game_url = host_link(
        f"{type(host).__name__}.new_game_url", host.new_game_url(request)
    )
    context = {
        "section": SECTION,
        "games": [game for game in games if game.archived_at is None],
        "archived": [game for game in games if game.archived_at is not None],
        "query": query,
        "new_game_url": new_game_url,
        "result": result,
        "refused": refused,
    }
    if new_game_url is None and creates_games(host):
        context["new_form"] = new_form or forms.NewGameForm()
    if offers_import(request):
        context["import_form"] = import_form or forms.ImportForm()
        context["import_limit"] = import_limits()["max_archive_mb"]
    if access.is_admin:
        context["update_form"] = update_form or forms.UpdateAllForm(
            targets=update_targets()
        )
    return render_page(request, "taflor_manage/games.html", context, status=status)


@require_safe
@manage_view(gm=True, importer=True)
def games(request):
    return render_list(request)


@require_POST
@manage_view(gm=True, importer=True)
def new_game(request):
    """Create a game through the host (``manage_create_game``), which decides who may. Not
    where the host has a page of its own for it (``new_game_url``): one way to start a game."""
    host = get_host()
    if not creates_games(host) or host.new_game_url(request) is not None:
        raise Http404
    form = forms.NewGameForm(request.POST)
    if not form.is_valid():
        return render_list(request, new_form=form, status=400)
    try:
        game = host.manage_create_game(request, form.cleaned_data["name"])
    except PermissionDenied:
        form.add_error(None, _("You may not create games on this instance."))
        return render_list(request, new_form=form, status=403)
    except ValidationError as error:
        form.add_error(None, error.messages)
        return render_list(request, new_form=form, status=400)
    audit.record(GAME_CREATE, actor=request.user, target=game.key, game=game)
    return redirect(screen_url(game))


def offers_import(request):
    host = get_host()
    return host.offers_import() and host.may_import_game(request.user)


def _import_refused(request, message, status):
    return render_list(request, refused={"message": message}, status=status)


def _too_large(request):
    message = _("The archive is larger than the %(limit)s MB an import may have.") % {
        "limit": import_limits()["max_archive_mb"]
    }
    return _import_refused(request, message, 413)


def _busy(request):
    message = _("An import of yours is running. Wait until it is done.")
    return _import_refused(request, message, 409)


@csrf_exempt
@require_POST
@manage_view(gm=True, importer=True)
def import_game(request):
    """The upload of an archive to import. Before anything reads the body: the user
    (``manage_view``), whether the host lets them import, a running import of theirs and the
    declared ``Content-Length``, as the table's uploads do. Only then the capped handler takes
    the upload and the CSRF check runs (``csrf_protect`` on ``_upload_archive``). An archive the
    view doesn't hand to a job is removed, also when the CSRF check refuses the request."""
    if not offers_import(request):
        raise Http404
    if transfer_jobs.busy(request.user):
        return _busy(request)
    limit = import_limits()["max_archive_mb"] * 1024 * 1024
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        declared = 0
    if declared > limit + MULTIPART_OVERHEAD_BYTES:
        return _too_large(request)
    handler = ArchiveUploadHandler(request, limit)
    request.upload_handlers = [handler]
    request.import_handler = handler
    request.import_kept = None
    try:
        return csrf_protect(_upload_archive)(request)
    finally:
        for path in handler.paths:
            if path != request.import_kept:
                Path(path).unlink(missing_ok=True)


def _upload_archive(request):
    form = forms.ImportForm(request.POST, request.FILES)
    if request.import_handler.too_large:
        return _too_large(request)
    if not form.is_valid():
        return render_list(request, import_form=form, status=400)
    uploaded = form.cleaned_data["archive"]
    path = uploaded.temporary_file_path()
    uploaded.close()
    try:
        job = transfer_jobs.start(path, uploaded.name, actor=request.user)
    except transfer_jobs.Busy:
        return _busy(request)
    request.import_kept = path
    return redirect("manage:game_import_job", job.pk)


def _import_job(request, job_id):
    job = get_object_or_404(GameImportJob.objects.select_related("game"), pk=job_id)
    if job.actor_id != request.user.pk:
        raise Http404
    return job


def _import_context(job):
    return {
        "section": SECTION,
        "job": job,
        "stale": transfer_jobs.is_stale(job),
        "poll": POLL_SECONDS,
        "report": job.report or {},
    }


@require_safe
@manage_view(gm=True, importer=True)
def import_job(request, job_id):
    job = _import_job(request, job_id)
    return render_page(request, "taflor_manage/import_job.html", _import_context(job))


@require_safe
@manage_view(gm=True, importer=True)
def import_job_status(request, job_id):
    """The job's status alone, which the page polls. Once it has an outcome, htmx loads the
    whole page again (``HX-Refresh``)."""
    job = _import_job(request, job_id)
    response = render_page(
        request, "taflor_manage/_import_status.html", _import_context(job)
    )
    if job.status not in transfer_jobs.RUNNING or transfer_jobs.is_stale(job):
        response["HX-Refresh"] = "true"
    return response


@require_POST
@manage_view()
def update_all(request):
    """The admin's "update all games" (§10.6)."""
    form = forms.UpdateAllForm(request.POST, targets=update_targets())
    if not form.is_valid():
        return render_list(request, update_form=form, status=400)
    plugin_id, _at, version = form.cleaned_data["target"].partition("@")
    try:
        moved, left = services.update_all_games(
            plugin_id,
            version,
            actor=request.user,
            confirm_growth=form.cleaned_data["confirm"],
        )
    except services.Refused as error:
        return render_list(
            request, update_form=form, refused=refusal(error), status=409
        )
    result = {
        "plugin": plugin_id,
        "version": version,
        "moved": moved,
        "left": [(game, error.message) for game, error in left],
    }
    return render_list(request, result=result)


# -- one game --------------------------------------------------------------------------------


def refusal(error):
    """What the page shows of a ``services.Refused``."""
    detail = error.detail if isinstance(error.detail, dict) else {}
    return {
        "code": error.code,
        "message": error.message,
        "errors": error.errors,
        "growth": detail if error.code == "confirm" else None,
    }


def plugin_rows(game, lock, pol):
    """The game's plugins: every bundled one, then every installed one the game may pin (the
    instance's and its own), each with whether it is on, what the lock left out and why, and
    how many of the game's objects of its kinds don't fit its version (``kind_recheck``)."""
    from taflor_server.kind_recheck import unfit_counts

    unfit = unfit_counts(game)
    value = locks.stored(game)
    off, pins = set(value["off"]), value["pins"]
    on = set(lock.ids())
    drops = {drop.plugin_id: drop for drop in lock.drops}
    rows = []
    for plugin in bundled.plugins():
        rows.append(
            {
                "id": plugin.id,
                "version": plugin.version,
                "scope": SCOPE_BUNDLED,
                "on": plugin.id in on,
                "switched_on": plugin.id not in off or plugin.id in pol.required,
                "required": plugin.id in pol.required,
                "locked": plugin.id in pol.locked,
                "drop": drops.get(plugin.id),
                "versions": (),
            }
        )
    versions = {}
    for record in PluginRecord.objects.filter(
        Q(game=None) | Q(game=game), bundled=False
    ):
        scope = SCOPE_GAME if record.game_id else SCOPE_INSTANCE
        versions.setdefault(record.plugin_id, {})
        # A game's own install of a version wins over the instance's (``locks``).
        if versions[record.plugin_id].get(record.version) != SCOPE_GAME:
            versions[record.plugin_id][record.version] = scope
    for plugin_id in sorted(set(versions) | set(pins)):
        known = versions.get(plugin_id, {})
        pinned = pins.get(plugin_id)
        rows.append(
            {
                "id": plugin_id,
                "version": pinned,
                "scope": known.get(pinned) if pinned else None,
                "on": plugin_id in on,
                "switched_on": pinned is not None,
                "required": plugin_id in pol.required,
                "locked": plugin_id in pol.locked,
                "drop": drops.get(plugin_id),
                "versions": [
                    {"version": version, "scope": known[version]}
                    for version in sorted(known, key=_version_key)
                ],
            }
        )
    for row in rows:
        row["unfit"] = unfit.get(row["id"], 0)
    return rows


def _names(manifest, registry, folder):
    """The short names ``manifest`` contributes to ``registry``: its list, or its ``names``,
    else the keys of its data file in ``folder``."""
    contribution = (manifest.get("contributes") or {}).get(registry)
    if isinstance(contribution, list):
        return [name for name in contribution if isinstance(name, str)]
    if not isinstance(contribution, dict):
        return []
    names = contribution.get("names")
    if isinstance(names, list):
        return [name for name in names if isinstance(name, str)]
    path = contribution.get("data")
    if folder is None or not isinstance(path, str):
        return []
    try:
        data = json.loads((folder / path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return (
        [name for name in data if isinstance(name, str)]
        if isinstance(data, dict)
        else []
    )


def skin_choices(lock):
    """The skins the plugins of ``lock`` register (§7.6), as ``(id, label)``."""
    by_id = {plugin.id: plugin for plugin in bundled.plugins()}
    members = lock.members
    if members is None:
        sources = [
            (plugin.id, plugin.manifest, plugin.folder) for plugin in by_id.values()
        ]
    else:
        sources = [
            (
                member.id,
                member.manifest,
                by_id[member.id].folder if member.bundled else member.folder,
            )
            for member in members
        ]
    choices = []
    for plugin_id, manifest, folder in sources:
        for name in _names(manifest, "skins", folder):
            choices.append((f"{plugin_id}:{name}", f"{name} ({plugin_id})"))
    return choices


def key_conflicts(game):
    """The key conflicts the game's tables reported (``plugin.error`` from the tool chain,
    §7.8), the newest first."""
    tables = dict(game.tables.values_list("pk", "name"))
    zone = timezone.get_current_timezone()
    return [
        {
            **entry,
            "table": tables[entry["table_id"]],
            "at": datetime.fromtimestamp(entry["at"], tz=zone),
        }
        for entry in plugin_errors.recent()
        if entry.get("where") == KEY_CONFLICT_WHERE and entry.get("table_id") in tables
    ]


def own_installs(game):
    """The game's own installs (§10.5), newest version first per plugin."""
    records = PluginRecord.objects.filter(game=game, bundled=False)
    newest_first = sorted(
        records, key=lambda record: _version_key(record.version), reverse=True
    )
    return sorted(newest_first, key=lambda record: record.plugin_id)


def install_url(request, game, pol):
    """Where the user installs a plugin into ``game``: the plugins screen, when the host mounts
    it and the user may install there. None otherwise."""
    if not (is_instance_admin(request.user) or pol.gm_may_install):
        return None
    try:
        url = reverse("manage:plugin_install")
    except NoReverseMatch:
        return None
    return f"{url}?{urlencode({'game': game.key})}"


def game_frame(request, game, tab):
    """What the game's own layout shows (``taflor_manage/game_base.html``): the game, its tab
    ``tab`` and the host's own page of the game as the way back (``game_url``, None where the
    host has none)."""
    host = get_host()
    return {
        "game": game,
        "game_tab": tab,
        "game_url": host_link(
            f"{type(host).__name__}.game_url", host.game_url(request, game)
        ),
    }


def sets_real_dice(host):
    """Whether the game's page sets its real dice: where the host reads them from the game's
    settings, as ``DefaultHost.manual_rolls`` does. A host that keeps them itself (PhaseSix: a
    campaign's "roll on site") overrides that method, and the page leaves them alone."""
    return getattr(type(host), "manual_rolls", None) is DefaultHost.manual_rolls


def stored_real_dice(game):
    """The game's own real dice, one of ``MANUAL_ROLLS``: "none" without a valid value."""
    settings = game.settings if isinstance(game.settings, dict) else {}
    value = settings.get(MANUAL_ROLLS_KEY)
    return value if value in MANUAL_ROLLS else "none"


def forced_real_dice(game, stored):
    """The label of what the game's dice system asks for beyond ``stored`` (a dice system's
    ``manual_rolls``, ``dice.manual_rolls``), read with one of the game's tables. None where it
    asks for nothing more, or the game has no table yet."""
    table = game.tables.order_by("name", "pk").first()
    if table is None:
        return None
    value = dice.manual_rolls(table)
    if value == stored:
        return None
    return forms.REAL_DICE_FORCED.get(value)


def real_dice_context(game, host, dice_form):
    if not sets_real_dice(host):
        return {"dice_form": None, "dice_forced": None}
    stored = stored_real_dice(game)
    return {
        "dice_form": dice_form or forms.RealDiceForm(initial={"manual_rolls": stored}),
        "dice_forced": forced_real_dice(game, stored),
    }


def render_game(
    request,
    game,
    *,
    refused=None,
    retry=None,
    skin_form=None,
    system_form=None,
    dice_form=None,
    status=200,
):
    pol = policy()
    lock = locks.resolve(game)
    skins = skin_choices(lock)
    host = get_host()
    return render_page(
        request,
        "taflor_manage/game.html",
        {
            **game_frame(request, game, "settings"),
            "rows": plugin_rows(game, lock, pol),
            "safe_mode": locks.safe_mode(pol),
            "skin_form": skin_form
            or forms.SkinForm(initial={"skin": game.skin}, skins=skins),
            "skin": game.skin,
            "system_form": system_form
            or forms.SystemForm(
                initial={"system": game.system},
                systems=services.system_choices(game),
            ),
            "system_plugin": migrations.system_plugin(lock, game.system),
            **real_dice_context(game, host, dice_form),
            "document_count": Document.objects.filter(game=game).count(),
            "skin_known": game.skin in {choice for choice, _label in skins},
            "conflicts": key_conflicts(game),
            "own": own_installs(game),
            "quota": {
                "used": game_scope.used_bytes(game),
                "total": game_scope.quota_bytes(),
            },
            "install_url": install_url(request, game, pol),
            "offers_export": host.offers_export(),
            "refused": refused,
            "retry": retry,
            "saved": request.GET.get("saved", ""),
        },
        status=status,
    )


@require_safe
@manage_view(gm=True)
def game(request, key):
    return render_game(request, game_or_404(request, key))


@require_POST
@manage_view(gm=True)
def plugin(request, key):
    """Switch a plugin on or off in the game, or pin another version (§10.6)."""
    game = game_or_404(request, key)
    form = forms.PluginForm(request.POST)
    if not form.is_valid():
        return render_game(
            request,
            game,
            refused={"message": _("That change isn't one this screen makes.")},
            status=400,
        )
    data = form.cleaned_data
    action, plugin_id, version = data["action"], data["plugin"], data["version"] or None
    try:
        if action == forms.ENABLE:
            services.enable(game, plugin_id, actor=request.user, version=version)
        elif action == forms.DISABLE:
            services.disable(game, plugin_id, actor=request.user)
        else:
            if version is None:
                raise services.Refused("missing", _("Choose a version."))
            services.update(
                game,
                plugin_id,
                version,
                actor=request.user,
                confirm_growth=data["confirm"],
            )
    except services.Refused as error:
        retry = None
        if error.code == "confirm":
            retry = {"action": action, "plugin": plugin_id, "version": version or ""}
        return render_game(
            request, game, refused=refusal(error), retry=retry, status=409
        )
    return redirect(f"{screen_url(game)}?saved={action}")


@require_POST
@manage_view(gm=True)
def remove(request, key):
    """Remove one version of the game's own install (``services.remove``). Its data stays: a
    re-install brings it back."""
    game = game_or_404(request, key)
    form = forms.RemoveForm(request.POST)
    if not form.is_valid():
        return render_game(
            request,
            game,
            refused={"message": _("That change isn't one this screen makes.")},
            status=400,
        )
    try:
        services.remove(
            form.cleaned_data["plugin"],
            form.cleaned_data["version"],
            actor=request.user,
            game=game,
        )
    except services.Refused as error:
        return render_game(request, game, refused=refusal(error), status=409)
    return redirect(f"{screen_url(game)}?saved=remove")


@require_POST
@manage_view(gm=True)
def skin(request, key):
    """The skin of the game's table pages (§7.6): one a plugin of its lock registers."""
    game = game_or_404(request, key)
    form = forms.SkinForm(request.POST, skins=skin_choices(locks.resolve(game)))
    if not form.is_valid():
        return render_game(request, game, skin_form=form, status=400)
    new = form.cleaned_data["skin"]
    with transaction.atomic():
        # Under the row lock, as ``locks`` writes: a concurrent lock change survives.
        row = Game.objects.select_for_update().get(pk=game.pk)
        settings = dict(row.settings) if isinstance(row.settings, dict) else {}
        old = row.skin
        if old != new:
            if new:
                settings[Game.SKIN_KEY] = new
            else:
                settings.pop(Game.SKIN_KEY, None)
            row.settings = settings
            row.save(update_fields=["settings", "modified_at"])
            audit.record(
                SETTING_CHANGE,
                actor=request.user,
                target=Game.SKIN_KEY,
                game=row,
                detail={"from": old, "to": new},
            )
    return redirect(f"{screen_url(game)}?saved=skin")


@require_POST
@manage_view(gm=True)
def system(request, key):
    """Change the game's system (``services.set_system``)."""
    game = game_or_404(request, key)
    form = forms.SystemForm(request.POST, systems=services.system_choices(game))
    if not form.is_valid():
        return render_game(request, game, system_form=form, status=400)
    try:
        services.set_system(game, form.cleaned_data["system"], actor=request.user)
    except services.Refused as error:
        return render_game(
            request, game, system_form=form, refused=refusal(error), status=409
        )
    return redirect(f"{screen_url(game)}?saved=system")


@require_POST
@manage_view(gm=True)
def real_dice(request, key):
    """Which rolls the game's players make with real dice (§8.5), where the host reads them
    from the game's settings (``sets_real_dice``). The tables read the value afresh for every
    roll, so a change counts at once."""
    game = game_or_404(request, key)
    if not sets_real_dice(get_host()):
        raise Http404
    form = forms.RealDiceForm(request.POST)
    if not form.is_valid():
        return render_game(request, game, dice_form=form, status=400)
    new = form.cleaned_data["manual_rolls"]
    with transaction.atomic():
        # Under the row lock, as ``locks`` writes: a concurrent lock change survives.
        row = Game.objects.select_for_update().get(pk=game.pk)
        settings = dict(row.settings) if isinstance(row.settings, dict) else {}
        old = stored_real_dice(row)
        if old != new:
            if new == "none":
                settings.pop(MANUAL_ROLLS_KEY, None)
            else:
                settings[MANUAL_ROLLS_KEY] = new
            row.settings = settings
            row.save(update_fields=["settings", "modified_at"])
            audit.record(
                SETTING_CHANGE,
                actor=request.user,
                target=MANUAL_ROLLS_KEY,
                game=row,
                detail={"from": old, "to": new},
            )
    return redirect(f"{screen_url(game)}?saved=dice")


def game_members(game):
    """The members of ``game`` (``TableHost.members`` of its tables), each once, by name."""
    host = get_host()
    found = {}
    for table in game.tables.all():
        for member in host.members(table):
            found.setdefault(member.user_id, member)
    return sorted(
        found.values(), key=lambda member: (member.name.lower(), member.user_id)
    )


def access_rows(documents):
    """``{document id: {user id: level}}`` of ``documents``' access rows."""
    rows = {}
    for document_id, user_id, level in DocumentAccess.objects.filter(
        document__in=documents
    ).values_list("document_id", "user_id", "level"):
        rows.setdefault(document_id, {})[user_id] = level
    return rows


def render_documents(request, game, *, refused=None, failed=None, status=200):
    members = game_members(game)
    names = {member.user_id: member.name for member in members}
    documents = (
        Document.objects.filter(game=game, parent=None)
        .annotate(embedded=Count("children"))
        .order_by("system", "type", "subtype", "name", "pk")
    )
    page = Paginator(documents, DOCUMENTS_PAGE).get_page(request.GET.get("page"))
    rows = access_rows(list(page.object_list))
    entries = []
    for document in page.object_list:
        levels = rows.get(document.pk, {})
        form = failed[1] if failed and failed[0] == document.pk else None
        entries.append(
            {
                "document": document,
                "owner": names.get(document.owner_id, document.owner_id),
                "levels": [
                    (names.get(user_id, user_id), level)
                    for user_id, level in sorted(levels.items())
                ],
                "form": form
                or forms.AccessForm(
                    members=members,
                    initial={
                        "owner": document.owner_id,
                        "default_access": document.default_access,
                        **{
                            f"level_{member.user_id}": levels.get(member.user_id, 0)
                            for member in members
                        },
                    },
                    prefix=str(document.pk),
                ),
            }
        )
    return render_page(
        request,
        "taflor_manage/documents.html",
        {
            **game_frame(request, game, "documents"),
            "page": page,
            "entries": entries,
            "members": members,
            "refused": refused,
            "saved": request.GET.get("saved", ""),
        },
        status=status,
    )


@require_safe
@manage_view(gm=True)
def documents(request, key):
    return render_documents(request, game_or_404(request, key))


@require_POST
@manage_view(gm=True)
def document_access(request, key, document_id):
    """Set a document's owner, default access and levels (``documents.set_access``), with an
    audit row."""
    game = game_or_404(request, key)
    if not Document.objects.filter(game=game, pk=document_id).exists():
        raise Http404
    members = game_members(game)
    form = forms.AccessForm(request.POST, members=members, prefix=str(document_id))
    if not form.is_valid():
        return render_documents(request, game, failed=(document_id, form), status=400)
    try:
        # The change and its audit row commit together, or neither does.
        with transaction.atomic():
            change = documents_api.set_access(
                game,
                request.user,
                ROLE_GM,
                document_id,
                members=[member.user_id for member in members],
                owner=form.cleaned_data["owner"],
                default_access=form.cleaned_data["default_access"],
                users=form.users(),
            )
            audit.record(
                DOCUMENT_ACCESS,
                actor=request.user,
                target=f"{change.document.name} ({document_id})",
                game=game,
                detail={
                    "document": str(document_id),
                    "default_access": list(change.default_access),
                    "users": {str(pk): list(pair) for pk, pair in change.users.items()},
                },
            )
    except documents_api.DocumentError as error:
        return render_documents(
            request,
            game,
            refused={"message": str(error)},
            failed=(document_id, form),
            status=409,
        )
    page = request.GET.get("page")
    query = f"?saved=access&page={page}" if page else "?saved=access"
    return redirect(f"{screen_url(game, 'documents')}{query}")


@require_POST
@manage_view(gm=True)
def export_game(request, key):
    """The game as ``<key>.taflor.zip`` (§11.4), for its GMs and the admins, when the host
    offers export. The archive is written to a nameless file in the data directory
    (``export.work_dir``), which the download streams and which is gone once the response is
    closed. A game whose archive would be larger than ``export.PAGE_LIMIT`` is the CLI's,
    and one export of a game runs at a time."""
    if not get_host().offers_export():
        raise Http404
    game = game_or_404(request, key)
    if transfer_export.estimate(game) > transfer_export.PAGE_LIMIT:
        message = _(
            "This game is too large to export here. Export it on the server: "
            "taflor game export %(key)s"
        ) % {"key": game.key}
        return render_game(request, game, refused={"message": message}, status=413)
    out = tempfile.TemporaryFile(dir=transfer_export.work_dir())
    try:
        transfer_export.export_game(game, out)
    except transfer_export.ExportError as error:
        out.close()
        return render_game(request, game, refused={"message": str(error)}, status=409)
    except BaseException:
        out.close()
        raise
    out.seek(0)
    audit.record(GAME_EXPORT, actor=request.user, target=game.key, game=game)
    return StreamingFileResponse(
        out,
        as_attachment=True,
        filename=transfer_export.file_name(game),
        content_type="application/zip",
    )


@require_POST
@manage_view(gm=True)
def archive(request, key):
    """Archive the game or restore it (``api.archive_game``, ``api.restore_game``)."""
    game = game_or_404(request, key)
    if request.POST.get("action") == "restore":
        if game.archived_at is not None:
            api.restore_game(game)
            audit.record(GAME_RESTORE, actor=request.user, target=game.key, game=game)
        return redirect(f"{screen_url(game)}?saved=restore")
    if game.archived_at is None:
        api.archive_game(game)
        audit.record(GAME_ARCHIVE, actor=request.user, target=game.key, game=game)
    return redirect(f"{screen_url(game)}?saved=archive")

"""The plugin screens (SPEC §10.5, §10.7, §11.1).

- ``installed``: the instance's plugins with their versions, sources, hashes and the games
  that use them, and the games' own installs. A GM reads it, limited to their games. A plugin
  that a catalogue lists a newer version of has the catalogue browser's "Update to" button
  (``services.listed_updates``).
- ``detail``: one plugin, with update, rollback, "disable everywhere" and uninstall (admin),
  and what the catalogues say of its versions: yanked, blocked, switched off as malware, with
  the admin's undo of a switch-off (``switch_on``, §10.12).
- ``install``: the catalogue browser first, then the forms of the other sources
  ``install_options`` allows. A source the policy leaves out isn't shown. A GM installs into a
  game they lead. The admin installs a catalogue's plugin with one click: the job commits it
  right after its checks, unless it asks for more than its card showed (``jobs.held``).
- ``job``: an install runs as a ``PluginInstallJob``. Its page polls the status part (htmx)
  until the plugin is staged, then shows the review (§10.5) and the commit.

Every change is a POST and goes through ``installs.services`` (or ``installs.jobs``, which
calls them), so the policy, the roles and the audit rows are the services'.
"""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from taflor_server import bundled
from taflor_server.host import get_host
from taflor_server.installs import catalogues, jobs, services
from taflor_server.installs.policy import policy
from taflor_server.manage.access import manage_view
from taflor_server.manage.csp import allow_images
from taflor_server.manage.plugins.forms import (
    SOURCE_FORMS,
    CatalogueFilterForm,
    CommitForm,
    ConfirmGrowthForm,
    RemoveForm,
)
from taflor_server.manage.views import render_page
from taflor_server.models import Game, PluginInstallJob, localized

#: How often the job page asks for news, in seconds.
POLL_SECONDS = 2


def _games(access):
    """The games ``access`` may install into or read about."""
    games = Game.objects.order_by("name", "pk")
    if not access.is_admin:
        games = games.filter(pk__in=access.led_game_ids)
    return games


def _game_ids(access):
    return None if access.is_admin else list(access.led_game_ids)


def _with_mirror(response):
    """The catalogue browser shows icons and screenshots from the registry's mirror only
    (§10.12): its pages allow pictures from there and nowhere else."""
    return allow_images(response, [catalogues.MIRROR_ORIGIN])


def _refused(request, refused, *, back, status=400, extra=None):
    return render_page(
        request,
        "taflor_manage/plugins/refused.html",
        {
            "section": "plugins",
            "refused": refused,
            "back": back,
            **(extra or {}),
        },
        status=status,
    )


# -- installed plugins ----------------------------------------------------------------------


@require_safe
@manage_view(gm=True)
def installed(request):
    access = request.manage
    game_ids = _game_ids(access)
    own = []
    for game in _games(access):
        plugins = services.installed(game=game, game_ids=game_ids)
        if plugins:
            own.append(
                {"game": game, "plugins": _with_updates(plugins, request.user, game)}
            )
    may_install = _may_install(request)
    context = {
        "section": "plugins",
        "plugins": _with_updates(
            services.installed(game_ids=game_ids), request.user, None
        ),
        "own": own,
        # By title, as the setup wizard and the cockpit name them, with the id as a tooltip.
        "bundled": sorted(
            (
                (localized(plugin.manifest.get("title"), plugin.id), plugin.id)
                for plugin in bundled.plugins()
            ),
            key=lambda pair: pair[0].casefold(),
        ),
        "may_install": may_install,
    }
    if may_install:
        # The install dialog holds what the install screen holds.
        context.update(_install_context(request, *_install_forms(request)))
    return _with_mirror(
        render_page(request, "taflor_manage/plugins/installed.html", context)
    )


def _with_updates(plugins, actor, game):
    """``plugins`` with ``update`` on each: the newer version a catalogue lists that ``actor``
    may install into the namespace of ``game`` (``services.listed_updates``), or None."""
    updates = services.listed_updates(plugins, actor=actor, game=game)
    for plugin in plugins:
        plugin["update"] = updates.get(plugin["id"])
    return plugins


def _may_install(request):
    """Whether the install screen has anything to offer the user."""
    access = request.manage
    if access.is_admin:
        return bool(services.install_options(request.user)["sources"])
    return any(
        services.install_options(request.user, game=game)["sources"]
        for game in _games(access)
    )


def _plugin(plugin_id, game_ids):
    for plugin in services.installed(game_ids=game_ids):
        if plugin["id"] == plugin_id:
            return plugin
    raise Http404


@require_safe
@manage_view(gm=True)
def detail(request, plugin_id):
    access = request.manage
    plugin = _plugin(plugin_id, _game_ids(access))
    return render_page(
        request,
        "taflor_manage/plugins/detail.html",
        {
            "section": "plugins",
            "plugin": plugin,
            "versions": [item["version"] for item in plugin["versions"]],
            "using": [
                {"game": game, "version": item["version"]}
                for item in plugin["versions"]
                for game in item["games"]
            ],
            "may_change": access.is_admin,
        },
    )


def _growth_page(request, refused, *, action, fields, back):
    """The confirmation an update that grows asks for (SAS3 L-C12): the diff, and the same
    POST again with ``accept_growth``."""
    return render_page(
        request,
        "taflor_manage/plugins/confirm.html",
        {
            "section": "plugins",
            "message": refused.message,
            "growth": refused.detail or {},
            "action": action,
            "fields": fields,
            "form": ConfirmGrowthForm(),
            "back": back,
        },
        status=409,
    )


@require_POST
@manage_view()
def move_games(request, plugin_id):
    """Pin every game that uses ``plugin_id`` to one installed version (update all games)."""
    back = reverse("manage:plugin", args=[plugin_id])
    version = request.POST.get("version", "")
    try:
        moved, left = services.update_all_games(
            plugin_id,
            version,
            actor=request.user,
            confirm_growth=bool(request.POST.get("accept_growth")),
        )
    except services.Refused as refused:
        if refused.code == "confirm":
            return _growth_page(
                request,
                refused,
                action=request.path,
                fields={"version": version},
                back=back,
            )
        return _refused(request, refused, back=back)
    return _changed(request, moved=moved, left=left, back=back)


def _changed(request, *, moved, left, back):
    return render_page(
        request,
        "taflor_manage/plugins/changed.html",
        {"section": "plugins", "moved": moved, "left": left, "back": back},
    )


@require_POST
@manage_view()
def pin_game(request, plugin_id, game_key):
    """Pin one game to another installed version: an update or a rollback."""
    back = reverse("manage:plugin", args=[plugin_id])
    game = get_object_or_404(Game, key=game_key)
    plugin = _plugin(plugin_id, None)
    versions = [item["version"] for item in plugin["versions"]]
    version = request.POST.get("version", "")
    current = next(
        (item["version"] for item in plugin["versions"] if game in item["games"]), None
    )
    if version not in versions or current is None:
        raise Http404
    confirm = bool(request.POST.get("accept_growth"))
    try:
        # The list is the newest first: a higher index is older.
        if versions.index(version) > versions.index(current):
            services.rollback(
                game, plugin_id, version, actor=request.user, confirm_growth=confirm
            )
        else:
            services.update(
                game, plugin_id, version, actor=request.user, confirm_growth=confirm
            )
    except services.Refused as refused:
        if refused.code == "confirm":
            return _growth_page(
                request,
                refused,
                action=request.path,
                fields={"version": version},
                back=back,
            )
        return _refused(request, refused, back=back)
    return redirect(back)


@require_POST
@manage_view()
def disable_everywhere(request, plugin_id):
    back = reverse("manage:plugin", args=[plugin_id])
    try:
        games, left = services.disable_everywhere(plugin_id, actor=request.user)
    except services.Refused as refused:
        return _refused(request, refused, back=back)
    return _changed(request, moved=games, left=left, back=back)


@require_POST
@manage_view()
def switch_on(request, plugin_id):
    """The admin's undo of a malware switch-off after a false positive (§10.12): the games
    that pin the version get it back."""
    back = reverse("manage:plugin", args=[plugin_id])
    try:
        services.undo_switch_off(
            plugin_id, request.POST.get("version", ""), actor=request.user
        )
    except services.Refused as refused:
        return _refused(request, refused, back=back)
    return redirect(back)


@require_POST
@manage_view()
def check_update(request, plugin_id):
    _plugin(plugin_id, None)
    job = jobs.check_update(plugin_id, actor=request.user)
    return redirect("manage:plugin_job", job.pk)


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view()
def remove(request, plugin_id):
    """Uninstall one version or all of them (§10.7): first the games that still enable it and
    the data that stays, then keep or delete."""
    plugin = _plugin(plugin_id, None)
    versions = [item["version"] for item in plugin["versions"]]
    version = request.GET.get("version") or request.POST.get("version") or None
    if version is not None and version not in versions:
        raise Http404
    back = reverse("manage:plugin", args=[plugin_id])
    host_backs_up = _host_backs_up()
    form = RemoveForm(request.POST or None, host_backs_up=host_backs_up)
    enabling = [
        game
        for item in plugin["versions"]
        if version is None or item["version"] == version
        for game in item["games"]
    ]
    last = version is None or len(versions) == 1
    if request.method == "POST" and form.is_valid():
        delete = form.cleaned_data["data"] == RemoveForm.DELETE
        try:
            backup = None
            if delete and host_backs_up:
                backup = get_host().backup()
            result = services.remove(
                plugin_id,
                version,
                actor=request.user,
                delete_data=delete,
                backup_done=bool(backup) or form.cleaned_data.get("backup_done", False),
            )
        except services.Refused as refused:
            return _refused(request, refused, back=back)
        except Exception as error:  # noqa: BLE001 - a failed backup stops the delete
            return _refused(
                request,
                services.Refused(
                    "backup",
                    _("The backup failed, so nothing was removed: %(error)s")
                    % {"error": error},
                ),
                back=back,
            )
        return render_page(
            request,
            "taflor_manage/plugins/removed.html",
            {
                "section": "plugins",
                "plugin_id": plugin_id,
                "result": result,
                "backup": backup,
                "still_installed": version is not None and len(versions) > 1,
            },
        )
    return render_page(
        request,
        "taflor_manage/plugins/remove.html",
        {
            "section": "plugins",
            "plugin": plugin,
            "version": version,
            "enabling": enabling,
            "data": services.data_left(plugin_id) if last else None,
            "last": last,
            "form": form,
            "host_backs_up": host_backs_up,
        },
        status=400 if request.method == "POST" else 200,
    )


def _host_backs_up():
    """Whether the host makes a backup itself before a delete (``TableHost.backup``)."""
    from taflor_server.host import DefaultHost

    host = get_host()
    return type(host).backup is not DefaultHost.backup


# -- browse and install ---------------------------------------------------------------------


def _chosen_game(request, games):
    """The game ``?game=<key>`` names among ``games`` (the Games screen links here with it),
    or None."""
    key = request.GET.get("game")
    return next((game for game in games if game.key == key), None) if key else None


def _install_forms(request, data=None, files=None):
    """The source forms ``request.user`` may use, by source type, in the order of
    ``SOURCE_FORMS``. A GM's forms take one of their games. Unbound, they preselect the
    game ``?game=<key>`` names."""
    access = request.manage
    chosen = None if data is not None else _chosen_game(request, _games(access))
    if access.is_admin:
        options = services.install_options(request.user)
        allowed = set(options["sources"])
        if not allowed:
            # Nothing instance-wide: what the admin may still install into a game.
            allowed = _game_sources(request)
    else:
        options = None
        allowed = _game_sources(request)
    max_mb = (options or services.install_options(request.user))["max_archive_mb"]
    forms_ = {}
    for source_type, form_class in SOURCE_FORMS.items():
        if source_type not in allowed or source_type == "catalog":
            continue
        kwargs = {"games": _games(access), "game_required": not access.is_admin}
        if source_type == "zip":
            kwargs["max_bytes"] = max_mb * 1024 * 1024
        if chosen is not None:
            kwargs["initial"] = {"game": chosen.pk}
        forms_[source_type] = form_class(data, files, **kwargs)
    return forms_, allowed


def _game_sources(request):
    allowed = set()
    for game in _games(request.manage):
        allowed.update(services.install_options(request.user, game=game)["sources"])
    return allowed


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view(gm=True)
def install(request):
    """The browse and install screen. A POST starts a job for one source and goes to its
    page; a form with errors shows again."""
    access = request.manage
    if request.method == "POST":
        source_type = request.POST.get("source_type", "")
        forms_, allowed = _install_forms(request, request.POST, request.FILES)
        if source_type == "catalog" and "catalog" in allowed:
            form = SOURCE_FORMS["catalog"](
                request.POST,
                games=_games(access),
                game_required=not access.is_admin,
            )
            forms_["catalog"] = form
        form = forms_.get(source_type)
        if form is None:
            return _refused(
                request,
                services.Refused(
                    "source", _("This instance doesn't install plugins from there.")
                ),
                back=reverse("manage:plugin_install"),
                status=403,
            )
        if form.is_valid():
            game = form.cleaned_data.get("game")
            # One click installs for the admin and for the whole instance only: a GM's
            # install and one into a game keep their review.
            one_click = (
                form.one_click_tier()
                if source_type == "catalog" and access.is_admin and game is None
                else None
            )
            job = jobs.start(
                form.source(), actor=request.user, game=game, one_click=one_click
            )
            return redirect("manage:plugin_job", job.pk)
        bound = {source_type: form}
    else:
        forms_, allowed = _install_forms(request)
        bound = {}
    forms_.update(bound)
    context = {
        "section": "plugins",
        **_install_context(request, forms_, allowed),
        "bound_source": next(iter(bound), ""),
    }
    if context["catalogue"]:
        # The page shows the catalogues' plugins at once, without a script: they come
        # first (the dialog of the plugin list loads them when it opens).
        context.update(_catalogue_context(request))
        context["catalogue_now"] = True
    return _with_mirror(
        render_page(
            request,
            "taflor_manage/plugins/install.html",
            context,
            status=400 if bound else 200,
        )
    )


def _install_context(request, forms_, allowed):
    """What the install screen and the plugin list's install dialog show: the source forms,
    the catalogue browser and its filter."""
    access = request.manage
    games = list(_games(access))
    pol = policy()
    if "catalog" in allowed:
        catalogue_off = ""
    elif not pol.allows_source("catalog"):
        catalogue_off = "source"
    elif not pol.catalogs:
        catalogue_off = "none"
    else:
        catalogue_off = "role"
    return {
        "forms": [form for form in forms_.values() if form.source_type != "catalog"],
        "catalogue": "catalog" in allowed,
        "catalogue_off": catalogue_off,
        "registry": catalogues.OFFICIAL_INDEX in pol.catalogs,
        "filters": CatalogueFilterForm(request.GET or None),
        "query": request.GET.urlencode(),
        "games": games if not access.is_admin else [],
        "game": _chosen_game(request, games),
        # The source whose form shows again with its errors: its tab comes first.
        "bound_source": "",
    }


@require_safe
@manage_view(gm=True)
def catalogue(request):
    """The catalogue browser's list, on its own for htmx and as a page without it."""
    template = (
        "taflor_manage/plugins/_catalogue.html"
        if request.headers.get("HX-Request")
        else "taflor_manage/plugins/catalogue.html"
    )
    return _with_mirror(
        render_page(
            request,
            template,
            {"section": "plugins", **_catalogue_context(request)},
        )
    )


def _catalogue_context(request):
    """The catalogue browser's cards for ``?q=``, ``?kind=``, ``?tier=`` and ``?game=``, and
    whether their install button installs with one click: for the admin, instance-wide."""
    access = request.manage
    filters = CatalogueFilterForm(request.GET or None)
    data = filters.cleaned_data if filters.is_valid() else {}
    games = list(_games(access))
    # An admin browses for the whole instance, or for the game ?game=<key> names. A GM
    # always for one of their games, the first unless named.
    game = _chosen_game(request, games)
    if game is None and not access.is_admin:
        if not games:
            raise Http404
        game = games[0]
    found = services.catalogue(
        query=data.get("q", ""),
        kind=data.get("kind", ""),
        tier=data.get("tier", ""),
        actor=request.user,
        game=game,
    )
    return {
        "entries": found["entries"],
        "problems": found["problems"],
        "game": game,
        "games": games if not access.is_admin else [],
        "filters": filters,
        "one_click": access.is_admin and game is None,
    }


# -- install jobs and the review ------------------------------------------------------------


def _job(request, job_id):
    job = get_object_or_404(PluginInstallJob.objects.select_related("game"), pk=job_id)
    if job.actor_id != request.user.pk:
        raise Http404
    return job


def _job_context(request, job):
    review = job.review or {}
    context = {
        "section": "plugins",
        "job": job,
        "stale": jobs.is_stale(job),
        "poll": POLL_SECONDS,
        "review": review,
        # Whether this server meets each requirement, as the one-click install checks it.
        "requirements": jobs.requirements(review, services.available_versions(job.game))
        if review
        else [],
    }
    if job.status == PluginInstallJob.STAGED:
        context["form"] = CommitForm(
            review=review, may_move_games=request.manage.is_admin and job.game is None
        )
    return context


@require_safe
@manage_view(gm=True)
def job(request, job_id):
    job = _job(request, job_id)
    return render_page(
        request, "taflor_manage/plugins/job.html", _job_context(request, job)
    )


@require_safe
@manage_view(gm=True)
def job_status(request, job_id):
    """The job's status alone, which the page polls. Once the job has an outcome, htmx loads
    the whole page again (``HX-Refresh``)."""
    job = _job(request, job_id)
    response = render_page(
        request, "taflor_manage/plugins/_job_status.html", _job_context(request, job)
    )
    if job.status not in (PluginInstallJob.QUEUED, PluginInstallJob.RUNNING) or (
        jobs.is_stale(job)
    ):
        response["HX-Refresh"] = "true"
    return response


@require_POST
@manage_view(gm=True)
def job_commit(request, job_id):
    job = _job(request, job_id)
    if job.status != PluginInstallJob.STAGED:
        return redirect("manage:plugin_job", job.pk)
    review = job.review or {}
    may_move = request.manage.is_admin and job.game is None
    form = CommitForm(request.POST, review=review, may_move_games=may_move)
    if not form.is_valid():
        context = _job_context(request, job)
        context["form"] = form
        return render_page(
            request, "taflor_manage/plugins/job.html", context, status=400
        )
    try:
        record = jobs.commit(
            job.pk,
            actor=request.user,
            trust_code=form.cleaned_data.get("trust_code", False),
        )
    except services.Refused as refused:
        return _refused(request, refused, back=reverse("manage:plugin_install"))
    if record is None:
        # Another submit of this review committed or discarded it meanwhile.
        return redirect("manage:plugin_job", job.pk)
    moved, left = [], []
    if form.cleaned_data.get("all_games"):
        try:
            moved, left = services.update_all_games(
                record.plugin_id,
                record.version,
                actor=request.user,
                confirm_growth=True,
            )
        except services.Refused as refused:
            left = [(None, refused)]
    return render_page(
        request,
        "taflor_manage/plugins/installed_done.html",
        {
            "section": "plugins",
            "record": record,
            "moved": moved,
            "left": left,
            "all_games": bool(form.cleaned_data.get("all_games")),
        },
    )


@require_POST
@manage_view(gm=True)
def job_discard(request, job_id):
    jobs.discard(_job(request, job_id).pk)
    return redirect("manage:plugin_install")

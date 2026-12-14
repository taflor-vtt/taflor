"""The Server extensions screen (SPEC §9.5, §10.7, §11.1), for instance admins.

- ``extensions``: every extension of the instance with its version, source and state: active,
  incompatible with the reason, waiting for the restart, or failed. The install form and the
  recent jobs.
- ``install``: the source is checked (``forms.InstallForm``), then a page says what an install
  means (§9.1) and asks for the confirmation. Only then does a job start (``jobs``).
- ``job``: the job's page, which polls its status part until it ends. Then it offers the
  restart (``restart.request_restart``).
- ``remove``: an extension the UI installed, with or without its tables. Dropping them makes a
  backup first and unapplies its migrations (``migrate <app> zero``).

Read-only when ``[extensions] ui_install`` is false (the ``hosted`` preset) or the instance is
preconfigured: the list stays, the install and the removal go to ``taflor extension`` on the
server.
"""

import os

from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from taflor_server import extensions as core_extensions
from taflor_server.manage.access import manage_view
from taflor_server.manage.views import render_page
from taflor_server.standalone import operator, restart
from taflor_server.standalone.ext_install import actions, lockfile, records
from taflor_server.standalone.manage_extensions import jobs
from taflor_server.standalone.manage_extensions.forms import (
    ConfirmForm,
    InstallForm,
    RemoveForm,
    git_hosts,
)
from taflor_server.standalone.models import instance_setting, instance_setting_lock

UI_INSTALL = "extensions.ui_install"
SECTION = "extensions"
POLL_SECONDS = 2

ACTIVE = "active"
PENDING = "pending"
REMOVED = "removed"
INCOMPATIBLE = "incompatible"
FAILED = "failed"
#: Left out while safe mode is on.
SAFE = "safe"


def read_only():
    """Why this screen may not install or remove, or "" when it may."""
    if instance_setting("setup.mode", "standalone") == "preconfigured":
        return _(
            "This instance is preconfigured: its extensions come with its image or its "
            "settings."
        )
    if not instance_setting(UI_INSTALL, True):
        by = instance_setting_lock(UI_INSTALL) or "taflor.toml"
        return _(
            "%(by)s sets extensions.ui_install to false: install and remove extensions with "
            "taflor extension on the server."
        ) % {"by": by}
    return ""


def _pins(entry):
    return (entry.get("requirement"), entry.get("wheel"), entry.get("sha256"))


def rows():
    """The extensions of the instance for the list: one dict per Django app with ``app``,
    ``id``, ``version``, ``origin``, ``source``, ``status`` (``ACTIVE`` … ``FAILED``),
    ``detail``, ``commit`` and ``removable``."""
    data_dir = settings.TABLE_DATA_DIR
    lock = lockfile.read_lock(data_dir)
    loaded = lockfile.LOADED
    loaded_apps = set(loaded.apps) if loaded else set()
    _enabled, _sources, config_safe = lockfile.operator_extensions(
        records.config_path()
    )
    safe = lockfile.safe_mode(data_dir, config_safe, os.environ)
    venv = lockfile.current_venv(data_dir)
    also = [lockfile.site_packages(venv)] if venv and lockfile.fits(venv, lock) else []
    found = {}
    for app, state in records.state().items():
        entry = lock["extensions"].get(app, {})
        row = {
            "app": app,
            "id": state["ext_id"],
            "version": state["version"],
            "origin": state["origin"],
            "source": state["source"],
            "status": state["status"],
            "detail": state["detail"],
            "commit": entry.get("resolved", {}).get("commit", ""),
            "removable": app in lock["extensions"]
            and entry.get("origin") != lockfile.ORIGIN_OPERATOR,
        }
        in_process = app in settings.INSTALLED_APPS
        if state["status"] == records.INCOMPATIBLE:
            row["status"] = INCOMPATIBLE
        elif not in_process and safe and row["origin"] == lockfile.ORIGIN_UI:
            row.update(status=SAFE, detail="")
        elif not in_process and not safe and lockfile.importable(app, also):
            # Installed since this process started: the restart loads it.
            row.update(status=PENDING, detail="")
        elif (
            in_process
            and loaded
            and app in loaded.lock.get("extensions", {})
            and _pins(loaded.lock["extensions"][app]) != _pins(entry)
        ):
            row.update(
                status=PENDING,
                detail=_("Updated to %(version)s.") % {"version": entry.get("version")},
            )
        elif state["status"] not in (ACTIVE, INCOMPATIBLE):
            row["status"] = FAILED
        found[app] = row
    # Removed since this process started: it runs until the restart.
    for app in sorted(loaded_apps - set(found)):
        found[app] = {
            "app": app,
            "id": "",
            "version": "",
            "origin": "",
            "source": "",
            "status": REMOVED,
            "detail": "",
            "commit": "",
            "removable": False,
        }
    # Those the settings install, such as a preconfigured instance's.
    for extension in core_extensions.all_extensions():
        if extension.app_name not in found:
            found[extension.app_name] = {
                "app": extension.app_name,
                "id": extension.id,
                "version": extension.version,
                "origin": "settings",
                "source": "",
                "status": ACTIVE if extension.active else INCOMPATIBLE,
                "detail": "; ".join(extension.reasons),
                "commit": "",
                "removable": False,
            }
    return list(found.values())


def _page(request, template, context, status=200):
    return render_page(
        request, template, {"section": SECTION, **context}, status=status
    )


def _list(request, *, form=None, refused="", status=200):
    blocked = read_only()
    return _page(
        request,
        "taflor_manage_extensions/list.html",
        {
            "rows": rows(),
            "read_only": blocked,
            "form": None if blocked else form or InstallForm(),
            "git_hosts": git_hosts(),
            "jobs": jobs.recent(),
            "running": jobs.running(),
            "refused": refused,
        },
        status=status,
    )


@require_safe
@manage_view()
def extensions(request):
    return _list(request)


def _taken():
    """The apps ``taflor.toml`` sets, which the UI can't replace."""
    enabled = (operator.from_file("extensions.enabled") or ([], ""))[0]
    sources = (operator.from_file("extensions.sources") or ({}, ""))[0]
    return sorted(set(enabled) | set(sources))


@require_POST
@manage_view()
def install(request):
    """The source first, then the confirmation, then the job."""
    blocked = read_only()
    if blocked:
        return _list(request, refused=blocked, status=403)
    confirming = "confirm_step" in request.POST
    form = (ConfirmForm if confirming else InstallForm)(request.POST)
    if not form.is_valid():
        if confirming and not form.has_error("source") and not form.has_error("app"):
            return _confirm_page(request, form, status=400)
        return _list(request, form=InstallForm(request.POST), status=400)
    if not confirming:
        return _confirm_page(
            request, ConfirmForm(initial=form.cleaned_data), parsed=form.parsed
        )
    job_id = jobs.start(
        jobs.INSTALL,
        {
            "source": form.cleaned_data["source"],
            "app": form.cleaned_data["app"],
            "address": form.address,
            "taken": _taken(),
        },
        actor=request.user,
    )
    return redirect("standalone_extensions:job", job_id)


def _confirm_page(request, form, *, parsed=None, status=200):
    if parsed is None:
        parsed = form.parsed
    return _page(
        request,
        "taflor_manage_extensions/confirm.html",
        {
            "form": form,
            "parsed": parsed,
            "supervised": restart.supervisor_id() is not None,
        },
        status=status,
    )


def _job_or_404(job_id):
    job = jobs.get(job_id)
    if job is None:
        raise Http404
    return job


def _job_context(job):
    return {
        "job": job,
        "poll": POLL_SECONDS,
        "supervised": restart.supervisor_id() is not None,
        "back": reverse("standalone_extensions:list"),
    }


@require_safe
@manage_view()
def job(request, job_id):
    return _page(
        request, "taflor_manage_extensions/job.html", _job_context(_job_or_404(job_id))
    )


@require_safe
@manage_view()
def job_status(request, job_id):
    """The job's status alone, which the page polls. Once it ended, htmx loads the whole
    page again (``HX-Refresh``), which then shows the restart banner."""
    job = _job_or_404(job_id)
    response = _page(
        request, "taflor_manage_extensions/_job_status.html", _job_context(job)
    )
    if job["status"] != jobs.RUNNING or job["stale"]:
        response["HX-Refresh"] = "true"
    return response


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view()
def remove(request, app):
    """Confirm the removal of ``app``, then run it as a job."""
    blocked = read_only()
    if blocked:
        return _list(request, refused=blocked, status=403)
    try:
        entry = actions.entry_of(app)
    except actions.OperatorOwned as error:
        return _list(request, refused=str(error), status=400)
    except actions.NotInstalled:
        raise Http404 from None
    loaded = actions.app_config(app) is not None
    form = RemoveForm(request.POST or None, loaded=loaded)
    if request.method == "POST":
        if form.is_valid():
            job_id = jobs.start(
                jobs.REMOVE,
                {"app": app, "keep_data": form.cleaned_data["data"] == RemoveForm.KEEP},
                actor=request.user,
            )
            return redirect("standalone_extensions:job", job_id)
    return _page(
        request,
        "taflor_manage_extensions/remove.html",
        {"app": app, "entry": entry, "form": form, "loaded": loaded},
        status=400 if request.method == "POST" else 200,
    )

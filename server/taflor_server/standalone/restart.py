"""Restarting a standalone instance (SPEC §9.5, §10.7, OD-31).

A server extension that is installed, updated or removed, and a change of safe mode, takes effect
when the server starts again. ``taflor serve`` runs hypercorn under a supervisor
(``standalone.supervisor``), and a restart is a request to it:

- ``request_restart(actor)`` writes ``restart/request.json`` in the data directory. The management
  screen of the extensions (E6) and the banner's button call it.
- The supervisor of every ``taflor serve`` that shares the data directory sees it within a
  second. It runs ``taflor extension sync`` and ``taflor migrate`` in new processes, and only
  when the migrations succeed does it close the table's websockets (close code 1012, the clients
  connect again) and start hypercorn anew. A failed migration leaves the running server as it
  is, and the banner says why (``state``).
- ``pending_changes()`` compares what this process loaded at its start with what a start would
  load now. The banner ``banner(request)`` lists them on every management screen until a
  restart. A process that no supervisor runs (several replicas behind a load balancer, or
  another ASGI server) gets the banner without the button: the operator restarts it.
"""

import json
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from taflor_server.installs import audit
from taflor_server.manage.access import manage_view
from taflor_server.manage.banners import Banner
from taflor_server.standalone import operator
from taflor_server.standalone.ext_install import lockfile

#: Set by the supervisor for the processes it starts: its id.
SUPERVISOR_ENV = "TAFLOR_SUPERVISOR"
#: The audit log's action of a restart request.
AUDIT_ACTION = "server.restart"

RUNNING = "running"
RESTARTING = "restarting"
FAILED = "failed"


def folder(data_dir=None):
    return Path(data_dir or settings.TABLE_DATA_DIR) / "restart"


def request_path(data_dir=None):
    return folder(data_dir) / "request.json"


def state_path(supervisor_id, data_dir=None):
    return folder(data_dir) / f"supervisor-{supervisor_id}.json"


def drain_path(supervisor_id, data_dir=None):
    return folder(data_dir) / f"drain-{supervisor_id}"


def write_json(path, data):
    """Write ``data`` to ``path`` atomically (a new file, then a rename)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.{os.getpid()}.new")
    new.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(new, path)


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# --- the request -------------------------------------------------------------------------------


def supervisor_id():
    """The id of the supervisor this process runs under, or None."""
    return os.environ.get(SUPERVISOR_ENV) or None


def request_restart(actor=None, reason=""):
    """Ask the supervisors to restart the server: returns the request written. Every
    ``taflor serve`` of this data directory that started before it restarts. Recorded in the
    audit log."""
    data = {
        "id": uuid.uuid4().hex,
        "at": time.time(),
        "by": actor.get_username()
        if actor is not None and actor.is_authenticated
        else "",
        "reason": reason,
    }
    write_json(request_path(), data)
    audit.record(AUDIT_ACTION, actor=actor, target="server", detail={"reason": reason})
    return data


def state(supervisor=None):
    """What the supervisor of this process (or ``supervisor``) last wrote: ``status``
    (``running``, ``restarting`` or ``failed``), ``detail``, ``started`` (when it started the
    running hypercorn, seconds since the epoch) and ``handled`` (the last request's time). None
    without a supervisor."""
    supervisor = supervisor or supervisor_id()
    if supervisor is None:
        return None
    return read_json(state_path(supervisor))


# --- what a restart would change -------------------------------------------------------------------


def _pins(entry):
    return (entry.get("requirement"), entry.get("wheel"), entry.get("sha256"))


def changes(loaded, apps, lock, safe):
    """The changes a start would bring, as lines for the banner: ``loaded`` is what this
    process loaded (``lockfile.Loaded``), ``apps``, ``lock`` and ``safe`` what a start would load
    now (``lockfile.wanted``)."""
    if loaded is None:
        return []
    found = []
    before, now = loaded.lock.get("extensions", {}), lock.get("extensions", {})
    if safe and not loaded.safe:
        found.append(_("Safe mode goes on: the installed server extensions stay out."))
    elif loaded.safe and not safe:
        found.append(
            _("Safe mode goes off: the installed server extensions load again.")
        )
    for app in apps:
        entry = now.get(app, {})
        version = entry.get("version") or "?"
        if app not in loaded.apps:
            if not (loaded.safe and not safe and app in before):
                found.append(
                    _("%(app)s %(version)s is installed and loads.")
                    % {"app": app, "version": version}
                )
        elif app in before and _pins(before[app]) != _pins(entry):
            found.append(
                _("%(app)s is updated to %(version)s.")
                % {"app": app, "version": version}
            )
    for app in loaded.apps:
        if now.get(app, {}).get(lockfile.BLOCKED):
            found.append(
                _("%(app)s is blocked by the registry as malware and stays out.")
                % {"app": app}
            )
        elif app not in apps and not (safe and not loaded.safe and app in now):
            found.append(_("%(app)s is removed.") % {"app": app})
    return found


def pending_changes():
    """``changes`` of this process: empty when it loaded what a start would load now."""
    loaded = lockfile.LOADED
    if loaded is None:
        return []
    data_dir = settings.TABLE_DATA_DIR
    apps, lock, safe = lockfile.wanted(data_dir, operator.operator_file(), os.environ)
    # An app the next start can't import stays out then, as now: no pending change (review
    # E5). The extensions screen names it.
    venv = lockfile.current_venv(data_dir)
    also = [lockfile.site_packages(venv)] if venv and lockfile.fits(venv, lock) else []
    apps = [app for app in apps if lockfile.importable(app, also)]
    return changes(loaded, apps, lock, safe)


# --- the banner and the button -----------------------------------------------------------------


def banner(request):
    """The "restart required" banner for an instance admin (``manage.banners``), or None."""
    access = getattr(request, "manage", None)
    if access is None or not access.is_admin:
        return None
    supervisor = supervisor_id()
    current = state(supervisor) or {}
    asked = read_json(request_path()) or {}
    waiting = supervisor is not None and asked.get("at", 0) > max(
        current.get("started", 0), current.get("handled", 0)
    )
    if current.get("status") == RESTARTING or waiting:
        return Banner(
            _("The server is restarting."),
            _("The tables connect again on their own. Reload this page in a moment."),
            level="info",
        )
    pending = pending_changes()
    failed = current.get("status") == FAILED
    if not pending and not failed:
        return None
    if failed:
        title = _("The restart failed.")
        text = _(
            "The server runs on as before. %(detail)s Fix it, then restart again."
        ) % {"detail": current.get("detail", "")}
    else:
        title = _("Restart required.")
        text = _("These changes take effect when the server starts again:")
    if supervisor is None:
        text += " " + _(
            "This server isn't run by taflor serve, so restart every Taflor process yourself."
        )
        return Banner(
            title, text, items=pending, level="failed" if failed else "warning"
        )
    if settings.REDIS_URL:
        text += " " + _(
            "The button restarts the processes that share this data directory. Restart "
            "replicas elsewhere yourself."
        )
    return Banner(
        title,
        text,
        items=pending,
        action=reverse("standalone_restart:request"),
        action_label=_("Restart now"),
        level="failed" if failed else "warning",
    )


@require_POST
@manage_view()
def request_view(request):
    """The banner's button: a restart request, then back to the screen it came from, where the
    banner says that the server restarts. Without a supervisor there is nobody to ask, and the
    banner has no button."""
    if supervisor_id() is not None:
        request_restart(request.user, reason=request.POST.get("reason", "")[:200])
    target = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = reverse("manage:dashboard")
    return HttpResponseRedirect(target)


app_name = "standalone_restart"
urlpatterns = [path("manage/restart/", request_view, name="request")]

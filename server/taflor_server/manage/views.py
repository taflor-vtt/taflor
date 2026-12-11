"""The management UI's screens of the core (SPEC §11.1): the dashboard, the audit log and the
design system's style guide.

Every view is a ``manage_view``: the strict policy, the login, and the admin or GM check. They
only read, so they answer GET and HEAD alone (``require_safe``).
"""

from datetime import date, datetime, time, timedelta

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_safe

from taflor_server import extensions
from taflor_server.host import get_host
from taflor_server.installs import catalogues
from taflor_server.installs.policy import policy
from taflor_server.manage import audit_labels, health, plugin_errors, sections
from taflor_server.manage.access import manage_view
from taflor_server.manage.forms import AuditFilterForm
from taflor_server.models import AuditEntry, Game

#: Rows per page of the audit log.
AUDIT_PAGE_SIZE = 50


def render_page(request, template, context=None, status=200):
    return render(
        request,
        template,
        {
            "sections": sections.visible(request.manage),
            "access": request.manage,
            **(context or {}),
        },
        status=status,
    )


@require_safe
@manage_view(gm=True)
def index(request):
    """The first screen the user may see: the dashboard for an admin, else the audit log."""
    visible = sections.visible(request.manage)
    return redirect(visible[0].url_name if visible else "manage:audit")


def health_context():
    checks = health.run(get_host().health_checks())
    return {
        "checks": [
            {
                "title": health.TITLES.get(check.name, check.name),
                "status": check.status,
                "status_label": health.STATUS_LABELS.get(check.status, check.status),
                "detail": health.detail_text(check),
                "hint": check.hint,
            }
            for check in checks
        ],
        "healthy": all(check.status != health.FAIL for check in checks),
        "passing": sum(check.status == health.OK for check in checks),
        "failing": sum(check.status == health.FAIL for check in checks),
    }


@require_safe
@manage_view()
def dashboard(request):
    """The technical status: versions, processes, the health checks, the server extensions
    and the plugins' recent errors."""
    loaded = [extension.as_dict() for extension in extensions.all_extensions()]
    # The daily catalogue check (§10.12), in the background: statuses and malware blocks.
    catalogues.refresh_if_due()
    return render_page(
        request,
        "taflor_manage/dashboard.html",
        {
            "section": "dashboard",
            "versions": health.versions(),
            "process": health.process_model(),
            "safe_mode": policy().safe_mode,
            "extensions": loaded,
            "extensions_down": sum(
                extension["status"] != "active" for extension in loaded
            ),
            "plugin_errors": [
                {
                    **entry,
                    "at": datetime.fromtimestamp(
                        entry["at"], tz=timezone.get_current_timezone()
                    ),
                }
                for entry in plugin_errors.recent()
            ],
            **health_context(),
        },
    )


@require_safe
@manage_view()
def health_part(request):
    """The checks alone, for the dashboard's "Check again" (htmx); without htmx the button
    reloads the dashboard."""
    return render(request, "taflor_manage/_health.html", health_context())


def _day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


@require_safe
@manage_view(gm=True)
def audit(request):
    """The audit log: every row for an admin, the rows of their own games for a GM."""
    access = request.manage
    rows = AuditEntry.objects.select_related("game")
    games = Game.objects.order_by("name", "pk")
    if not access.is_admin:
        rows = rows.filter(game_id__in=access.led_game_ids)
        games = games.filter(pk__in=access.led_game_ids)
    actions = rows.order_by("action").values_list("action", flat=True).distinct()
    form = AuditFilterForm(request.GET or None, actions=list(actions), games=games)
    if form.is_bound and form.is_valid():
        data = form.cleaned_data
        if data["area"]:
            area = Q()
            for prefix in audit_labels.AREAS[data["area"]][1]:
                area |= Q(action__startswith=prefix)
            rows = rows.filter(area)
        if data["action"]:
            rows = rows.filter(action=data["action"])
        if data["actor"]:
            rows = rows.filter(actor_name__icontains=data["actor"])
        if data["game"]:
            rows = rows.filter(game=data["game"])
        # The first and last days a date can name leave that end open: a day before or after
        # them doesn't exist, and their midnight may not exist in UTC either.
        if data["since"] and data["since"] > date.min + timedelta(days=1):
            rows = rows.filter(at__gte=_day_start(data["since"]))
        if data["until"] and data["until"] < date.max - timedelta(days=1):
            rows = rows.filter(at__lt=_day_start(data["until"] + timedelta(days=1)))
    elif form.is_bound:
        rows = rows.none()
    page = Paginator(rows.order_by("-at", "-pk"), AUDIT_PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    query = request.GET.copy()
    query.pop("page", None)
    names = audit_labels.prop_names(page.object_list)
    entries = [
        (entry, audit_labels.readable(entry, names)) for entry in page.object_list
    ]
    return render_page(
        request,
        "taflor_manage/audit.html",
        {
            "section": "audit",
            "form": form,
            "page": page,
            "entries": entries,
            "query": query.urlencode(),
            "filtered": form.is_bound
            and any(form.data.get(key) for key in form.fields),
        },
    )


#: The default game covers of the design system (static/taflor_ui/img/covers/), for the style
#: guide; the games' own covers come with the cockpit.
STYLEGUIDE_COVERS = (
    ("fantasy", "Nordlicht"),
    ("sea", "Sturmfahrt"),
    ("horror", "Moorhaus"),
    ("scifi", "Ringstation Kepler"),
    ("western", "Redwater"),
    ("steampunk", "Messingflotte"),
    ("cyberpunk", "Neonregen"),
    ("wilderness", "Die alten Bögen"),
)


@require_safe
@manage_view()
def styleguide(request):
    """Every component of the design system (taflor_ui/ui.css) on one page, for instance admins.
    It isn't in the navigation: the design checkpoint and the screens' authors open it."""
    return render_page(
        request,
        "taflor_manage/styleguide.html",
        {"section": "styleguide", "covers": STYLEGUIDE_COVERS},
    )

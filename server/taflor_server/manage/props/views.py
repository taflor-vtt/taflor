"""The props library (3D objects) for instance admins: the list, a prop's settings, and the
import by link, search or upload with the ``prop_import`` code. The admin's pages for props
stay, this is the way to them without the admin.

Imported props start switched off, as in the admin: the list switches them on for the tables.
Every change writes an audit row (SPEC §11.1): ``prop.import``, ``prop.change``,
``prop.enable``, ``prop.disable`` and ``prop.delete``, with the identifier as the target.
"""

import hashlib
from urllib.parse import urlsplit

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, TextField
from django.db.models.functions import Cast
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from taflor_server.csp import media_origin, url_origin
from taflor_server.installs import audit
from taflor_server.manage.access import manage_view
from taflor_server.manage.csp import allow_images
from taflor_server.manage.props.forms import PropFilterForm, PropForm
from taflor_server.manage.views import render_page
from taflor_server.models import TableProp
from taflor_server.prop_import import importer
from taflor_server.prop_import.sources import SEARCHABLE, site_by_key
from taflor_server.prop_import.views import (
    LinksForm,
    PickForm,
    SearchForm,
    UploadForm,
)

SECTION = "props"
#: Props per page of the list.
PAGE_SIZE = 48
#: The list's query keys a redirect back keeps.
LIST_KEYS = ("q", "state", "page")


def _sha256(field):
    """The SHA-256 of a stored file, "" when it can't be read."""
    if not field:
        return ""
    digest = hashlib.sha256()
    try:
        with field.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 16), b""):
                digest.update(chunk)
    except OSError:
        return ""
    finally:
        field.close()
    return digest.hexdigest()


def _record_imports(request, results):
    """One ``prop.import`` row per imported prop."""
    for result in results:
        if not result.ok:
            continue
        prop = result.prop
        detail = {"source": prop.source, "license": prop.license}
        if not result.created:
            detail["note"] = "updated"
        audit.record(
            "prop.import",
            actor=request.user,
            target=prop.identifier,
            detail=detail,
            sha256=_sha256(prop.model_file),
        )


def _with_uploads(response):
    """The previews are uploads: their origin, where it isn't the page's."""
    return allow_images(response, [media_origin()])


def _list_url(query=""):
    """The list with the filter and page of ``query`` (a query string), nothing else."""
    given = QueryDict(query)
    kept = QueryDict(mutable=True)
    for key in LIST_KEYS:
        if given.get(key):
            kept[key] = given[key]
    url = reverse("manage:props")
    return f"{url}?{kept.urlencode()}" if kept else url


@require_safe
@manage_view()
def props(request):
    form = PropFilterForm(request.GET or None)
    rows = TableProp.objects.all()
    if form.is_valid():
        query = form.cleaned_data["q"].strip()
        if query:
            rows = rows.annotate(names_text=Cast("names", TextField())).filter(
                Q(names_text__icontains=query)
                | Q(identifier__icontains=query)
                | Q(author__icontains=query)
            )
        state = form.cleaned_data["state"]
        if state:
            rows = rows.filter(is_active=state == "active")
    page = Paginator(rows.order_by("ordering", "identifier"), PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    query = request.GET.copy()
    query.pop("page", None)
    counts = {
        "all": TableProp.objects.count(),
        "active": TableProp.objects.filter(is_active=True).count(),
    }
    counts["inactive"] = counts["all"] - counts["active"]
    return _with_uploads(
        render_page(
            request,
            "taflor_manage/props/list.html",
            {
                "section": SECTION,
                "form": form,
                "page": page,
                "query": query.urlencode(),
                "here": request.GET.urlencode(),
                "counts": counts,
                "filtered": bool(
                    form.is_bound and any(form.data.get(k) for k in ("q", "state"))
                ),
            },
        )
    )


@require_POST
@manage_view()
def prop_active(request, pk):
    """Offer the prop at the tables (``active=1``) or not."""
    prop = get_object_or_404(TableProp, pk=pk)
    active = request.POST.get("active") == "1"
    if prop.is_active != active:
        with transaction.atomic():
            prop.is_active = active
            prop.save(update_fields=["is_active", "modified_at"])
            audit.record(
                "prop.enable" if active else "prop.disable",
                actor=request.user,
                target=prop.identifier,
            )
    if prop.is_active:
        messages.success(
            request, _("The tables offer %(name)s now.") % {"name": prop.name}
        )
    else:
        messages.success(
            request, _("The tables no longer offer %(name)s.") % {"name": prop.name}
        )
    return redirect(_list_url(request.POST.get("back", "")))


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view()
def prop(request, pk):
    """A prop's settings."""
    instance = get_object_or_404(TableProp, pk=pk)
    form_class = PropForm.for_languages()
    form = form_class(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        if form.has_changed():
            with transaction.atomic():
                form.save()
                audit.record(
                    "prop.change",
                    actor=request.user,
                    target=instance.identifier,
                    detail={"fields": sorted(form.changed_data)},
                )
        messages.success(request, _("%(name)s is saved.") % {"name": instance.name})
        return redirect("manage:props")
    names = [form[name] for name in form.fields if name.startswith("name_")]
    groups = {
        key: [form[name] for name in fields] for key, fields in PropForm.GROUPS.items()
    }
    return _with_uploads(
        render_page(
            request,
            "taflor_manage/props/prop.html",
            {
                "section": SECTION,
                "prop": instance,
                "form": form,
                "names": names,
                "groups": groups,
            },
            status=400 if form.is_bound else 200,
        )
    )


@require_POST
@manage_view()
def prop_delete(request, pk):
    """Delete the prop and its files. A table that shows it loses it."""
    prop = get_object_or_404(TableProp, pk=pk)
    name, identifier = prop.name, prop.identifier
    files = [field for field in (prop.model_file, prop.preview) if field]
    storage_names = [(field.storage, field.name) for field in files]
    with transaction.atomic():
        prop.delete()
        audit.record(
            "prop.delete",
            actor=request.user,
            target=identifier,
            detail={"name": str(name)},
        )
        for storage, file_name in storage_names:
            transaction.on_commit(
                lambda storage=storage, file_name=file_name: storage.delete(file_name)
            )
    messages.success(request, _("%(name)s is deleted.") % {"name": name})
    return redirect("manage:props")


def _matches(host, hosts):
    """Whether ``host`` is one of ``hosts``, where ``.example.org`` stands for its
    subdomains."""
    return any(
        host == entry or (entry.startswith(".") and host.endswith(entry))
        for entry in hosts
    )


def thumbnail_origins(site, results):
    """The https origins of the results' thumbnails that are hosts of ``site``: the only
    pictures from elsewhere the import page shows."""
    if site is None:
        return []
    hosts = site.all_hosts() if hasattr(site, "all_hosts") else site.hosts
    origins = set()
    for remote in results:
        parts = urlsplit(remote.thumbnail_url or "")
        if (
            parts.scheme == "https"
            and parts.hostname
            and _matches(parts.hostname, hosts)
        ):
            origin = url_origin(remote.thumbnail_url)
            if origin:
                origins.add(origin)
    return sorted(origins)


def _report(request, results):
    """The imports' messages in this screen's words (``prop_import.views.report`` speaks the
    Django admin's)."""
    ok = [result for result in results if result.ok]
    created = sum(result.created for result in ok)
    if created:
        messages.success(
            request,
            ngettext(
                "%(count)d new 3D object. It is switched off until you offer it at the tables.",
                "%(count)d new 3D objects. They are switched off until you offer them at the tables.",
                created,
            )
            % {"count": created},
        )
    if len(ok) > created:
        updated = len(ok) - created
        messages.success(
            request,
            ngettext(
                "%(count)d 3D object updated from its source. Your changes to it stay.",
                "%(count)d 3D objects updated from their source. Your changes to them stay.",
                updated,
            )
            % {"count": updated},
        )
    for result in results:
        if not result.ok:
            messages.error(request, f"{result.link}: {result.error}")


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view()
def prop_import(request):
    """Links, a search on Poly Pizza or Poly Haven, or a .glb upload: the admin's import
    page (``prop_import.views``) in the management UI."""
    # Each form its own ids: the links and the upload form both have a "license" field.
    links_form = LinksForm(auto_id="links-%s")
    upload_form = UploadForm(
        initial={"license": TableProp.LICENSE_CC0}, auto_id="upload-%s"
    )
    search_form = SearchForm(request.GET or None, auto_id="search-%s")
    results = []
    what = request.POST.get("what") if request.method == "POST" else None
    if what == "links":
        links_form = LinksForm(request.POST, auto_id="links-%s")
        if links_form.is_valid():
            results = importer.import_links(
                links_form.cleaned_data["links"],
                license=links_form.cleaned_data["license"] or None,
            )
    elif what == "pick":
        pick = PickForm(request.POST)
        if pick.is_valid():
            results = [importer.import_link(pick.cleaned_data["link"])]
    elif what == "upload":
        upload_form = UploadForm(request.POST, request.FILES, auto_id="upload-%s")
        if upload_form.is_valid():
            data = upload_form.cleaned_data
            results = [
                importer.import_upload(
                    data["file"],
                    data["name"],
                    data["license"],
                    author=data["author"],
                    author_url=data["author_url"],
                    source_url=data["source_url"],
                )
            ]
    if results:
        _record_imports(request, results)
        _report(request, results)
        # One new prop: straight to it, to look at its settings and switch it on.
        if len(results) == 1 and results[0].ok and what != "pick":
            return redirect("manage:prop", results[0].prop.pk)

    search_results, search_error, site = [], "", None
    if search_form.is_valid() and search_form.cleaned_data["q"]:
        site = site_by_key(search_form.cleaned_data["site"])
        search_results, search_error = importer.search(
            search_form.cleaned_data["site"], search_form.cleaned_data["q"]
        )
    imported = set(
        TableProp.objects.filter(
            source_url__in=[remote.source_url for remote in search_results]
        ).values_list("source_url", flat=True)
    )
    # The tab to show first: the one the user just used, else the search where a site
    # can be searched.
    searchable = [site for site in SEARCHABLE if site.available()]
    tab = (
        what
        if what in ("links", "upload")
        else "search"
        if search_form.is_bound or searchable
        else "links"
    )
    response = render_page(
        request,
        "taflor_manage/props/import.html",
        {
            "section": SECTION,
            "links_form": links_form,
            "upload_form": upload_form,
            "search_form": search_form,
            "search_results": search_results,
            "search_error": search_error,
            "imported": imported,
            "results": results,
            "searchable": searchable,
            "missing_keys": [site.label for site in SEARCHABLE if not site.available()],
            "tab": tab,
        },
        status=400 if what and not results else 200,
    )
    return allow_images(response, thumbnail_origins(site, search_results))

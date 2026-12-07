"""Versioned script tags for the table client (see ``taflor_server.importmap``)."""

from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from taflor_server import bundled, importmap

register = template.Library()


def _nonce(context):
    """`` nonce="…"`` with the page's CSP nonce, if it has one (SPEC §10.9)."""
    nonce = context.get("csp_nonce")
    return format_html(' nonce="{}"', nonce) if nonce else ""


@register.simple_tag(takes_context=True)
def table_import_map(context):
    """The import map, with the installed plugins of the page's lock
    (``plugin_lock``); must come before the first module script of the
    page."""
    return format_html(
        '<script type="importmap"{}>{}</script>',
        _nonce(context),
        mark_safe(importmap.import_map_json(context.get("plugin_lock"))),
    )


@register.simple_tag(takes_context=True)
def table_plugin_preloads(context):
    """``modulepreload`` links with integrity for the page config's plugins
    (SPEC §10.8): each entry, then every module it imports from its folder
    (``bundled.page_preloads``, and an installed plugin's from the page's
    lock, ``locks.InstalledAssets``), so the browser fetches the plugins' whole
    module graphs at once and in parallel with the table's modules, not one
    import level after the other. Also for browsers without import map
    integrity. Then the core modules the plugins reach through ``@taflor/api``
    that ``main.js`` doesn't load itself (``importmap.plugin_core_preloads``),
    and the plugins' data files. Everything comes from one snapshot of the
    plugins' assets (``bundled.page_preloads``).
    """
    config = context.get("config") or {}
    preloads = bundled.page_preloads()
    lock = context.get("plugin_lock")
    installed = {member.id: assets for member, assets in lock.installed} if lock else {}
    if installed:
        # An installed plugin's files never change: its URLs carry no ?v.
        preloads = {
            "modules": {
                **preloads["modules"],
                **{plugin_id: a.preloads for plugin_id, a in installed.items()},
            },
            "data": {
                **preloads["data"],
                **{plugin_id: a.data for plugin_id, a in installed.items()},
            },
            "imports_api": preloads["imports_api"]
            or any(a.imports_api for a in installed.values()),
        }
    nonce = _nonce(context)
    entries = [
        entry
        for entry in config.get("plugins", ())
        if entry.get("url") and entry.get("integrity")
    ]
    plugins = format_html_join(
        "\n",
        '<link rel="modulepreload" href="{}" integrity="{}"{}>',
        (
            (url, integrity, nonce)
            for entry in entries
            for url, integrity in (
                (entry["url"], entry["integrity"]),
                *preloads["modules"].get(entry["id"], ()),
            )
        ),
    )
    core = format_html_join(
        "\n",
        '<link rel="modulepreload" href="{}"{}>',
        (
            (url, nonce)
            for url in (
                importmap.plugin_core_preloads(preloads["imports_api"])
                if entries
                else ()
            )
        ),
    )
    # The data files the loader fetches (`fetch(url)`: CORS mode, same-origin
    # credentials, which `crossorigin` matches), plugins without code too.
    data = format_html_join(
        "\n",
        '<link rel="preload" href="{}" as="fetch" crossorigin{}>',
        (
            (url, nonce)
            for entry in config.get("plugins", ())
            for url in preloads["data"].get(entry["id"], ())
        ),
    )
    return format_html_join(
        "\n", "{}", ((part,) for part in (plugins, core, data) if part)
    )


@register.simple_tag
def table_module_url(path):
    return importmap.module_url(path)


@register.simple_tag
def table_asset_url(path):
    """Versioned URL of a non-module static file such as ``table/css/table.css``."""
    return importmap.asset_url(path)

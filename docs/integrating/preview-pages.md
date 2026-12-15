---
id: offline-pages
summary: "The host's preview and sandbox pages: their template, the #table-config element, the stylesheets and scripts, the bar's switch, hint and roll button, and what api.offline_config and api.preview_config fill in."
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Preview and sandbox pages { #offline-pages }

A preview shows a table to someone who only looks, such as a reader of a published plot. A sandbox
is a table that lives in the browser, a demo where nothing is saved. Neither has a socket, and
Taflor serves neither page itself: the host renders the template, and the core's entry module
does the rest. The configs come from `api.preview_config` and `api.offline_config` (see
[Pages without a socket](../extending/reference/server-api.md#offline-pages)). This page describes
the markup around them.

## What every page needs { #offline-pages-basics }

The entry modules start from `readPage()`, which needs two elements:

- `<div id="table-root"></div>`: the table draws itself into it.
- `{{ config|json_script:"table-config" }}`: the config as JSON. Name the context variable
  `config`, since `{% table_plugin_preloads %}` reads the plugins from it.

After them come the import map and the entry module. `{% load table_assets %}` gives the tags the
table page uses:

| tag | what it writes |
|---|---|
| `{% table_asset_url 'table/css/table.css' %}` | the versioned URL of a static file |
| `{% table_import_map %}` | the import map of the table's modules and the plugins' `@taflor/api` |
| `{% table_plugin_preloads %}` | `modulepreload` links for the config's plugins. It's optional but saves a round of requests |
| `{% table_module_url 'table/js/preview/main.js' %}` | the versioned URL of an entry module |

The import map, the preloads and the entry module carry the nonce in the context's `csp_nonce`
when there is one. Taflor's own policy (`TABLE_CSP`) covers only its table page. A host that sends
a policy on these pages puts its nonce in `csp_nonce`.

The stylesheets are the table page's, plus `sandbox.css` for the bar and the page's layout and
`preview.css` on a preview: `table.css`, `markers.css`, `marker-effects.css`, `token-trails.css`,
`masterlock.css`, `brand.css`, `sandbox.css` and `preview.css`, all under `table/css/`. The body's
class gives the table its size: `table-sandbox-page`, and on a preview `table-sandbox-page
table-preview-page`. The host's skin needs no link: the page applies the config's `theme.skin`
(its tokens, its stylesheet and `data-skin`) as the table page does. The bar (`.sandbox-bar`) gets
the skin's tokens too (since 1.7.0), so its background, text and accent follow the table's colours.
Without a skin, the bar takes the page's Bootstrap variables, if it has any, else its own colours.

## The preview { #offline-pages-preview }

```django
{% load i18n table_assets %}<!doctype html>
{% get_current_language as LANGUAGE_CODE %}
<html lang="{{ LANGUAGE_CODE }}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex">
  <title>{{ table }} ({% translate "Preview" %})</title>
  <link rel="stylesheet" href="{% table_asset_url 'table/css/table.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/markers.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/marker-effects.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/token-trails.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/masterlock.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/brand.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/sandbox.css' %}">
  <link rel="stylesheet" href="{% table_asset_url 'table/css/preview.css' %}">
</head>
<body class="table-sandbox-page table-preview-page">
  <header class="sandbox-bar">
    <a class="sandbox-bar__back" href="{{ back_url }}">&larr; {{ back_label }}</a>
    <div class="sandbox-bar__tools">
      <span class="preview-bar__hint" id="preview-spoilers-hint" data-preview-hint hidden>
        <span data-preview-count></span>
        {% translate "Dashed outlines and sealed pins are game master material." %}
      </span>
      <button type="button" class="sandbox-bar__button" data-preview-spoilers aria-pressed="false" hidden
              data-label-show="{% translate 'Show spoilers' %}"
              data-label-hide="{% translate 'Hide spoilers' %}">
        <span data-preview-spoilers-label>{% translate "Show spoilers" %}</span>
      </button>
    </div>
  </header>
  <div id="table-root"></div>
  {{ config|json_script:"table-config" }}
  {% table_import_map %}
  {% table_plugin_preloads %}
  <script type="module"{% if csp_nonce %} nonce="{{ csp_nonce }}"{% endif %} src="{% table_module_url 'table/js/preview/main.js' %}"></script>
</body>
</html>
```

`back_url` must be a URL the host builds itself. Escaping doesn't stop a `javascript:` URL, so a
`?back=` parameter taken as it comes opens the page to script injection and an open redirect.
A view that takes one checks it first:

```python
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

back = request.GET.get("back", "")
if not url_has_allowed_host_and_scheme(
    back, allowed_hosts={request.get_host()}, require_https=request.is_secure()
):
    back = reverse("plots:detail", kwargs={"pk": plot.pk})
context = {"config": config, "table": table, "back_url": back, "back_label": plot.name}
```

The preview's config is `api.preview_config(request, table, portrait_url=..., labels=...)`, the
whole of it. It holds everything the game master sees: hidden objects, what lies in fog, GM info
and the host's GM-only `meta`. So the host renders the page only for visitors who may see all of
that, such as a plot's staff or someone who accepted its spoilers. The spoiler switch hides that
content only on screen. `labels` may name the status line's text, such as
`{"status.offline": pgettext("table", "Preview")}`.

The bar's two elements are optional, and a page without them shows the table sealed:

- `[data-preview-spoilers]` is the spoiler switch. The client shows it only while the table holds
  something hidden (`hidden` comes off), sets `aria-pressed` and writes `data-label-show` or
  `data-label-hide` into its `[data-preview-spoilers-label]`. Off, which is how every page load
  starts, hidden objects show as dashed silhouettes, GM info as sealed pins and the fog of war
  opaque. On, the table looks as its game master sees it. Nothing is stored.
- `[data-preview-hint]` explains the silhouettes while the switch is off. Its
  `[data-preview-count]` gets "Hidden elements: N." (the label `preview.hiddenCount`). Give it an
  `id`: the switch points to it with `aria-describedby` while the hint shows. Where `preview.css`
  hides the hint on a narrow bar, the table says it once as a toast.

The bar's other texts and links are the host's.

## The sandbox { #offline-pages-sandbox }

The sandbox's template is the preview's with `body class="table-sandbox-page"`, without
`preview.css`, and with `table/js/sandbox/main.js` as the entry module. Its bar may hold a button
with `data-sandbox-roll`: it rolls the scene's dice (`roll`) on the selected token, or in the
middle of the table without one. A link to the same page is enough for a reset, and one with
`?as=player` lets the visitor play a player when the host's view builds `me` from it. The
`sandbox-bar__views` class styles such a pair of links.

The config is `api.offline_config(request.user, skin=..., labels=...)` with the scene over it. The
page needs `table`, `me`, `objects`, `views`, `sources`, `players`, `looks` and `roll`. The rest
is optional:

| key | what |
|---|---|
| `table` | the table as `state` has it: `id`, `name`, `settings` |
| `me` | the visitor: the game master, or a player |
| `objects` | the scene's objects, in the shape `state` sends them. A note's and a GM info's `html` is `api.note_html(text)` of its `data.text` ([Pages without a socket](../extending/reference/server-api.md#offline-pages)) |
| `views` | where the camera starts: `landscape`, `portrait` and `small_landscape` boxes (`x`, `y` the centre, `width`, `height`), `portrait_objects` and `small_landscape_objects` (ids moved to `{x, y}` on those screens) and `small_without` (ids a phone leaves out) |
| `saved_views` | optional, the views the scene comes with |
| `sources` | the token sources the picker offers |
| `players` | `{user_id, name}` of each player at the table |
| `looks` | the players' looks, as `state` has them |
| `roll` | the bar's roll: `{header, expression}`, an expression of the page's dice system such as `"2d6"` |
| `dice_system` | optional (since 1.7.0), the dice system every roll of the page rolls with: the bar's roll, the dice log's field and initiative. An entry of the `diceSystems` registry (`<plugin>:<name>`) that a client plugin of the page registers. Without it, or until its plugin registers it, the page rolls with `standard` ([Rolling without a server](../extending/dice.md#dice-systems-registry)) |
| `credits` | optional, who made the scene's music or pictures: a list of `{name, credit: {author, source, license}}` |

The props, the plugins, the labels, the visitor's preferences and the skin come from
`offline_config`. Nothing a visitor does in a sandbox leaves the browser.

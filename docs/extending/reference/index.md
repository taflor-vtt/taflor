---
id: reference
summary: "Where Taflor's reference lives: the registries, hooks, plugin API and bundled plugins pages, and the schemas and catalogues they come from."
kind: reference
since: 0.1.0
applies_to: pre-release
---

# Reference { #reference }

| page | what | source |
|---|---|---|
| [Registries](registries.md) | every registry a plugin can fill, its def shape, its fallback and which take data files | checked against `manifest/v2.json` and `manifests.DATA_REGISTRIES` at build time |
| [Hooks](hooks.md) | the client hook catalogue | generated from `protocol/data/hooks.json` |
| [Plugin API (ctx)](plugin-api.md) | the `ctx` of plugin API 1.0 and the `@taflor/api` module | the JSDoc of `static/table/js/api/index.js` |
| [Bundled plugins](bundled-plugins.md) | the plugins that ship with Taflor | generated from their manifests, tested against `bundled.plugin_ids()` |
| [Host interface](host.md) | what a host implements, calls and configures, and what is stable | the docstrings of `taflor_server/host.py`, `page-config/v1.json` |
| [Plugin registry](plugin-registry.md) | the registry's index, the catalogue format, version statuses and the optional signature | `catalogue/v1.json`, tested against sample indexes and the documented examples |
| [Server API](server-api.md) | `taflor_server.api`: the operations a host calls, the links to games, tables and objects, the model fields a host may read | `taflor_server/api.py`, tested in `test_api_operations.py` |

The machine-readable sources are in `@taflor/protocol` (`protocol/` in the repository). The
schemas are also served at their `$id`, `https://taflor.org/schemas/<path>`, for example
https://taflor.org/schemas/manifest/v2.json:

- `schemas/manifest/v2.json`: the plugin manifest, `table-plugin.json`
- `schemas/catalogue/v1.json`: a catalogue, the registry's index among them
- `schemas/protocol/v3/`: every websocket and HTTP message
- `schemas/content/v1/`: the data files of the registries that take one, by registry
- `schemas/page-config/`, `schemas/sheet/`, `schemas/extension/v1.json`: the table page's config,
  the sheet protocol, the server extension descriptor
- `data/hooks.json`, `data/capabilities.json`, `data/permissions.json`: the hook, capability and
  permission catalogues
- `conformance/v3/`: the conformance scenarios ([Testing a plugin](../testing.md#conformance))

The server's host interface (`TableHost`, `DiceSystem`, `RollLog`, the providers) is listed on
[Host interface](host.md), with the details in the docstrings of `taflor_server/host.py`, and its
public functions on [Server API](server-api.md).
The plugin API and server API pages are written by hand, not generated, and the protocol
messages have their schemas. `scripts/doc_refs.py` fails the docs check when a page names a file
or symbol that the code doesn't have.

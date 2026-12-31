---
id: examples
summary: "Complete example plugins, one per kind, with every file: a content plugin, two skins, a client plugin and a game system."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Examples { #examples }

Each page shows a complete plugin with all its files, from the manifest to the tests. The guides
explain the parts, and these pages show how they fit together. The plugins are in the repository
under `docs/examples/plugins/`, and Taflor's checks start each of them through the same loader the
table uses, so they work with the Taflor version these docs describe.

| page | plugin | kind | shows |
|---|---|---|---|
| [Content plugin](content.md) | `sea-patterns` | content | two cloth patterns from a data file and SVG tiles |
| [Skin](skin.md) | `ink-cobalt`, `harbour-skin` | skin | an ink with its CSS, and a look for the whole table |
| [Client plugin](client.md) | `lantern` | client | a table effect, a menu entry and a tool with a key |
| [Image overlay](overlay.md) | `map-places` | client | names on a map that can be clicked, drawn over the picture |
| [Game system](system.md) | `pbta-system` | system | a character type, a sheet and named rolls |
| [Your first server extension](../first-server-extension.md) | `clocks` | client, with a server extension | an object kind and two commands on the server, drawn by the plugin |

The examples are released one by one in the repository
[taflor/plugins](https://lorebase.eu/taflor/plugins), as zips without their tests:
`https://lorebase.eu/taflor/plugins/releases/download/<id>@<version>/<id>-<version>.zip`. An
instance admin installs one by upload, or by the URL of its release manifest
`<id>-<version>.json` next to it ([Installing plugins](../../hosting/plugins.md)). The Taflor
registry lists them. Taflor 1.0 and 1.1 attached them to their own releases as
`example-<id>-<version>.zip`, and those files stay there.

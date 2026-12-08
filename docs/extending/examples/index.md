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
| [Game system](system.md) | `pbta-system` | system | a character type, a sheet and named rolls |
| [Your first server extension](../first-server-extension.md) | `clocks` | client, with a server extension | an object kind and two commands on the server, drawn by the plugin |

Every Taflor release carries the examples as zips, without their tests:
`example-<id>-<version>.zip` under
`https://lorebase.eu/taflor/taflor/releases/download/<release>/`. An instance admin installs one
by upload or by its URL ([Installing plugins](../../hosting/plugins.md)).

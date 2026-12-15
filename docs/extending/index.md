---
id: extending
summary: "Writing plugins and systems for Taflor: the plugin kinds and tiers, guides, testing, publishing and the reference of every interface."
kind: explanation
since: 0.3.0
applies_to: pre-release
---

# Extending Taflor { #extending }

This part is for people who write [plugins](../glossary.md#plugin) for Taflor: new dice, effects,
skins, tools, object kinds or the rules of a game system. A plugin is a folder with a manifest
`table-plugin.json` and data, CSS, pages or JavaScript. It never contains server code, which goes
into a [server extension](server-extensions.md). Most of the table itself is made of [bundled
plugins](../glossary.md#bundled-plugin) that use the same interfaces.

## Plugin kinds and tiers { #kinds }

A plugin has one of four kinds:

| kind | brings | examples |
|---|---|---|
| `content` | data and pictures for the table's catalogues | marker styles, papers, cloth patterns |
| `skin` | CSS and fonts, plus content | a look for the whole table |
| `client` | JavaScript for the table page | a tool, an effect, a new object kind |
| `system` | the rules of a game: document types, sheets, dice, initiative | a game system |

Taflor computes a plugin's [tier](../glossary.md#tier) from what it contains. The tier decides who
may install it, and an instance admin sees it before installing. A plugin with only data is T0, a
plugin with JavaScript for the table page is T3. [Plugins](../hosting/plugins.md#tiers) in Hosting
Taflor lists the tiers.

## Pages in this part { #pages }

[What changes where](ui-map.md) starts from the screen: pictures of the table with numbered
elements, and for each element what adds to it or changes it.

The guides go from plugins without code to plugins with code, each kind building on the one
before:

- [Your first plugin](first-plugin.md): a content plugin from an empty folder to a table
- [Content plugins](content-plugins.md): data files and pictures for the table's catalogues
- [Skins](skins.md): CSS and fonts, new inks and papers, and a look for the whole table
- [Client plugins](plugins.md): JavaScript for the table page, with registries, menus, tools,
  hooks and effects
- [Object kinds](object-kinds.md): kinds of objects of your own
- [Systems](systems.md): the rules of a game, and [Dice beyond the spec](dice.md)
- [Testing a plugin](testing.md) and [Publishing a plugin](publishing.md)
- [Loading and isolation](loading-and-isolation.md): how the table loads plugins and contains
  their errors
- [Server extensions](server-extensions.md): Django apps that extend the server, and [Your first
  server extension](first-server-extension.md), a server extension with its plugin from the
  package to a table

[Examples](examples/index.md) shows a complete plugin of each kind with every file.

Reference:

- [Overview](reference/index.md)
- [Manifest](reference/manifest.md), [Plugin API](reference/plugin-api.md),
  [Registries](reference/registries.md) and [Hooks](reference/hooks.md)
- [Sheet protocol](reference/sheet-protocol.md) and [Dice notation](reference/dice-notation.md)
- [Bundled plugins](reference/bundled-plugins.md)
- [Host interface](reference/host.md), [Server API](reference/server-api.md) and [Document
  API](reference/documents.md), for hosts

---
id: manifest
summary: "Every field of a plugin's manifest table-plugin.json: identity, compatibility, dependencies, files, contributions, permissions, document types, dice, update locations and the rules the server checks."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Manifest { #manifest }

Every [plugin](../../glossary.md#plugin) has a manifest named `table-plugin.json` at the top of its
folder. Taflor takes no other file name. The manifest validates against the JSON Schema
`manifest/v2.json` of `@taflor/protocol`, served at `https://taflor.org/schemas/manifest/v2.json`.
With that URL in `$schema`, an editor that reads JSON Schemas completes and checks the manifest.

Unknown fields are refused, at the top level and inside the fields below, with an error that names
the field. The fields marked "since 1.2" came with Taflor 1.2, and Taflor 1.1 refuses a manifest
that has them. Fields of your own go at the top level under names that start with `x-` (lower case
letters, digits and `-`), which Taflor ignores. Paths are relative to the plugin's folder and may
not leave it.

<!-- checked: manifest -->

| field | required | type | meaning |
|---|---|---|---|
| `$schema` | no | URL | the schema's URL, for editors |
| `manifestVersion` | yes | integer | `2` |
| `id` | yes | text | the plugin's id: 2 to 32 characters, lower case letters, digits and `-`, starting with a letter or digit. It equals the folder's name. `core` is reserved |
| `version` | yes | text | the version, strict semver such as `1.2.0`. A version with build metadata (`1.0.0+b`) is refused |
| `kind` | yes | text | `content`, `skin`, `client` or `system` ([Kinds and tiers](../index.md#kinds)) |
| `title` | yes | texts by language | the name, `{"en": "…", "de": "…"}`. English is required |
| `description` | no | texts by language | a description, English required if present |
| `authors` | no | list | names, or `{name, email?, url?}` |
| `license` | no | text | an SPDX expression such as `MIT` or `CC0-1.0`. The registry requires one |
| `homepage` | no | URL | the plugin's page |
| `icon` | no | path | a square SVG or PNG (256 px) for the install dialog and the registry. Since 1.2 |
| `media` | no | list | at most 12 of `{type, url, caption?}`: `type` `screenshot`, `cover` or `video`, `url` a path or an https URL, `caption` texts by language. Since 1.2 |
| `category` | no | text | one of `system`, `dice`, `props`, `maps`, `tokens`, `ui`, `sound`, `content` and `tools`. Since 1.2 |
| `tags` | no | list | at most 8 keywords, each like a short name (`sea`, `deep-sea`). Since 1.2 |
| `systems` | no | list | the systems it is made for, `{id, version?}` with `version` a range. Empty or absent: any. Since 1.2 |
| `languages` | no | list | the languages its texts cover, such as `["en", "de"]`. Since 1.2 |
| `bugs` | no | URL | where to report problems. Since 1.2 |
| `changelog` | no | path or URL | the changelog, a file in the plugin or an https URL. Since 1.2 |
| `readme` | no | path or URL | the long description in Markdown, a file in the plugin or an https URL. Since 1.2 |
| `source` | no | URL | the public source repository. Since 1.2 |
| `compatibility` | no | object | `{verified}`: the Taflor version you tested with, shown as advice. Since 1.2 |
| `api` | for `client` and `system` | semver range | the plugin API versions it works with, such as `"^1.0"` |
| `protocol` | with `messages` | list of integers | the table protocol versions it works with, such as `[3]` |
| `requires` | no | list | plugins or server extensions it needs: `{id, version, reason?, type?}`, `type` being `plugin` (the default) or `server-extension`. Checked when a game switches it on. A server extension has to be active on the server, in range, and enabled for the game: one that belongs to a plugin only when the game has that plugin on too |
| `recommends` | no | list | the same shape, for plugins that go well with it |
| `conflicts` | no | list | the same shape, for plugins it can't run with |
| `loadAfter` | no | list of ids | plugins to start before this one, without depending on them |
| `entry` | for code | path | the JavaScript module with `export default {activate, deactivate?}`. Makes the plugin T3. Not allowed for `content` and `skin` |
| `styles` | no | list of paths | CSS files the table loads with the plugin. Makes the plugin at least T1 |
| `labels` | no | paths by language | flat JSON files of texts, `{"en": "i18n/en.json"}` |
| `contributes` | no | object | per [registry](registries.md), the short names the plugin registers, as `[name, …]` or `{names?, data?}` with a data file. `objectKinds` holds the server's half of each [object kind](../object-kinds.md#manifest) |
| `settings` | no | path | the JSON Schema of the plugin's settings, with a scope and a visibility per key |
| `permissions` | no | list | what the plugin asks to do, `{name, reason}`, shown at install with the author's reason: `objects.write`, `messages`, `sound`, `network` or, for a system whose sheets use [other documents of the system](sheet-protocol.md#docs), `documents` (needs Taflor 1.8, older versions refuse the manifest) |
| `needs` | no | list | table capabilities the plugin requires, such as `["combat"]`. The table doesn't start the plugin where one is missing |
| `messages` | no | list | the plugin's own socket messages, `{name, mode, to?, roles, schema, rate?}`: `mode` `relay` or `query`, `to` `all`, `gm` or `others`, `schema` the path of the payload's JSON Schema, `rate` such as `"5/s"` or `"30/m"` |
| `dataPolicies` | no | list | rules for the plugin's keys under an object's `data.ext.<id>`: `{kind, key, writable_by?, visible_to?, hidden_by?, when?}`. Checked at the install, but [not applied yet](#data-policies) |
| `csp` | no | origins by directive | extra origins: `frame-src` from T2, and `connect-src`, `img-src`, `media-src` and `font-src` for T3 only. `https` origins, `http` only for `localhost`, `127.0.0.1` and `[::1]`. No wildcards, paths or keywords |
| `sheets` | no | list | sheet pages, `{kind, url, origins?}`: `kind` the kind of document, `url` inside `frames` with `{ref}` for the sheet's source. Each kind at most once ([Systems](../systems.md#sheets)) |
| `frames` | with own sheets | path | the folder of the frame pages, such as `"frames/"`. Its files are served only on the frames path. Makes the plugin at least T2 |
| `types` | no | object | document types for `system`, `{type: {subtype: {schema, schemaVersion, playerCreatable?, title?, initialData?, token?}}}`. A `client` plugin may declare `plugin-state` subtypes for its own state ([Systems](../systems.md#types)) |
| `dice` | no | object | the declarative dice, `system` only ([Dice notation](dice-notation.md)) |
| `extends` | no | object | `{id, version}`, the system this one extends, `system` only |
| `migrations` | no | list | `{type, subtype, to, steps}`, one entry per schema version from 2 up ([Systems](../systems.md#migrations)) |
| `performance` | no | list | switches in the Performance tab, `{key, cost, reduced?}`: `cost` per browser engine (`blink`, `gecko`) `low`, `medium` or `high`. "Reduce effects" covers the key unless `reduced` is `false` |
| `manifest` | no | URL | where the newest manifest lies, for updates |
| `download` | no | URL | the release archive |
| `sha256` | no | text | the archive's SHA-256 as hex |

The tier that decides who may install a plugin comes from its files, not from `kind`: JavaScript
outside `frames` makes it T3, a `frames` folder or `sheets` T2, CSS T1, and otherwise it is T0
([Installing plugins](../../hosting/plugins.md#tiers)).

## Data policies { #data-policies }

!!! warning "The server doesn't apply `dataPolicies` yet"
    The install checks that the entries are well-formed. The server doesn't read them after that,
    neither `writable_by` and `visible_to` nor `hidden_by` and `when`. Everything in `data.ext` of an
    object goes to everyone who sees the object, players and viewers too, and whoever may change the
    object's data may change every plugin's part. Keep secrets in an object with `hidden: true`.

## Permissions { #permissions }

`objects.write` lets the plugin create, change and delete objects with
[`ctx.objects`](plugin-api.md#objects), since plugin API 1.2. Without it those calls reject with
`role.denied`. Reading objects needs no permission. The permission gives no one new rights: the
server checks each write against the rights of the user whose browser runs the plugin.

An admin sees every permission before the install, in the review and in `taflor plugin install`,
as its name with the author's reason: "objects.write: Adds the game master's notes about places". An
update that asks for a new one has to be confirmed again.

`messages` are sent through `ctx.messages` ([Plugin API](plugin-api.md#messages)): the
`relay` ones in 1.0, the `query` ones with 1.x.

## An example { #example }

```json
{
  "$schema": "https://taflor.org/schemas/manifest/v2.json",
  "manifestVersion": 2,
  "id": "sea-pack",
  "version": "1.2.0",
  "kind": "client",
  "title": {"en": "Seafaring pack", "de": "Seefahrt"},
  "license": "MIT",
  "api": "^1.0",
  "requires": [{"id": "dice-skins", "version": "^1.0"}],
  "entry": "dist/index.js",
  "styles": ["css/sea.css"],
  "labels": {"en": "i18n/en.json", "de": "i18n/de.json"},
  "contributes": {
    "tableEffects": ["seagulls", "bioluminescence"],
    "tokenFrames": ["porthole", "lifebuoy"],
    "diceSkins": ["seaglass"]
  },
  "performance": [{"key": "effects", "cost": {"blink": "high", "gecko": "high"}}],
  "permissions": [{"name": "sound", "reason": "Gull cries in the seagulls effect"}],
  "manifest": "https://example.org/sea-pack/manifest.json",
  "download": "https://example.org/sea-pack/sea-pack-1.2.0.zip"
}
```

The table stores what a plugin contributes as `<plugin>:<name>`, so a table with the porthole
frame stores `sea-pack:porthole`.

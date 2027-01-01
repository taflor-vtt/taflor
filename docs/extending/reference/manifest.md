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
| `dataPolicies` | no | list | rules for the plugin's keys under an object's `data.ext.<id>`: `{kind, key, writable_by?, visible_to?, hidden_by?, when?}`. See [Data policies](#data-policies) |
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

`dataPolicies` say who may write and who sees the keys a plugin keeps on objects, under
`data.ext.<plugin id>`. The server applies them since Taflor 1.12 (plugin API 1.3). Older servers
accept the field and ignore it, so a plugin that keeps secrets needs `"api": "^1.3"`.

This plugin keeps the depth of a place on tokens and notes. Only the game master sees it on notes.
On tokens the game master can switch it on and off for the players:

```json
"dataPolicies": [
  {"kind": "note", "key": "depth", "writable_by": "gm", "visible_to": "gm"},
  {"kind": "token", "key": "depth", "writable_by": "gm", "hidden_by": "hide_depth"}
]
```

- `kind`: one kind of object, such as `token` or `dice:die`. A kind without an entry has the
  defaults, so a secret that is kept on several kinds needs an entry for each
- `key`: a key at the top of the plugin's part, with everything in it. A dot is refused
- `writable_by`: `controller` (the default: whoever may change the object's data), `gm`, `server`
  (only the host and server extensions) or `player-permission:<switch>`, for players only while this
  [player permission](../../using/player-permissions.md) is on (`edit_all` or `ping`)
- `visible_to`: `all` (the default) or `gm`
- `hidden_by`: another key of the same part, true or false. While it is true, players don't get
  `key`. Without an entry of its own only the game master sees and writes it
- `when`: limits the entry to objects with these values, of `source.provider` and `source.kind`.
  The entry stops applying once a token loses its source

If several entries cover a key of an object, the first one counts.

!!! warning "A secret shouldn't depend on `when` alone"
    When a foe is deleted on the host's side, its tokens stay on the table without a source. An
    entry with `"when": {"source.kind": "foe"}` doesn't cover them any more, and the players
    receive the key at once, without the game master doing anything. Give the key an entry without
    `when` and `"visible_to": "gm"`, or keep the secret under a key that only ever holds secrets.

- A write replaces the plugin's part. Keys its writer may not write stay as they are, without an
  error, and so do keys a player doesn't get. A player's plugin can therefore write the part it
  knows.
- A policy gives no one a new right. Players can't write `data.ext` of most objects unless the
  permission to edit everything is on.
- The version the game uses decides. If an update or a rollback drops a policy, players see the
  data. Whoever changes the version is told which keys that are and has to confirm it.
- While a game doesn't load the plugin, only the game master gets its data, also after an
  uninstall. If the plugin shares its id with the host or a server extension, this covers
  [their data too](../../integrating/host-plugins.md#secrets).
- After a change of a hidden key, the players' clients still get the object, and
  `ctx.objects.on("changed")` fires with the same data as before.
- Objects keep `data.ext` when the game master converts them, for example GM info to a note. Declare
  the policy for both kinds.

Test what players get with [`playerData`](../testing.md) of the testkit.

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

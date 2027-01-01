---
id: plugin-api
summary: "The ctx object a plugin's activate gets in plugin API 1.3, member by member, and the @taflor/api module."
kind: reference
since: 0.3.0
applies_to: pre-release
---

# Plugin API (ctx) { #plugin-api }

Plugin API `1.3.0` (`API_VERSION` of `@taflor/api`) since Taflor 1.12. It adds no member: from this
version on the server applies the manifest's [`dataPolicies`](manifest.md#data-policies). It was
`1.2.0` in Taflor 1.11, which added `ctx.objects` and `ctx.table`. It was `1.1.0` in Taflor 1.10, which added `ctx.ui.imageOverlay`, and `1.0.0` before. A manifest's `api` is a semver range over
it, `"^1.0"`. The typed declarations are the JSDoc of
`server/taflor_server/static/table/js/api/index.js` (`PluginContext`, `PluginUi`, `PluginTools`,
`PluginToolDef`, `PluginObjectsApi`, `PluginTableApi`, `PluginRegistry`, `Plugin`).

## The entry module { #entry }

```text
export default {
  activate(ctx)    // required; may be async; 5 s
  deactivate()     // optional; ctx.dispose callbacks and the rollback run anyway
}
```

## `ctx` { #ctx }

`ctx` is frozen and made per plugin. After the plugin stops, its methods that register or write throw ("the plugin was stopped").

| member | what |
|---|---|
| `plugin` | `id`, `version`, `settings` (the lock's, read-only), `assetUrl(path)` (a file of the plugin, versioned), `t(key, vars)` (its labels) |
| `me` | `userId`, `role`, `isGm`, live and read-only |
| `access` | `may(kind, what)`, `mayEdit(object)`, `seesHidden`, `readOnly`, `on("change", fn)` |
| `host` | the page's host providers and capabilities, read-only |
| `registry` | one [registry](registries.md) per name: `register(shortName, def) → unregister`, `get`, `resolve`, `list`, `label(id)` (the entry's label as text, read in its owner's labels), `on("change", fn)` |
| `frame` | `request(callback(time, dt), {fps?, perfKey?, still?}) → cancel`: the shared per-frame scheduler |
| `hooks` | `on`, `filter`, `provide` ([Hooks](hooks.md)) |
| `perf` | `enabled(key)` (a plugin key or a core switch), `reduced`, `on("change", fn)` |
| `prefs` | `get(key)`, `set(key, value) → Promise`: the user's preferences the server keeps, only the bundled plugins' picks (token frame, ping, cursor, trail, dice skin and effects). Other keys read `undefined`, and `set` rejects them |
| `local` | `get(key)`, `set(key, value)`: per-device JSON values in `localStorage`, namespaced (`table.plugin.<id>.<key>`) |
| `ui` | `notify(message, level)` and the mount points: `addMenu`, `contextMenu`, `hud`, `settings`, `looks`, `inspector`, `drawer`, `modal` ([mount points](../plugins.md#mounts)), and since 1.1 `imageOverlay` ([overlays on images and maps](../plugins.md#image-overlays)) |
| `tools` | `register(def) → unregister`, `activate(id) → boolean`, `deactivate(id)`, `isActive(id)` ([tools](../plugins.md#tools)) |
| `messages` | `send(name, payload) → Promise`, `on(name, fn(payload, {by})) → off`: the plugin's own namespaced messages `x.<id>.<name>` ([below](#messages)) |
| `objects` | since 1.2: `get(id)`, `all(filter?)`, `create(kind, fields?) → Promise`, `update(id, patch) → Promise`, `delete(id) → Promise`, `on(event, fn) → off`: the objects on the table ([below](#objects)) |
| `table` | since 1.2: `info`, `ext()`, `setExt(value) → Promise`, `on("change", fn) → off`: the table, and what the plugin keeps on it ([below](#table)) |
| `dispose(fn)` | runs `fn` when the plugin stops, in reverse order |
| `log` | `warn`, `error`: the console, tagged with the plugin id |

Every handler a plugin gives `ctx` runs through its guard: an error is caught, logged and
reported, and past the error budget (20 errors within 60 s) the plugin is switched off for the
page load.

!!! note "Not in plugin API 1.3 yet"
    The design (SPEC §7.5) also has `selection`, `camera`, `sound`, `documents` and
    `messages.query`. They come with later API versions. Until then a plugin reads the camera or
    the selection only through hooks (`selection.changed`, `camera.settled`). A system's sheet reaches its
    documents through the [sheet protocol](sheet-protocol.md).

## `ctx.ui.imageOverlay` { #image-overlay }

Since plugin API 1.1. `imageOverlay({id, kinds?, match?, mount}) → remove`.
[Overlays on images and maps](../plugins.md#image-overlays) explains it.

| type | members |
|---|---|
| `ImageOverlayDef` | `id`, `kinds?` (`"image"`, `"map"`), `match?(object) → boolean`, `mount(el, overlay) → OverlayHandlers \| void` |
| `OverlayHandle` | `object` (as it is now), `signal`, `setPoints(points)` |
| `OverlayHandlers` | `update?(view)`, `click?(point, {pointerType})`, `hover?(point \| null)`, `dispose?()` |
| `OverlayView` | `object`, `width`, `height`, `scale`, `pixelRatio`, `visible` (`OverlayBox \| null`) |
| `OverlayPoint` | `id`, `x`, `y`, `radius?`, `boxes?` (`OverlayBox[]`), `label?` |
| `OverlayBox` | `x`, `y`, `width`, `height`, in fractions of the object before its rotation |
| `OverlayObject` | the object's data, frozen, without the explored area of its fog: `id`, `kind`, `name`, `url`, `x`, `y`, `width`, `height`, `rotation`, `z`, `layer`, `hidden`, `locked`, `data` |

## `ctx.objects` { #objects }

Since plugin API 1.2. [Reading and changing objects](../plugins.md#objects) explains it.

| member | what |
|---|---|
| `get(id)` | the object as this user's client has it, a frozen copy, or null. The same copy until the object changes. While this user drags it, with the box as it is on screen |
| `all(filter?)` | all objects, as copies. `filter` is `{kind?, layer?}` with exact values, or a function that gets the copy |
| `create(kind, fields?) → Promise` | resolves with the new object's id once `get` gives the object. A player's marker in unexplored fog is the exception: it exists, but players don't receive it, so `get` stays null for them. `fields` are `x`, `y`, `width`, `height`, `rotation`, `z`, `name`, `data`, and for a game master `hidden`, `locked`, `layer`, `controlled_by` and a token's `source` |
| `update(id, patch) → Promise` | changes the fields the patch names. `data` merges key by key, `data.ext` plugin by plugin (null removes the plugin's part) |
| `delete(id) → Promise` | deletes the object |
| `on("added" \| "changed" \| "removed", fn) → off` | `fn(object)` with a copy, on `removed` the last one. Also for the plugin's own writes. `changed` can fire although nothing is different. Quiet during a full state and for an object this user is dragging |
| `on("state", fn) → off` | `fn()` runs after every full state: the first one and one after each reconnect |

A copy (`ObjectView`) has the object's fields: `id`, `kind`, `name`, `x`, `y`, `width`, `height`,
`rotation`, `z`, `layer`, `hidden`, `locked`, `controlled_by`, `url`, `data`, and where they apply
`source` (what a token stands for), `html` (a note's text as the server renders it), `fogged` and
`meta` (what the host adds). Other fields are the core's and may change. `kind` is always the full id, such as `note` or
`gminfo:gminfo`. `data.ext` has the plugins'
parts. Since 1.3 a player's copy lacks the keys that a manifest's
[`dataPolicies`](manifest.md#data-policies) keep for the game master, and the part of a plugin the
game doesn't load. Everything else in `data.ext` goes to every player who sees the object, so
[secrets](../plugins.md#objects) need a policy or a hidden object.

The unit of a battlemap's distance per cell, `data.grid.unit`, is `m`, `km`, `ft` or `mi`. `km` and
`mi` came with Taflor 1.13 without a new API version. An older server rejects them with
`payload.invalid`, so a plugin that writes them should catch that and fall back to `m` or `ft`, with
`amount` converted.

`create` takes these kinds:

| kind | who |
|---|---|
| the plugin's own | the game master, and players where `playerFields.create` is true. Name it by the short name from the manifest (`"buoy"`) or in full (`"sea-pack:buoy"`). A short name of the plugin's own wins over a core kind of the same name |
| `note`, `token`, `prop` | the game master, and players as far as the player permissions allow |
| `map` | the same, but without a picture, because a plugin can't upload one |
| `measure:measure`, `paths:path`, `markers:marker`, `dice:die` | the same. Every player may place markers |
| `gminfo:gminfo` | the game master only. Always hidden from the players |

Images, audio and video need an upload, which `ctx.objects` doesn't have. `create` rejects them with
`kind.unavailable`.

`create`, `update` and `delete` reject with an error that has a `code`:

| `code` | why |
|---|---|
| `role.denied` | the user may not do this. Without sending anything also when the manifest's `permissions` lack `objects.write`, or when the data names another plugin in `ext`. The error's `message` says which |
| `role.viewer` | the user is a viewer. Nothing was sent |
| `object.unknown` | there is no such object, or the user may not know of it |
| `object.locked` | the object is locked, and the user is no game master |
| `capability.missing` | the table doesn't offer what the kind belongs to, such as dice, paths or GM info |
| `kind.unavailable` | the kind doesn't exist in this game or can't be created without an upload |
| `payload.invalid`, `payload.too_large` | a field or the data is not what the kind allows, or larger than 64 KiB |
| `internal.error` | the server failed. That is a bug and no refusal by a rule |
| null | there was no answer. Either the write wasn't sent (no connection, or the table is read-only right now), or the connection was lost or no answer came within 15 s. In that case the server may have done it. Look for the object after the reconnect before you create it again |

Other codes are possible, and later versions can add some, so handle an unknown one like any refusal.

The browser checks the permission and the plugin id in `ext`, because the server can't tell which plugin
sent a message. That keeps a plugin to what its admin was shown. It is no sandbox.

## `ctx.table` { #table }

Since plugin API 1.2. [Sharing a value with the table](../plugins.md#table-data) explains it.

| member | what |
|---|---|
| `info` | `{id, name}` of the table, read-only and live. Null until the table's first state arrived, which is after `activate` |
| `ext()` | what the plugin keeps on the table, a frozen copy, or null. The same copy until the value changes |
| `setExt(value) → Promise` | replaces the plugin's whole value with a JSON object of at most 64 KiB, or removes it with null. Resolves once `ext()` gives the new value |
| `on("change", fn) → off` | `fn()` runs when `info` or the plugin's value changed: with the first state, by anyone's write (the plugin's own too) and after a reconnect |

`setExt` rejects with an error that has a `code`:

| `code` | why |
|---|---|
| `role.denied` | the user is no game master. Nothing was sent |
| `payload.invalid` | the value is no JSON object and not null, and nothing was sent. The server also refuses a text with a NUL character or half a surrogate pair, which the database can't store |
| `payload.too_large` | it is larger than 64 KiB as JSON. The server counts six bytes for most characters beyond ASCII, such as `ü` |
| `plugin.disabled` | the plugin isn't on for the game (any more) |
| null | there was no answer. Either the value wasn't sent (no connection, or the table is read-only for the game master right now), or the connection was lost or no answer came within 15 s. In that case the server may have saved the value. `ext()` and `change` tell after the reconnect |

Everyone at the table receives the value, players and viewers too, so it is no place for secrets.
On an offline page `OfflineSync` keeps the value until the page is closed.

## Messages { #messages }

A plugin talks to the other users at its table, and to its server extension, through messages it
declares in its manifest's `messages` ([Manifest](manifest.md)). `ctx.messages` adds the plugin's
id: `ctx.messages.send("gull-cry", payload)` sends `x.sea-pack.gull-cry`, and a plugin hears only
its own messages.

The server checks every message: the plugin or extension is enabled for the game, the message is
declared, the sender's role is one of its `roles`, the socket stays within its `rate` (10 a
second without one, never more than 50), and the payload is at most 64 KiB as JSON and valid
against its schema. A message has one of two modes in 1.0:

- `relay`: the server sends it to `all` (the sender too), the `gm` or the `others`, and nothing
  is kept. `on(name, fn)` gets `fn(payload, {by})`, `by` the sender's user id (null for an
  anonymous viewer).
- `command`: a server extension registers it (`api.registry.messages`, [Server API](server-api.md#registry)),
  and its handler is the authority. What it changes reaches the table as any change does.

`send` resolves once the server took the message: with the command's reply, or undefined. It
rejects with a `MessageError`, whose `code` is the refusal's (`message.unregistered`,
`plugin.disabled`, `role.denied`, `role.viewer`, `rate.limited`, `payload.invalid`,
`payload.too_large`, or the extension's own `x.<id>.<reason>`), or null when the message could not
be sent (no connection, no answer within 15 s). Nothing is queued while the table is offline. A
viewer sends the messages whose `roles` name `viewer`.

`query` (an answer from another user) is planned for a later 1.x release: a manifest may declare
one, and the server refuses it with `message.unregistered` until then. On an offline page
`OfflineSync` is the authority: it takes the messages the plugins' manifests declare, relays them
and checks the role and rate, and the payload only where the page gives it a check. A command
needs the server.

## `@taflor/api` { #api-module }

| export | stability |
|---|---|
| `API_VERSION` | stable |
| `Emitter` | stable: a small event emitter, `on(event, handler) → off` and `emit(event, payload)` |
| type definitions (`Plugin`, `PluginContext`, `EffectDef`, `PathStyle`, ...) | stable within 1.x, except those marked experimental |
| `effects`, `frames`, `paths`, `pings`, `kinds`, `TableObject` | experimental: they may change within API 1.x ([details](../plugins.md#api-module)) |

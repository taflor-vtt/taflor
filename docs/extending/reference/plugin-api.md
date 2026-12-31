---
id: plugin-api
summary: "The ctx object a plugin's activate gets in plugin API 1.2, member by member, and the @taflor/api module."
kind: reference
since: 0.3.0
applies_to: pre-release
---

# Plugin API (ctx) { #plugin-api }

Plugin API `1.2.0` (`API_VERSION` of `@taflor/api`) since Taflor 1.11, which added `ctx.table`. It
was `1.1.0` in Taflor 1.10, which added `ctx.ui.imageOverlay`, and `1.0.0` before. A manifest's `api` is a semver range over
it, `"^1.0"`. The typed declarations are the JSDoc of
`server/taflor_server/static/table/js/api/index.js` (`PluginContext`, `PluginUi`, `PluginTools`,
`PluginToolDef`, `PluginTableApi`, `PluginRegistry`, `Plugin`).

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
| `table` | since 1.2: `info`, `ext()`, `setExt(value) → Promise`, `on("change", fn) → off`: the table, and what the plugin keeps on it ([below](#table)) |
| `dispose(fn)` | runs `fn` when the plugin stops, in reverse order |
| `log` | `warn`, `error`: the console, tagged with the plugin id |

Every handler a plugin gives `ctx` runs through its guard: an error is caught, logged and
reported, and past the error budget (20 errors within 60 s) the plugin is switched off for the
page load.

!!! note "Not in plugin API 1.2 yet"
    The design (SPEC §7.5) also has `objects`, `selection`, `camera`, `sound`,
    `documents` and `messages.query`. They come with later API versions. Until then a plugin can't
    write objects, and reads the camera or the selection only through
    hooks (`selection.changed`, `camera.settled`, `object.*`). A system's sheet reaches its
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

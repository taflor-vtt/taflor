---
id: registries
summary: "Every registry a Taflor plugin can fill: its def shape, its fallback for unknown ids, and whether a data file may fill it (the allowlist for content and skin plugins)."
kind: reference
since: 0.3.0
applies_to: pre-release
---

# Registries { #registries }

A plugin declares the short names it registers in its manifest's `contributes`, per registry, and
registers them with `ctx.registry.<name>.register(shortName, def)` (or, where the "data file"
column says yes, from a JSON file: `"contributes": {"noteInks": {"names": ["cobalt"], "data":
"inks.json"}}`). Stored ids are `<plugin>:<name>`. Each registry has `register`, `get`, `resolve`,
`list`, `label` and `on("change", fn)`.

- Labels: a def's `label` is a key of its [plugin's](../../glossary.md#plugin) labels file, a key
  of the core's, or plain text. `label(id)` gives the text as the pickers show it, in that order, so
  a plugin's own pickers show another plugin's entries in their owner's words.

- Data file: data files are limited to the registries whose defs the core checks and keeps
  inert, used as text, numbers, ids and asset URLs, never as markup or code. The server refuses
  a manifest, and the loader a plugin, that gives any other registry a data file. A `content` or
  `skin` plugin has no code (the manifest schema and the loader refuse its `entry`), so data files
  are all it can bring. Each data file has a schema, `content/v1/<registry>.json` of
  `@taflor/protocol`, and an install refuses a file that doesn't match it, naming the entry and
  field.
- Fallback: a reader that meets an unknown id (a plugin switched off) uses the fallback,
  without changing what is stored. A registry without one shows nothing for an unknown id. A
  bare fallback (`classic`, `none`) is the core's own entry or a reserved value. A bundled
  plugin's is `<plugin>:<name>`, like every id a plugin owns.
- perfKey: animated defs name a Performance switch, and every `tableEffects` def is animated.

This table is checked against the manifest schema and the server's allowlist when the docs are
built.

<!-- checked: registries -->

| registry | data file | fallback | def (plugin API 1.0) |
|---|---|---|---|
| `tableEffects` | no | `none` | `{label, group, resolution?, fps?, tint?(intensity, layer), create() → {resize(view), frame(ctx2d, time, dt, view), still(ctx2d, view)}, perfKey}`, table and image effects |
| `tokenFrames` | no | `classic` | `{label, group?, build(outline) → {base, anim?, motion?}, css?}`. Helpers in `frames.token` |
| `imageFrames` | no | - | `{label, placement: "inner" \| "outer", animated, render(layer, box, source)}`. Helpers in `frames.image` |
| `pathStyles` | no | `paths:solid` | `{label, group, defaults: {color, width, spacing}, animatable, stamped?, spaced?, render(pathCtx)}`. Helpers in `paths.decor` |
| `pathMotions` | no | - | `{label, scope, group?, stamp?(pathCtx, index, count, timing), path?(pathCtx, wrapper, timing)}` + CSS |
| `pathMarkers` | no | `none` | `{label, render(pathCtx, at, dir)}` |
| `markerStyles` | yes | - | `{label, group: "marker-position" \| "marker-effect", ...}`: a marker's glyph or effect area. Needs a [data file](#marker-groups) |
| `notePapers` | yes | `papers:sticky` | `{label, font?, size?, align?}` + CSS on `[data-note-style]` |
| `noteFonts` | yes | `papers:default` | `{label}` + CSS on `.table-note[data-note-font]`, with its `@font-face` |
| `noteInks` | yes | `papers:light` | `{label}` + CSS on `[data-note-ink]` |
| `fogStyles` | no | `fog-styles:plain` | `{label, paint(fogPaint), layers?}` + stepped CSS |
| `clothPatterns` | yes | `cloth-patterns:linen` | `{label, tile: <file>, size: [w, h], detail, noise?}` |
| `trails` | yes | `trails:steps` | `{label, spacing, lifetime, scatter}` + CSS |
| `cursorStyles` | no | `arrow` | `{label, svg, hotspot, trail?}` |
| `pingStyles` | no | `ripple` | `{label, markup() → string}` + CSS. Helpers in `pings` |
| `diceSkins` | no | `dice-skins:light` | a dice skin: colours, materials, `paint?`, `numeral?`, `pipShape?`, `family` |
| `diceEffects` | no | - | `(effectCtx) => void`, at most 1.5 s per roll |
| `dieModels` | no | - | `{sides, geometry()}` |
| `props` | no | - | `{name: {lang: text}, model?: url, procedural?: (three) => {object, anchor, flicker(n)}, size?, light?, credit?}` |
| `icons` | no | - | `{svgPath, evenOdd?}` on a 24×24 grid, path data only |
| `skins` | yes | - | `{label, stylesheet?, tokens?: {--table-*: value}, defaults?: {frame?, pattern?}}`, [skin tokens](#skin-tokens) only |
| `diceSystems` | no | - | `{label?, parse(expression), evaluate(plan, context, random) → RollResult, initiative?(record)}` ([Dice beyond the spec](../dice.md#dice-systems-registry)) |
| `groups` | no | - | `{label, order}`: picker groups, ids `<catalogue>-<group>` (`effect-magic`) |
| `sheetKinds` | no | - | `{kind, url, origins, provider?, sandboxed?, plugin?}`: `url` a string with `{ref}` for the URL-encoded JSON of the sheet's source reference, or a function of the reference. `provider` defaults to `docs`. The loader registers a manifest's `sheets` here as `<plugin>:<kind>`, sandboxed, below the plugin's frames folder (since 0.11) |
| `tokenOverlays` | no | - | `{label, render(token, element), slot?, key?, hiddenBy?, when?(token)}`, drawn since 0.8.0 ([Token overlays](#token-overlays)) |
| `objectKinds` | no | fallback object | the browser half of an object kind (`Class`, `label`, ...). The server half is `contributes.objectKinds.<name>` in the manifest ([Object kinds](../object-kinds.md)) |

## Marker styles need a data file { #marker-groups }

The server accepts a marker only in a style whose group it knows, and it reads the group from the
plugin's data file:

```json
"contributes": {"markerStyles": {"names": ["buoy"], "data": "markers.json"}}
```

Each entry of `markers.json` names its `group`, `marker-position` or `marker-effect`. The table
registers the entries from that file, so the plugin's code must not register them again. A
[client plugin](../plugins.md) can bring its marker styles this way too, with its stylesheet for
the effects.

A style that only JavaScript registers shows up in the picker, but the server refuses markers of
that style. Other markers are not affected. For the plugins that come with the server, the host's
own included, the system check `taflor_server.W002` names the plugin and these styles.
[Marker styles](../content-plugins.md#marker-styles) describes the entries.

A marker created without a style gets `markers:pin` or `markers:fire`, depending on its group.

## Token overlays { #token-overlays }

Since 0.8.0 the core draws the `tokenOverlays` defs on every token: what a system shows from a
token's data besides its picture, name and health bar, such as stars above the head or status
discs down an edge.

- `label`: a label key, the overlay's name as it reads inside a sentence ("wounds"). The GM's
  switch for it says "Players see <label>". Since 0.9.0 the core looks the key up in the
  plugin's own labels first (the `labels` files of its manifest, in the page's language), then
  in the core's, and shows a label that is neither as it stands.
- `render(token, element)`: draws the overlay into `element`, a `div.table-token__overlay` with
  `data-overlay="<plugin>--<name>"`. It runs each time the token renders while the token shows
  the overlay, and gets the same element each time. The core clears the element's title before
  each run, so `render` sets it every time.
- `slot`: `above` the head (the default), or down the `right` or the `left` edge. Overlays in one
  slot stack in registration order, the first nearest the token. A slot grows with the token and
  the zoom up to the cap the name has.
- `key`: the `data` key the overlay draws. A plugin's overlay with the key of a core overlay
  would take its place on every token, but the core has none since 0.9.0.
- `hiddenBy`: the GM switch in `data` that the GM uses to hide `key` from players. It needs a
  `key`. Since 0.8.0 the GM gets one checkbox per `hiddenBy`, "Players see <label>" after the first
  overlay that names it, in the inspector and the context menu of the tokens that have one of its
  overlays' keys in their data. The checkbox writes the switch. While the switch is on, the GM sees
  the overlay dimmed (`is-hidden-from-players`), with "hidden from players" after its title. That
  is all the core does with it. What players get is the host's choice: without a `DataKeyPolicy`
  with `hidden_by` (or `visible_to: "gm"`) for the key, players get it and the overlay draws it
  for them. The checkbox's hint says so.
- `when(token)`: whether the token shows the overlay. Without it, whether `data[key]` is set, and
  always for a def without a `key`.

`token` is a frozen copy of the object, its `id`, `name`, `data` and the rest of its state. An
overlay whose `when` or `render` throws is hidden on that token and reported once in the console.
Its look comes from the plugin's stylesheet (`styles` in the manifest), on
`[data-overlay="<plugin>--<name>"]`. Build the overlay with `textContent` and DOM methods, never
`innerHTML` from token data: players may write the keys of the tokens they control.

```js
// table-plugin.json: "contributes": {"tokenOverlays": ["wounds"]}
ctx.registry.tokenOverlays.register("wounds", {
  label: "wounds.label",
  slot: "left",
  key: "wounds",
  hiddenBy: "hide_wounds",
  render(token, element) {
    element.textContent = String(token.data.wounds);
    element.title = ctx.plugin.t("wounds.title", { count: token.data.wounds });
  },
});
```

The core draws no overlays of its own (since 0.9.0): a table without plugins shows a token's
picture, name and health bar only. Until 0.8 it drew PhaseSix's stars and status discs itself.
A host that relied on them draws them in its own plugin now
([Upgrading a host](../../integrating/upgrading.md#token-overlays)).

To test an overlay without a browser, mount the plugin on the page's registries and draw a
token with the testkit's `drawOverlays` ([Testing a plugin](../testing.md#overlays)).

The `token.overlays` filter ([Hooks](hooks.md)) gets the list of `{id, label, slot, key,
hiddenBy}` a token would show, with the token as context, and may drop or reorder entries. It
takes effect when the token next renders.

## Skin tokens { #skin-tokens }

A `skins` def sets the core's custom properties, and only these. Each value must match its type
exactly, or the def is refused and the plugin fails to start: nothing in a skin reaches the CSS as
`url()`, `var()`, a second declaration or markup. `stylesheet` is a `.css` file of the plugin.
`defaults` names a token frame and a cloth pattern by their full id (`token-frames:rivets`,
`cloth-patterns:planks`). The table page applies the skin the host names in its page config
(`host.theme.skin`): its tokens on the table's root and its stylesheet. Its `defaults` go where
nobody chose: the frame on the tokens of members who chose no frame, the pattern on a table whose
pattern was never set (switched on, unless the GM switched it off). A choice made on purpose
wins.

| token | type | values |
|---|---|---|
| `--table-accent`, `--table-accent-text`, `--table-text`, `--table-muted`, `--table-danger`, `--table-cloth` | colour | `#rrggbb` or `#rrggbbaa` |
| `--table-accent-rgb`, `--table-black-rgb`, `--table-white-rgb`, `--table-panel-rgb`, `--table-fog-rgb` | RGB triple | `R, G, B`, each 0 to 255 |
| `--table-handle-size`, `--table-character-panel-width` | length | a number with `px` (up to 2000), `rem` or `em` (up to 120) |
| `--table-heading-font` | font | up to four families, separated by `,` or `, `: generic ones (`serif`, `system-ui`, ...), `"Quoted Name"` or bare words of letters, digits and hyphens |

```json
--8<-- "plugins/harbour-skin/skins.json"
```

A skin's stylesheet may colour the dice effects with `--dice-<event>` on
the dice layer (`one`, `six`, `explode`, `crit`, `megacrit`). Write them as `#rrggbb`: the effects
read the value as one opaque colour, and a translucent colour or anything that isn't a colour falls
back to the event's own colour.

Labels (`label`) are keys in the registering plugin's own label catalogue. A def's file fields
(a cloth pattern's `tile`) are paths inside the plugin, and the loader turns them into URLs.

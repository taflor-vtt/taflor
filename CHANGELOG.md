# Changelog

Notable changes to Taflor, newest first. Versions follow semantic versioning; the docs page
"Releases and versioning" (`docs/explanation/releases.md`) explains them. Each section is compiled
at the release from the fragments in `changes/`.

<!-- towncrier release notes start -->

## 0.5.0 (2026-12-06)

### Removed

- `css/brand.css` no longer holds PhaseSix's brand looks keyed on `<html data-table-brand>`. It only
  puts a skin's heading font (`--table-heading-font`) on the headings. A host brings its own looks as
  skin plugins.
- `taflor-protocol` and `@taflor/protocol` now carry protocol 3 and `manifestVersion` 2 only. The package no longer has protocol 2's schemas, conformance scenarios and fixtures, the schema of `manifestVersion` 1, the defs `persistedId` and `pluginKindId` in `common/v1.json` or the `namespaced` field of the page configuration. Protocol 2 and `manifestVersion` 1 stay available in 0.4.x.

### Added

- New command `manage.py taflor_adopt_tables` for hosts that switch to Taflor from a previous app with the label `table` whose tables already have the schema of `0001_taflor_initial`. Run it before `migrate`. It records `table.0001_taflor_initial` as applied once every migration in the new setting `TABLE_ADOPTED_MIGRATIONS` is recorded and every table has exactly the columns of `0001_taflor_initial`. Otherwise it names what is missing or different. On Taflor installs it does nothing.
- The setting `TABLE_CSP` now chooses how the table page sends its Content Security Policy: `"report-only"` (the default, as before) reports violations and blocks nothing, `"enforce"` blocks them and still reports them, `False` sends no policy. `True`, the old value, still means `"report-only"`, and any other value stops the start.

### Changed

- Plugin authors and hosts have to follow a breaking change: every id and object kind a plugin owns is now `<plugin>:<name>`, the bundled plugins' included. A bare id belongs to the core (`classic`, `ripple`, `none`). So the token frame `crystal` is now `token-frames:crystal`, the dice skin `bronze` is `dice-skins:bronze` and the kind `marker` is `markers:marker`. Plugin kinds use `:` too (`pbta:clock`, formerly `pbta.clock`), and so do the mount entries and tools a plugin registers (`lantern:tide`): the menus, the HUD and the tool chain refuse a bare id from a plugin. Migration `0003_plugin_ids` renames what tables, objects, preferences and props store, and readers no longer accept the old ids. Each browser converts the looks it remembers once, and that conversion will be removed in 0.7.0.

  - `PROTOCOL_VERSION` is 3. Open tabs of version 2 reload after the update.
  - Plugin manifests need `"manifestVersion": 2` (schema `manifest/v2.json`), and `protocol` lists 3 where a manifest declares it. A `dataPolicies` entry names a plugin kind as `<plugin>:<name>`. The server refuses `manifestVersion` 1. `@taflor/protocol` carries protocol 3 and manifest 2 only, and 0.4.x keeps protocol 2 and manifest 1.
  - The kind constants `TableObject.KIND_MARKER`, `KIND_PATH`, `KIND_DIE`, `KIND_MEASURE`, `KIND_GMINFO`, `KIND_AUDIO` and `KIND_VIDEO` hold the new kinds. A host that stores or compares kinds itself has to follow.
  - The id lists hosts read (`protocol.note_styles()`, `note_fonts()`, `note_inks()`, `fog_styles()`, `path_styles.path_styles()`, `table_settings.effect_kinds()` and the like) return the prefixed ids. Defaults are now `paths:solid`, `papers:sticky`, `dice-skins:light`, `fog-styles:plain`, `cloth-patterns:linen` and `trails:steps`.
  - `@taflor/testkit`: `mountPlugin` no longer takes `namespaced`, and `assertOwnNamespace` expects `<plugin>:<name>` from bundled plugins too.
- Sheet protocol v1 keeps its version and its messages, but a roll result it passes on to a sheet page is now protocol 3's `dice.rolled`, so a dice skin or effect in it is named `<plugin>:<name>`, for example `dice-skins:bone`. An effect that is switched off stays the core's `none`.
- The sandbox's battlemap (`static/table/sandbox/battlemap.svg` and `battlemap.jpg`) is by Sven
  Bröckling and licensed CC0 1.0 instead of GPL-3.0-or-later.
- taflor.org and the documentation say how to install the latest release: `pip install taflor-server`,
  on Python 3.14 with PostgreSQL, as a Django app in a host project. The roadmap moves on to M1.


## 0.4.1 (2026-12-06)

### Changed

- The demo table on taflor.org starts with a calmer scene: the battlemap with three heroes, one foe in
  sight, one measurement, one GM info pin and one die. The travel map is a saved view away, and
  everything else the table can do you add from the menu.

### Fixed

- 0.4.0 published nothing, although its notes said publishing starts with it: its release job failed at the first step, because the job image had no Node to run the actions, and 0.3.0's had failed the same way. 0.4.1 is the first release whose packages are published: `taflor-server` and `taflor-protocol` on PyPI, and `@taflor/protocol` on npm, which becomes public there once a maintainer approves the staged version. The CI checks and the changelog check had the same fault and run now.


## 0.4.0 (2026-12-06)

### Added

- Releases are published: from 0.4.0 on, the release job uploads `taflor-server` and `taflor-protocol` to PyPI and `@taflor/protocol` to npm (public once a maintainer approves the staged version), and makes a release on Forgejo with the release notes, the files and their sha256 sums. `@taflor/testkit` stays unpublished until the table client is a package of its own.

### Changed

- A table page starts its plugins with less work. The Appearance tab builds its frame, ping, trail and cursor tiles when it opens, and the inspector and battlemap panel fill their paper, font, ink, image frame and fog style pickers when they show. Before, each of them was rebuilt for every entry a plugin registered, for panels nobody had opened yet: 497 frame previews on each load of the dev page, now none. While a panel is open, a plugin that starts rebuilds it once, not once per entry.
- Breaking for plugin authors: a plugin may import another plugin only through that plugin's entry (`@plugin/<id>/<entry>`), no longer through its inner modules (SPEC §10.8). `@taflor/testkit`'s `mountPlugin` takes the option `bundle` to test a plugin from its bundle (SPEC §7.15).
- The plugin loader does less work when a table page starts. It writes the crash-loop key in the browser's session storage about 30 times per load instead of about 80, all plugins share one frozen copy of the host settings, and a plugin's views of the registries and the menus are made when it first uses them. The plugins' stylesheets go into the page in one step.
- The sandbox's music, "Yavonian Folk Music" by Frank Kröner (credited as "efka"), is licensed CC0 1.0
  and is part of the `taflor-server` wheel and sdist again (`static/table/sandbox/yavonian-folk-music.mp3`).
- The table page loads faster: a release of `taflor-server` ships each bundled code plugin pre-built as one ES module (`plugins/<id>/_bundle/`), and the server serves it instead of the plugin's source modules as long as it matches the plugin's files. Hosts install nothing new. The setting `TAFLOR_PLUGIN_BUNDLES` decides when bundles are used: `"auto"` (the default) when `DEBUG` is off, `"on"` always, `"off"` never. `manage.py check` warns with `taflor_server.W001`, naming the reason, when a plugin runs from its sources where bundles are allowed, as in a git install.
- The table page opens its connection while its plugins load, not after them. It acts on what the connection brings only once the plugins have started, in the order it came (SPEC §7.4).
- The website taflor.org is shorter and shows a screenshot of the demo table, labelled with the plugins
  that draw its parts. The site and the documentation have a dark mode: they follow the system's
  setting, and a button in the header switches it and remembers the choice in the browser.
- The website taflor.org shows the latest release, taken from this changelog, and what 0.3.0 brought.
  The documentation has a changelog page, generated from `CHANGELOG.md`.

### Fixed

- The website image builds again. Its Dockerfile copies the files the docs and the demo are built from:
  the bundled plugins, the hook catalogue, the manifest schema and the changelog. A website test now
  fails when the build reads a file the image leaves out.
- With `DEBUG` on, a plugin or core file edited right after a page render (in the same tick of the file system's clock, or with its
  old modification time kept) now gets a new URL on the next render, and a page looks at the files once per render.


## 0.3.0 (2026-12-06)

### Removed

- The table client no longer has PhaseSix's adventure and world pickers or the keep choice in the upload dialog, and it no longer reads their page config keys (`plot_url`, `plot_add_url`, `plot_foe_add_url`, `world_url`, `world_add_url`, `world_foes_url`, `keep_as_url`). Breaking for hosts: offer that content through `LibraryProvider` (§6.9, §8.6). The offline table no longer takes a demo plot, wiki or world foes.
- The wheel and the sdist no longer carry the stand-in host (`taflor_server.testing.standin`), a
  test-only Django app that 0.2.0 shipped by mistake. `taflor_server.testing.settings` installs it
  only when it is present, as in a checkout of the repository.

### Added

- A skin plugin can bring table skins from a data file: `skins` joins the registries that take data files. Every
  token a skin sets is one of the core's `--table-*` properties and must match its type exactly (`#rrggbb[aa]`
  colours, `R, G, B` triples, `px`/`rem`/`em` lengths, a font family list), so no skin value reaches the CSS as
  `url()`, a second declaration or markup.
- Bundled base plugins: `taflor_server/plugins/<id>/` with their manifests are read at start (a broken
  manifest, a missing requirement or a cycle stops it, naming the problem), ordered as SPEC §7.4 says and
  sent as `state.plugins`, all of them on for every game until game locks exist. Their files are static
  files under `table/plugins/<id>/`: a host adds `taflor_server.bundled.BundledPluginsFinder` to
  `STATICFILES_FINDERS`. None are bundled yet, so nothing changes for now.
- Client plugin hooks (`ctx.hooks`, SPEC §7.10): listeners, filters and providers with the catalogue of §7.10.2, published as `hooks.json` in `@taflor/protocol` with its schema `manifest/hooks/v1.json`. The table feeds the object, state, selection, access, camera and dice hooks, never during drags.
- Dice systems can send their own data with a roll: `RollResult.ext`, a JSON object keyed by the system's id (at most 4096 bytes), goes with `dice.rolled` and the roll's log entry and reaches the system plugin's `dice.classify` and the new `dice.summary` provider in a frozen copy of the roll. Players get `ext` null for a roll on a token hidden from them, live and in the history. `dice.summary` adds one line of plain text under the total on the tray's card and in the dice log, in the reader's language; a provider that throws shows nothing. `dice.classify` providers that throw no longer break the card.
- New core error code `csrf.failed` (403): a session-authenticated HTTP write whose CSRF token is missing or no longer valid. The standalone host answers a JSON request that fails the CSRF check with `{"error", "code": "csrf.failed"}` through its new `CSRF_FAILURE_VIEW` (`taflor_server.csrf.csrf_failure`), and a form with Django's HTML page as before. Other hosts keep their own view and MAY answer an HTML 403 without a code. The table client treats both as "reload the page" and says so, instead of "log in again".
- New standalone setting `TABLE_TRUSTED_PROXIES` (comma-separated addresses or networks): the reverse proxies whose `X-Forwarded-For` names the client. Name only the proxies' own addresses, never a network that clients sit in too; a bad entry stops the start. Per-client limits, so far the CSP report limit, use it through `taflor_server.client_ip`; without it the client is `REMOTE_ADDR`. The table page now sends `Cache-Control: private, no-store` (it holds the CSRF token, the page config and the CSP nonce), and the CSP report endpoint counts logged lines against its limits and strips C1 controls, Unicode line breaks and user info from what it logs.
- The documentation covers the plugin system of 0.3.0: writing and testing a plugin with `@taflor/testkit`,
  the registries, the hook catalogue, `ctx` and the experimental `@taflor/api` helpers, dice systems with
  `RollResult.ext`, `dice.classify` and `dice.summary`, and the list of bundled plugins, with example plugins
  that the tests run.
- The in-process Python conformance runner (`taflor_server.testing.conformance`) plays every scenario
  of `protocol/conformance/v2` against the real server as part of the server's test suite, and
  `taflor_protocol.scenarios()` loads the scenarios. It reads YAML: install
  `taflor-protocol[scenarios]`.
- The table has a generic library picker. Under "From the library" in the Add menu, the GM browses the host's libraries (one tab each, a search, folders with a way back) and adds their entries, hidden from the players by default. "Keep as …" in the inspector and the context menu keeps an object in a library. A library announces what it keeps as through the optional `LibraryProvider.keep_kinds`, which the page config passes on as `library[].keep` (`[{kind, label, objects?}]`). An entry of kind `folder` is opened, never added: the server refuses to add it. A malformed `keep_kinds` entry is left out and logged, so the table page still loads.
- The table messages `roll` (an expression through the game's dice system, for the sender or a source
  they own), `table.ext` (what a plugin keeps on the table, GM only) and `plugin.error` (a plugin's
  caught error, logged for the server), and `plugins`/`extensions` in `state`. Manifests and extension
  descriptors are checked strictly (`taflor_server.manifests`), with every unknown field named.
- The table page sends a Content Security Policy as `Content-Security-Policy-Report-Only` (SPEC §10.9), with a nonce per request on the import map, the module preloads and the entry script. Browsers report violations to the new endpoint `csp-report/`, which logs them, rate-limited per client and overall. New standalone settings: `TABLE_CSP`, `TABLE_STATIC_ORIGIN`, `TABLE_MEDIA_ORIGIN`, `TABLE_FRAMES_ORIGIN`. Nothing is blocked yet.
- The table page starts its plugins before the table: the loader registers each plugin's data first, then activates the plugins in lock order within 5 s, rolls back a plugin that fails and skips the plugins that require it, guards every call into plugin code with an error budget and `plugin.error` reports, and offers `?safe` to the GM. Plugins get a frozen `ctx` and may import `@taflor/api`; the import map names every plugin module `@plugin/<id>/<path>` with its integrity, and a plugin's URLs carry a hash over its files, so a changed file never meets a stale cache. The plugin id `core` is reserved.
- The testkit's `fakeStore` takes `registries` (a `mountPlugin`'s `registry`), so the rows of a test that mounts a kind plugin into its own registries get the plugin's kind instead of the fallback object.
- `@taflor/protocol` has a JavaScript conformance runner (`conformance.js`). It plays the scenarios
  against any target, and the table client's tests run it against `OfflineSync`.

### Changed

- A cold load of the table page takes longer than in 0.2.0, because many features now ship as bundled plugins with
  their own modules (172 → 255 JS modules): on the busy test scene about +120 ms (260 → 380 ms) with production-style
  static serving over HTTP/1.1. Idle, pan, drag, wheel and rolls stay within their budgets. Fewer,
  bundled modules per plugin are planned for 0.4.0.
- A plugin manifest of kind `skin` may no longer declare `entry`, `sheets`, `frames` or `csp`: a skin is CSS,
  fonts and data and runs no code. The server and the testkit refuse such a manifest, naming the field, and the
  table page refuses a `content` or `skin` plugin that names an entry without loading its code.
- Audio and video are the bundled plugin `media` now: their kinds (still `audio` and `video` on the wire), the players, the playback the game master shares, each user's own audio volume and the inspector's track volume moved out of the core into `plugins/media/`. The server keeps its own rules: audio and video still come only from uploads it checks for type, content and size. For plugin authors: a kind's offline rules may say what an upload of it makes (`upload`), and a plugin error report may name `attach`, `offline` or `dragHandle` as where it happened.
- Every refusal of the table page's JSON endpoints (uploads, the cloth, the roll log, portraits, token
  sources, props, dice and table preferences) is `{"error", "code"}` with a code of the protocol's set,
  as the library endpoints already were: `role.denied`/`role.viewer` (403), `object.unknown` (404),
  `capability.missing` (404, a table without roll log), `type.unknown` (405), `json.invalid` or
  `payload.invalid` (400), `payload.too_large` (413). On the socket, JSON that is not an object now gets
  `payload.invalid` instead of `json.invalid`, and a create-only field in `object.update` (such as
  `source`) gets `payload.invalid` instead of `role.denied`, from the server and from OfflineSync.
- GM info is the bundled plugin `gminfo` now: its kind (still `gminfo` on the wire), the pins, the card, the search (Ctrl/⌘+K), its menus and the conversion from and to notes moved out of the core into `plugins/gminfo/`. The server keeps its own rules for GM info, so players still never receive it. For plugin authors: a kind's manifest may say `carriedByMaps: {"keepsSize": true}`, a bundled kind's detach also runs when its plugin stops or fails, and the testkit's `fakeCamera` has real events.
- Placing a marker is part of the bundled `markers` plugin: its marker tool, the "Add" menu's "Marker…" and the empty table's "Place a marker here…" come with it, and its style picker keeps the table's keys off through the modal layers.
- Protocol 2 (breaking): every `error` carries a `code` from `protocol/v2/error.json` and echoes the
  `request` it answers; a hidden object and a missing one both answer `object.unknown`. The table is
  `{id, name, settings, ext}`: the settings moved under `settings`, `table.update` takes
  `{name?, settings?}` and refuses unknown keys, and there is no `master` key (a master table is one
  whose capabilities leave out `players`). The `presence` capability no longer gates the keepalive.
- Protocol v2, additive: `dice.rolled` now carries `at` (server time in ms). Every roll has one `roll_id`, shared by its `dice.rolled` and its roll log entry. **Host contract change:** `RollLog.record` gets the roll's log entry (`entry`) and stores it, and `RollLog.history` returns `{records: [entry, …], cursor}` newest first (SPEC §8.5, `protocol/v2/roll-log.json`). `api.broadcast_roll(..., record=True)` logs a roll from outside the table through the `RollLog`. A host that logs such a roll itself stores `api.roll_log_entry(message, token)`, which marks a hidden token's roll.
- The 13 cloth patterns are the bundled content plugin `cloth-patterns` (`server/taflor_server/plugins/cloth-patterns/`): the loader registers its `patterns.json` without code, each tile as the plugin's URL with its asset version. The client and `table_settings.pattern_keys()` read the `clothPatterns` registry. The sandbox, the preview, `dev.html` and the website demo load the bundled plugins too (`startOfflinePlugins`, `findBundledPlugins`).
- The 21 animated table effects are the bundled plugins `effects-weather`, `effects-magic`, `effects-water` and `effects-wonders`; the four sea effects stay in the core until the sea pack. `ocean_storm` is now `ocean-storm`: the old id is still read and becomes the new one on the next change. An effect whose plugin is missing shows as none and stays stored. The plugins import `@taflor/api`, so a host page that loads them needs the import map (`dev.html` and the website demo have one).
- The browser-only table (`OfflineSync`: the dev harness and the sandbox) now sends the v2 shapes. That covers `plugins`, `extensions` and `presence` in the state, a complete `me` and `looks`, and `meta`, `html` and `fog` on objects. It refuses a viewer's changes with `role.viewer` and rolls standard expressions (`NdS±M`) like the core does without a dice system, so the conformance scenario `dice/roll` now runs offline too. A scenario that binds a seat or object ref with `@=name` is now an error of the scenario in both conformance runners.
- The dice effects are the bundled plugin `dice-effects` (`server/taflor_server/plugins/dice-effects/`): it registers 16 effects in four groups of the `diceEffects` registry (`dice-light`, `dice-impact`, `dice-magic`, `dice-festive`), with their styles in its `effects.css`. The three seafaring effects stay core (`diceEffectsSea.js`, group `dice-seafaring`) until the sea-pack plugin takes them over. `DiceEffects.js` keeps the events and their colours and plays a registered effect, and nothing for "none" or an unknown name. The effect pickers list the same effects in the same groups as before. `dice.EFFECTS` on the server is "none", the plugin's manifest and the core's sea effects, with the same names as before. The offline pages and the website demo load the plugin too.
- The dice placed on the table are the bundled plugin `dice` (`server/taflor_server/plugins/dice/`): it registers the kind `die` under its bare name and, through the kind's `attach`, the dice bag, the dice keys (R and digits), "Set value…", the inspector's dice part, the context menu's "Roll" and "Set value…" and the pace of sets and rolls, with their CSS. The 3D dice, their models and skins stay core, and so does `readDie` (now in `diceModels.js`). Its manifest declares the server's rules for a die (`contributes.objectKinds.die` with a `dataSchema`), and a server test holds them to `protocol.die_data`. The core gains three generic hooks: an inspector part may be `players: true`, a kind's class may name its objects (`TableObject.fallbackName`), and `Table.addRefusalHandler` lets a part take a server refusal before its toast. `@taflor/api` `kinds` gains `dice` and more `ui` helpers, experimental like the rest of `kinds`.
- The dice skins are the bundled plugin `dice-skins` (`server/taflor_server/plugins/dice-skins/`): it registers 43 skins in seven families, each family a group of the `diceSkins` registry (`dice-classic` … `dice-tech`). The nine seafaring skins stay core (`diceSkinsSea.js`, group `dice-seafaring`) until the sea-pack plugin takes them over. `diceSkins.js` keeps drawing the faces for the dice models and draws an unknown skin as `light`. The skin pickers list the same skins in the same families as before. `dice.SKINS` on the server is the plugin's manifest plus the core's sea skins. The offline pages (`dev.html`, `dice.html`, `diceModels.html`, the website demo) load the plugin too.
- The fog styles and the note papers are bundled plugins. `fog-styles` (`server/taflor_server/plugins/fog-styles/`) registers ten of the twelve fog styles in the `fogStyles` registry; the seafaring `seachart` and `deepwater` stay core until the sea-pack plugin takes them over, and without the plugin the fog still hides the map with the core's plain fog. `papers` (`plugins/papers/`), the first skin plugin, brings eight papers, nine fonts and the six inks of text labels as data files with their stylesheet and fonts; the core keeps the text label and the seafaring papers `wanted` and `logbook` and font `pirate`. The four note fonts the table used to load from the PhaseSix theme (Playfair Display, Metamorphous, Noto Sans, Oxanium) are now bundled with the plugin, as Google Fonts latin subsets under the SIL OFL. A note or fog whose look is not registered shows the default. `protocol.FOG_STYLES`, `NOTE_STYLES`, `NOTE_FONTS` and `NOTE_INKS` are now the plugins' ids followed by the core's (`fog_styles()`, `note_styles()`, `note_fonts()`, `note_inks()`). The offline pages and the website demo load both plugins.
- The marker object kind joins the bundled plugin `markers` (`server/taflor_server/plugins/markers/`), which is now a client plugin with code: it registers the kind `marker` under its bare name and, through the kind's `attach`, the marker style picker, the markers the saved views popup lists and flies to, the context menu's marker entries ("Place a marker here…", "Change marker style", "Show in navigation", a player's "Delete") and the inspector's "Show in navigation", which now comes last among a marker's inspector fields. Offline pages (dev harness, sandbox, demo) now make and change markers as the server does: checked data, a position marker kept 64 px and upright, an effect's size within its bounds. Its manifest declares the server's rules for a marker (`contributes.objectKinds.marker` with a `dataSchema`), and a server test holds them to `protocol.marker_data`. Placing markers (`MarkerTool`) stays core for now; without the plugin there is no style picker and markers can't be placed. `@taflor/api` `kinds` gains `markers` (the style registry's reader and the marker art, which stay core), experimental like the rest of `kinds`.
- The marker styles (10 position markers, 11 area effects) are the bundled plugin `markers` (`server/taflor_server/plugins/markers/`): data and CSS, no code, of kind `skin` (SPEC §7.2: a skin may carry content data, catalogue entries without code). The loader registers its `styles.json` in the `markerStyles` registry; the core builds the art from those defs and keeps a frozen copy of each def and refuses any outside a strict shape (an SVG element and attribute whitelist: no scripts, links, `style` or event handlers). The server reads each style's group from the same file (`bundled.data`, `protocol.marker_styles()`). The sea markers (anchor, jolly roger, whirlpool, sea spray) stay core until sea-pack. An unknown style still shows the first style of its group.
- The measure object kind is the bundled plugin `measure` (`server/taflor_server/plugins/measure/`): the measure objects, their bar for shape, colour and a cone's opening, the size labels and the "Add" menu's entry, with their stylesheet. It is the first kind plugin on the core-only `attach(table)` hook. Measures keep their wire name `measure`, and the server keeps its rules for them; the plugin's manifest repeats them and a test checks both agree. In the "Add" menu, "Measurement" now comes after "Path". Without the plugin, measures show as unknown objects and the ruler doesn't offer to keep a line.
- The path object kind moves into the bundled plugin `paths`, beside its styles, motions and end markers. The plugin now brings the kind `path` under its bare name, its objects, its double click (edit mode, a node's type, a new node) and offline rules that check and complete a path's data like the server. Through the kind's `attach` it also adds the path bar with its style picker, "Edit nodes" in the context menu and the camera scale, with their CSS. Its manifest declares the server's rules for a path (`contributes.objectKinds.path` with a `dataSchema`), and a server test holds them to `protocol.path_data`. The core keeps the path data contract and geometry, the drawing engine and the pen tool, and its keys move into `PathTool.key`. `@taflor/api` `kinds` gains `path`, experimental like the rest of `kinds`; `kinds.dice` loses `onSkinsChange`, and the dice plugin follows the skins through its own `ctx.registry` instead. Without the plugin a path shows as the fallback object.
- The path styles, motions and end markers are the bundled plugin `paths` (`server/taflor_server/plugins/paths/`): 34 styles, 15 motions and 4 end markers register through `pathStyles`, `pathMotions` and `pathMarkers`, with their CSS. The core keeps the fallbacks (motions `none` and `own`, marker `none`) and the sea entries until sea-pack. A motion is now a def with `stamp` and `path` functions that the core plays. `@taflor/api` gains `paths.decor`, the stamp and decor helpers, experimental until plugin API 1.0. The path bar and its style picker follow the registries: a stored style, motion or marker that registers late is shown again. The server's lists (`path_styles`) come from the bundled plugins.
- The pen tool for paths moves into the bundled plugin `paths`, next to the path kind whose edit mode it also is. The plugin now draws new paths, places its tool in the input chain where the core had it, adds "Path" to the Add menu and hands the node grips of a path in edit mode to its tool. The node editing helpers move with it. A drawing now also ends when the user may no longer create paths, and edit mode when they may no longer change the path, not only when the table turns read-only. The tool chain gains two generic hooks, `doubleClick` (a double click or double tap, before the object under it has it) and `busy` (no paste of copied objects while true), and `@taflor/api` `kinds.path` gains `segments`, `cubicPoint` and `cloneNode`.
- The ping styles, the ghost cursor styles and the movement trails are the bundled plugins `pings`, `cursors` and `trails` (`server/taflor_server/plugins/`): `pings` registers 14 ping styles (beacon to feather) in the `pingStyles` registry, `cursors` 14 cursor styles (hand to eye) in `cursorStyles`, both with their styles in a stylesheet of their own; `trails` is a skin plugin, without code, whose `trails.json` brings 10 trails (footsteps to ghostly wisps) into `trails`, with their marks in `trails.css`. The core keeps the defaults (the ripple and the arrow), "none", the still ping of reduced motion and the seafaring styles (anchor, cannon shot and spyglass pings, cutlass, spyglass and hook cursors, the wake) until the sea-pack plugin takes them over. The ping markup helpers are `@taflor/api` `pings`, experimental. A style nothing registered shows as the default (ripple, arrow, footsteps) and its name stays stored; the Appearance tab shows it once its plugin registers. The pickers list the core's styles first. The styles look as before. `preferences.PING_STYLES`, `CURSOR_STYLES` and `TRAIL_STYLES` are the plugins' manifests and the core's, with the same names as before (the wake is listed last now). The offline pages and the website demo load all three plugins.
  A plugin's data file (`contributes.<registry>: {names, data}`) now fills only the registries whose defs the core checks and keeps inert: marker styles, note papers, fonts and inks, cloth patterns and trails. The server refuses a manifest, and the table a plugin, that gives a data file to any other registry, such as the cursor or ping styles, whose defs become markup.
- The procedural 3D props are the bundled plugin `props-basic` (`server/taflor_server/plugins/props-basic/`): the candle and the electric lamp register their three.js builders in the `props` registry, by the id a library prop names as `procedural`. The props layer asks the registry instead of a fixed list. A prop whose builder is missing or fails draws as a plain grey drum of its size, and the layer and the prop picker build it again once its builder registers. The server checks a prop's `procedural` against the bundled plugins' `props` (the model's choices are unchanged).
- The ruler tool is now part of the bundled `measure` plugin. Its HUD button and the key M work as before, and so does measuring. The button looks like the other icon buttons in the HUD: muted until it is pressed. When the grid fit of a map and the ruler are both on, Escape now ends the fit first. Without the plugin there is no ruler tool, but other people's rulers still show.
- The seafaring entries are the bundled plugin `sea-pack` (`server/taflor_server/plugins/sea-pack/`), on in every game: the table effects, image frames, fog styles, token frames, dice skins and effects, ping and cursor styles, the wake, the path styles, motions and anchor marker, the marker styles, the papers `wanted` and `logbook` and the font `pirate` (Pirata One). It is no base plugin, so their stored ids are now `sea-pack:<name>` (`porthole` becomes `sea-pack:porthole`, the old dice skin `scrimshaw` becomes `sea-pack:whalebone`). Migration `0002_sea_pack_ids` renames stored table settings, objects and preferences by object kind and JSON path, and it is reversible. The server and the table still accept the old bare ids and store the new ones, so old cached pages and preferences in the browser keep working. The entries keep their labels and the Performance switches of their catalogues.
- The table client follows protocol v2's table shape and error codes. It reads the table's settings from `table.settings`, sends `table.update` as `{patch: {name?, settings?}}`, and recognizes a master plot's table by the missing `players` capability instead of `table.master`. Breaking for hosts: a host's page configs for the sandbox and the preview pass the table in the same `{id, name, settings, ext}` shape, and a preview may pass `capabilities`. Errors are matched by their code. When an object is unknown (`object.unknown`), the client quietly drops its stale copy, and the offline table answers with the server's codes.
- The table client has no PhaseSix dice rules any more (exploding d6, criticals at 11 and 17, success counting, exploding offline initiative): the tray and the dice log show a roll as its dice system sent it, with exploded dice from the faces' `exploded` flags and crit, megacrit and fail from its `classes`, and the dice event "A 6" is now "A die explodes". The new bundled plugin `standard` is the dice system the dev harness, the sandbox and the website's demo roll with (`NdS±M`, initiative entered by hand); the sandbox's `config.roll` takes an `expression` instead of `dice` and `minimum`.
- The table client takes its host as `new Table(root, {sync, host, plugins})`. The flat options are gone: `players`, `gmUserIds`, `maxUploadMb`, the panel URLs, `myCharacters`, `dicePrefs`, `tablePrefs`, `diceLogUrl`, `role`, `locked`, `loginUrl` and `backUrl`. The `ClientHost` (`clientHost.js`) now has provider methods: `tokens.list()` and `tokens.portrait(id)`, `library.browse`, `add` and `keep`, `sheets.page(kind, id)`, `rolls.page(cursor)`, `props.list()`, the preferences' `load` and `save`, and `files.upload` and `files.setCloth`. These requests left `SyncClient`, which is the websocket transport only. A write on a read-only table is refused in the host before it goes out. `host.capabilities` follows `state.capabilities`. The sandbox, the preview, the dev harness and the website's demo build their host with `offlineClientHost(sync, options)`.
- The table page's config (`#table-config`) has one documented shape, `page-config/v1.json` in `@taflor/protocol`: `identity` (who the user is, the members, the GMs, the user's actors, the login and back links), `host` (the providers as URLs and initial values: tokens, library, sheets, rolls, props, prefs, files, theme, i18n) and the plugin lock. The client builds its `ClientHost` from it (`clientHost.js`). `TableHost.page_config()` now returns a fragment of that config with only `identity.backUrl`, `backLabel`, `myActors`, `me.locked`, `host.sheets` and `host.theme`; any other key is an `ImproperlyConfigured` error. The old flat keys are gone, and so is the raw host dict under `host`. A host's sheet URLs reach the client again, and providers the host lacks (token sources without token providers, the library for non-GMs, the roll log without `rolls`) are left out, so the table hides their features.
- The token frames and the image frames are the bundled plugins `token-frames` and `image-frames` (`server/taflor_server/plugins/`): `token-frames` registers 25 frames (vine to web) in the `tokenFrames` registry, `image-frames` 25 frames (wood to tape) in `imageFrames`, each with its styles in its `frames.css`. The core keeps classic, the seafaring frames (five of each) until the sea-pack plugin takes them over, and what draws them: `tokenLooks`, the freeze while the camera moves, the image frame layer and its thickness. The drawing helpers both share are `@taflor/api` `frames.token` and `frames.image`, experimental like `paths` and `kinds`. A frame nothing registered shows as classic on a token and as no frame on an image, and its name stays stored; the pickers show it once its plugin registers. The pickers list the core's frames first. The frames look as before. `preferences.TOKEN_FRAMES` and `protocol.image_frames()` are the plugins' manifests and the core's, with the same names as before; `protocol.IMAGE_FRAMES` still resolves to the same tuple. The offline pages and the website demo load both plugins.

### Fixed

- A bundled plugin's fonts are cache-busted: each `url()` in its stylesheets carries the file's own hash (`?v=`), which a server test checks, so a replaced font no longer keeps its cached URL.
- A dice effect now gets its colour as a parsed `#rrggbb`: the event's colour comes from the CSS custom property `--dice-<event>`, which a skin may set, and the effects write it into SVG markup, so a crafted value could have added an event handler to the page. Note font defs (`noteFonts`) carry only their label now: the unused `family` field is gone, the font itself stays the stylesheet's.
- A plugin's file paths stay inside its folder: `ctx.plugin.assetUrl` and the loader's labels, data files, styles and data fields (`ASSET_FIELDS`) refuse encoded dots and slashes (`%2e`, `%2f`, `%5c`), backslashes, `?`, `#` and anything the URL parser resolves outside the folder (`pluginFileUrl`).
- Library adds respect the table's capabilities (`capability.missing` for a die, path or GM info the
  table doesn't offer) and refuse files and images over the limits with `payload.too_large`. A server
  extension's registered object kind can be created.
- On the offline pages (the dev harness, the sandbox, the preview and the website demo), the bundled plugins' "Add" entries, HUD buttons, menus and tools now show on the table. They used to register out of the page's sight.
- On the pages without a server (dev harness, sandbox), the presence list holds the user, as the server's state does, instead of nobody, so the HUD shows their dot. Without a socket the list shows no latency, rather than "measuring…" forever.
- The Add menu shows "Dice", "GM info" and "Path" again instead of their raw label keys: the bundled plugins that add these entries through their kind's `attach` now pass the translated label, as `ui.addMenu.contribute` does for every plugin. The testkit's `mountPlugin` takes the page's `hooks`, so a test can mount a plugin and emit, apply and ask its hooks.
- The core's font in table.css (Pirata One) is cache-busted like the bundled plugins' fonts: its `url()` carries the file's own hash (`?v=`), and the server test that checks the plugins' stylesheets checks the core's CSS too.
- The dice log works with a v2 server: live rolls and history pages show each roll once, newest first, and a roll of the game's dice system is ranked by its `classes`. Before, the log failed to load the server's history and dropped every live roll.
- The dice tray and the dice log show a roll of the server's dice system as it was sent. A d20 showing 17 used to be drawn as three exploding d6 (6 + 6 + 5) and announced as a mega critical. Now exploded dice follow the `exploded` flags of their faces, and the card takes crit, megacrit and fail from the roll's `classes`.
- The offline table (`OfflineSync`) refuses invalid setting values with the server's texts and `payload.invalid` instead of ignoring them (conformance scenario `core/table-settings-invalid`). `ClientHost.library.keep` returns null when the host answers without an object. `hooks.json` marks the hooks the core doesn't call yet (`"called": false`). The testkit needs Node 22.15 and unmounts through `loader.stop`. A JSON `Accept` with `q=0` gets the HTML CSRF page. The dice log colours a roll's total by its rank and styles the crit tag. German: "versuche es dann erneut" throughout.
- The table page loads its plugins' code in parallel again: the loader imports every plugin's entry at once, alongside
  the data step, and still activates them one at a time in lock order; the page preloads each plugin's whole module
  graph, the core modules behind `@taflor/api` and the plugins' data files. On the busy scene the network rounds before
  the table's socket drop from 39-40 to 7.
- The website check builds from a copy of the files git tracks (`scripts/check.sh tracked-copy`), so a directory only one checkout has, such as an empty `static/table/fonts/`, can no longer make it pass.
- With `DEBUG` on (the dev server), a table page renders fast again: the plugins' files are read and hashed once per change, not once
  for each of the page's preload links.
- `plugin.error` reports are logged with the client's text escaped, so a newline in it can't forge a
  log line of its own.


## 0.2.0 (2026-12-05)

### Added

- A stand-in host for the tests (`taflor_server.testing.standin`, installed only by the test
  settings): a game platform's generic models and `StandInHost`, which the host-specific tests and
  the T24 perf seed run on.
- Library endpoints under the HTTP API (`api/v2/tables/<id>/library/<provider>/`, `add/`, `keep/`):
  the GM browses the host's `LibraryProvider`s, adds entries (placed where they cover nothing,
  files through the upload checks) and keeps table objects as library content. The page config
  lists the libraries (`library`, `library_url`).
- The server's texts (the table's labels, error messages, refusals and the admin) are available in German: `taflor_server` ships a German message catalogue.

### Changed

- Tables follow the capability catalogue: without `dice`, `fog`, `paths`, `gminfo`, `presence`,
  `cursors`, `combat` or `view-pull` the server refuses their messages with `capability.missing`,
  creates no objects of the kinds they gate and sends none of their messages.
- The server refuses object data keys without a data-key policy (`payload.invalid`). The core declares
  policies for its own kinds; plugins keep their data under `data.ext.<plugin id>`, and server
  extensions register policies for their keys. Objects of unavailable kinds are kept but refuse
  changes with `kind.unavailable`.
- User preferences (token frame, ping, cursor, trail, colour, dice skin and effects) are stored as
  namespaced keys in one `UserPrefs` model, per user and for the instance or a game; the two
  fixed-column preference models are gone. Hosts migrating data map their columns to the keys listed
  in SPEC §5.1.
- `taflor-server` now depends on `taflor-protocol` of the same version, the package with the protocol's
  JSON Schemas and catalogues, and installs it with jsonschema. Releases publish `taflor-protocol`
  first.


## 0.1.0 (2026-12-05)

### Removed

- PhaseSix's own table features left the core: sheet panels, adventure and wiki pickers, keep-as,
  master tables, preview, sandbox, brands, civic stars and the table list pages. A host provides
  them through `TableHost` (`docs/migration/apps-table.md`).

### Added

- One check script for development and CI (`scripts/check.sh`): ruff, the migration check, the
  import contract that keeps PhaseSix out of the core, REUSE licensing, and the server, client and
  website tests. CI on Forgejo Actions with a sign-off (DCO) check on pull requests.
- The table server and client, taken over from PhaseSix's virtual table with their history (cut
  point PhaseSix `5150f653`, `CUT_POINT.md`). Three assets of unknown source were left out and have
  stand-ins (`docs/assets.md`).
- The website taflor.org: the product page in English and German, the documentation site, imprint
  and privacy pages. The texts of the website and the documentation are licensed under CC BY 4.0.
- Versioned releases: one product version for all packages (`VERSION`), this changelog from
  fragments, a release job for tags of the form `X.Y.Z`, and `SECURITY.md`.

### Changed

- A core without PhaseSix: the standalone Django project (PostgreSQL only, configured from the
  environment, hypercorn), the `TableHost` interface with a default host, and a data model without
  links to PhaseSix's apps (`Game`, object sources as data, one new initial migration).
- Breaking: the table protocol is now version 2. Objects carry `source`, `owner` and `meta` instead
  of PhaseSix's ids, the state names the table's capabilities, and the host decides roles, token
  sources, data-key policies, rolls and props through `TableHost`; hosts get `api.broadcast_roll`,
  `api.show`, `api.people`, `api.tables_with_people` and `api.place_free`.

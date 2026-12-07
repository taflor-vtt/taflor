# Changelog

Notable changes to Taflor, newest first. Versions follow semantic versioning; the docs page
"Releases and versioning" (`docs/explanation/releases.md`) explains them. Each section is compiled
at the release from the fragments in `changes/`.

<!-- towncrier release notes start -->

## 0.10.0 (2026-12-07)

### Added

- The server takes the object kinds that bundled and installed plugins declare in `contributes.objectKinds` (SPEC §7.7), on the tables of a game that has the plugin on. It applies the kind's layer, sizes and default data, lets players create and change only what `playerFields` names, and checks `data` against the kind's `dataSchema` on every change. The install refuses a `dataSchema` outside the limits that "Object kinds" in the plugin how-to lists, such as `pattern` or a schema larger than 16 KB, and the server refuses data that would take too long to check (`payload.too_large`). An object whose plugin is off or gone stays on the table unchanged and can't be changed (`kind.unavailable`). The table documents a host serves still create only the core and bundled kinds.
- `taflor backup --keep N` deletes all but the N newest archives after writing the new one. An archive now always has a `media/` folder, an empty one while nobody has uploaded anything, so the restore's check and its unpacking of `media/` work for every archive.

### Fixed

- A review submitted twice installs the plugin once and the job stays "committed". Two commits into the same game no longer both pass the game's quota. When the next install starts, jobs whose server process died end as failed, and staging folders that no job holds are removed after a day.


## 0.9.0 (2026-12-07)

### Removed

- Hosts upgrading from 0.8: the core no longer draws PhaseSix's civic stars (`data.civic`) or status effect discs (`data.status_effects`) on tokens, nor the GM's two "Players see ..." switches for them, as announced with 0.8.0. `SourceEntry.role`, `role_display` and `tier` are gone too, and the token picker draws only `badges`. Breaking for hosts that relied on them: draw such details with token overlays in a plugin of your own, and send a foe's role and tier as badges. See "From 0.8 to 0.9" in Upgrading a host.

### Added

- A GM can install content packs and skins into their own game, where `plugins.gm_may_install` allows it. They live apart from the instance's plugins and from other games' installs, so the same id and version may exist in each. Only the game's members load them, and each game's installs together stay within `plugins.game_quota_mb` (100 MB by default). A game uses a plugin either from its own installs or from the instance's, not both, and the Games screen lists its own installs with "Remove". "Update all games" and "switch off everywhere" leave a game's own installs alone. A plugin the operator lists in `plugins.locked` gets no game-scoped copy either.
- A standalone instance reads the operator file `taflor.toml` in its data directory (or the path in `TAFLOR_CONFIG`). Its sections `[instance]`, `[auth]`, `[games]`, `[plugins]` and `[security]` set instance settings, which the setup wizard then shows as set by the operator. Env comes first, then the file, then what the wizard stored. `[setup] preset = "hosted"` selects the preset for hosting services (only bundled and catalogue plugins, no plugins with their own JavaScript, no plugin CSP origins). A file that doesn't parse, an unknown key or a value of the wrong type stops the start with the file and the line.
- A table takes the names its game's installed plugins contribute (table effects, cloth patterns, dice skins, frames, fog, notes, markers, paths, props), and a user's preferences take those of plugins installed for the whole instance. Dev links load from their folder with DEBUG on. Installed plugins' files are read at install and at start, not on the first table page.
- A token overlay's `label` is now read in the plugin's own labels (the `labels` files of its manifest) before the core's, as the registry reference describes, so the GM's "Players see ..." switch shows the plugin's translation. Plain text and the core's keys still work. The testkit gains a small DOM for Node (`Element`, `installDom()`) and `drawOverlays(token)`, so host and plugin authors can test their overlays without a browser.
- Each game has its own plugin lock: bundled plugins are on unless the game switches them off, and installed plugins load at the version the game pins. The table page, the state and the import map read it, and an installed plugin that no longer fits after an upgrade is left out with the reason, without changing the stored pins.
- Installed plugins are served at `plugins/<id>/<version>/` below the table URLs, cached as immutable, and a game's own plugins at `plugins/g/<game>/<id>/<version>/` for whoever may open that game's tables. A plugin's frame pages are served only at `plugin-frames/<id>/<version>/`, each with the sandbox of §10.8, so a frame runs its scripts in an origin of its own without the table's cookies. SVG files there carry a policy that runs no script when one is opened on its own. A dev link is served from its folder without caching, and only with `DEBUG` on.
- On a standalone table the game master finds the game's NPCs in the library "Characters" and can place one or several at once, numbered ("Goblin 1" to "Goblin 4"). A picture on the table can be kept as a new NPC, which gets its own copy of the picture, so deleting the picture from the table doesn't change the character. A new table starts with a token of each player character in the middle, clear of anything already there.
- Plugins install for real now (SPEC §10), through the services the management screens will share and through the command line:
  - `taflor plugin install` takes a folder, a `.zip` file, `owner/repo[@tag]` from GitHub, a manifest URL or `catalog:<id>[@version]`. It shows the review (tier, permissions, CSP origins, modules, size, hash and whether it is verified) and asks before installing. A module (T3) plugin also needs `--trust-code`.
  - `list`, `verify`, `update` (with `--game` or `--all-games` to move games to the new version, and `--confirm-growth` when it asks for more), `remove` (keeps the plugin's data unless `--delete-data`, which runs `taflor backup` first), `enable` and `disable` per game, and `link` for development (DEBUG only).
  - `taflor safe-mode on|off|status` runs every table with the bundled plugins only.
  - The instance keeps the two newest versions of each plugin and every version a game pins. Every action writes an audit row.
  - `plugins.preinstalled` is installed from the configured catalogues when `taflor serve` starts. A preconfigured host runs `manage.py taflor_plugins_preinstall`.
- Standalone games have character pages, linked from the game page. Players create their own characters, and the game master creates NPCs and decides who plays a character. Players never see the NPCs. Each character has a small sheet, which the table opens in its panel: health with -1 and +1, the condition, and the rolls "Initiative" and "1d20" plus the initiative bonus. The sheet's rolls are made on the server and show at every table of the game. An initiative roll is entered for the character's tokens in a combat that have none yet. Where the game rolls with real dice, the sheet leaves those rolls out. A change on the sheet reaches every token of the character, and the sheet in the panel follows changes made on the table.
- The data files of the seven registries that take one (`markerStyles`, `notePapers`, `noteFonts`, `noteInks`, `clothPatterns`, `trails` and `skins`) have JSON Schemas in `@taflor/protocol`, `content/v1/<registry>.json`, served at https://taflor.org/schemas/content/v1/. Installing a plugin checks its data files against them, and a malformed def is refused with a line that names the registry, the file, the entry and the field, such as "pin.motion in the markerStyles data 'styles.json': 'spin' is not one of ['bob', 'sway', 'breathe']". Before, only the table checked these defs, when it registered them.

  An install also refuses a plugin id, version or other manifest name that ends in a line break, which the server's check took before, and JSON files with `NaN`, `Infinity` or numbers too large to be finite, as the browser does.
- The docs have a new section, "Integrating Taflor": a walkthrough of a host, with the standalone server's characters app as the example. It covers each seam of the host interface with the app's code, from the host class and the token source to overlays, sheets, dice and libraries, and ends with a checklist for your own host.
- The documentation has a page for instance admins on installing plugins: the review screen, the four trust tiers, and what `required` and `locked` mean. The upgrade notes from 0.8 to 0.9 cover the enforced Content Security Policy and how to switch back, the game's plugin lock, `TABLE_PLUGINS` and its no-installs default, mounting the management pages, the two commands for a host's scheduler, and archived games.
- The first part of installing plugins (SPEC §10):
  - The models `PluginRecord`, one installed plugin version, and `AuditEntry`, the audit log, with migration `table.0004`. The admin shows both read-only.
  - The permission `table.manage_instance` for the instance role admin.
  - The install policy, set with `TABLE_PLUGINS`. A host that doesn't set it allows bundled plugins only, so it installs nothing and never a module plugin. The standalone server uses §10.10's standalone defaults.
  - The plugin storage `STORAGES["plugins"]`, by default `TABLE_DATA_DIR/plugins/`.

  Nothing can be installed yet: the steps behind `taflor_server.installs.services` follow in later 0.8.0 work.
- The management UI gets two more screens. Users lists every account with its roles for instance admins, who can end all of an account's sessions there and switch game accounts on or off. A game master sees the game accounts and open invites of the games they lead. Security sets where plugins may come from, which tiers may be installed, the catalogues, the plugins' CSP origins, the frames origin and safe mode. A setting the operator made in the environment or in `taflor.toml` shows as "set by the operator" and can't be changed there. Every login and every setting change writes an audit row.
- The management UI has a Games screen. An instance admin sees every game and a GM the games they lead. For each game it switches plugins on and off, pins their versions and shows what the lock left out and why. It also sets the skin of the game's tables, lists the key conflicts the tables reported, and archives or restores the game. Instance admins can move every game to a new plugin version with "update all games". GMs reach the screen from the table's settings dialog. A game's tables now wear the skin its GM chose there.
- The management UI has plugin screens (SPEC §10.5, §11.1):
  - **Plugins** lists every installed version with its tier, source, hash and the games that use it. A plugin's page updates or rolls back one game or all of them, switches the plugin off in every game, checks its source for an update and uninstalls one version or all of them, after showing the data that stays and offering to delete it after a backup.
  - **Install** browses the configured catalogues (search, kind, tier and whether a plugin fits this Taflor's API) and installs from a folder, a `.zip` file, GitHub or a manifest URL, each only where the policy allows it. The fetch runs in the background while the page waits.
  - The review shows the tier, the API range, `requires`, what the plugin contributes, its permissions with their reasons, the table capabilities it needs, its CSP origins, the module count, size, source and hash. An update shows what it asks for in addition and needs confirming. A code (T3) plugin needs "I trust this code".
  - GMs read the lists for their games and install content, and skins where `gm_may_install` allows it, into a game they lead. Only the instance admin installs from a folder on the server.
  - A version that was removed comes back only with the same files. A rebuilt plugin needs a new version number.
  - Why a plugin can't be installed is now told in the user's language. A data file a plugin brings may have 1 MB at most, and a refusal lists the first 50 reasons and counts the rest.
- The management pages at `/manage/` start with a dashboard for instance admins (versions, process model, health checks, safe mode, recent plugin errors) and the audit log, which a GM sees for the games they lead. They load no plugin and send a strict Content Security Policy, as the setup wizard now does too. The audit log keeps rows for 365 days: `taflor serve` deletes older ones at every start, and a host without `taflor serve` runs `taflor_audit_prune` itself.
- The origins a plugin names in its manifest's `csp` now join the Content Security Policy of the tables whose game enables it: `frame-src` from T2 and T3 plugins, `connect-src`, `img-src`, `media-src` and `font-src` from T3 plugins only. The install policy's `plugin_csp = "deny"` leaves them out.
- The standalone server brings its first host plugin, `standalone-characters`, with two token overlays for the characters app. A character's condition, such as "Poisoned", shows on the token's right edge, and the game master's switch "Players see condition" hides it from players. NPC tokens carry a small "NPC" mark above the head, which only the game master sees. The plugin is bundled like Taflor's own plugins, in the packages and in the image.
- With `EMAIL_URL` (`smtp://`, `smtps://` or `console://`) and its public address (`instance.public_url`), a standalone instance offers a password reset by mail for accounts of the instance. Game accounts still get a new password from their game master. The reset page answers the same for every address and sends the mail after the answer, and `taflor doctor --send-test-mail <address>` checks the mail server. Without `EMAIL_URL` the instance sends no mail and offers no reset.

### Changed

- A character's page in the table's panel now gets the `table-panel-refresh` message when the health or protection of a token of that character changes elsewhere, as foe and pet panels already do. A host whose character panel loads `panel_embed.js` sees the events named in its `[data-panel-refresh]` elements fire then, once for each token of the character that changed. PhaseSix's character panel gets these events too: a health card that listens for them reloads.
- Hosts upgrading from 0.8 (PhaseSix too): `table.Game` gets a nullable `archived_at` column (migration `0006`), and `taflor_server.api` gets `archive_game` and `restore_game`. A host may use them or ignore them, since nothing archives a game unless someone calls them. An archived game's table pages say only that it is archived (status 410, and only to someone the host lets in), its tables' requests and new sockets are refused, and its open sockets close. A host can offer "New game" on the Games screen through the new `DefaultHost.manage_create_game(request, name)` hook. Without it, the screen offers none. The page config gets `host.manage`, the GM's link to the game's page of the management screens, wherever the host mounts them with the namespace `manage`. The GM's plugin changes through the install services now ask the host's `led_game_ids`, and the services refuse every change of a plugin in `plugins.locked`: switching it on or off and moving its version, in one game or in all, on every screen and on the command line. Only the operator changes it, in the policy.
- Hosts upgrading from 0.8: a logged-in user's table socket now checks, at its regular membership recheck, that the session it came with still exists. After a logout elsewhere, or once an admin has ended the user's sessions, the table closes with "your session has ended" within seconds. Signed-cookie sessions and visitors without an account aren't checked. A host can register its own store for the Security screen (`taflor_server.manage.security.store`). Without one, every key of `TABLE_PLUGINS` shows as set in the host's settings.
- Standalone games roll with a small dice system of the standalone host, the example of the `DiceSystem` seam. It rolls the same standard rolls as before (`NdS`, `NdS±M`), with two changes every standalone game will see. A single d20 that shows 20 or 1 is marked as a critical or a failure in the dice tray and the dice log, also in games where a low roll is good (roll-under). And the combat tracker's "Roll initiative" rolls 1d20 for a token without an initiative of its own, where it used to ask for the value. A game that rolls real dice still enters initiative by hand.
- The 3D prop import in the admin connects to exactly the address it checked, so a DNS answer that changes between the check and the download can no longer point it at the server's own network. A download that takes longer than 90 seconds in all is stopped, however slowly the server sends. The import now ignores `HTTPS_PROXY` and the other proxy variables, because a proxy would resolve the name again (docs: Self-hosting, "Outgoing connections").
- The table page now enforces its Content Security Policy by default (`TABLE_CSP = "enforce"`, breaking): browsers block what the policy doesn't allow and still report it. A host that loads scripts, stylesheets, fonts or images from an origin the policy doesn't name, or that adds its own inline scripts to the page, should check its pages with `TABLE_CSP = "report-only"` before it upgrades, and can set that value to go back. Static files from another origin need no setting: the policy takes their origin from an absolute or scheme-relative `STATIC_URL`. Django's CSP middleware no longer adds the site's policy next to the table page's.

### Fixed

- The testkit's DOM keeps text: a string appended to an element becomes a text node that `textContent` reads, and `prepend` puts nodes first, so overlays that draw with `append("2")` look in `drawOverlays` as they do on the page.


## 0.8.0 (2026-12-07)

### Removed

- Taflor publishes nothing to npm from 0.8.0 on: `@taflor/protocol` and `@taflor/testkit` are private packages in the repository, the `@taflor` scope stays reserved with the versions published before, and milestone M4 decides again. The protocol package stays on PyPI (`taflor-protocol`), and a plugin author who works in JavaScript only runs Taflor from its container image (docs: Releases and versioning, "npm").
- The browser no longer converts the plugin ids from before 0.5.0 that it kept, as the 0.7.0 changelog announced. A look a browser remembered for a table under such ids, because it hasn't opened that table since, loses those ids. The next note or text label there keeps its remembered size, alignment and colour but gets the default paper, font and ink, and the next path the default style, end markers and motion, until the player picks them again. A movement trail the browser kept from the time it was a device setting is dropped, except "no trail", which still goes to the server once. Nothing stored on the server changes.

### Deprecated

- `SourceEntry.role`, `role_display` and `tier` are deprecated since 0.8.0 and go in a later release, announced in its changelog. Until then the picker draws them as before for an entry without `badges`.

### Added

- A container image for the standalone Taflor, with a `compose.yaml` that starts it next to PostgreSQL 18. The image migrates on start, serves with one hypercorn worker (more only with `REDIS_URL`, set by `TAFLOR_WORKERS`), serves its static files and uploads itself and answers `/healthz` with the state of the database, the data folder and the disk. The release job builds it as `lorebase.eu/sven/taflor`.
- A new instance starts with a setup wizard at `/setup/`, which every page leads to until it has finished: the setup token from the log, the checks of `taflor doctor`, the administrator account, the instance's name and address, the sign-in methods, the base plugins, the first game with its table, and an invite link. Finishing locks the wizard and deletes the token, `taflor setup reset` opens it again, and an environment variable now sets only the instance settings Taflor knows, each by its type (`TAFLOR_INSTANCE_NAME=2026` is the text "2026").
- A token source provider can answer a source's initiative only when the combat needs it: its optional `initiative(table, ref) -> InitiativeSpec | None` is asked when a token joins the combat or rolls initiative and its `SourceRecord.initiative` is None, never for a table's state. A provider whose initiative costs queries leaves it out of `resolve`, so a cold state resolves each source cheaply. Providers that fill `initiative` in `resolve` work as before.
- Plugins can draw on tokens: the core now draws the `tokenOverlays` registry's defs above a token's head or down its edges, and calls the `token.overlays` filter. A plugin's overlay for `civic` or `status_effects` replaces the core's civic stars or status effects, which leave the core once PhaseSix draws them itself.
- Since 0.8.0 the token picker draws the badges a host sends with each entry, `SourceEntry.badges` (`SourceBadge(label, title="", meter=None)`): text badges, and a meter drawn as rising bars that screen readers hear as the badge's title ("Tier 2 of 4"), or as "2 of 4" after its label without one. A badge the picker can't draw is left out, with a warning in the server's log. Hosts upgrading from 0.7: send a foe's role and tier as badges (docs/how-to/upgrading.md).
- The console script `taflor` runs a standalone instance: `serve`, `migrate`, `createadmin`, `setup reset`, `doctor` and `backup` (the database and the uploads in one archive under `/data/backups/`), and `manage` for any other Django command. While setup is open, `taflor serve` prints a one-time setup token and writes it to `/data/setup-token`. The image's entrypoint runs `taflor`, so `docker compose exec taflor taflor doctor` checks a running instance.
- The docs explain how to run a standalone instance: the how-to "Self-hosting" (Docker Compose, the `.env`, a reverse proxy with `TABLE_BEHIND_PROXY`, health, backup and restore, upgrading) and the reference "Standalone image" (every environment variable, the entrypoint, `/healthz` and the instance settings with their `TAFLOR_` variables).
- The game master's "Players see …" switches now come from the token overlays: a plugin overlay that names a GM switch (`hiddenBy`) gets one in the inspector and the context menu. Each switch's hint says that players are kept from the data only where the host's data policy uses the switch. The context menu now offers the switches on every token with the data, as the inspector did, not only on characters.
- The protocol's JSON Schemas are served at their `$id`, `https://taflor.org/schemas/<path>.json`, with open CORS, so editors and validators can fetch them. A plugin manifest that starts with `"$schema": "https://taflor.org/schemas/manifest/v2.json"` gets completion and checks in editors that read JSON Schemas (docs: Writing a plugin, "The manifest").
- The standalone server has pages for games. The home page lists your games, and any instance user may start a new one, which they then lead. A game's page lists its tables and members. Its game masters add tables and remove members, and a game always keeps one game master. Roles at a table now come from game membership (`StandaloneHost`, the standalone default `TABLE_HOST`), and a game with public viewing lets anyone watch. An instance admin leads only the games they belong to. Games from before this release get every superuser as their game master, so no table is locked out.
- The tutorial "Your first table" goes from nothing to a played table on your own computer: start the image, run the setup wizard, invite two players (one with a game account, one with an account of the instance), and move, roll and hide things on the table together. "Self-hosting" now backs up with `taflor backup`, shows how to copy the archive off the machine, prune old archives and restore it into an empty database, and lists the commands of `taflor`.

### Fixed

- A connected game master's role is now checked again while they play, like everyone else's (SPEC §4.3, which makes no exception for game masters). Before, a game master who lost access, for example a co-GM removed from the game, kept full control over their open table until they closed it. Now the socket closes within 10 seconds: with 4403 when access ended, or with an ordinary close when the role changed, so the client reconnects with the new role. This holds for every host. `TableHost.recheck_role` is now also asked for game masters, at most every 10 seconds per socket.
- A connected user whose role changed but who keeps access (a player who may still view, a game master who is a player now, a player who became a game master) no longer gets the error "not a member of this table" before the socket closes. Only a user who lost access gets it, with the 4403 close. Before, the client could show that error for a moment before it reconnected with the new role.


## 0.7.1 (2026-12-07)

### Added

- Since 0.7.1 `api.set_initiative(..., keep_existing=True)` sets a combatant's initiative only when it has none yet and says whether it did, as the table's own rolls keep the first value, so a sheet's re-roll can't replace it. `api.initiative_of(table, object_id)` reads a token's initiative in the combat.
- Since 0.7.1 a token source provider can build a token's starting data only when the token is created or copied, with the optional `TokenSourceProvider.initial_data(table, ref)`, so a table's state no longer pays for costly `SourceRecord.data` on every cold resolve. The record cache's lifetime is the new setting `TABLE_SOURCE_CACHE_SECONDS` (default 300).

### Fixed

- A broadcast reads an object's controllers once for the GM's and the players' shape instead of once per shape, and `api.sync_source` reads them for all the source's tokens in one query instead of two per token.
- The table asks the host's `extend_object` only for the role it shapes an object for and caches each role's answer separately, so a cold state costs one `extend_object` call per object instead of two. `api.shape_objects` reads the controllers of objects that weren't prefetched in one query.
- Two quick initiative rolls for the same combatant could both be stored, so the second replaced the first. The check for an existing roll now runs under the combat's lock: the second roll still shows in the dice tray but is no longer stored. A game master's entered value still replaces a rolled one.


## 0.7.0 (2026-12-06)

### Added

- A host can put tokens into a table's combat tracker, for example a sheet that sends a pet into combat. `api.add_combatant(table, object_id, initiative=None)`, `api.set_initiative(table, object_id, value)` and `api.remove_combatant(table, object_id)` change the same combat as the game master's tracker, with one broadcast per change and hidden tokens kept from the players.
- A library may say what it kept of a table's objects with the optional `LibraryProvider.kept(table, object_ids)`. The core asks it once when it builds the game master's table page and passes the answer on in the page config as the library's `kept`, so the inspector shows "Kept as" after a reload too. Players and viewers get none of it, and a library without the method works as before. A successful keep now links to what the library kept at once.
- Hosts upgrading from 0.6: a table skin's `defaults` now apply. Its token frame goes on the tokens of members who chose no frame, and its cloth pattern shows on a table whose pattern was never set. A choice made on purpose wins, `classic` or the default pattern too, and switching skins changes only what nobody chose. `defaults` name a frame or pattern by its full id (`token-frames:rivets`), and a bare id that matches nothing gets a console warning. To tell chosen from unset, the server sends `looks.frames_unset` and `settings.unset`, both optional additions to protocol v3. A pattern change now stores only the keys it names. A table whose pattern was changed before 0.7.0 stored every key, so it keeps its pattern under any skin.
- `api.create_objects(table, specs, *, user=None)` creates many objects at once, all or nothing, for example a campaign table's tokens. Each spec gets the checks of `api.create_object`, a spec that is refused raises a `ProtocolError` with the spec's `index` (also for a spec that isn't a mapping), and the number of queries doesn't grow with the number of objects. `api.sync_source` writes the tokens it changes with one `UPDATE`, however many tables link the source.

### Changed

- Each browser's one-time conversion of the looks it remembers to the plugin ids of 0.5.0 (`crystal` to `token-frames:crystal`) stays until 0.8.0, not 0.7.0 as the 0.5.0 changelog announced. Tables that switched from PhaseSix's own table app only now still find the old ids in their players' browsers.

### Fixed

- A library entry's `label` loses its surrounding spaces, and a label that is blank after that is left out, so the picker shows the entry's kind instead.
- An upload's `data` keeps to the data-key policies as a game master's patch does: a key without a policy is refused and a key only the server writes is dropped. The kind's own data, such as a map's grid, is not checked, and `api.create_file_object` still writes a host's data as it comes.


## 0.6.0 (2026-12-06)

### Added

- A host can ship its own table plugins (a system plugin, skins, panels): the setting `TABLE_HOST_PLUGIN_DIRS` lists their directories, and the server runs them as bundled plugins next to Taflor's, served, bundled (`bundle-plugins.mjs --plugins <directory>`) and on for every table. A host plugin with the id of one of Taflor's, or of another host plugin, stops the server at start.
- A host's own file creators for `api.docs` are a public contract. `api.docs` exports `FileCreator`, `ImageCreator`, `MapCreator`, `MediaCreator`, `AudioCreator` and `VideoCreator`, and the API reference says what a subclass registered with `register_creator(..., replace=True)` may set and override (`fields`, `required`, `clean`, `prepare`, `box_size`, `data`). The helpers `api.docs.grid_under` and `api.docs.spot` say which map grid and which table point a position lands on, and `api.docs.table_props(table)` lists the props a table offers (identifier and localised name), the same ones the prop creator accepts.
- A visitor who may not open a table gets the host's way back: `TableHost.denied_links(request, table)` gives a `backUrl` and `backLabel` that the access dialog offers, and a `backUrl` without a label reads "Back". The core asks the host for nothing else on that page, neither `page_config` nor `page_head`, so a denied visitor sees no table name, game data or other host data.
- An upload can be kept as library content in the same step. The upload dialog offers "Keep in <library>" with the kinds that library keeps pictures as, and the upload, with `keep_library` and `keep_as`, keeps the picture in the transaction that creates it. Keeping an object that a library kept before answers 409 `keep.already` with what was kept, and the table names it with a link. A library's `keep_as` refuses with a reason by raising `api.KeepRefused`, and `api.AlreadyKept` for an object it kept before.
- Games can roll with real dice: `Game.settings["manual_rolls"]` is `none`, `initiative` or `all`. A host that keeps this setting itself answers it through `TableHost.manual_rolls`, and a dice system can raise it. With `initiative` or `all` the server rolls no initiative and the table asks for every result. With `all` a `roll` is refused with the new error code `roll.manual`. `InitiativeSpec.manual` has one combatant's result entered by hand, and "Roll for all NPCs" now asks for the combatants without a way to roll instead of skipping them.
- Hosts can serve tables and their objects as Markdown documents through `api.docs`: a table with its settings and objects, its object list and each object, which the game master reads, writes and deletes, for example over MCP. Hosts and server extensions add their own kinds, creators and documents through its registries, and their own frontmatter through a `DocHost`.
- Hosts shape more of the table page. `TableHost.page_head` adds stylesheets and icons to its head, and `table_page_redirect` sends the core's address of a table elsewhere, for example a master table to the host's own page. The page config's `identity.links` puts links such as "Preview" beside the way back, and `TableDetailView.as_view(table_kwarg=..., host_redirect=False)` serves the page at an address of the host's own.
- Hosts upgrading from 0.5: `SourceRecord.reveals_fog` lets a host say that tokens of a player's source explore nothing, for example pets or vehicles. It is true by default, so every owned source reveals as before. Tokens with it off are still never fogged.
- Hosts upgrading from 0.5: `api.update_game(game, *, name=None, public_view=None)` renames a game or opens its tables to viewers, and viewers of a table that is no longer public lose it at their next heartbeat. `api.GAME_NAME_MAX_LENGTH` (128) is the longest game name. A host hands a token to players with `api.update_object(table, pk, {"controlled_by": [...]})`, and the fog follows. `created_at`, `modified_at` and `TableObject.created_by` are stable read fields. A token whose source or owners change through `repoint_sources`, `source_removed` or `object_changed` goes into or out of the fog at once, so a host calls `object_changed` for every token of a record whose owners changed. The api functions take the table's lock before an object's, as the socket does. A host transaction that changes several tables locks them first with `api.table_lock`, lowest pk first, or two such transactions can deadlock.
- Hosts upgrading from 0.5: `taflor_server.api` builds the config of pages without a socket, so a host needs no private module for them. `offline_config` gives a sandbox's labels, plugins, props, preferences and skin. `preview_config` gives a whole preview with the table as its game master receives it, hidden objects and GM info included, so the host shows it only to someone who may see that. Its `looks` leave out the table's other game masters. Both pass the host's skin (`theme.skin`), checked as for the table page, and the preview and sandbox scripts apply it. Also new: `repoint_sources` moves tokens to another source, `user_at_any_table` says whether a user has one of the tables open, and `broadcast_roll` takes `batch` and `initiative`, which a recorded roll keeps in its log entry.
- Hosts upgrading from 0.5: `taflor_server.api` now exports the table operations a host needs, so it no longer has to import `taflor_server.operations` or `models`. They are `create_table`, `update_table`, `get_object`, `create_object`, `create_file_object`, `update_object`, `change_die`, `delete_object`, `reset_fog`, `remove_battlemap` and `keep_from_table`, with `require_gm`, `max_upload_bytes`, `ProtocolError` and `UploadError`. The helpers `create_game`, `tables`, `source_of`, `objects_with_source` and the `KIND_*` constants replace a host's own model queries. Like the socket, `create_object` refuses a kind the table doesn't offer (`capability.missing`), and `keep_from_table` refuses an object of another table. `create_object` and `update_object` act as the server for the data-key policies, so a host writes keys with `writable_by="server"` (a foe's spent protection) through them, while patches from clients, the game master's included, can't. The new reference page "Server API" lists them with the model fields a host may read.
- Hosts upgrading from 0.5: a library entry from `LibraryProvider.browse` may name its `icon` (one of `host.LIBRARY_ICONS`: image, text, foe, map, handout, location, folder, note, token, generic) and a `label`, the text the GM reads for its kind. `kind` stays a machine word. Without an icon the picker guesses it from English words in `kind`, so a host that sent translated kinds keeps `kind` in English and sends the translation as `label`, or names the `icon`. The picker then shows the right icons and words in every language.
- Hosts upgrading from 0.5: the host interface is stable. `TableHost` and its defaults, the token source and library providers, `DiceSystem`, `RollLog`, page config v1 and the host settings are stable since 0.5, and every name in `taflor_server.api` since 0.6.0. They change only through announced, versioned breaks. The new reference page "Host interface" gives the contract of each part, and the new how-to "Upgrading a host" says what to check when moving from 0.5 to 0.6. `SheetProvider` is not part of it, because sheets go through the page config's `host.sheets`.
- Hosts upgrading from 0.5: the table page now applies the skin its host names in the page config (`host.theme.skin`), which it ignored before. It sets the skin's colours, sizes and heading font, loads its stylesheet and puts a `data-skin` attribute on the table for the skin's own CSS. The fog of war takes the skin's colours as soon as the skin applies. A skin whose plugin stops is taken off again, and an unknown skin keeps the table's own look. The skin's default token frame and cloth pattern are not applied yet.
- The GM chooses how many tokens a library entry with a count places, from 1 to 99, for example a scene's foes. The tokens are numbered after the ones of the same source already on the table ("Ghoul 4", "Ghoul 5"). Library tokens now snap to the grid cell they are dropped on and fill the free cells around it, instead of keeping 80 pixels apart.
- The new how-to "Preview and sandbox pages" describes the host's templates for both: `#table-root` and `#table-config`, the stylesheets and scripts, the spoiler switch and hint and the roll button. The `harbour-skin` example's stylesheet selects `.table-root[data-skin="harbour-skin--harbour"]`, as the plugin guide asks.
- The packages name the public repository in their metadata: `[project.urls]` of `taflor-server` and `taflor-protocol`, and `homepage`, `repository` and `bugs` of `@taflor/protocol`. Issues and changes go to https://lorebase.eu/taflor/taflor, and https://github.com/taflor-vtt/taflor is a read-only mirror.
- `api.MAX_IMAGE_SIDE` and `api.DEFAULT_SIZES` give the boxes that new images and media players get, for a host's upload form.
- `api.broadcast_game_roll(game, result, ...)` shows one roll from outside the tables, a character sheet's, say, at every table of a game or at some of them. It sends one message with one `roll_id`, so the roll is logged once. A hidden token's roller stays hidden from the players of every table that shows no visible token of it. With `tokens={table id: object id}` a roll from a token's panel lands on that token at its table and not on the first token of the same source.
- `api.objects_with_sources(provider, kind=None, ids=None, *, games=None, tables=None)` finds the tokens of many sources at once, such as a game's foe tokens or the tokens of a set of ids, without a host reading how sources are stored. With `kind` and `ids` the database answers it from its index of sources.
- `api.sync_source` takes `keys` (it writes only those, but always fills in a key a token lacks), `for_table(table, values)` (each table's own values) and `dry_run`. The new signal `api.objects_duplicated` hands a host each duplicated object with its original, so the host can copy its links to the copy.

### Changed

- Hosts upgrading from 0.5: a roll for a source now shows in the colour of the source's player (`color_user_id`), not of whoever rolled, and a source without exactly one player (an NPC, a foe) shows none. Players get no colour for a token hidden from them. An initiative roll's log entry has `initiative: true`, so a `RollLog` can tell it, and its description is the new `InitiativeSpec.label`.
- Hosts upgrading from 0.5: the GM's token picker lists the sources under the host's kinds and their labels, offers the chosen kind's filters and leaves the search, kind and filters to `TokenSourceProvider.list`, which has to apply them now. The picker no longer narrows the list itself. With a kind, only the providers that list it are asked, so a kind that no provider lists gives no sources. A line shows the source's type, its role and tier as badges and its health, from the new `SourceEntry` fields `type`, `role`, `role_display`, `tier` and `health`, which `/sources/` returns.
- Hosts upgrading from 0.5: the page config's `identity.backUrl`, the URLs of `identity.links` and the `href` of `page_head` must be paths or http(s) URLs. Another scheme, such as `javascript:` or `data:`, raises `ImproperlyConfigured`.
- The inspector shows an object a library has kept as "Kept as …" with a link to it, instead of offering to keep it again. The table learns this when the GM keeps the object, when an upload keeps it, or when the library refuses to keep it a second time.
- The prop library's admin edits a prop's names in one field per language of the site instead of raw JSON, and its list links the import page.
- The table documents (`api.docs`) take the names of the tokens' sources from the records the table's clients get: one `TokenSourceProvider.resolve` per source, cached until the host syncs or removes the source, instead of one per token and read.

### Fixed

- A token placed by a click in the token picker no longer lands on top of a token that already stands in the middle of the view. It takes the nearest free cell of the battlemap there, or without a grid the nearest free spot one token apart.
- Hosts upgrading from 0.5: a deleted table takes its cloth image along and a deleted object its file, also when they go with their game, in a cascade or in the admin. Until now only an object deleted on its own removed its file. A host that removed these files itself can drop that code.
- Hosts upgrading from 0.5: a host no longer has to set `TABLE_MAX_UPLOAD_MB`, `TABLE_MAX_IMAGE_PX`, `TABLE_MAX_IMAGE_PIXELS`, `TABLE_PROP_MAX_MB`, `POLY_PIZZA_API_KEY` or `SKETCHFAB_API_TOKEN`. Without them, uploads and the prop import used to fail with an `AttributeError`. Now they use the defaults that the host interface's settings list: 50 MiB, 4096 px, 64 million pixels, 30 MiB, and no keys, which switches those sites off. The four limits are stable since 0.6.0, and the prop import's keys are not. `TABLE_PROP_IMPORT_EXTRA_HOSTS` has to be a list or tuple of host names: a single text raises `ImproperlyConfigured` at the import.
- Hosts upgrading from 0.5: players control the tokens of the sources they own in the browser too, as SPEC §5.4 and the server have it. They move, roll for and enter the initiative of a character the GM placed from the picker without being ticked as its controller. "Roll for all NPCs" (`combat.roll` with `who: "npcs"`) leaves every token a player controls or owns to that player, so with real dice it no longer asks the GM for a player's character. A token with a controller but no owned source is no longer rolled as an NPC either. A player who enters initiative by hand gets one field for it, in the initiative prompt while it shows the token, else under the tracker's card. Offline tables and the sandbox follow the same rules.
- Hosts upgrading from 0.5: the game master can show a token source without a picture, and the showcase then shows a card with the first letter of its name. For a showcase the core asks `TokenSourceProvider.image` for 1600 px instead of 1024, and the URL it returns for the GM goes to everyone at the table.
- The sandbox and other offline tables keep the explored fog of war their scene comes with. Objects on explored ground are no longer badged "In fog of war", and a sandbox player sees them.
- The stand-in host no longer fails with a server error on a non-ASCII digit such as "²" or an overlong number in a picker filter, a source id, a library path or a roll log cursor.
- The table documents (`api.docs`) write object and table names on one line, so a name with line breaks can't add headings or entries to the game master's documents. A name ending in a backslash keeps its link.
- The table page links `masterlock.css`, so a table that opens locked shows its lock card and pill with their styles again.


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

# Changelog

Notable changes to Taflor, newest first. Versions follow semantic versioning, and the docs page
"Versioning" (`docs/integrating/versioning.md`) explains them. Each section is compiled at the
release from the fragments in `changes/`.

<!-- towncrier release notes start -->

## 1.14.0 (2027-01-01)

### Added

- The upload dialog has *Hide from players*. Players get neither the new object nor its file until the
  game master shows it. The upload endpoint takes the field `hidden` for it. The dialog only opens
  where a library of the table can keep content (`keep_kinds`), as on the standalone server. Other
  hosts can add a hidden file with `api.create_file_object(..., hidden=True)`.

### Changed

- The check of an uploaded or imported WebP no longer reads the whole file into memory if the image is stored unchanged. For a map of 130 MB that took about 260 MB for a moment.


## 1.13.0 (2027-01-01)

### Added

- The distance per cell of a battlemap and of the table's grid defaults can be in kilometres and miles, next to metres and feet. The ruler and measurements show distances in the new units. Hosts upgrading from 1.12: code that reads a grid's `unit` has to know `km` and `mi`.


## 1.12.0 (2027-01-01)

### Added

- An update or a rollback of a plugin that would show players data only the game master saw so far names the keys and has to be confirmed, on the management screens and with `--confirm-growth` in `taflor plugin update`.
- The testkit's `playerData(manifest, object)` gives an object's data as a player gets it, so a plugin's tests can check its `dataPolicies`.

### Changed

- A plugin's part of an object's data (`data.ext.<plugin id>`) has to be a JSON object. The server took any JSON value before and now refuses a new one that is none with `payload.invalid`. Values that are already stored stay, and the objects that have them can still be changed, copied and imported.
- Hosts upgrading from 1.11: the server applies a plugin's `dataPolicies`. Players no longer receive a key with `"visible_to": "gm"`, or one whose `hidden_by` switch is on. Writes a policy doesn't allow are ignored without an error, and a player's write no longer removes keys the player can't see. What a plugin keeps on objects in `data.ext` goes to the game master alone while the game doesn't load the plugin. The plugin API is 1.3.0, so a plugin that relies on its policies asks for `"api": "^1.3"`.
- The install refuses `dataPolicies` the server can't apply: a dot in `key` or `hidden_by`, and a `when` field other than `source.provider` and `source.kind`. Installed versions keep working. A key whose `when` can't be read stays with the game master.


## 1.11.1 (2027-01-01)

### Fixed

- A plugin can keep its part in `data.ext` of an object of any kind. The server refused it on GM info, markers, dice, measurements, paths and props. Converting between notes and GM info keeps it now as well.


## 1.11.0 (2027-01-01)

### Added

- Plugins can keep a value on the table with `ctx.table`: the game master sets it, the server stores it, and every client's copy of the plugin hears of the change. The plugin API is 1.2.0. Players receive the value too, so it is no place for secrets.
- Plugins can read the objects on the table with `ctx.objects`, create, change and delete them, and hear of changes. The server checks every write like a change by the user, and the plugin's manifest has to ask for `objects.write`. It is part of plugin API 1.2.0. In protocol 3, `object.update` and `object.delete` take an optional `request`, which the sender's copy of the answer carries.

### Fixed

- An object or a plugin's table value whose text holds a NUL character or half a surrogate pair is refused with `payload.invalid`. Before, the database refused it, and the server logged a traceback and answered `internal.error`.
- The documentation now says that the server doesn't apply a plugin manifest's `dataPolicies` yet. They are checked at the install only, so everything a plugin keeps in `data.ext` of an object goes to every player who sees the object. Secrets belong in a hidden object.
- The example plugin `map-places` is 0.1.1. When a map gets the name of another map the plugin knows, it
  shows that map's places instead of the old ones.


## 1.10.0 (2027-01-01)

### Added

- Plugins can draw on images and battlemaps, above the picture and below its grid and fog of war, and
  mark places there that everyone at the table can click. This is `ctx.ui.imageOverlay` in plugin API
  1.1.0, and the new example plugin `map-places` shows how it works.
- The environment variable `TABLE_MAX_UPLOAD_MB` sets the largest file a table of the standalone server
  takes (50 MB by default). The docs say what to check for large files.
- The game master can replace the file of an image or battlemap with a new version (*Replace file…* in
  its context menu). Position, grid, fog and the explored area stay. Hosts do the same with
  `api.replace_file`, and the server API is now 1.4.0.
- The standalone server answers requests for a part of an uploaded file (`Range`, with `If-Range` and
  `ETag`), so a browser can jump within a video and a plugin can load a piece of a large map.

### Changed

- The docs now promise that an image within the limits and without a rotation in its EXIF or XMP data is
  stored byte for byte, also when it is duplicated and when its game is exported and imported. An
  invalid orientation no longer makes Taflor re-encode the image.

### Fixed

- An uploaded or duplicated file is no longer deleted when the server fails right after saving the object,
  for example because Redis can't be reached. The object used to stay on the table without its file.
- Duplicating an object no longer reads its whole file into the server's memory.
- The example system pbta-system 1.1.1 has the new `taflor-sheet.js`, so its sheet waits up to 150 seconds for the answer to a roll.


## 1.9.0 (2026-12-22)

### Changed

- Taflor sends the text files of installed plugins compressed with gzip, and so does the standalone
  server with its own static files. A system's sheet with 1,290 kB of files now needs 417 kB. Each file
  is compressed once. Pages and API answers stay uncompressed.

### Fixed

- A system's sheet waits up to 150 seconds for the answer to a roll, not 15. On a slow computer the first
  3D dice could hold up the table for longer, and the sheet then reported no answer although the dice had
  fallen. Plugin authors get this with the new `taflor-sheet.js`, which they copy into their plugin.
- The heading of an open sheet follows the document's name. A new character's stayed "Character (new)"
  after the character had got its name, until the sheet was opened again.
- The table notices a connection that died without being closed, for example after a router went away, a
  radio link broke or a laptop slept. It used to go on showing itself as connected. Now it asks the server
  for a sign of life and connects again when nothing has come for about 20 seconds.


## 1.8.0 (2026-12-17)

### Added

- A system's sheet can read the files of the content plugins made for its system that the game has
  switched on, also those installed into one game only. The sheet protocol v1 has `hello.caps`,
  `hello.content` and the request `content.get`, the page config marks these plugins with `content`, and
  `taflor-sheet.js` has `sheet.content` and `sheet.getContent(plugin, path)`. The testkit's new
  `fakeSheetTable` runs a sheet page against the table's side of the protocol.
- A system's sheet now follows its documents: the table sends `refresh` for every change of the sheet's
  own document, the ones embedded in it and its plugin's state documents, also when the sheet was opened
  from the *Characters* drawer, and after a lost connection. The sheet's own changes bring no `refresh`,
  except those that change the token it was opened for. Until now only a change of the token's data did.
- The sheets of a system can list, read, change and create the other documents of their system, with the
  rights of whoever has them open. The system's manifest asks for it with the new permission `documents`,
  which the admin sees at install. Older Taflor versions refuse a manifest with it. The sheet protocol v1
  has the cap `docs`, `hello.docs`, the requests `doc.list` and `doc.create`, and `docs` in `refresh`.
  `taflor-sheet.js` has `sheet.docs`, `sheet.list` and `sheet.create`.

### Changed

- The install refuses a plugin whose manifest names two `sheets` for the same `kind`, and says which. The
  table refused such a system anyway when it loaded. Plugins that are installed already stay as they are.
- The server takes at most 10 `doc.create` a second on one socket and refuses more with `rate.limited`.
  Creating documents over HTTP and importing a game aren't affected.
- `doc.subscribed` comes in pages of at most 256 KiB instead of 4 MiB, so one long list no longer blocks a
  slow line. Clients that follow the `cursor` need no change, and these further pages have a limit of
  their own, 160 a second. Reload a table that was open during the update: until then its "Characters" list
  may lack some of more than 1 MiB of characters.

### Fixed

- A bundled or host plugin whose marker styles name no group the server knows no longer stops every
  marker on the table. Only markers of these styles are refused, and `manage.py check` names them with
  the new warning `taflor_server.W002`. New markers without a style stay `markers:pin` and
  `markers:fire`, even if another plugin's styles load first.
- A table effect or cloth pattern of an installed plugin stays after the page is loaded again. The
  table's state, the host API and the table documents showed the default in its place.
- One person's slow or dead connection no longer holds up everybody else on the server. Until now all
  tables stood still while the server waited for that person to read, and sometimes until it was
  restarted. Now only a connection that falls more than 8 MiB or 10,000 messages behind is closed, and
  its table connects again. If more than 64 MiB wait for all connections together, 1 MiB is enough for that.
- The "Characters" drawer can be closed with its close button, with Escape and with the "Characters" button.
  Until now only a plugin's drawer closed it, and the token and prop pickers opened over it.
- The open "Characters" drawer follows the characters again after a lost connection. Until now it missed
  what was created, changed or deleted from then on, until it was closed and opened.
- The open "Characters" drawer keeps the keyboard focus when a sheet reads a character that hasn't
  changed.
- The table ends a subscription to documents whose answer didn't come within 15 seconds. It used to stay
  on the server and count towards the 20 a connection may have.


## 1.7.0 (2026-12-15)

### Added

- A host's sandbox can roll with its own dice system: the config key `dice_system` names an entry of the `diceSystems` registry (`<plugin>:<name>`), and the bar's roll, the dice log's field and initiative roll with it. Without the key, or until its plugin registers it, the sandbox rolls with `standard` as before. `api.note_html(text)` renders a note's or GM info's text as the table shows it, for the `html` of the notes in a sandbox's scene, so a host no longer imports a private module for it. The server API is now 1.3.0. The bar of a sandbox or a preview takes the skin's colours, as the table does.

### Changed

- Hosts upgrading from 1.6: a paper note grows until its whole text shows, on every page and for every table, and it never shrinks. It keeps its top edge and its width, and nobody can make it lower than its text. A host that sized its notes for one language or one font can give them a smaller height ("Upgrading a host" explains it). A paper note also resizes freely, without keeping its aspect ratio, and Shift changes nothing. A kind's new optional field `freeResize` does the same for a plugin's kind, and its `afterResize` now also runs after a resize that changed only the height. Text labels fit their text as before.


## 1.6.0 (2026-12-15)

### Added

- On the standalone server a game master sets a game's real dice on the game's management page: off, for initiative or for every roll. The change counts from the next roll, and open tables show the new roll field after a reload. A game system that asks for more real dice still wins, and the page says so. The Players tab of the table settings now says "Measurements", as the rest of the table does.
- The docs have a new page under Extending Taflor, "What changes where": pictures of the table, its bar, menus, inspector, settings, pickers, dice and a system's sheet with numbered elements, and for each element the registry, mount point, manifest field or host method that adds to it or changes it.

### Changed

- The pictures of the server's pages (the hall, the eight default covers and the picture of empty states) are AI-generated with FLUX.3 [klein] and now come under CC0 1.0 by Sven Bröckling instead of the FLUX Kommunity License v1.0. The licence expression of `taflor-server` no longer names `LicenseRef-FLUX-Kommunity-1.0`.
- The table names each thing one way: the permission for 3D props now says "3D objects" (German "3D-Objekte"), and the English labels use British spelling ("Licence", "centres"). The docs had a pass for style and are up to date with 1.5: what changed in which release, the server extensions, real dice and the upload limits.


## 1.5.0 (2026-12-15)

### Removed

- Hosts upgrading from 1.4: Taflor no longer switches a plugin off when the official index blocks it as malware. A block of any reason type refuses new installs and new games, and warns the admin and the game masters, who switch the plugin off everywhere or uninstall it. The undo screen, the audit rows `plugin.switch_off` and `plugin.switch_off_undo` and the reload of open tables through `plugins.changed` are gone. `plugins.changed` stays in the protocol schema, and no server sends it. `manage.py migrate` runs `table.0018_drop_switched_off`, which removes the pins of a plugin that 1.2 to 1.4 switched off as malware from its games, so it stays off, and then drops `PluginRecord.switched_off` ("Upgrading a host" explains it).
- Hosts upgrading from 1.4: server extensions no longer install from the registry. The source `registry:<id>`, the list *From the catalogue* on the *Server extensions* screen, `extensions/blocked.json` and the audit row `extension.block` are gone, and the registry lists plugins and systems only. An extension installs from `pip:`, `git+https:` or `path:`, and one already installed from `registry:` keeps running from the wheel its lock holds. Breaking for hosts: Taflor 1.5 doesn't start while `[extensions.sources]` in `taflor.toml` names a `registry:` source. Name the extension's `pip:`, `git+https:` or `path:` source instead ("Upgrading" explains it).

### Changed

- Taflor reads the official registry's index unsigned over https, like any other catalogue, and ships no registry key. Each plugin is still checked against the index's sha256. The registry no longer signs its index, so Taflor 1.2 to 1.4 refuse it and offer nothing from the registry until they update. An operator who sets the registry's public keys in `TABLE_REGISTRY_KEYS` keeps the signed mode. Yanks and blocks work without a signature, and the yanks of an unsigned index don't lapse.
- The registry on taflor.org is now a service in the folder `registry/` of the Taflor repository. Authors submit the https URL of a release zip at taflor.org/registry/submit/, a maintainer reviews every version, and the service writes the index from its database. The index names the authors' download URLs with the sha256 and size the registry computed. It has no mirror, no pictures, no server extensions and no `manifest`, so Taflor 1.1 installs nothing from it. The install dialog and the plugins page at taflor.org/plugins/ show no icons or screenshots and no "needs Taflor 1.2" mark, and the plugins page shows a listing's first letter in place of its icon.


## 1.4.0 (2026-12-12)

### Added

- *Manage > Plugins* says when a catalogue lists a newer version of an installed plugin: its card has *Update to* with the version, which leads to the same review of what changed as the button in the catalogue. The list takes this from the last index Taflor read and never reads a catalogue itself, so nothing shows while a catalogue can't be read.
- Hosts upgrading from 1.3: the server API is 1.2.0. `api.rename_source(ref, name, *, old=None)` gives the tokens of a renamed source the new name, and the document store's `Change` has `old_name`. A host whose own token sources can be renamed calls it where it called `api.object_changed` for a new name ("Upgrading a host" explains it).
- In a game whose system has its own character sheets, *Characters* at the top of the table opens a drawer with the system's characters instead of the standalone characters page. The game master sees all of them, a player their own and the ones shared with them. It creates new ones, opens their sheets, and the game master places their tokens from it. A host switches the drawer on with `host.docs.characters` in its `page_config` (page config schema: `host.docs.characters` and `host.docs.system`, since 1.4.0).
- On the standalone server a new table starts with two welcome notes in the creator's language: one for everyone on moving around and adding things, one for the game master on invites, hiding objects, GM info and fog of war, hidden from the players. They are ordinary notes, so the game master changes, shows or deletes them, and imported or copied tables get none.
- The example system pbta-system 1.1.0 has an edit mode on its sheet, where the character's owner and the GM change its name, look, stats, harm clock and notes. A click on a stat rolls only in play. A new character opens in edit mode, so its owner names it first.

### Fixed

- A token linked to a document or a character now takes its new name when the document or the character is renamed, on every table and for everyone at once: the label, the properties panel, the sheet panel's title and the dice tray. A token numbered after the old name keeps its number ("Ghoul 3" becomes "Ghast 3"), and every other token gets the new name, one the game master gave it by hand included, until it is renamed again.


## 1.3.0 (2026-12-12)

### Changed

- A game's management page moved from the management screens to the game: `/g/<key>/manage/` on the standalone server, with the game's name, *Back to the game* and the tabs *Settings* and *Documents* in place of the management tabs. The game page's *Manage* cards and the games under *Games* lead there, and on *Your games* the card of a game you may manage has a button for it. The old addresses under `/manage/games/g/<key>/` redirect to the new ones. Who may open the page is unchanged: the game's game masters and the instance admins, never a game account. On *Games*, the panel for no games yet and *Import a game* have space between them again.
- Hosts upgrading from 1.2: a game's management screens show the game's own layout instead of the management tabs, and `taflor_server.manage.games.urls` gives them a second address under the host's game address, as the standalone server's `/g/<key>/manage/`. A host that mounts only `manage.urls` keeps its addresses, and one that mounts both gets two working addresses per screen ("Upgrading a host" explains both).
- The management tabs start with *Games*, and the dashboard is now *Status*, the last tab. The top bar
  drops *Status*, whose count moves onto *Management*, and *Change password*, which is on the account
  page. While something needs a look, *Management* leads to *Status*. Plugin cards show what a plugin
  gets as chips, and *Server extensions* says how to install one.

### Fixed

- After *Restart now* in the banner "Restart required", `taflor extension list` showed a newly installed server extension as `pending-restart` until the next start of the container, although it was running. The restart now notes each extension's state as a start does. On *Server extensions*, a catalogue entry's *Needs* no longer breaks a requirement such as `taflor-server>=1.0.0.dev0` at its hyphen. The review of a plugin install says for each requirement whether this server has it: in range, missing, or at another version, server extensions included.


## 1.2.0 (2026-12-11)

### Added

- "Install a plugin" opens on the registry: the cards of the instance's catalogues come first, and the zip upload, manifest URL, GitHub and folder follow under "Other sources". The instance admin installs a listed plugin for the whole instance with one click. The install job fetches the plugin, checks its hash against the catalogue and validates it as before, then installs it without the review step. It stops at the review when the plugin asks for more than its card showed: permissions, table capabilities, CSP origins, code for the table page (T3), another tier than listed, a required plugin the instance lacks or a conflicting one it has, or an update of an installed plugin. One click is for the instance only: an install into a game keeps its review. Each card says what its tier gets. A card the policy rules out says why and has no install button. An installed plugin shows its version and, when the catalogue has a newer one, "Update to" with the review. When a catalogue can't be read or its index is refused (signature, expiry), or the operator switched catalogues off, the screen says which, and the other sources stay usable. A GM's installs into a game keep their review.
- Plugin manifests may describe a plugin for the coming Taflor registry: `icon`, `media` (screenshots, a cover, videos), `category`, `tags`, `systems`, `languages`, `bugs`, `changelog`, `readme`, `source` and `compatibility.verified`, all optional. Taflor 1.1 refuses a manifest that uses them. The new JSON Schema `catalogue/v1.json` describes a catalogue, with listings, version statuses (`stable`, `yanked`, `blocked` with a reason type such as `malware`), server extensions as wheels and the signature envelope of the official index. Catalogues written for 1.1 stay valid, and Taflor 1.1 installs from the official index the versions whose manifest uses none of the new fields. The reference "Plugin registry" and "Publishing" describe the registry, its entries and what a listing needs.
- Server extensions install from the official registry: `taflor extension install registry:<id>[@<version>]`, or the new *From the catalogue* list on the *Server extensions* screen, which shows each listed extension's licence, compatibility with the server's extension API, dependencies and the registry's notes. Taflor downloads the wheel from the registry's mirror, checked against the hash of the signed index. A yanked version installs only when named, a blocked one never, from any source. An installed extension that the signed index blocks as malware stays out from the next start, with a banner and the audit row `extension.block`. An install over another version of the same extension is now audited as `extension.update`.
- Taflor reads the official registry, `https://taflor.org/registry/index.json`, which new instances list in `plugins.catalogs` (remove it to switch the registry off). It checks the index's ed25519 signature with the keys it ships, its expiry, and that it is no older than the last one it accepted. The install dialog shows each plugin's icon, screenshots, category, systems, licence and whether it needs Taflor 1.2, with pictures only from the registry's mirror. A yanked version is no longer offered as the newest. A blocked one is refused from every source and in new games. A version the registry blocks as malware is switched off in every game at once, with audit rows and a banner, until an admin switches it back on after the registry lifts the block. Each blocked install counts in the status count of the icon bar. `taflor_catalogues_check` reads the catalogues again from cron. A catalogue version without an `api` range counts as compatible.
- The Docker guide says where installed plugins and server extensions live in the container (`/data/plugins/` and `/data/extensions/`, so they stay when the container is recreated), which connections an install needs, and how to install a plugin from a zip file where the registry can't be reached.
- The guide "Publishing a plugin" explains one repository per plugin or a monorepo with `<id>@<version>` tags, the release manifest `<id>-<version>.json`, a fixed URL for the newest manifest, the submission form at taflor.org/registry/submit/, the review of new versions, and yanking and blocking. The plugins page's "Suggest a plugin" leads to the form.
- The testkit's browser helpers have `retryOnNetworkChange`: a smoke step whose page loads a network change on the machine broke (Chromium's `net::ERR_NETWORK_CHANGED`, for example when a container starts or stops) runs again in a fresh browser context, and every other failure still ends the smoke. The repository's browser smoke uses it for its page loads.
- When the registry switches a plugin off as malware, or the admin switches it on again, the open tables of the games that use it show a notice and reload at once, through the new server message `plugins.changed`.
- taflor.org has a plugins page at /plugins/ (German at /de/plugins/): it searches the catalogue of plugins, game systems and server extensions by name, description, tag or id, filters it by kind, category, game system, tier, language and whether it works with the current release, and shows one listing with its screenshots, versions, licence and install steps at a link of its own. It reads the registry's index, and says so while there is none yet.

### Changed

- Releases no longer attach the docs' example plugins as `example-<id>-<version>.zip`. The examples are released one by one in the repository taflor/plugins, with tags `<id>@<version>`, and the docs link those releases. The files on the releases up to 1.1 stay. The example system `pbta-system` is now 1.0.1: its manifest names `CC0-1.0 AND MPL-2.0`, since its copy of `taflor-sheet.js` is MPL-2.0, and it ships the MPL's text as `LICENSES/MPL-2.0.txt`.

### Fixed

- A table page whose scripts didn't load, for example because the Wi-Fi or a VPN changed while it loaded, reloads once on its own. When that fails too, it says so and offers "Reload now" instead of staying blank.
- The docs and the example plugins' tests say to run a plugin's tests with `node --test tests/*.mjs`. The `node --test tests/` they named before fails on Node 22.
- `taflor serve` streams installed plugins' files, uploads and the game export in chunks. Before, it read each file whole into memory before sending it and logged Django's warning "StreamingHttpResponse must consume synchronous iterators".


## 1.1.0 (2026-12-10)

### Added

- A new instance can set itself up on the first start, without the setup wizard: `TAFLOR_ADMIN_USERNAME` and `TAFLOR_ADMIN_PASSWORD` create the first administrator and complete the setup, and `/setup/` then answers 404. The hosting docs show this for Docker Compose, Docker Swarm, Kubernetes and a local network. Secrets can come from files (`SECRET_KEY_FILE`, `DATABASE_PASSWORD_FILE` and the like), and without `SECRET_KEY` Taflor generates one into the data directory.
- An empty token picker, library or prop picker now says how to fill it, with links that open in a
  new tab: on the standalone server to the game's characters, its settings and, for admins, the
  plugins and the 3D objects. A player's empty token picker says that the game master adds the
  characters.
- Instance admins manage the 3D objects on the new management screen *3D objects*: they import them from Poly Haven, Poly Pizza, Sketchfab or a `.glb` link, upload them, change their names, size and light, and switch them on for the tables. The audit log records each of these changes. The hint in an empty prop picker links to this screen and shows the link to instance admins only, so staff accounts with just the Django permission to add props no longer see it.
- The Users screen has *Add account* for instance admins: a new instance account with a name and a password that meets the password rules, recorded in the audit log.
- The standalone server's start page, *Your games*, shows your games as cards with a cover, their system, when they were last played and your role, with a filter and *New game*. A game master chooses a game's cover on its card there, on *New game* or with *Change cover* on the game page: one of eight default covers or a picture of their own. A game export carries the cover, and its schema `export/v1/export.json` has the optional `cover` and `cover_art`. An archive imports into the release that made it or a newer one, so Taflor 1.0 refuses an archive from 1.1. An instance admin also sees tabs for the systems and plugins, and a panel with the server's status (failing checks, a required restart, server extensions) and a link to the technical status. A "What's new" panel shows the installed version's changelog, read from the package, not from the web. A development checkout shows its changelog fragments as the changes since the last release. The icon bar of every page counts what needs an admin's look. Games have a cover and the time they were last played (migration `table.0015`).
- With server API 1.1.0 (`api.API_VERSION`), a host gets five optional `TableHost` methods and the dice classes of declarative specs. `empty_hints()` gives the texts and links of empty pickers, which the page config carries as `host.hints`. `note_text(table, obj, text, for_gm)` changes the text of notes and GM info before the table shows it, and PhaseSix uses it to turn its wiki links `[[slug|Label]]` into links. The stored text stays as typed, and the core renders the host's text with the same sanitiser as any note. `new_game_url()` names the host's own *New game* page, which the management screen *Games* then links instead of its own form, and `game_url()` names the host's page of a game, which the game's management screen links as the way back. `display_name(user, table=None)` gives the name people see for a user, at a table and in the audit log, so `StandaloneHost` shows a game account by its own name and never by its internal `ga+` name. `api.SpecSystem` and `api.SpecPlan` roll by a system plugin's declarative dice spec, so a host can subclass them to add rules of its own and keep the roll field's check in the browser. Without these methods, a host works as it did with 1.0.

  Hosts upgrading from 1.0: `manage.py migrate` gives every game a default cover and the time it was last played (`table.0015`), adds the candle and the table lamp as switched-on 3D objects where no prop builds them (`table.0016`), and on a standalone instance writes the game accounts' names in older audit rows as people see them (`taflor_standalone.0006`). A link in a note to another host without a scheme is no longer a link. "From 1.0 to 1.1" in Upgrading a host describes all of it.

### Changed

- Links in notes and GM info open with `rel="noopener noreferrer"`. A link to another host without a scheme (`//example.org/`) is no longer a link, like a `javascript:` link before, even when character references such as `&#47;` hide its slashes or scheme. Paths on the same site (`/wiki/page/`) stay links.
- On the standalone server, games without a system or with `standard` roll by the `standard` system's dice, so the dice log's roll field takes `4d6kh3`, `2d6!` and `6d10>=8`. A single d20 still marks a 20 as a critical and a 1 as a fumble, and initiative is still 1d20 for a token without its own.
- The characters page shows each character as a card with its picture, health bar, initiative bonus and condition, grouped into player characters and NPCs for the game master, and into your characters and the party for a player. The game master can filter the NPCs by name. The mini sheet shows the last roll with its dice, marks a natural 20 or 1, and has a field for any roll, such as 4d6kh3. The character form can remove a picture.
- The cockpit shows *What's new* only to instance admins, since the release notes are for whoever runs the instance.
- The game page is now the game's dashboard: its tables as cards, the characters, the members with a
  dialog for a game account's new password, the invites and, for game masters and admins, cards for
  each part of the game's settings. *New game* on the management screen *Games* opens the same page
  as on the start page, *Your games*, so a game always starts with its system chosen. The *Games* screen lists the
  games as cards with a search by name or key and links back to the game page.
- The instance's default language from the setup wizard now applies when the browser asks for no language Taflor has. Before, it was stored but unused. The pages already showed times in the instance's time zone.
- The management screens use the design of Taflor's other pages and show plugins, systems, users, server extensions and security settings as cards. Plugins are installed from a dialog on the plugin list, and the audit log groups its entries by day, names actions and details in plain words and filters by area.
- The pages name things the same way everywhere: roles start with a capital ("Game master"), systems and plugins show their titles (with German titles and descriptions for the bundled plugins), and the audit log shows sign-in methods and 3D objects in words. Dates follow one format per language, "9 Dec 2026" and "09/12/2026 16:58" in English, "9. Dez. 2026" and "09.12.2026 16:58" in German, and the audit log's date fields take dates the same way. Messages now appear at the bottom right, where they no longer cover the navigation, and an invite link has a copy button in the setup wizard too.
- The server's own pages (the start page, the game pages, the setup wizard, the login pages and the management screens) share a new dark design, with the lamplit hall at the top of every page. Its pictures, the hall, the eight default covers and the picture of empty states, are AI-generated with FLUX 3 Image Klein and come under the FLUX Kommunity License v1.0. The package `taflor-server` and the image ship them, and the package's licence expression now ends in `AND LicenseRef-FLUX-Kommunity-1.0`.
- The setup wizard lists its steps in a rail with a progress bar and shows each step on a card, and from the third step on *Back* returns to the step before. The login, invite, password and logins pages use the design system's cards and form fields. The texts now say that players make game accounts on the invite page, that the administrator manages the instance under `/manage/` and that a game can switch off the bundled plugins.

### Fixed

- A roll typed on a character sheet is refused above 200 characters, and its error repeats only the start of it.
- Error pages (not found, no access, server error) now look like the rest of Taflor and lead back home, in English and German. The setup wizard's checks, the Systems screen and the bundled plugins use the names that the management *Dashboard* and the start page, *Your games*, show. The start page says "Played just now" instead of "0 minutes ago", and the 3D object import counts its objects with the right plural.
- On a busy computer or a slow device, dragging an object could turn into a ping, because the half-second hold fired before the browser passed on the pointer's move. The hold now waits for the next frame, so a drag started in time stays a drag.
- Table documents: a note grows when a write makes its text longer than its box holds, unless the same write gives `width` or `height`, and it never shrinks. A token's `data.frame` refuses an unknown name with the names the game knows instead of storing null, and the object list no longer calls GM info "hidden".
- The *Objects* drawer offers the candle and the table lamp of the bundled props. Before, nothing made 3D objects of them, so on a new instance the drawer stayed empty until an admin added some. The upgrade adds both to every instance where no 3D object builds them yet, switched on.
- The hosting docs on going back to an older release were wrong: an older release does start on a database a newer one has migrated, but it doesn't know the new data. Restoring the backup from before the upgrade stays the way back. The docs also show the error with which 1.0 refuses a game archive of 1.1.


## 1.0.1 (2026-12-09)

### Fixed

- Markers and 3D props on the table no longer sit on a box: an anchor or a pin shows without the shaded square behind it, and a prop on the map layer, such as a ship, without the dark rectangle around it. The style picker shows the markers without a ground shadow too, as they look on the table. For plugin authors: an object kind's content no longer gets a shadow from the table; a kind that should look like a card sets it in its own styles.


## 1.0.0 (2026-12-09)

### Added

- A plugin's `requires` of type `server-extension` is checked: the extension has to be active on
  the server, at a version in the range, and enabled for the game, so one that belongs to a plugin
  needs that plugin on too. Before, such a requirement always counted as missing. The table page
  no longer skips a plugin that requires a server extension, and an unknown message of an enabled
  extension is refused as unregistered, not as disabled.
- A standalone instance can offer logins at OpenID Connect providers, such as "Log in with PhaseSix". An admin adds a provider on the *Users* screen, which shows the redirect URI to register, or the operator sets it in `[auth.oidc.<name>]` of `taflor.toml`. A client secret comes only from `taflor.toml` or `TAFLOR_AUTH_OIDC_<NAME>_CLIENT_SECRET`. A first login makes an account only when the provider allows it, or when the login follows an invite, and never links to an existing account by its e-mail address. Users connect and disconnect such logins on their new page *Your logins*, and the login methods of server extensions can be switched on beside them. The how-to "OIDC login" describes the setup.
- A standalone instance installs server extensions with `taflor extension install`, from `pip:<package>==<version>`, a git tag or a folder, and removes them with `taflor extension remove`, which backs up the database and drops the extension's tables first. `[extensions]` in `taflor.toml` names extensions too. Each install pins the extension's wheel and its dependencies with SHA-256 hashes in `extensions/extensions.lock` and puts them in a Python environment of their own in the data directory, where Taflor's own packages come first, so an extension can't replace them. The image runs `taflor extension sync` before every start: it installs the extensions again when that environment is missing, and after an upgrade resolves them for the new version and leaves out those that no longer fit. Safe mode leaves out the extensions of `taflor extension install` from the next start, and `taflor safe-mode`, `doctor`, `extension list` and `extension sync` work while an extension stops the server from starting. The image now contains `uv` and `git`. The how-to "Server extensions" in the hosting part describes it.
- Conformance scenarios can start with explored fog of war, documents of the new `conformance` system plugin and a running combat (`taflor-protocol`, `conformance/FORMAT.md`). `run_scenario` takes a `seat` function, so a host can run the scenarios against its own class. The standalone host passes all of them.
- Plugins and server extensions talk through namespaced messages `x.<id>.<name>`. A plugin sends
  its own with `ctx.messages.send` and hears them with `ctx.messages.on`. A `relay` goes to everyone
  at the table, the game masters or the others, and a server extension registers `command`
  messages with a handler in `api.registry.messages`. The server checks that the plugin is
  enabled, the message declared, the role allowed, the rate kept and the payload valid, and answers
  a message with a request with `message.done`. `query` messages come with 1.x and are refused
  until then.
- Server extensions register object kinds, object shapes (`meta.<id>`), data-key policies,
  capabilities and document kinds through `api.registry`, each entry under the extension's id. A
  name the core or another extension has already fails the extension that registers it, and an
  extension with a `plugin` counts only in the games that use that plugin. An object kind's
  `clean(patch, obj)` runs after the schema check, so it gets only data of the types its schema
  promises, and data it changes is checked again.
- Server extensions register token source and library providers, which a table lists after the
  host's, login methods, and for a system plugin the Python form of its dice, through
  `api.registry`. The default host rolls that dice system in the games of the system, and a host
  with a dice system of its own keeps it. `api.hooks` has the
  listener hooks as Django signals, sent after the commit: tables and objects created, changed
  and deleted, combat changes, recorded rolls, document changes and users joining a table. Their
  catalogue is `server-hooks.json` in `@taflor/protocol`.

  Hosts upgrading from 0.12: the core finds a token source provider through
  `DefaultHost.token_provider` and `resolve`, which now merge the extensions' providers after the
  host's. A host that overrides either merges them itself, or the extensions' tokens don't resolve
  at its tables. See "From 0.12 to 1.0" in Upgrading a host.
- The conformance suite has 28 more scenarios, 40 in all: hidden objects, players and their permissions, fog of war, GM info and paths (`taflor-protocol`, `conformance/v3/`). Both the test host and the standalone host pass all of them.
- The conformance suite has 28 more scenarios, 68 in all: combat, placed dice, documents, presence, ghost cursors, view pulls and a table without some capabilities (`taflor-protocol`, `conformance/v3/`). Both the test host and the standalone host pass all of them. The offline table now refuses the messages of a capability it doesn't offer, sends a die's set or roll to everyone who sees the die, and passes cursors and view pulls on to the other seats. Its combat no longer shows players a combatant in unexplored fog, and they get a new combat when the fog takes a combatant in or out.
- The management interface has a *Server extensions* screen for instance admins. It lists the extensions with their versions, sources and states, installs one from a `pip:` source or a git source on an allowed host (`extensions.git_hosts`) after a confirmation, and removes one, with a backup and its migrations undone if its tables go. It is read-only on a preconfigured instance and with `extensions.ui_install = false`. An install keeps the running server on the extensions' environment it started with until the restart. The supervisors of `taflor serve` that share a data directory now migrate one after the other, and hypercorn's workers stop with it.
- The server reads the descriptor `table_extension` of every installed Django app, checks its
  `api` range against the new `api.API_VERSION` ("1.0.0") and its `protocol` list against the
  table protocol, and mounts the URLs of each active extension at `x/<id>/`. The table's `state`
  lists the extensions enabled for its game in `extensions`. The dashboard of the management
  screens shows the server API's version and every extension with its status, and why an extension
  is incompatible or failed.
- The tutorial "Your first server extension" builds progress clocks: the server extension `taflor-clocks` with an object kind and two commands for the game master, and the client plugin `clocks` that draws them. Both are in `docs/examples/`, and Taflor's tests run the tutorial as written. The page on server extensions is complete now, with messages, enablement per game, URLs, models and the listener hooks. Environments of the extensions that no process uses any more are deleted at the next restart or sync instead of the next install, and `taflor serve` stops hypercorn's workers when hypercorn ends on its own.
- `@taflor/testkit/browser` has helpers for a smoke test of a running Taflor in a real browser, with playwright-core as an optional peer dependency: `launchBrowser` (headless Chromium or Firefox), `watchConsole` (every page's console errors and uncaught exceptions), `openTable` and helpers that wait for the table to connect and for objects to come, go or move. CI runs a browser smoke with them on every push (a GM, a player and a viewer at one table in Chromium) and nightly in Firefox.
- `api.extension_enabled(table, extension_id)` says whether a server extension counts in a table's game, so the listener hooks of an extension with a `plugin` can skip the games that don't use the plugin. The example `taflor-clocks` takes the table's lock in `x.clocks.tick`, so two ticks at once no longer lose one.
- `api.registry` exports `token_providers_for(table, host=None)` and `library_providers_for(table, host=None)`: a table's token source and library providers, the host's followed by those of the server extensions enabled for its game. A host that overrides `token_provider` or `resolve` looks its providers up there with `host=self`, so the extensions' providers stay in, without importing Taflor's internals.
- `taflor serve` runs hypercorn as a process of its own and starts it again when the management screens ask, without a restart of the container. Before it does, it runs `taflor extension sync` and `taflor migrate`, and when the migrations fail the server runs on as before. The tables' connections close with the code 1012 first, and the tables connect again on their own. Every management screen shows an instance admin a "Restart required" banner with the changes that wait for the next start, such as an installed or removed server extension, with a *Restart now* button where `taflor serve` runs the server. The how-to "Server extensions" describes it.

### Fixed

- A GM info card names the battlemap its GM info lies on. Before, it always said the GM info was on the table.
- On the pages without a server (a host's sandbox, the website's demo and the dev page), the plugins' namespaced messages work: the page config's plugin entries carry the manifests' `messages`, and the offline table relays them and checks the role and rate as the server does (the payload's schema only where the page gives a check). Before, every `ctx.messages.send` there was refused with `message.unregistered`. The offline table also sends the fresh combat after fog or a hidden token took a combatant in or out to the players only, as the server does.
- The dice log names the player who rolled as themselves. Before, it said "GM" for every roll without a character, a player's own included, while the roll's card at the table named the player. A roll for a token hidden from the reader still says "GM".
- The install review (the management screen and `taflor plugin install`) lists the names a
  plugin adds to a registry it fills from a data file, such as `clothPatterns: waves, dots`. It
  showed the manifest's keys `data, names` instead. A data path written as `./inks.json` counts too.
- The invite screens no longer end their sentence with two full stops when the end time is an English one, as in "It works until 12/15/2026 4:58 p.m.".
- The offline table and the sandbox now check deletes like the server: a player deletes only what they see and may delete, so hidden GM info and objects in unexplored fog stay out of reach, and deleting an object that is gone is refused. Copies leave out what a player doesn't see, and previews, pings and new notes and paths follow the player permissions as on the server.
- The result card after a roll and the dice log list the dice highest first again, as the PhaseSix table did: each kind of die in a roll on its own, a die that exploded by its sum. In the dice log, a long row of dice wraps instead of squeezing the roll's label into a narrow column.
- The standalone image runs `tini` as its first process. The workers of a hypercorn that `taflor serve` restarted or that ended no longer stay behind as zombie processes in the container.
- Two disconnects of the same login at the same moment record one `identity.unlink` in the audit log, not two.


## 0.12.2 (2026-12-08)

### Fixed

- A turned path, measure, image or note whose unexplored part lay between its corners could stay visible to players although the fog covered it. The server now finds every sample under a turned box, and migration `table.0013` checks the objects saved before.


## 0.12.1 (2026-12-08)

### Fixed

- Hosts upgrading from 0.12.0: the migration `table.0012` gives the `unfit` column of table objects, added in 0.12.0, a database default (`false`). Without it, code of an older release, which leaves the column out, couldn't create table objects during a rolling deploy or after a rollback. It changes only the column's default and runs at once.


## 0.12.0 (2026-12-08)

### Added

- A library's keep kinds take two optional switches. With `preselect: false` the upload dialog starts with "Don't keep" instead of that kind. With `battlemaps: false` a battlemap can't be kept as it. The standalone server's characters library sets both, so an upload there starts with "Don't keep" and a battlemap no longer offers "Keep as Character…".
- Game masters do more on the standalone game page: they delete a table after a confirmation page, make a member a second game master (or a player or viewer again), and set a new password for a player's game account. Each change is in the game's audit log. A game keeps at least one game master. Hosts get `api.delete_table(table)`, which also closes the table's open sockets.
- Taflor's own pages (the standalone home and game pages, the setup wizard, the login and password pages and the management screens) follow the browser's light or dark setting (`prefers-color-scheme`), with a text contrast of at least 4.5:1 in both. The table page keeps its skin's look.
- The dice log has a roll field. Type a roll such as `2d6+1 Go aggro` and the server rolls it for everyone, with the words after the dice as its label. The key T opens it. The field checks a roll against the game's dice rules before it sends it, shows a system's named rolls as buttons and keeps your last ten rolls per game in the browser. With one of your tokens selected, the roll is that character's. A game that rolls real dice for everything gets a line that says so instead. The standalone server has the field. A host switches it on with `host.dice.roller` in its page config (since 0.12.0), which also carries the game's `manual_rolls`.
- The game master can show an image object on the table to everyone with *Show image to everyone*, in its context menu or the inspector, as with a character's picture. It works only for an image the players see already: not for a hidden one or one in unexplored fog of war, and it closes when the image is hidden, goes into the fog or is deleted. Protocol 3's `showcase.show` takes an image object's `id` as well as a `source`.
- When a plugin's version in a game changes (switched on again, updated, rolled back), the server checks the game's objects of that plugin's kinds against the new version. Objects it refuses stay on the table as placeholders with their data, marked `unfit` in the protocol's object, copies of them included, and the game's page counts them per plugin. Imports keep such objects the same way instead of refusing the archive. A game too large for a page is checked with `taflor plugin enable <id> --version <version> --game <key>`, and `taflor plugin recheck <id>` checks the games after you change a version that `taflor.toml` forces.

### Changed

- Hosts upgrading from 0.11: breaking for installations without Docker that never set `TABLE_DATA_DIR`. Their data (uploads, backups, `taflor.toml`, static files, setup token) is in `.data` inside the virtual environment's `site-packages`, and Taflor no longer starts that way: move that folder out before you install the new version or make a new virtual environment, set `TABLE_DATA_DIR` to the new place and run `collectstatic` again ("Upgrading", "From 0.11 or earlier"). The error names the folder. Outside the image, Taflor now refuses to start without `TABLE_DATA_DIR`, except with `DEBUG`, where it defaults to `~/.local/share/taflor`. `taflor serve` and `taflor doctor` create the data directory, doctor no longer fails before the first start, and its fix fits a pip install. Hypercorn's "ASGI Framework Lifespan error" warning at every start is gone. The setup wizard shows the invite link only once.
- New objects from *Add*: a note opens with its text ready to type, as text does. A new GM info that is closed without saving (*Cancel*, Escape or the cross) is taken away again instead of staying with its default heading. A new marker is named after its style, like a measurement or a path, and a marker named so takes the new style's name when restyled.
- The token picker's heading says "Tokens" instead of "Campaign tokens", on every host. Hosts that called it a campaign's tokens now show "Tokens" too.

### Fixed

- A drag into the fog no longer shows players where the dragged object goes: once a preview would lie in unexplored fog, the players lose the object as when it moves there, and get it back when the drag comes out again. This includes a path whose node is dragged into the fog. A path created through the API or a plugin with a curve outside its box gets its box grown to the curve, so the fog hides the whole stroke.
- Escape closes the token and prop pickers and a plugin's side drawer, with the focus on the table (after the selection) or inside the drawer, its search field included. The table then has the focus again.
- On a phone or a narrow window, a player's character badge no longer covers the first entries and the round of the combat tracker: while the badge is shown, the tracker sits below it on screens up to 1200 px wide.
- On a phone the table no longer opens at a tiny zoom like 18 %. Showing everything (the Home key, the zoom percentage, a table without a start view) stops at 50 % there, or where the table fills the screen, and centres on the tokens. A measurement's label shrinks with the scene below 50 % zoom, so it no longer covers what it measures.
- Rolls from the standalone character sheet show the character's name and the roll ("Initiative", "d20 roll") in the dice log, not "GM" and "Roll".
- The "Plugins and skin of this game" link in Settings > Table has the table's accent colour instead of the browser's dark blue, which was hard to read on the dark panel.
- The standalone pages show times (an invite's end, the audit log) in the instance's time zone from the setup wizard, in the format of the page's language. The setup wizard's invite step shows its link again after a reload, and its finish step no longer leads back to it. A new game account that joins through an invite is welcomed like a site account. The page header links the password page, the game page links its management screen for its GMs and admins, and "Your games" links the management. The login and password pages now have the standalone pages' style.
- The table's pickers show an installed plugin's registry labels in its own words, not as raw keys such as "pattern.waves". Cloth patterns, table and image effects, frames, papers, fonts, inks, fog styles, trails, cursors, pings, marker styles, dice skins and effects, path styles, motions and markers, and their group headings all read a label in its owner's labels first, then the core's. Plugins get the same through `ctx.registry.<name>.label(id)`.
- Token names no longer overlap when tokens stand side by side: a name is at most as wide as its token and ends in "…" when it is longer. Hover over a token or select it to see more of its name.


## 0.11.0 (2026-12-08)

### Security

- Fog of war no longer shows players the hidden part of an object that reaches into it. Before, the fog hid an object only when its centre lay in unexplored fog, so a GM's path, measure, image or note drawn from explored ground into the fog stayed visible to players along its whole length. Now any part in the fog hides the whole object until all of it is explored. Tokens and dice still go by their centre.

  Hosts upgrading from 0.10: migration `0010_fog_long_objects` puts the objects that reach into unexplored fog into it once, table by table, so existing tables don't keep showing them to players. It only sets the flag on objects, changes no other column and has no reverse.

  A game import works the flag out from the fog of the imported maps instead of taking it from the archive, so an object that a player controlled or owned in the exported game, which the import leaves without controllers or a foreign source, is in the fog when it lies there. An archive whose explored fog doesn't read is refused.

### Added

- A client plugin can now declare `migrations` for its `plugin-state` types. When a game moves to another version of any plugin, the plugin's own `plugin-state` documents in that game are migrated with its steps, under the same rules as a system's documents: one failing document refuses the change, a rollback below the documents' schema version is refused, and a page refuses a run that would take too long and names the `taflor plugin update` command that runs it on the server. A lock change that migrates several plugins shares one time limit.
- A declarative dice system's class labels now show under the total (SPEC §8.5): the label of the first of a roll's classes that has one is the line on the dice tray's card and in the dice log, in the reader's language, without a client plugin. The PbtA example shows "Miss", "Weak hit, at a cost" and "Strong hit". `dice.rolled` and the roll log entries carry it as `summary` (`{lang: text}`, new and optional), and `RollResult` has a `summary` field for host dice systems, `None` by default. A system's `dice.summary` provider still has the say when it gives a line.
- A game can be exported as `<key>.taflor.zip` (SPEC §11.4): its tables with their objects, fog and combat, its documents and the files they use, without any user. The game's GMs and the administrators find "Export this game" on the game's page, and the CLI has `taflor game export <key>`. Hosts: the new optional method `game_transfer()` says whether the screens and the CLI offer export and import. `DefaultHost` answers `"none"`, the standalone hosts `"both"`.
- A game's system now counts. A system plugin can't be switched off while it is a game's system, a system that `extends` another is checked when it is switched on, and a new version of it migrates the game's documents with the manifest's `migrations`. If one document fails, the version change is refused with the reason, and a rollback below the documents' schema version is refused too. A migration that would hold the game for more than about three seconds is refused on a page and names the command that runs it on the server, `taflor plugin update <system> --version <version> --game <key>`, which now also moves a game to an installed version of an uploaded plugin. The management interface has a Systems screen with the installed systems and each game's migration status. On a game's page the GM picks its system (only while the game has no documents of the current one) and sets each document's owner and access, and every change writes an audit row. New standalone games use `standard` unless their creator picks another system. Installs check a system's schemas, token pointers and migrations, and a bundled plugin may not declare document types. Hosts: a `Game.system` without a system plugin, such as `phasesix`, stays as it is and nothing reads it.
- An archive from a game export can be imported as a new game (SPEC §11.4): on Manage → Games ("Import a game") for whoever may create games, or with `taflor game import <file> --gm <user>`. The import never replaces a game: the new game gets new ids, its importer leads it and owns its documents, and a token linked to another instance's record keeps its values without the link. Plugins are pinned at the archive's version where installed, and the missing ones are listed. Documents of a system the instance lacks, or has only in a version that doesn't take them, refuse the archive, and older documents are migrated. The archive is checked before anything is written: the path, entry and zip-bomb rules of the plugin archives, every record against the protocol's schemas and its document schema, every object's data and every table's settings as a create checks them (an object of a plugin the instance lacks keeps its data), every file as an upload. Nothing reads the upload before the user and the declared size are checked, the upload stops at `import.max_archive_mb` (2,000 MB) while it streams in, and `[import]` in `taflor.toml` sets the limits. Whoever may import opens Manage → Games for it, also without a game of their own. Hosts: two new optional methods, `may_import_game(user)` and `game_imported(game, user)`.
- Every release carries the example plugins of the docs as `example-<id>-<version>.zip`, ready to install by upload or URL, and lists them in `SHA256SUMS`.
- Games roll by a system plugin's declarative dice (`dice` in its manifest) on the server and in the browser: explode, keep highest or lowest, count successes, named rolls and classes by result. The bundled `standard` is now a system plugin with the plain spec and no code. The socket's `roll` lands its dice on a `token` the sender may roll for, and takes a `description` and a `context` for the dice system.
- Players and GMs create documents on the table (SPEC §5.5): the Add menu has a "New …" entry for every subtype of the game's system the user may create, the GM every one and a player the `playerCreatable` ones. It opens the new document's sheet. A new document starts with its subtype's starting data, under the data its creator sends: `initialData` in the manifest's `types` (manifest version 2, new and optional, with `title`, the subtype's name in that entry), or else the `default` values of its schema. An install refuses `initialData` that doesn't fit the schema. The page configuration's `host.docs` now goes to players too, with `creatable`, and `accessUrl` stays the GM's. The PbtA example system starts a character with every stat at 0 and six segments of harm.
- Tables with the capability `docs` read and write the document store on their socket (`doc.subscribe`, `doc.get`, `doc.create`, `doc.update`, `doc.delete`, `doc.access`, SPEC §6.6) and over HTTP under `/api/v2/tables/<id>/docs/` (SPEC §6.9). Every reader gets a document in the shape of their own level, and a reader who loses access gets `doc.deleted`. A change reaches the subscribed sockets of every table of the game, at most every 250 ms per document with its latest revision, while the writer gets its answer at once. `doc.update` is limited to 10 per second and socket, and so are `doc.subscribe` and `doc.get` together. A page of documents holds at most 500 of them and 4 MiB, and its cursor brings the rest. An access change gives the document and its embedded documents a new revision, so a client's `doc.update` based on the old one gets `doc.conflict`. The standalone server offers `docs` for games whose system declares document types. Hosts: `DefaultHost` still offers no `docs`, so nothing changes for a host until its `table_capabilities` adds it. A socket of a table with `docs` joins one more channel group, `game-<id>-docs`.
- The actors of a game's system are token sources now: the core's `docs` provider lists the actors a user may read, grouped by subtype, and a token of one keeps its health equal to the actor in both directions. The subtype's `token` block in the manifest names where health and its maximum sit in the actor's data, and its initiative expression may use the actor's numbers. A change on a token goes through the document store with the writer's own access level, so a player who may not write the actor gets `doc.forbidden` and the token stays as it was. A token's owners are the actor's owner and the users with level 3 on it. Standalone games whose system declares document types get the provider next to the characters. Hosts: the provider is opt-in, `api.documents.provider()` added to `token_providers`, and `DefaultHost` still lists none. `store.Change` has two new fields, `picture` and `renamed`, for a change of a document's picture or name.
- The server has a document store for game systems (SPEC §5.5): documents with a type, a schema version, a name, a picture and data, checked against the schema their system declares in its manifest's `types`, with access per reader and quotas per plugin and game. Uninstalling a plugin counts its documents among the data it leaves behind and deletes them with the rest. Hosts upgrading from 0.10: migration `0007_documents` adds three tables (`Document`, `DocumentAccess`, `DocumentMigration`) and changes no existing row. `taflor_server.api` gets `documents`, and the setting `TABLE_DOCUMENTS` changes the limits (256 KiB per document, 5,000 documents and 50 MiB per plugin and game). Nothing on the table uses the store yet. Pictures lie under `docs/<game>/` in the media storage, so a host that serves media should serve that folder as it serves `table/`.
- The table speaks the sheet protocol v1 (SPEC §7.14). A system plugin's sheets open in sandboxed frames from `/plugin-frames/`, read and change the documents of their actor through the table, and roll through its socket. On tables with the capability `docs` the GM sets a document's owner and access levels from its sheet or its token's menu. Refused rolls (an unknown token, a bad context) now count toward the roll limit, and turning back the roll records migration keeps each roll's time. `@taflor/testkit` adds `connectSheet`, the page's side of the protocol, for authors of sheet pages. Hosts: the table sends `hello` to a host's sheets only when `host.sheets.v1` is true, and without it a host's sheets get the same messages as before. A host may name sheets by provider and kind in `host.sheets.kinds`.
- `@taflor/protocol` settles the formats of game systems: the document messages with the new `doc.get` and `doc.access` (a patch now addresses `/name` and `/data/…`), the manifest's `types`, `dice` and `migrations`, the declarative dice spec (`dice/v1.json`) and the game export (`export/v1/`). The socket `roll` and the sheet protocol's `roll.request` take an optional `token`, `description` and `context`, and `hello` an optional `token`. Protocol version 3 and manifest version 2 stay. Hosts upgrading from 0.10: a system plugin's `dice` must now match `dice/v1.json`, where 0.10 took any object or string, so an install or update of a system written for 0.10 may be refused until its dice follow the spec.

### Changed

- An install that refuses a system's `initialData` because it lacks a key the schema requires now names that key's path, for example "it lacks /notes, which the schema requires".
- Hosts upgrading from 0.10: a table roll now passes the sender's `context` to the host's `DiceSystem.evaluate`, which always got `{}` in 0.10. Only `context["taflor"]` (the actor and token the server checked) comes from the server. Every other key comes from the player's browser, so a dice system that reads a minimum, a bonus or a similar value from the context must look it up itself for table rolls or ignore it. Initiative rolls and `api.broadcast_roll` still pass `{}`. See "From 0.10 to 0.11" in Upgrading a host.
- Hosts upgrading from 0.10: migration `table.0008` adds `RollRecord`, the core's roll log, and `api.rolls.record_log()` returns it for a host's `roll_log`. Nothing writes there unless `roll_log` returns it, so a host with its own log or none keeps what it has. `DefaultHost.dice_system` now rolls a game by its system plugin's declarative dice when `Game.system` names a plugin of kind `system`, and gives None as before for any other id, also when a client plugin has that id. A host's roll description longer than 2,000 characters is cut. The standalone server moves the characters app's rolls into `RollRecord` (its migration `0002`). See "From 0.10 to 0.11" in Upgrading a host.
- The documentation is rewritten in four parts: "Using Taflor" for game masters and players, with screenshots, "Hosting Taflor" for Docker and installs without it, "Extending Taflor" for plugins from content packs to game systems, with an examples chapter and the reference pages, and "Integrating Taflor" for Django projects that embed it. Most pages moved. The old addresses under `tutorials/`, `how-to/`, `explanation/` and `reference/` don't redirect, so links into the docs need updating.

### Fixed

- A game import checks the objects of a plugin that the archive leaves out but this instance has installed, against that plugin's newest version, and stores them as that check cleans them. Objects that version wouldn't take stay placeholders with their data, as in the game they came from, and the import's report counts them per plugin. Before, all of them came in unchecked.
- A player with a game account can open a plugin's sheet: the frame pages under `/plugin-frames/` answered them with 403, so the sheet stayed empty.
- A viewer who sends a document's access change over HTTP now gets `role.viewer`, as on the socket and for every other write, instead of `doc.forbidden`.
- SPEC §7.7 and the manifest reference for `contributes.objectKinds` now say what 0.10.0 does: only the client applies `snap`, the server doesn't check it, and the server takes `playerFields.update` literally, so a kind lists `x` and `y` if players should move its objects.
- The Docker image's entrypoint now passes `game` on to `taflor`, so `docker compose run --rm taflor game export <key>` and `game import` work like `plugin` and `backup`. Before, the image tried to start a program called `game`.
- The install review of a plugin with document types, sheets or dice lists them, under *Manage > Plugins* and in `taflor plugin install`. A system plugin's review said "Contributes: nothing" before.
- The lantern example plugin's tool now switches with the key N. Its old key L is one of the table's pan keys, so the tool never switched on.
- The standalone server answers `/favicon.ico` with Taflor's logo instead of a 404 on every page.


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

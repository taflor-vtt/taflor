# Taflor: specification (draft)

Status: draft, started 2026-12-05. The client half (§1-3, 7, 10, 11) and the server half (§4-6, 8,
9, 12-14) were merged on 2026-12-05 and reworked after review SAS10 the same day. Decisions are in
§15, applied on 2026-12-05, when the migration order also changed to "cut early" (OD-1, §14). The
spec was built from the November 2026 evaluation, the requirements below and read-only
investigations of the PhaseSix code. Those investigations, the reviews and the evaluation are not
part of this repository (Appendix A). No code changes in this phase.

## 0. Requirements (user, 2026-12-05)

R1 Auth: Django auth by default; pluggable auth methods, e.g. "Log in with PhaseSix"
   (PhaseSix becomes an OAuth/OIDC provider); per-game accounts with passwords that are not
   site-wide users (changed by OD-5, 2026-12-05; originally "per-table users").
R2 Setup: two modes. (a) a complete standalone instance, (b) a preconfigured instance
   (PhaseSix, a hosting service). It can pick up an existing Django session, e.g. when it
   runs on a subdomain of the host (`table.example.org`).
R3 Plugins: everything in the table can be a plugin. Existing effects, skins etc. become
   base/example plugins in the repo itself.
R4 Plugin installation: bundled, local filesystem, zip upload, GitHub repo, manifest URL
   (like Foundry).
R5 Strict, well-defined, versioned protocols and APIs for plugins; extensibility from the
   ground up as a base feature.
R6 Documentation: thorough, with plugin authoring guides and how-tos, agent-friendly and
   searchable.
R7 Management: a separate management interface to install plugins and systems; Django
   admin only as fallback.
R8 Systems: extensible character/foe/entity/dice systems (plugins or a separate class
   "systems"). Plugins are pure JavaScript, so the server offers a generic storage protocol.
R9 Server extensions: besides JS plugins, extensions can be standalone Django apps,
   installable via pip, GitHub or local path.
R10 Project: a new, independent project with its own repository, next to PhaseSix (name per
   OD-14). The spec moves there.

## Conventions and glossary

- **MUST**, **MUST NOT**, **SHOULD**, **SHOULD NOT** and **MAY** are used as in RFC 2119.
- The product is called **Taflor** (OD-14). Package and file names use `taflor`.
- **[PhaseSix]** marks where PhaseSix plugs in.
- Rationale lines cite the investigations listed in Appendix A by label: SAS1 client, SAS2
  server, SAS3 prior art (lessons L-C*/L-A*), SAS5 tests and docs, SAS6 PhaseSix and migration,
  SAS7 install, setup and management. Example: "(SAS7 §1.6, SAS3 L-A1)". These investigations
  are not part of this repository.
- Decisions are referenced as OD-n (§15). All of them were made on 2026-12-05, by the user or
  by the team, and §0-§14 follow them.

| term | meaning |
|---|---|
| **instance** | one running installation of Taflor (one database, one set of installed packages) |
| **host** | the deployment adapter that tells the core who may do what and where game content comes from: `TableHost` on the server (§5.8, §12.2), `ClientHost` on the client (§3.5). The standalone host ships with Taflor; PhaseSix ships its own |
| **ClientHost** | the client side of the host: the object passed to `new Table` (§3.5) |
| **game** | the unit a group plays in: its members, tables, documents, system and enabled plugins. (SAS2 called it *scope*; Foundry calls it *world*. "World" is avoided because PhaseSix uses it for a setting with a wiki.) |
| **table** | one virtual tabletop surface of a game, with its objects |
| **object** | an item on a table: token, image, map, note, measure, path, marker, die, … of an **object kind** (§5.2, §7.7) |
| **member** | a user with a role in a game: `gm`, `player` or `viewer` (§4.3) |
| **user** | a Django user: the only kind of principal (§4.1); a **game account** is a user that may log in to one game only |
| **document** | a JSON record in the generic document store (§5.5): an actor, item, journal entry, plugin state, … |
| **actor** | a document type for anything a token can stand for: character, NPC, foe, vehicle, pet |
| **system** | the game rules of a game: entity schemas, sheets, dice, initiative (§8); a plugin of kind `system` |
| **plugin** | an installable package with a manifest `table-plugin.json` (§7.3, §10): kinds `content`, `skin`, `client`, `system`. Plugins are data, CSS and JavaScript, never server code |
| **base plugin** | a plugin bundled with Taflor that the core itself is built from (§7.16) |
| **server extension** | a Django app that extends the server (§9). A plugin MAY require one (`requires` with `type: "server-extension"`, §7.3); installing it is an admin action and needs a restart |
| **provider** | an object implementing one host-facing interface: `TokenSourceProvider`, `LibraryProvider`, `SheetProvider`, `DiceSystem`, `RollLog`, `AuthMethod`, … |
| **capability** | a named feature group a server or table supports (`combat`, `fog`, `docs`, …) and announces in `state` (§6.4). Not to be confused with a plugin's manifest `permissions` (§7.3) |
| **ctx** | the per-plugin API object passed to `activate` (§7.5) |
| **plugin lock** | a game's enabled plugins with pinned versions, integrity and settings (§7.4, §10.6); sent as `state.plugins` (§6.4) |
| **tier** | the trust level of a plugin, T0 to T4 (§10.4) |
| **core** | Taflor without any plugin or extension |

Identifier forms (collected from §5-§10; each is defined where cited):

| what | form | example | defined in |
|---|---|---|---|
| plugin and server extension id | `^[a-z0-9][a-z0-9-]{1,31}$` (at most 32 characters), one namespace for both | `sea-pack` | §7.3, §9.2 |
| short name inside a plugin (catalogue entry, kind, message) | `^[a-z0-9][a-z0-9-]{0,31}$`, no `.` or `:` | `porthole` | §7.3, §10.2 |
| plugin object kind | `<plugin>:<name>` (core kinds bare) | `pbta:clock` | §5.2, §7.7 |
| namespaced wire message | `x.<id>.<name>` | `x.pbta.move` | §6.6, §7.11 |
| persisted catalogue id | `<plugin>:<name>`, the bundled plugins' included; manifests and `ctx` use the short name | `sea-pack:porthole` | §3.6, §7.6, §7.11 |
| plugin data on core records | `data.ext.<id>`, `table.ext.<id>`, prefs `<id>.<key>`, labels `<id>.<key>` | `data.ext.pbta` | §5.3, §7.11 |
| server-written object info | `meta.<extension id>` | `meta.phasesix` | §6.5 |
| error code | `<area>.<reason>`, plugins `x.<id>.<reason>` | `doc.conflict` | §6.3 |

A bare id or kind always belongs to the core. Everything a plugin owns and the server stores, its
catalogue entries and its object kinds, is `<plugin>:<name>`, for the bundled plugins too. Names
in the protocol's own key space (messages, capabilities, settings and pref keys, labels, data
paths) are dotted. (N1, 2026-12-06)

Packages: PyPI `taflor-server` (import `taflor_server`, Django app label `table`) and
`taflor-protocol` (import `taflor_protocol`: schemas + conformance). The JavaScript packages
`@taflor/protocol`, `@taflor/testkit` and the planned `@taflor/client` live in the repository and
are not published on npm from 0.8.0 on: the `@taflor` scope stays reserved there with the
versions published before (§13.4). The JSON Schemas are served at their `$id`,
`https://taflor.org/schemas/<path>.json`. The client's public module for plugins is
`@taflor/api` (§10.8). (NPM0, 2026-12-07)

---

## 1. Goals and non-goals

### 1.1 Goals

G1. **One table codebase, several hosts.** Taflor is an independent project in its own
repository (R10). It runs as a complete standalone instance and as a preconfigured component of
a host such as PhaseSix (R2). Every fix reaches all hosts. (slides p. 2, 11)

G2. **Extensible from the ground up.** Everything the table shows or does beyond a minimal core
is contributed through registries that the core itself uses: effects, skins, frames, styles,
props, object kinds, tools, menus, panels, dice systems, sheets (R3, R5). The existing effects,
skins and catalogues ship as **base plugins** in the repository (R3).

G3. **Strict, versioned contracts.** The plugin API (`api`), the wire protocol (`protocol`), the
manifest schema and the sheet protocol are each versioned with semver, published as JSON Schema
or typed declarations, and tested by a conformance suite (R5; SAS5 §2; SAS3 L-C1, L-C2).

G4. **Install like Foundry, trust like a server.** Plugins come from the bundled set, a local
folder, a zip upload, a GitHub release, a manifest URL or a catalogue (R4). They are installed
locally, verified by hash and pinned per game; nothing runs from a remote URL at play time
(SAS3 L-A7).

G5. **Systems for any game.** Character, foe and entity systems with their own dice and sheets.
Client plugins are pure JavaScript, so the server offers a generic document store (R8; §5, §8).
PhaseSix becomes system and host number one, which exercises the interfaces every day
(slides p. 2).

G6. **Server extensions** as ordinary Django apps installable via pip, a Git URL or a local path
(R9; §9).

G7. **Flexible authentication.** Django auth by default, pluggable methods such as "Log in with
PhaseSix" (OIDC) and game accounts that cannot log in anywhere outside their game (R1; §4.1,
OD-5).

G8. **A management interface of its own** for plugins, systems, server extensions, games, users and
health. Django admin remains only as a fallback (R7; §11).

G9. **Documentation as a deliverable**: authoring guides, how-tos, a generated reference, and
agent-friendly, searchable docs shipped with every install (R6; §13).

G10. **No regression for players.** Performance stays at today's level, measured with the T24
harness before and after each core step (§14.2; slides p. 13; SAS5 §4.2).

### 1.2 Non-goals (for version 1)

N1. **No hosted multi-tenant SaaS in the core.** Hosting services use the preconfigured mode
and their own operations around it.

N2. **No untrusted in-page code.** Third-party code from unvetted sources runs only in
sandboxed iframes (tier T2, §10.4). In-page ES modules (T3) are trusted code installed by an
admin. A frozen `ctx` is not a security boundary (SAS3 L-A8).

N3. **No marketplace or payment handling.** Catalogues are static JSON indexes (SAS3 L-C14),
the official registry's included (§10.12).

N4. **No build step for development.** The core and the plugins are plain ES modules with JSDoc
`@ts-check`, edited and run as they are. A release of `taflor-server` ships pre-built bundles of
the bundled plugins next to their sources (§10.8, plugin bundles), and a host never runs a
build tool. Plugin authors MAY use a bundler for their own output (§10.2).

N5. **No peer-to-peer or Node server in v1.** The server is Django (slides p. 11, option A).
The client keeps its transport behind `Sync`, so a later P2P or Node authority stays possible.

N6. **No server-side JavaScript sandbox in v1.** Dice rules that the server must evaluate are
declarative (§8); arbitrary JS on the server is out of scope (slides p. 10).

N7. **No automatic migration of foreign VTT data** (Foundry worlds, Roll20 exports).

N8. **No database other than PostgreSQL**, now or later (OD-2). Self-hosters get PostgreSQL in the
compose file (§2.6).

What goes into 1.0 and what follows in 1.x is proposed in §14.5. Where §14.5 defers an item, the
MUSTs of its section apply from the release named there.

---

## 2. Deployment modes and setup (R2)

### 2.1 Modes

| mode | what runs | config source | typical user |
|---|---|---|---|
| **standalone** | the Taflor Django project from the `taflor_server` package: one image or `pip install` + CLI | settings stored in the database by the setup wizard and the management UI; an optional operator-owned `taflor.toml` in the data directory and env override them | a GM or group hosting their own table |
| **preconfigured** | (a) `taflor_server` as Django apps inside a host project ([PhaseSix]: `INSTALLED_APPS += ["taflor_server", "<host adapter app>"]`); or (b) the standalone image started with a preset (a hosting service) | the host's settings or `taflor.toml` with a preset; env overrides; keys set there are **locked** | PhaseSix, hosting services |

- An instance MUST know its mode at startup (`[setup] mode = "standalone" | "preconfigured"`,
  or implicitly preconfigured when no data directory is configured and `TABLE_HOST` points to a
  host adapter).
- Config precedence MUST be **env > operator file (`taflor.toml` or host settings) > values
  stored in the DB > defaults**. Every key set by env or the operator file MUST be shown as
  locked ("set by the operator") in the management UI, which MUST NOT offer to change it
  (SAS7 §4.2).
- The setup wizard and the management UI MUST write only the database (an `InstanceSetting`
  table) and the UI-owned `extensions.lock` (§9.5). They MUST NOT write `taflor.toml`; that file
  and env belong to the operator. Otherwise every key the wizard sets would lock itself.

### 2.2 Process models

| model | requirements | used by |
|---|---|---|
| single process | ASGI server (hypercorn, OD-25) with 1 worker; in-memory channel layer; local-memory cache for presence; PostgreSQL | standalone default |
| multi process | Postgres + Redis channel layer + shared cache; any number of workers and containers | preconfigured hosts, larger standalone installs |

Taflor runs on PostgreSQL only, in every mode (OD-2). The image MUST refuse to start more than
one worker unless `REDIS_URL` is set. The health screen (§11) MUST show the active model.
Rationale: in-memory channels and local-memory presence only hold within one process
(SAS2 §5.6).

### 2.3 Data directory (standalone)

```
/data/                          # TABLE_DATA_DIR, the image's volume (PostgreSQL keeps its own)
  taflor.toml                   # optional, operator-owned; never written by the UI (§2.1)
  media/                        # uploads (MEDIA_ROOT)
  plugins/<id>/<version>/       # installed plugins, read-only after install (§10); the default
                                #   filesystem backend of STORAGES["plugins"] (§5.6)
  plugins/.staging/             # extraction target, renamed into place atomically
  extensions/                   # UI-owned: extensions.lock, wheels/, venv/ (§9.5, §10.7)
  backups/
  setup-token                   # only until setup has finished
  secret-key                    # generated when the operator sets no SECRET_KEY (§2.4)
```

Outside the image, an installed package MUST refuse to start without `TABLE_DATA_DIR` unless
`DEBUG` is set (then `$XDG_DATA_HOME/taflor`, else `~/.local/share/taflor`). A checkout uses
`.data` next to `manage.py`. The package's own folder is never the default, since a new virtual
environment loses it (since 0.12.0). An installed package that still has the `.data` folder of
0.11 and earlier in its own folder MUST refuse to start, with or without `DEBUG`, and name that
folder, so the operator moves it instead of starting without uploads, backups or `taflor.toml`.
`taflor serve` and `taflor doctor` create the directory when it doesn't exist yet.

Bundled plugins MUST resolve from the package (`taflor_server/plugins/<id>/`, or the host
adapter's package) and MUST NOT be copied into `/data`. They ship with the
image and are not installs, so `allow_tiers` (§10.10) does not apply to them.
A host's own plugins are bundled plugins from the directories its setting
`TABLE_HOST_PLUGIN_DIRS` lists. The server reads them with Taflor's as one set, under the same
rules: the same manifest checks and load order (§7.4), ids as `<plugin>:<name>` (§7.11), served,
bundled and on for every game alike (§10.8). A host plugin MUST NOT have the id of one of Taflor's
bundled plugins or of another host plugin, and the server refuses to start if one does.

### 2.4 First-run wizard (standalone)

1. **Setup token.** On the first start with an empty database the server MUST generate a
   one-time token, print it to the log and write it to `/data/setup-token`. The wizard MUST NOT
   proceed without it. Rationale: a freshly exposed instance must not be claimable by the first
   visitor (SAS7 §4.1).
2. **Checks**: database reachable and migrated, data directory writable, free disk, process
   model, public URL and allowed hosts (taken from the request, confirmed by the user), a
   websocket round trip. Each check shows a fix hint. The health screen (§11) reuses the same
   checks.
3. **Admin account** (a Django superuser).
4. **Instance**: name, public URL, default language, time zone, upload limits.
5. **Auth methods** (§4): `password` (default), `game-account`, `oidc:<name>` providers. A preset for a
   host's identity provider ("Log in with PhaseSix") fills issuer and scopes, and the admin pastes
   the client id they registered with that provider (§12.4) [PhaseSix].
6. **Base plugins and systems**: the base plugins are pre-selected (§7.16); `standard` is
   the default system. Optional systems come from the bundled set or a configured catalogue
   ([PhaseSix] system).
7. **First game and table**, plus an invite link.
8. Finish: setup MUST lock itself (`setup.completed_at`). Re-opening it MUST be possible only
   through the CLI (`taflor setup reset`).

**Unattended setup.** An operator who deploys from a script or an orchestrator names the first
administrator in the environment (`TAFLOR_ADMIN_USERNAME`, `TAFLOR_ADMIN_PASSWORD` or
`TAFLOR_ADMIN_PASSWORD_FILE`, `TAFLOR_ADMIN_EMAIL`) and the instance settings as in §2.1. The first
start of a new instance (no `setup.completed_at` at all) then creates that administrator and
completes setup without a token. Later starts change nothing, and `taflor setup reset` reopens the
wizard for good. Every secret the server reads from the environment MAY come from a file that
the same variable with `_FILE` names, and without `SECRET_KEY` the server generates one into the
data directory once.

In preconfigured mode there is no wizard. The first admin comes from the host (or
`createsuperuser`), and the plugin and auth configuration comes from the preset.

### 2.5 Presets (preconfigured)

A preset is an operator file (a `taflor.toml` fragment) shipped with the package or by the host, so
everything it sets is locked (§2.1). It sets:
- the allowed install sources and tiers (§10.4)
- catalogues
- preinstalled and required plugins
- auth methods
- the host adapter
- features hidden because the host owns them (accounts, invitations)

Example for a game platform as host [PhaseSix]:

```toml
[setup]
mode = "preconfigured"
host = "platform_table.host.PlatformHost"

[plugins]
sources     = ["bundled"]                 # upgrades only through the image
allow_tiers = ["content", "skin", "iframe"]   # no installed T3, the host's own plugins ship bundled
preinstalled = ["core-effects@1", "standard@1", "platform@1", "skin-platform@1"]
required    = ["platform"]

[auth]
methods = ["host-session"]                # the host's session is the table's session (§4.2)
```

### 2.6 Packaging

| form | contents | MUST/SHOULD |
|---|---|---|
| Docker image `taflor:<version>` | one ASGI process (hypercorn, OD-25), whitenoise for static files, `/data` volume, `HEALTHCHECK` on `/healthz`. The entrypoint runs `migrate`, installs `extensions.lock`, verifies the plugins, then serves. **The documented default install** is the shipped `compose.yaml`: Taflor, PostgreSQL and their volumes (OD-2). `taflor backup` covers the database dump and `/data` | MUST |
| `pip install taflor-server` + CLI `taflor` | needs Python 3.14 or later (OD-24) and a PostgreSQL server (`DATABASE_URL`); `serve`, `migrate`, `createadmin`, `setup reset\|status`, `doctor`, `backup`, `safe-mode on\|off\|status`, `plugin install\|list\|update\|remove\|verify\|link\|enable\|disable\|recheck`, `extension install\|remove\|list` (§9.5), `game export <key>` and `game import <file> --gm <user>` (§11.4), `manage <command>`. `taflor serve` and `taflor doctor` create the data directory, so there is no `init` | MUST. Every management action MUST also exist as a CLI command, for scripting and agents (R6) |
| Django apps in a host project | `taflor_server` + the host adapter in `INSTALLED_APPS`; `TABLE_*` settings; URLs included under a prefix or a host name | MUST ([PhaseSix]) |

### 2.7 Running on a subdomain of a host (table.example.org)

Covered by §4 (session sharing or OIDC). From the client side: when the table and a host's sheet
pages share a site, sheets MAY stay on the host origin. The host MUST then allow framing through
`frame-ancestors` for the table origin, and the table's CSP `frame-src` MUST list the host origin
(§10.9). When they don't share a site, the sheet protocol's token handshake (§7.14) applies,
because third-party cookies do not reach the frame (SAS2 §2b, SAS7 §4.4).

---

## 3. Architecture and packages

### 3.1 Repositories and packages

The Taflor repository (R10) lives on Forgejo (lorebase, OD-13), next to PhaseSix, with a public read-only mirror on a public forge that links back to lorebase for issues and changes. Its layout is
aligned with the migration plan (SAS6 §3):

```
taflor/
  server/          pip "taflor-server", Python package taflor_server (Django app label "table")
    taflor_server/
      static/table/js/…      the client, served as Django static files (no build step)
      plugins/<id>/…         bundled base plugins (§7.16)
      plugins/<id>/_bundle/  a code plugin's pre-built bundle (release builds only, §10.8)
      manage/                management UI and setup wizard (§11)
      standalone/            settings, urls, asgi of the standalone project; CLI
      testing/               FakeHost, the PhaseSix-like stand-in host and fixtures (§14.2),
                             socket test client, conformance runner (§13)
  client/          "@taflor/client": the same client files as a package for non-Django hosts (later)
  protocol/        pip "taflor-protocol", JS "@taflor/protocol" (not on npm): JSON Schemas
                   (messages, manifest, registries, sheet protocol), conformance scenarios,
                   PROTOCOL_VERSION, API_VERSION
  testkit/         "@taflor/testkit" (not on npm): fakeHost, mountPlugin, perf probe (§13)
  plugins/         sources of the base plugins (if they are developed outside server/; §7.16)
  scripts/bundle/  the plugin bundler, a pinned esbuild (§10.8), not shipped
  docs/            documentation site sources (§13)
```

[PhaseSix] A host's adapter lives in the host's own repository: a Django app with the server
adapter, sheet panels and MCP specifics, and its client plugins and system data as that app's
static files (§12.1). The PhaseSix team writes PhaseSix's adapter for the switch (§14.2 SW).

- Licences (OD-4): `taflor-server` (the `server/` tree) is GPL-3.0-or-later; `@taflor/client`, `@taflor/protocol` (schemas and conformance scenarios) and `@taflor/testkit` are MPL-2.0, so client plugins may use any licence. The repository MUST be REUSE-compliant: an SPDX header or a `.license` file for every file, the licence texts in `LICENSES/`, and `reuse lint` in CI. An inventory (`docs/assets.md`) lists every bundled third-party asset (fonts, icons, libraries, patterns, sounds, images) with its source and licence; an asset without a known source is replaced or removed before the first public release. Contributions are accepted under the DCO (`Signed-off-by`), checked in CI.
- The client and the server MUST ship in one release of `taflor-server`, so `PROTOCOL_VERSION`
  on both sides never diverges in a deployment (SAS6 §3).
- `@taflor/protocol` MUST be the single source of the schemas. Server validation, client types
  and the conformance suite MUST be generated from it or checked against it (SAS5 §2).

### 3.2 Layers

```
  ┌──────────── plugins (content, skin, client, system) ─────────────┐   §7, §8
  │            ctx API (api x.y)          sheet protocol v1          │
  ├────────── client core ───────────┬───── ClientHost (§3.5) ───────┤
  │ Table shell, Camera, ObjectStore,│ standalone host / [PhaseSix]  │
  │ Selection, Transformer, Access,  │ host: identity, providers,    │
  │ registries, plugin loader, Sync  │ prefs, files, theme, i18n     │
  ├───────────── protocol (websocket + HTTP, protocol N) ────────────┤   §6
  ├────────── server core ───────────┬───── TableHost (§12) ─────────┤
  │ consumer, operations, protocol,  │ standalone host / [PhaseSix]  │
  │ fog, combat, documents, registry,│ host: roles, providers, dice, │
  │ plugin manager, management UI    │ rolls, panels, page config    │
  ├──────────── server extensions (Django apps, §9) ─────────────────┤
```

Rules:
- The core MUST NOT import host, system, plugin or server extension code. A host, plugin or server extension
  reaches the core only through `ctx` (client), `taflor_server.api` and registries (server), and
  the protocol. An import contract checked in CI MUST enforce this (SAS6 S2: `import-linter` on
  the server; on the client, a lint that allows only `@taflor/api` in plugins).
- Whatever a plugin can reach is API (SAS3 L-A2). Core internals MUST NOT be exposed by bare
  specifier (§10.8).

### 3.3 Client/server split

| concern | authority | client role |
|---|---|---|
| object state, fog, combat, dice results, permissions | server | renders and predicts; never trusted |
| catalogue ids (frames, styles, effects, ...) | server validates against the registry of the enabled plugins (§3.6) | renders; an unknown id falls back to the default |
| plugin state | server stores namespaced data (§7.11, §5) | owns the meaning |
| derived values of systems | system JS, optionally also run by the server (§8; SAS3 L-C7) | shows them |
| per-device settings (performance, reduced effects) | client only | localStorage |

### 3.4 Sync (client transport)

`Sync` keeps the realtime transport only: objects, table settings, live events (ping, ruler,
cursor, view pull), game messages (showcase, combat, dice, fog), presence, and namespaced plugin
messages. The data methods that fetch host content over HTTP today (token sources, props, plot,
world, portrait, keep-as) MUST move to `ClientHost` providers (SAS1 §2b: 11 of 31 methods).
Implementations: `SocketSync` (websocket), `OfflineSync` (in-memory authority for the dev harness,
tests and demos), `SnapshotSync` (read-only preview). Every implementation MUST pass the client
part of the conformance suite (§13.2, in-process JS runner).

```js
/** @typedef {Object} Sync  (api 1.x; the full list is generated from @taflor/protocol) */
{
  connect(), setReadOnly(readOnly),
  create(kind, props) → Promise<id|null>, update(id, patch, fling?), preview(id, patch),
  delete(id), duplicate(ids, x, y), convert(ids, to),
  updateTable(patch), setSavedViews(views),
  ping(x, y), ruler(from, to), rulerClear(), cursor(x, y), cursorLeave(), pullView(rect, c),
  showcase(source|{object}|null), combat(request), die(id, action, value?), fogReset(id), removeBattlemap(id),
  send(type, payload, {request?}),     // "x.<plugin>.<name>" only (§6.6, §7.11)
  doc(type, payload) → Promise,        // "doc.*" (§6.6), used by ctx.documents
  on("message"|"status"|"queued"|"protocol", fn) → unsubscribe,
}
```

### 3.5 ClientHost

`new Table(root, {sync, host, plugins})`. Every part of the host is optional. A missing part
hides its feature, which is how the table already treats missing panel and preference URLs
(SAS1 §1c).

```js
/** @typedef {Object} ClientHost */
{
  identity: { me: {userId, role, name}, members: Member[], gmIds: number[],
              myActors: ActorRef[], loginUrl?: string, backUrl?: string },
  tokens?:  TokenSourceProvider,    // list(query, filters) → TokenSource[]; portrait(tokenId); filters; groups
  library?: LibraryProvider[],      // {id, label, icon, browse(query, cursor), add(item, at) → ObjectSpec[], keepAs?(objectId, kind)}
  sheets?:  SheetProvider,          // url(ref) → string|null; origins: string[]
  rolls?:   RollLog,                // history(cursor)
  dice?:    DiceConfig,             // {roller, manualRolls, game, notation, spec?}: the dice log's roll field (since 0.12.0, §8.5)
  prefs:    PreferenceStore,        // get(key), set(partial); default: localStorage
  files:    { upload(file, at, opts), setCloth(file|null) },
  theme:    { skin: string },       // a `skins` registry entry, "<plugin>:<name>" (§7.6)
  i18n:     { lang: string },
  capabilities: Set<string>,        // from state.capabilities (§6.4); e.g. a host's master tables drop "players", "combat", "view-pull" (§12.2)
}
```

The page MUST pass the host configuration as one JSON document, `#table-config`, with the enabled
plugin lock (§10.6). Its schema is `page-config/v1.json` in `@taflor/protocol`:

```js
{ table_id, ws_url, csrf_token, debug, labels, host_id,
  identity: { me: {userId, role, name, locked?}, members, gmIds, myActors, loginUrl?, backUrl?, backLabel?, links? },
  host: { tokens?: {sourcesUrl, portraitUrl}, library?: {url, providers}, sheets?: {character?, foe?,
          pet?, vehicle?, origins, v1?, kinds?: [{provider, kind, url, by}]}, docs?: {creatable, accessUrl?, characters?, system?},
          rolls?: {url}, dice?: {roller, manualRolls, game, notation, spec?}, props: {url},
          prefs: {url, initial, dice: {url, initial}},
          files: {uploadUrl, clothUrl, maxUploadMb, replaceUrl?}, theme: {skin}, i18n: {lang} },
  plugins: [ /* lock entries as in state.plugins, each with manifest?: {kind, requires,
                contributes, performance, styles, labels, sheets} for the loader, and
                frames_url?, content?: {title} */ ] }
```

- The provider parts are URLs and initial values; the client builds the provider objects from them
  (`clientHost.js`). An optional provider is left out when the host has none (no token providers,
  no library for this user, no roll log), and the client hides its feature.
- The core fills identity and its own providers from the other `TableHost` methods. The host's own
  parts come from `TableHost.page_config()` (§5.8): the way back (`backUrl`, `backLabel`) and the
  links beside it (`links`), the
  user's actors, whether the table opens locked, sheets and the theme. Only the GM and the players
  get `myActors` and `sheets`. `sheets.v1: true` opts the host's sheet frames into the sheet
  protocol v1 (§7.14). Without it they get the legacy messages only.
- The four keys of `sheets` open the sources of any provider but `docs`: `character` the kinds
  `character` and `npc` by their source id, `foe` the kinds `foe`, `plot_foe` and `world_foe`,
  `pet` and `vehicle` their kinds, these by the token's id. `sheets.kinds` names more sheets of
  the host, by provider and kind: `url` has `{id}`, the source's id for `by: "source"` and the
  token's for `by: "token"`. Their origins join the page's `frame-src` as the four keys' do. A
  source of provider `docs` opens only a plugin's sheet (§7.14), never one of the host's.
- `dice` (since 0.12.0) goes to the GM and the players of a table with the capability `dice`
  where the host switches the dice log's roll field on (`host.dice.roller`). Without the switch
  the page has no `dice`, and the core doesn't ask the host's dice system for the page.
  `roller` is then true, `manualRolls`, the game's real dice (`dice.manual_rolls`, §8.5), `game`, the
  table's game, under which the browser keeps the user's last rolls, and `notation`, how the
  server reads a roll: `spec` by the game's declarative spec, with `spec` its `explode`,
  `success` and named `rolls`, `standard` the core's `NdS±M`, `host` the host's own dice system.
- `docs.creatable` lists the subtypes of the game's system the user may create,
  `[{system, type, subtype, title?}]`, for the GM and the players on a table with the capability
  `docs`. The Add menu's "New …" entries come from it (§5.5).
- `docs.accessUrl` is the GM's route to a document's access (§6.9), with `{id}` for the
  document. The core sets it on tables with the capability `docs` for the GM only, and the table
  offers the access dialog with it (§5.5).
- `docs.characters` and `docs.system` (since 1.4.0) give the table its "Characters" button and
  drawer, where the host switches them on (`host.docs.characters` of `page_config`). The drawer
  lists the actors of `system` the user may read (`doc.subscribe`), opens their sheets, has a "New …"
  button for each actor subtype in `creatable` and lets the GM place a token of one. The page puts the
  button beside the way back. The button closes the drawer too, and gets the focus back when the
  drawer is closed with its close button or with Escape in it.
- `hints` (since 1.1.0) are what the pickers say when they list nothing, from
  `TableHost.empty_hints()` (§5.8), for the GM and the players: `tokens` for the token picker,
  `tokenKinds` by kind, `libraries` by library id, `library` for any other library and `props` for
  the prop picker. A hint is `{text, links?}`, and its links open in a new tab. The client shows a
  hint only for a list that is empty without a search or a filter, and the core's neutral text
  where the host gives none.
- `frames_url` is the folder of the game's system plugin on the frames route (§10.8), ending in
  `/`, when that plugin is installed for the whole instance and has a `frames` directory: the
  table loads the manifest's `sheets` from below it. Documents open only in their system's
  sheets (§8.3), so no other plugin gets one, whatever its manifest declares, and the loader
  registers sheets only of a plugin of kind `system`. Game-scoped and bundled plugins have none.
- `content` (since 1.8.0) marks the installed content plugins whose `systems` name the game's
  system, when that system has a `frames_url`. `title` is the plugin's title in the page's
  language. The table tells the system's sheets of them and reads their files for them (§7.14).
  A version range in `systems` doesn't count here. A pack that needs one puts it in `requires`.
- `documents: true` (since 1.8.0) marks the game's system when it has a `frames_url` and its
  manifest has the permission `documents` (§7.3). The table then offers its sheets the other
  documents of the system (§7.14).
- A denied user's page carries only `table_id`, `identity` (`me`, `loginUrl` and the host's way
  back, `backUrl` and `backLabel` from `TableHost.denied_links()`, §5.8), `labels` and `debug`.
  The core never asks `page_config()` for a denied page.

[PhaseSix] implements every provider over its existing endpoints. The standalone host implements
identity, prefs, files and library over the document store (§5) and leaves sheets to systems.

### 3.6 Registries (shared ids)

- Every catalogue (§7.6) is a registry keyed by id. The core and the plugins fill the client
  registries at activation.
- The server MUST learn the ids that persisted data may name from the plugins' manifests
  (`contributes`, §7.3), merged with the core's own. It MUST NOT learn them from parsing JS
  source. This replaces the hand-kept Python mirrors and the regex sync tests of today (SAS1 §1a:
  15 tuples, 10 tests).
- A persisted id MUST be `<plugin>:<name>`. Bare ids are the core's own entries and its
  reserved values (`none`, `own`, `image`) (§7.11).

### 3.7 Versioning

| artefact | version | compatibility rule |
|---|---|---|
| plugin API (`ctx`, `@taflor/api`) | `API_VERSION` semver | plugins declare `api: "^1.2"`; minor adds only; deprecations warn with `since`/`until` for at least one minor (SAS3 L-C13) |
| wire protocol | `PROTOCOL_VERSION` integer (§6) | plugin messages are namespaced and never bump it (SAS2 §5.4) |
| manifest schema | `manifestVersion` integer | the server accepts the current one only. Unknown fields are refused with an error naming the field. A minor release MAY add optional fields to the current `manifestVersion`, which a server before it refuses (the registry fields of §7.3 came with 1.2). Anything else comes with a new `manifestVersion`. Plugin-specific extras go only in top-level fields named `x-<name>`, which the server ignores. The server extension descriptor follows the same rule (§9.2) |
| sheet protocol | `v` integer in the handshake (§7.14) | both sides announce supported versions |
| plugin | its own semver | `requires` ranges (§7.3) |

---

## 4. Authentication and identity (R1)

### 4.1 Principals

- Every principal that acts on the server MUST be a Django user (`AUTH_USER_MODEL`), so groups, ownership, presence, rolls and preferences key on one id. Anonymous viewers are the only exception (§4.3). (SAS2 §2: 9 places key on `User.pk`; a second principal type would touch all of them.)
- A **game account** is a user created for one game with a username and password that are valid only there. It MUST be marked by a one-to-one `GameAccount(user, game, username, created_by)` row; the username MUST be unique per game, not per instance. The Django `User.username` is synthesized as `ga+<game pk>+<username>` (unique per instance, valid Django username characters, never shown); people see `GameAccount.username`. So that the synthesized name always fits Django's 150 characters and charset, `GameAccount.username` MUST be at most 64 characters and match Django's username characters (letters, digits, `@ . + - _`).
- Game accounts MUST NOT log in through any other auth method, MUST NOT be staff or superusers, and MUST be refused (403) on every endpoint outside their game. The core enforces this in one middleware and in the websocket connect. The middleware MUST allow: static files; `/plugins/` (instance plugins and their own game's game-scoped plugins, §10.8); logout and their own password change; `/g/<game>/…` of their game; and the table endpoints (`/ws/table/<id>/`, `/api/v<n>/tables/<id>/…`) and game endpoints (`/api/v<n>/games/<game>/…`) whose table or game belongs to their game. Everything else is refused.
- An **external identity** `(issuer, subject)` links a user to an OIDC provider (§4.2). One user MAY have several.

### 4.2 Auth methods

```python
class AuthMethod(Protocol):
    id: str            # "password", "game-account", "oidc:phasesix", "host-session"
    label: str         # i18n key
    def login_url(self, request, next: str, game: Game | None = None) -> str: ...
    def urls(self) -> list[URLPattern]: ...   # mounted under /auth/<id>/
    # A successful login ends in django.contrib.auth.login(request, user, backend=…)
```

- The set of enabled methods MUST be configurable (`[auth] methods` in `taflor.toml` or a preset, §2.5, or the host's settings); the login page lists them.
- Built-in methods the core MUST ship:
  - `password`: Django `ModelBackend`. Optional self-registration with e-mail activation (setting, default off) is 1.x (§14.5). In 1.0 accounts come from the admin and from invites.
  - `game-account`: `GameAccountBackend.authenticate(request, game=…, username=…, password=…)` on a per-game login page (`/g/<game>/login/`).
  - `oidc:<name>`: an OpenID Connect relying party with configured `issuer`, `client_id`, optional `client_secret`, `scopes`; authorization code flow with PKCE. For a host's identity provider such as "Log in with PhaseSix", the instance admin registers the instance with that provider (§12.4) and enters the client id; there is no secret. It maps `(issuer, sub)` to a user via external identities, creating one on first login if the provider's switch allows it (per provider, default off, decided 2026-12-08). Following an invite always may create the account, since the invite admits the person. Providers are set on the Users and auth screen (database) or in `[auth.oidc.<name>]` of `taflor.toml`, which locks what it sets (§2.1). A `client_secret` comes only from env or `taflor.toml`, never from the database. Logging out ends the Taflor session only. RP-initiated logout at the provider is 1.x (§14.5). A first OIDC login MUST NOT be linked to an existing user by e-mail address (an IdP that lets users set any address would allow account takeover). It links only through an explicit "connect account" step that the user starts while logged in. Library: an existing RP library, no own crypto (SAS2 §2a; choice OD-26).
  - `host-session`: the host's existing Django session is the table's session (preconfigured mode, same deployment, §12.5). Nothing to log in to, so it needs no `AuthMethod` object: the host's own login is the one the table uses.
- Server extensions MAY register further methods (§9.3).
- Passwords MUST use Django's hashers and validators. Login endpoints MUST be rate limited per IP and per username.

### 4.3 Roles

- A user's role at a table is one of `gm`, `player`, `viewer`, `denied`. It comes from `TableHost.role_for(table, user)` (§12.2 for PhaseSix; the standalone host derives it from game membership).
- `viewer` sees exactly what players see and changes nothing; it MAY be granted to anonymous visitors if the game allows public viewing. Anonymous viewers have no user id: they get no saved views, preferences or per-user groups.
- The role is fixed when a socket connects. The server MUST re-check it while connected (default: at most every 10 s, on the next message or broadcast) through `TableHost.recheck_role` and close the socket with 4403 when access ended (SAS2 §1.5), after a `role.denied` error. When it closes a socket for a changed role that keeps access, it uses an ordinary code and sends no error, so the client reconnects with the new role.
- Instance administration (installing plugins and extensions, §10.5, §11) needs the instance role `admin`: Django `is_superuser` or the permission `table.manage_instance` (§11.1). Game creation needs a setting-controlled permission (default: any instance user).

### 4.4 Sessions, websocket and cross-origin parts

- HTTP and websocket MUST authenticate with the same Django session (cookie). The websocket stack MUST check the origin with `AllowedHostsOriginValidator` and authenticate with `AuthMiddlewareStack` (Channels). Today `AuthMiddlewareStack` wraps the URL router and the validator wraps each websocket route; any order with the same effect is fine. (SAS2 §2)
- Session cookies SHOULD be `Secure`, `HttpOnly`, `SameSite=Lax`.
- Sheets and panels from **another site** (§8.3) MUST NOT rely on cookies (third-party cookies are blocked). The table hands such an iframe a short-lived token bound to the sheet's origin and ref, in the `auth` message of the sheet protocol (§7.14), obtained from the host's sheets provider, or the sheet runs its own OAuth flow. Sandboxed T2 frames get no token (§7.14).
- Scripts and agents use **personal access tokens** (bearer, only the digest stored, revocable, per-user cap, rate limited) or OAuth access tokens of a configured provider. Tokens MUST carry the user's rights and no more. Both come in 1.x, together with the standalone instance's MCP endpoint (§12.3, §14.5). In 1.0 the HTTP API takes the session only (§6.9).

### 4.5 Invites and membership (standalone host)

- A GM invites through links that carry a random, revocable token (not derived from object fields) with an optional role (`player` default, `viewer`), expiry and use count.
- Following an invite asks the visitor to log in with any enabled method or to create a game account. The result is a membership `(game, user, role)`.
- On the game page, a game's GMs change a member's role (`gm`, `player`, `viewer`) and remove members. A game MUST keep at least one GM: the last GM can neither step down nor be removed. Both changes are checked again under a lock on the game's memberships, so a GM demoted or removed meanwhile changes nothing.
- A GM sets a new password for a game account of their game that is not a GM itself, and never their own (they use their password page): game accounts have no e-mail for a reset. The password validators run, and the account's sessions end. A fellow GM's account stays theirs.
- GMs delete a table of their game after a confirmation page (`api.delete_table`).
- Each of these changes writes an audit row of the game (§11.1): `member.role`, `member.remove`, `game_account.password` (never the password) and `table.delete`.
- A host such as PhaseSix keeps its own membership rules behind `role_for` (§12.2).

### 4.6 A host as identity provider (hook for §12.4)

Taflor MUST NOT contain host-specific auth code. "Log in with <host>" is an `oidc:<name>` method configured with the host's issuer URL, for PhaseSix `oidc:phasesix`. The provider side lives in the host's repository (§12.4).

---

## 5. Data model and generic storage (R8)

### 5.1 Entities

| model | key fields | notes |
|---|---|---|
| `Game` | `key` (unique slug), `name`, `system` (a system id, §8.1), `settings` JSON (the plugin lock, §7.4/§10.6, and game-scope plugin settings, §7.12), `public_view` | the standalone host owns games; a host such as PhaseSix links its own records to games (§12.2) |
| `Membership` | `game`, `user`, `role` | standalone host only; other hosts answer `role_for` themselves |
| `GameAccount` | `user` 1:1, `game`, `username` | §4.1 |
| `Table` | `game`, `name`, `background_color`, `cloth_image`, `settings` JSON, `start_view` JSON | `settings` holds core table settings and `ext.<plugin>` |
| `TableObject` | UUID pk, `table`, `kind`, `name`, transform (`x, y, width, height, rotation`), `z`, `layer`, `hidden`, `locked`, `file`, `data` JSON, `source` JSON, `fog_explored`, `fogged`, `unfit` (§7.7), `controlled_by` M2M user, `created_by` | `source` §5.4; no FK into any game-content model |
| `Combat`, `Combatant` | as today | core; initiative values come from the system (§8.5) |
| `SavedView` | `table`, `user`, `key`, `name`, `x, y, scale`, `position` | |
| `UserPrefs` | `user`, `game` (null: the instance scope), `values` JSON object | one row per user and scope; namespaced keys `<plugin>.<key>`, a game's values override the instance's key by key; replaces today's fixed-column dice/table preference models (OD-9). The core's own preferences carry the ids of the base plugins they move to (§7.16) and `core`: `token-frames.frame`, `pings.style`, `cursors.style`, `trails.style`, `core.color` (absent: the automatic colour), `dice-skins.skin`, `dice-effects.effects`, `dice-effects.tint` |
| `Document`, `DocumentAccess` | §5.5 | |
| `RollRecord` | `game`, `table` (null), `user` (null), `actor` (the `SourceRef` or null), `roll_id`, `at`, `entry` JSON (the log entry, §8.5), `visibility`, `created_at` | the core's `RollLog`, which a host returns from `roll_log`. A game has one log, this one or the host's own (§8.5) |
| `PluginRecord`, `ExtensionRecord` | | installed plugins and server extensions; defined in §10.2 |

- All models MUST keep the Django app label `table` for the table models (`Table`, `TableObject`, `Combat`, `Combatant`, `SavedView`), so existing PhaseSix data migrates without renaming tables (§14.3).
- Game-content models (characters, foes, plots, wiki pages) MUST NOT be referenced by foreign keys from core models. Hosts keep links in their own tables (§5.4, §12.2). (SAS6 §1, SAS2 §5.1)

### 5.2 Object kinds

- `kind` MUST be an open string (no model `choices`, `max_length` 80: a 32-character plugin id, `:` and a 32-character name fit with room to spare), validated against the kind registry at run time, so a new kind needs no migration. (SAS2 §4: today `max_length=10` with choices)
- Core kinds have bare names: `image`, `map`, `token`, `note`, `prop`. Plugin kinds MUST be named `<plugin>:<name>`, the bundled plugins' too: `markers:marker`, `paths:path`, `dice:die`, `measure:measure`, `gminfo:gminfo`, `media:audio` and `media:video`.
- Each kind declares layer and placement defaults, size rules, whether battlemaps carry it, which fields players may create and change, a JSON Schema for `data`, and its data-key policies (§5.3). The server learns these from the plugin manifest's `contributes.objectKinds` (§7.3, §7.7) or from a server extension's `object_kinds` registry (§9.3), never from client code.
- A server MUST keep objects of kinds whose plugin is disabled or missing, send them unchanged (to players without what §5.3 keeps for the GM, such as the `data.ext` of a plugin the game doesn't load) and reject changes to them (updates, previews, copies, new objects of the kind) with error code `kind.unavailable`. The GM MAY still delete them. The client renders them with the generic fallback.

### 5.3 Data-key policies

`TableObject.data` is shared by the core, the system, the host and plugins. Each key MUST have a policy, declared by whoever owns the key:

```json
{"kind": "token", "key": "health",          "writable_by": "controller", "visible_to": "all"}
{"kind": "token", "key": "protection_used", "writable_by": "server",     "visible_to": "gm", "when": {"source.kind": "foe"}}
{"kind": "token", "key": "conditions",      "writable_by": "server",     "visible_to": "all", "hidden_by": "hide_conditions"}
{"kind": "token", "key": "hide_conditions", "writable_by": "gm",         "visible_to": "gm"}
```

- `writable_by`: `server` (only the server and providers write it; client patches never change it), `gm`, `controller` (GM or a user who controls the object), `player-permission:<switch>` (guarded by the table's player permissions).
- `visible_to`: `all` or `gm`. `hidden_by` names a GM switch key that hides the key from players while true.
- The server MUST apply these policies when it validates patches and when it shapes objects for players. Keys without a policy are refused (`payload.invalid`), except under `data.ext.<plugin>` (the plugin's own namespace, policy from its manifest; default `controller`/`all`). A patch to `data.ext` changes only the plugins it names; `null` removes a plugin's part.
- **A plugin's own keys** (since 1.12.0). A manifest's `dataPolicies` (§7.3) cover the keys at the top of the plugin's part `data.ext.<plugin>`, each with everything in it. The version the game uses now decides, for sockets that connected before a change too.
  - A part is a JSON object. A new one that is none is refused (`payload.invalid`). One stored before 1.12.0 stays: it may be sent back unchanged, and it goes to the GM only while a policy for the kind hides anything.
  - Players MUST NOT receive a key with `visible_to: "gm"`, or one whose `hidden_by` switch is stored with any value but `false` and `null`. A switch without an entry of its own is `gm`/`gm`, and a written one MUST be a boolean. A part with nothing left for players is left out.
  - The part of a plugin the game doesn't load goes to the GM only, and only the GM and the server write it. The ids of the host and of the game's server extensions count as loaded, unless a plugin with the same id is bundled, or is or was installed for the game or the instance, and the game doesn't load it. So the data of a removed plugin stays with the GM, and what a host or an extension keeps under such an id goes to the GM only until the game loads the plugin again.
  - A written part replaces the stored one key by key. A key its writer may not write keeps its stored value, and so does a key a player doesn't get. The server sends no error for it. `null` removes the keys its writer may write, and the part when nothing is left.
  - A policy gives nobody a new right: who may change an object's data at all is decided as for its other keys. `player-permission:<switch>` names a switch of the table's player permissions without a dot (`edit_all`, `ping`), any other counts as `gm`.
  - `when` looks at the source the token has now. When it loses the source (`api.source_removed`), the policy no longer covers it and players receive the key. A secret SHOULD NOT depend on `when` alone.
  - A change of a hidden key still sends players an `object.upserted` (§6.7), which looks like the one before.
- Policies come from the host's token source providers, from server extensions (the `data_policies` registry, §9.3) and from the core, in that order of precedence. The core declares a policy for every key of its own kinds (§5.2). Its keys are `controller`/`all`, except those the table's player permissions guard (`player-permission:<kind>.<property>`, e.g. a note's `text`), a marker's `color` (`server`: the creator's colour) and GM info (`gm`). A key a token's source mirrors (`SourceRecord.mirrored_keys`) is its provider's: without a declared policy it is `controller`, and the write-back decides (§5.4).
- (SAS6 §1 #7: today `SERVER_DATA_KEYS`, `GM_DATA_KEYS`, `GM_FOE_DATA_KEYS`, `PLAYER_HIDDEN_BY` are hard-coded.)

### 5.4 Source references and ownership

```json
"source": {"provider": "docs", "kind": "actor", "id": "6f1c…"}
"source": {"provider": "phasesix", "kind": "character", "id": "12"}
```

- A token MAY link one source. `provider` names a registered `TokenSourceProvider` (§8.4), `kind` and `id` are the provider's (strings). The core treats the reference as opaque.
- The provider resolves a reference to a `SourceRecord`: name, image, footprint, initial `data`, mirrored keys, owner users and initiative spec (§8.4). A provider MAY give the initial `data` through its optional `initial_data(table, ref)` instead (since 0.7.1), which the core calls only when it creates or copies a token, never for a table's state. Likewise it MAY leave the initiative spec None and give it through its optional `initiative(table, ref)` (since 0.8.0), which the core calls only when a token joins the combat or rolls initiative.
- **Mirrored keys** (e.g. `health`) are kept equal to the source by the provider: the host calls `api.sync_source(ref, values)` when the source changes. A token's name is its own, copied from the record when it is placed. When the source is renamed the host calls `api.rename_source(ref, name, old=old_name)` (since API 1.2.0): a token numbered after the old name keeps its number ("Ghoul 3" becomes "Ghast 3"), every other token takes the new name, one the GM gave it by hand included. A client patch to a mirrored key goes through `provider.apply_token_patch(token, patch)` inside the server's transaction, which writes the source and returns the patch to store (write-back, e.g. a pet's health). (SAS6 §1 #6)
- **Ownership**: the users who own the source control the token. The object's wire shape carries `owner` (§6.5). A token without a source is controlled only through `controlled_by`.
- If a source disappears, the provider tells the core (`api.source_removed(ref)`); the token keeps its last data and loses the link.

### 5.5 Document store

For systems that exist only as JavaScript plus data, the server stores their entities (R8). (SAS2 §3, SAS3 L-C6, L-A4, L-A5)

```python
class Document(Model):
    id = UUIDField(primary_key=True)
    game = ForeignKey(Game)
    system = SlugField()            # plugin id of the schema owner ("dnd5e", or a plugin's own id)
    type = SlugField()              # "actor", "item", "journal", "roll-table", "plugin-state", …
    subtype = SlugField()           # "character", "npc", "weapon", …, never blank
    schema_version = PositiveIntegerField()
    name = CharField(max_length=200)
    data = JSONField()
    image = FileField(null=True)    # the picture, under docs/<game>/ (§5.6)
    parent = ForeignKey("self", null=True)   # embedded documents (an actor's items)
    owner = ForeignKey(User, null=True)
    default_access = SmallIntegerField()     # 0 none, 1 limited, 2 observer, 3 owner
    revision = PositiveIntegerField()
    created_at, modified_at

class DocumentAccess(Model):
    document, user, level
```

- **Types:** a document's `(type, subtype)` MUST be declared in the manifest `types` (§7.3, §8.2) of plugin `system`, in the version the game's lock pins. Only a plugin of kind `system` declares types other than `plugin-state`. A `client` plugin MAY declare `plugin-state` subtypes for its own state. A new document gets the `schemaVersion` its subtype has in that version. A plugin that isn't in the game's lock gets no writes (`doc.invalid`).
- **Validation:** every write MUST be validated against the JSON Schema the owning plugin declares for `(type, subtype, schema_version)`, plus core limits (default 256 KiB per document, nesting depth 32). Invalid writes are refused with `doc.invalid` and the schema path.
- **Document schemas** have limits of their own, larger than an object kind's (§7.7) because a system's actors carry items, spells and abilities: at most 256 KiB per schema file and 8,192 expanded nodes, with the keywords an object kind's schema may use plus `x-taflor-limited`. The server validates within a step budget, so a document at the limits can't hold the server.
- **Access:** GMs have level 3 on every document of their game. A player's level is the maximum of `default_access`, their `DocumentAccess` row and 3 for the owner. `default_access` counts for players only: a viewer gets only what a `DocumentAccess` row gives them, and an anonymous viewer of a public game (§4.3) gets no documents at all. `limited` (1) sees `name`, the picture and the keys of `data` whose property in the schema's top-level `properties` carries `"x-taflor-limited": true`, with everything below them. `observer` (2) reads everything, `owner` (3) writes and deletes. The server MUST shape every document per reader.
- **Who creates:** the GM creates documents of every declared `(type, subtype)`. A player creates documents of the subtypes the system marks `playerCreatable` (a player character) and owns them. The GM's documents other than `plugin-state` ones have no owner and `default_access` 0, a player's have `default_access` 0, and the GM grants access afterwards. An embedded document's `parent` MUST be a document of the same game that the user may write.
- **Starting data:** a new document's `data` is its subtype's starting data with the `data` its creator sends over it, key by key at the top level. The starting data is the subtype's `initialData` in the manifest (§7.3) or, without it, what the `default` values of its schema give. An install refuses `initialData` that doesn't fit the schema. A create refused for a value that only the starting data gave names the system and the subtype. The table's Add menu has a "New …" entry for every subtype the user may create, from the page configuration's `host.docs.creatable`: it sends `doc.create` with empty `data` and opens the new document's sheet.
- **Setting access:** only the GM sets `owner`, `default_access` and the `DocumentAccess` rows, with `doc.access` (§6.6) or its HTTP twin (§6.9). `owner` and the users given levels MUST be members of the game, users with a role in it, else the change is refused with `payload.invalid`. The management interface's documents list (§11.1) and the table's access dialog both use them. The table offers that dialog only to the GM, only on tables with the capability `docs`, and only on document-backed sheets and tokens whose source is provider `docs`, so a table without `docs` keeps its token menu and panels as they are. An owner who is a player can't change access, and `doc.update` never touches it.
- **Concurrency and patches:** updates carry the `revision` they are based on. A stale revision is refused with `doc.conflict` and the current revision. An access change (`doc.access`) gives the document and its embedded documents a new revision too, so a write based on the revision before it gets `doc.conflict`, and a reader can tell an older shape of the document from the one under the new access. A patch is an RFC 6902 JSON Patch of at most 100 operations on the object `{name, data}`: its paths are `/name` (`replace` and `test` only) or `/data` and below. `owner`, `default_access`, `system`, `type`, `subtype`, `parent`, `schema_version`, `revision` and the picture are never patched. The server checks the user's level before it evaluates a patch, so a `test` operation tells nothing to a user who may not write.
- **Pictures:** a user who may write a document uploads its picture through `POST …/docs/<id>/image/` (§6.9), with the checks of §5.6. It goes out as `image_url`, to `limited` readers too. A URL in `data` is never used as a picture, so nobody can point a token at another site.
- **Schema migrations:** a system ships ordered migration steps (manifest field `migrations`, §7.3), declarative JSON only in v1 (OD-6). A `client` plugin MAY ship them for its `plugin-state` subtypes, and they work the same way on its own documents. The steps: `rename`, `move`, `delete`, `default` (set a value where none is) and `map` (replace values). Each entry leads the documents of one `(type, subtype)` from schema version `to` minus 1 to `to`, and every version up to the subtype's `schemaVersion` has one. The server runs them in the transaction that changes the version of a plugin in a game's lock (an update, a pin, the update of all games, an enable at another version than before), with the game row locked. It migrates every document of the game's system, or every `plugin-state` document of any other plugin, in the game in memory, validates each against the new version's schema and writes them with new revisions only when all pass. A failure refuses the version change with the reason and changes nothing. A change made from a page migrates only as much as the game row may stay locked for a request, and refuses a larger run with the CLI command that runs it on the server. A `doc.update` that races it waits for the document's lock: it lands before and is migrated with the rest, or comes after with a stale `base` and gets `doc.conflict`. A create takes the game row lock before it reads the version, so nothing is stored at the old version after the change. The server records each run. (SAS3 L-C6)
- **Rollback past a migration:** a rollback or pin to another version of a game's system, or of a plugin with `plugin-state` documents in the game, is refused, with the reason, when that version's manifest declares a lower `schemaVersion` for a `(type, subtype)` the game has documents of than those documents have, or doesn't declare that subtype at all. A GM who needs the old version restores the game from an export (§11.4).
- **Lagging documents:** a document whose `schema_version` isn't the current `schemaVersion` of its subtype takes no writes (`doc.invalid`).
- **Quotas:** per plugin and game (documents, bytes), configurable with the setting `TABLE_DOCUMENTS`, and counted under a lock on the game row. Uninstalling a plugin MUST list its documents and offer to delete them. (SAS3 L-A5)
- **Change broadcast:** through the table protocol (`doc.*`, §6.6) to every socket of the game whose user may read the document, shaped per reader, and through the HTTP API (§6.9). Access follows the role on the table that a socket or a request names. Changes fan out per game, so a host that turns `docs` on MUST give a user the same role on every table of a game.
- **Plugin state:** `type="plugin-state"`, `system=<plugin id>`, with a subtype the plugin declares under `types["plugin-state"]`. A plugin-state document belongs to the game or to one user. One without an owner is the game's: the GM creates and writes it, and it has `default_access` 2, so the players read it. One with an owner is that user's, with `default_access` 0, so only they and the GM read it. A player creates their own for a plugin the game has on and owns it. The GM gives one of the GM's own an owner with `doc.access`. Small per-object state stays in `data.ext.<plugin>`, per-table state in `Table.settings.ext.<plugin>`.

### 5.6 Files

- Files MUST go through Django's storage API (`STORAGES`), so S3-like backends work. Paths: `table/<table_id>/…`, `docs/<game>/…`. Installed plugins use the storage alias `STORAGES["plugins"]` with paths `plugins/<id>/<version>/…`; its default backend is the filesystem under the data directory (§2.3, §10.2).
- Uploads MUST be checked by content (image decoding, magic bytes for audio/video), size-limited (`TABLE_MAX_UPLOAD_MB`, `TABLE_MAX_IMAGE_PX`, `TABLE_MAX_IMAGE_PIXELS` keep their meaning, and their defaults are in docs/extending/reference/host.md, Settings) and stored under a random, unguessable, server-chosen name (at least 122 random bits, e.g. `uuid4().hex` as today). Media is served without authentication, so the files of hidden objects stay hidden only through their names.
- An image within these limits whose EXIF and XMP data ask for no rotation MUST be stored byte for byte, an animated one too, and stay so through `object.duplicate` and a game's export and import (§11.4). Only an image over `TABLE_MAX_IMAGE_PX` or with a rotation in its EXIF data (or, without one there, its XMP data) is re-encoded, which loses additional chunks.
- The standalone server answers a single `Range` on an upload with 206, an unsatisfiable one with 416, and honours `If-Range` against the file's `ETag` or `Last-Modified`. Its environment variable `TABLE_MAX_UPLOAD_MB` sets the limit per file.

### 5.7 Databases and process model

- Taflor runs on PostgreSQL only, permanently (OD-2). No other database is a target, tested or supported.
- Table-wide serialisation stays a PostgreSQL advisory lock taken inside the transaction (today the fog lock, SAS2 §5.6). The planned lock interface with several backends no longer earns its place: it existed for SQLite and for a process-local fallback, and the advisory lock works in the single-process and the multi-process model alike. What remains is one public helper, `api.table_lock(table)` (§9.4), so server extensions serialise with the core on the same lock.
- Multi-process deployments MUST use a shared channel layer and cache (Redis). Single-process deployments MAY use the in-memory channel layer and local-memory cache.

### 5.8 The server host interface (`TableHost`)

Collected here from the places that use it (§4.3, §5.4, §6.4, §6.5, §8, §12.2; SAS2 §5.2, SAS6
§1). The setting `TABLE_HOST` names the implementation (§2.1, §2.5). The standalone host
answers from `Game`, `Membership` and the document store; PhaseSix's host is described in §12.2.

```python
class TableHost(Protocol):
    id: str                                                           # meta.<id>, page config host_id; default "host" (§8.4)
    # identity and roles (§4.3)
    def role_for(self, table, user) -> Role: ...                     # "gm" | "player" | "viewer" | "denied"
    def recheck_role(self, table, user, role: Role) -> Role: ...     # while connected
    def gm_user_ids(self, table) -> list[int]: ...
    def members(self, table) -> list[Member]: ...                     # names, colours, roles for presence and pings
    def display_name(self, user, table=None) -> str: ...              # the name people see (since 1.1.0)
    def controls(self, obj, user) -> bool | None: ...                 # None: the core rule (owner, controlled_by)
    # what a table offers (§6.4, §6.5)
    def table_capabilities(self, table) -> set[str]: ...
    def extend_object(self, obj, for_gm: bool) -> dict: ...           # becomes meta.<host id>
    def table_props(self, table, props) -> QuerySet[TableProp]: ...  # the props a table offers (state.props); default: all active
    # content (§8)
    def token_providers(self, table) -> list[TokenSourceProvider]: ...
    def library_providers(self, table) -> list[LibraryProvider]: ...
    def sheet_provider(self, table) -> SheetProvider | None: ...      # URLs, allowed origins, cross-site tokens (§7.14)
    def dice_system(self, table) -> DiceSystem | None: ...          # None: the core's own dice apply
    def roll_log(self, table) -> RollLog | None: ...                  # None: rolls are not logged
    def manual_rolls(self, table) -> str: ...                         # "none", "initiative", "all" (§8.5)
    def game_transfer(self) -> str: ...                               # "none", "export", "import", "both" (§11.4)
    # pages (§3.5)
    def page_config(self, request, table) -> dict: ...                # the host's part of the page config (§3.5)
    def denied_links(self, request, table) -> dict: ...               # the way back for a denied visitor (§3.5)
    def page_head(self, request, table) -> list[dict]: ...            # links in the page's head: stylesheets, icons
    def empty_hints(self, request, table, role) -> dict: ...          # what empty pickers say (since 1.1.0)
    def note_text(self, table, obj, text, for_gm) -> str: ...         # Markdown for a note's html (since 1.1.0)
    def table_page_redirect(self, request, table, role) -> str | None: ...  # the core's page address sends role elsewhere
    # the management UI (§11)
    def new_game_url(self, request) -> str | None: ...               # "New game" leads to a page of the host (since 1.1.0)
    def game_url(self, request, game) -> str | None: ...              # the host's page of a game, the way back (since 1.1.0)
```

- `page_config` returns a fragment of the page config (§3.5) with only these keys:
  `identity.backUrl`, `identity.backLabel`, `identity.links`, `identity.myActors`,
  `identity.me.locked`, `host.sheets`, `host.theme`, `host.dice.roller` (a boolean, since
  0.12.0: the dice log's roll field, off without it) and `host.docs.characters` (a boolean,
  since 1.4.0: the "Characters" drawer of a table with the capability `docs`, off without it). The core refuses any other key (a
  configuration error) and fills the rest itself. `links` (`[{"url", "label"}]`) are more links
  beside the way back, a preview of the table for instance.
- `denied_links` gives a visitor that `role_for` denies, anonymous ones included, the way back:
  `{"backUrl"?, "backLabel"?}`, `backUrl` a path or an http(s) URL. The core takes nothing else
  of the host for a denied page and doesn't call `page_config` for it, because what that returns
  is meant for the table's people (its `backLabel` often names the campaign). The label MUST NOT
  name the table, its game or anything else the visitor may not know. Any other key or value is
  a configuration error. The default gives nothing.
- `page_head` adds `[{"rel", "href", "type"?, "sizes"?}]` to the table page's `<head>` for every
  role but `denied` (an `href` can name what a stranger may not know), after the core's
  stylesheets. `rel` MUST be `stylesheet`, `icon` or `apple-touch-icon`,
  anything else is a configuration error. The page's CSP (§10.9) allows stylesheets and fonts
  only from the site and its static files. Enforced (the default) it blocks others, Report-Only only
  reports them.
- `empty_hints` gives the GM and the players hints for empty pickers (§3.5 `hints`):
  `{"tokens"?, "tokenKinds"?, "library"?, "libraries"?, "props"?}`, a hint being
  `{"text", "links"?}` with a text of at most 500 characters and at most 4 links
  `{"url", "label"}`. `role` lets the host give links only to users who can act on the page
  behind them. Any other key or value is a configuration error. The default gives none.
- `display_name` (since 1.1.0) is the name people see for a user. With a table, the name the
  people at that table know: presence, pings, rulers, cursors and the table documents'
  `controlled_by`. Without one, a name that tells the user apart on the whole instance: the audit
  log stores it as `actor_name` when it writes a row, so the row keeps it after the account is
  gone. A host whose accounts carry an internal username answers here, so no screen shows that
  name. Anything but a non-empty `str` is a configuration error. The default is the username.
- `note_text` returns the Markdown the core renders as a note's or GM info's `html` instead of
  `data.text` (§6.5), for the role `for_gm` names: a host turns its own notation, such as wiki
  links `[[slug|Label]]`, into Markdown links. The stored text, `data.text`, the table documents
  (§12.3) and game export (§11.4) keep the typed text. The core asks only for a non-empty text and
  caches the answer per object and role until the text changes, `api.object_changed` or
  `TABLE_SOURCE_CACHE_SECONDS`, so a move never asks the host. The answer goes through the same
  sanitiser as any note text: links keep an `http`, `https` or `mailto` URL or a path on the site,
  and lose any other `href`, protocol-relative ones (`//host`) included. Anything but a `str` is
  a configuration error. The default returns the text unchanged.
- The host's link URLs (`backUrl`, every `links` entry's `url`, every `page_head` entry's `href`,
  every hint link's `url`) MUST be a path or an http(s) URL. The core refuses any other scheme as a configuration error.
- `new_game_url` and `game_url` (since 1.1.0) give the management UI (§11.1) links to the host's
  own pages: where *New game* on the Games screen leads, and the way back from a game's screen
  to the host's page of the game. None for no page: *New game* is then the screen's own form
  (`manage_create_game`), and the game's screen links nothing. While a host names a *New game*
  page, the screen's form is closed, so a game starts one way. A link MUST be a path or an
  http(s) URL, anything else is a configuration error.
- `table_page_redirect` is asked on every request of the core's address of the table page. A
  URL sends the user there, None shows the page. A host MAY serve the page at an address of its
  own (the core's view in its URLconf with `table_kwarg` and `host_redirect=False`), where the
  page, its socket and its endpoints stay the core's and the redirect is not asked.
- Every method except `role_for` MAY fall back to the core default (the standalone host's
  behaviour). Lifecycle events (`table_created`, cloning, source changes) are hooks and API
  calls (§9.3, §9.4), not host methods.
- The host MUST NOT be called per frame or per preview message; results that the socket needs
  repeatedly (role, capabilities) are cached per connection, as today.
- Token source listings (§8.4) use "group" twice: `SourceKind.group` is a heading that gathers
  several kinds in the picker, while an entry's `group` names the `SourceKind.id` it is listed
  under (empty: its `ref.kind`).
- `game_transfer` says which of game export and import (§11.4) the host offers. The core default
  (`DefaultHost`) answers `"none"`, since an imported game has none of a host's own links, and the
  standalone host `"both"`.
- `dice_system` MAY return `None` when the host brings no dice system of its own. The core's plain
  `NdS±M` then applies. The core default (`DefaultHost`) returns the declarative spec of the game's
  system plugin (§8.1, §8.5) when the game's lock has a plugin of kind `system` with the game's
  `system` id, else `None`. A host that overrides `dice_system` keeps its own.

---

## 6. Protocol (websocket + HTTP)

### 6.1 Endpoints

| endpoint | purpose |
|---|---|
| `GET /ws/table/<table_id>/?v=<protocol>` (WebSocket) | realtime sync of one table |
| `POST /api/v<api>/tables/<id>/upload` | file objects, cloth |
| `GET/POST/PATCH/DELETE /api/v<api>/tables/<id>/docs/…` | the document store over HTTP (§6.9) |
| `GET /api/v<api>/tables/<id>/snapshot` | read-only state for previews (GM shape, needs the host's permission) |
| `GET /api/v<api>/tables/<id>/library/<provider>/`, `POST …/add/`, `POST …/keep/` | the GM's libraries: browse, add, keep (§6.9, §8.6) |
| `GET /plugins/<id>/<version>/<path>` | instance plugins: modules, CSS and assets, immutable (§10.8) |
| `GET /plugins/g/<game>/<id>/<version>/<path>` | game-scoped plugins, members of that game only (§10.5, §10.8) |
| `GET /plugin-frames/<id>/<version>/<path>` (or the frames origin) | T2 frame pages (§10.8) |
| `POST /api/v<api>/…` management actions | the management interface and CLI share one service layer (§11.2) |
| provider endpoints | mounted by hosts and extensions under their own prefixes (§9.3) |

The JSON Schemas in `@taflor/protocol` (§6.10) are the normative definition of every message. Where this text and a schema disagree, the schema wins and the text is a bug.

### 6.2 Versions

- `PROTOCOL_VERSION` is one integer for the core message set. The client sends it as `?v=`. A server that speaks another version MUST accept the socket, send `{"type": "protocol", "version": N}` and close with **4426**; the client reloads once. (SAS2 §1.4)
- Client and server of one instance MUST come from the same release, so they always agree. The version MUST be raised for every change after which an old client and a new server (or the reverse) no longer work together: removed or renamed fields or messages, changed meaning. Adding optional fields, optional messages or capabilities MUST NOT raise it.
- Plugins and extensions never raise `PROTOCOL_VERSION`. Their messages live in namespaces (§6.6) and are versioned with the plugin. (SAS1 §4.7, SAS3 L-A6)
- The current version is **3**: objects carry `source`, `owner` and `meta` (§6.5), `state` has `capabilities`, `plugins` and `extensions`, plugin messages are namespaced (§6.6), documents use `doc.*` (§5.5), and every catalogue id and object kind a plugin owns is `<plugin>:<name>` (§3.6, §7.7).

### 6.3 Envelope, errors, close codes

- Every message is a JSON object with a string `type`. A text frame that is not JSON gets `json.invalid`; JSON that is not an object (`[]`, `null`, a string) gets `payload.invalid`, as over HTTP (§6.9), and an object without a known string `type` gets `type.unknown`. Client requests that expect an answer carry `request` (any text of ≤64 characters); the answer echoes it. A request without `request` gets no answer beyond the broadcasts (e.g. `object.created` only answers an `object.create` that carried one).
- Receivers MUST ignore top-level fields they don't know, in both directions: adding an optional field does not raise `PROTOCOL_VERSION` (§6.2). Patches and object `data` are checked key by key (§5.3), and unknown keys there are refused.
- Errors: `{"type": "error", "code": "<area>.<reason>", "message": "<localised text>", "id"?: "<object id>", "request"?: "…"}`. Every refusal MUST carry a code, and an error answering a request MUST echo its `request`. Codes are stable API; messages are for people. Core codes include `json.invalid`, `type.unknown`, `role.viewer`, `role.denied`, `csrf.failed` (an HTTP write without a valid CSRF token, §6.9: reload the page for a new one), `kind.unavailable`, `object.unknown`, `object.locked`, `die.throttled`, `fling.throttled`, `combat.manual` (roll by hand), `roll.manual` (the game rolls real dice: the server rolls nothing for `roll`), `combat.inactive` (no combat running or not started yet), `doc.invalid` (with `path`, the JSON Pointer of the failing place), `doc.conflict` (with `revision`, the document's current revision), `doc.forbidden`, `capability.missing`, `internal.error` (the server failed; a bug, never a refusal by rule), `keep.already` (a library kept the object before, §6.9), and for namespaced messages and limits `message.unregistered` (no such `x.<id>.<name>`), `plugin.disabled` (plugin or extension not enabled for the game), `payload.invalid` (the default for a value the server refuses), `payload.too_large`, `rate.limited`. Plugin codes are `x.<plugin>.<reason>`.
- Documents (§5.5): `object.unknown` answers an id of a document that doesn't exist, one the user can't read and one of another game alike, so none of them can be told from the others. `doc.forbidden` answers a write to a document the user may read but not write, a create the user may not make, and a `doc.access` from anyone but the GM. The server checks the role before it looks an id up, so a `doc.access` from anyone but the GM gets `doc.forbidden` and a viewer's write gets `role.viewer` whatever the id names.
- `object.unknown` answers both an id that names no object and one hidden from the sender (by the GM or by fog): a player MUST NOT be able to tell them apart, so there is no "hidden" code. A code is lower case: `<area>` matches `[a-z][a-z0-9-]*`, `<reason>` `[a-z][a-z0-9_-]*`.
- Close codes: **4403** no (more) access, the client shows why and does not reconnect; **4426** protocol mismatch, the client reloads. 4400-4499 are reserved for the core. Every other code is a lost connection: the client connects again and gets the full `state`. The server uses **1013** for a client that fell too far behind (below) and **1012** for a restart (§9.5).
- One client's slow or dead line MUST NOT delay another connection: the server never waits for a client to read. It keeps what a connection still has to send, in order, up to a limit (the reference server: 8 MiB or 10,000 messages behind the one that is being written), and closes a connection that falls further behind with 1013 in place of what still waited. It MAY limit all its connections together as well (the reference server: 64 MiB per process, beyond which a connection keeps at most 1 MiB). The one message that comes next MAY be larger, so a large `state` gets through. (Since 1.8.0)
- A connection can die without a close. The client pings with `presence.ping {t, rtt}` every 15 s (a hidden tab every minute), and since 1.9.0 also when a request that may wait longer has had no answer for 15 s. The server answers with `presence.pong {t}`, except a ping within 5 s of the last one it answered, which it drops. A client therefore waits until 5 s after the last `presence.pong` before it pings again. Any message is a sign of life. When none comes within 20 s of a ping, and none waits to be read, the client SHOULD treat the connection as closed: the requests that wait end, and it connects again. It SHOULD NOT hang up earlier, since a server whose process is busy can't answer either.
- A malformed or failing message MUST NOT close the socket: the server answers with an error and continues.

### 6.4 `state`

```json
{
  "type": "state",
  "server_time": 1733400000123,
  "me": {"user_id": 5, "role": "player", "is_gm": false, "presence_key": "…"},
  "capabilities": ["core", "players", "fog", "combat", "dice", "paths", "gminfo", "presence", "cursors", "view-pull", "docs", "rolls"],
  "plugins": [{"id": "effects-weather", "version": "1.0.0", "url": "/plugins/effects-weather/1.0.0/index.js", "integrity": "sha384-…", "settings": {}}],
  "extensions": {"pbta": "1.2.0"},
  "table": {"id": 7, "name": "Ruins", "settings": {…}, "ext": {…}},
  "objects": [ … ],
  "combat": null, "showcase": null, "props": {…}, "looks": {…}, "presence": [ … ], "saved_views": [ … ]
}
```

- `server_time` is the server's clock in integer milliseconds since the epoch, the time base of media playback.
- `capabilities` is decided per table by core settings and `TableHost.table_capabilities()`. The client MUST hide features whose capability is missing; the server MUST refuse their messages with `capability.missing`, and refuse to create objects of the kinds it gates. (SAS6 §1 #2: master tables have no players or combat)
- Capability names come only from the **capability catalogue** `capabilities.json` in `@taflor/protocol`: name, description, the messages it gates, the object kinds it gates, the API version that added it. Initial entries:
  - `core`: the table itself. Every table has it; it gates nothing.
  - `players`: player seats and player permissions. Without it the host seats no players (a GM-only table such as a master table) and the client hides the players tab. It gates no message.
  - `fog` (`fog.reset`), `combat` (`combat.*`, `combat`), `presence` (`presence`, the keepalive `presence.ping`/`presence.pong` is transport and never gated), `cursors` (`cursor`, `cursor.leave`), `view-pull` (`view.pull`), `docs` (`doc.*`).
  - `dice`: placed dice, `die.set`, `die.roll`, `roll` and the kind `dice:die` (§8.5).
  - `paths`: the kind `paths:path`. `gminfo`: the kind `gminfo:gminfo` and `object.convert`.
  - `rolls`: the game keeps a roll log (`TableHost.roll_log`, §8.5): the dice log and its history (§6.9). It gates no message; `dice.rolled` is sent with or without it. Server extensions add theirs through the `capabilities` registry (§9.3), named `<id>.<name>`. Capability names are not message names (`view-pull` gates the message `view.pull`).
- `table` is `{id, name, settings, ext}`; `id` is a positive integer (as in §6.1's URL).
  - `settings` holds the core's table settings, always complete: `background_color`, `cloth_image_url` (read-only, set by uploading the cloth), `pattern {enabled, key, color, opacity, scale}`, `grid_defaults {size, color, opacity, unit, amount}` (`unit` is `m`, `km`, `ft` or `mi`, as in a battlemap's `data.grid`; `km` and `mi` since 1.13), `start_view {x, y, scale}` or null, `effect {kind, layer, intensity}`, `player_permissions` and `cursors`. `unset` (since 0.7.0) lists the settings the table never set, as `pattern.<key>`: the page's skin's `defaults.pattern` (§7.6) may fill them in. A pattern change in `table.update` sets only the keys it names. A client that gets no `unset` counts every value as chosen.
  - `ext` holds, per plugin id, what the plugin keeps on the table (`ctx.table.setExt`, §7.11).
  - `table.update {patch: {name?, settings?}}` changes them (GM only): `pattern`, `grid_defaults`, `effect` and `player_permissions` merge key by key, `start_view` is replaced whole. `player_permissions` names a kind by its full id (`dice:die`), while the label of its switches stays the short name (`perm.die`). `table.ext {plugin, value}` replaces `ext.<plugin>` (GM only, the plugin must be enabled for the game; null removes it). Both answer with `table.updated {table}` to everyone. The sender's copy of the answer to a `table.ext` with a `request` carries the `request` (since 1.11). `props` are the props this table offers (`TableHost.table_props`), by id; props that plugins bring come through the `props` registry (§7.6).
- `looks` holds per-user looks keyed by user id: `{gm, gm_id, frames, colors, trails, frames_unset?}`. `frames` are the users' token frames, `gm` the GM's. A token wears `frames[owner.frame_user_id]`, else `gm`. `frames_unset` (since 0.7.0) lists the users in `frames` who chose no frame (or one no plugin offers any more): their tokens wear the page's skin's `defaults.frame` (§7.6) where it has one. A frame chosen on purpose, `classic` too, is not in it, and a client that gets no `frames_unset` counts every frame as chosen.
- `plugins` is the game's plugin lock (§7.4, §10.6), minus plugins the table switched off (OD-18) and every plugin that requires one of those (§7.4). The client loads exactly these, in this order. `url` is the entry module and `integrity` its hash; both are null for content and skin plugins, whose files the client finds under `/plugins/<id>/<version>/` (§6.1). Each entry's `settings` is shaped per reader (§7.12: keys marked `gm` only for GMs, `server` keys never).
  - Bundled base plugins (§7.16) are static files of the server: their files are under `<STATIC_URL>table/plugins/<id>/` instead of `/plugins/<id>/<version>/`, and `url` is `<STATIC_URL>table/plugins/<id>/<entry>?v=<asset version>`, or the entry of the plugin's bundle under `_bundle/` while the server uses it (§10.8, plugin bundles). The asset version is a hash over all the plugin's served files, bundle and sources alike, so a file that changes without a version bump still gets a new URL (and the integrity that goes with it); the page config sends it as `asset_version` for the URLs the client builds. Until game locks exist (M2), every bundled plugin is on for every game and `plugins` is their lock, in §7.4 order.

### 6.5 Object shape (v2)

```json
{
  "id": "0b5f…", "kind": "token", "name": "Mira",
  "x": 120, "y": 80, "width": 64, "height": 64, "rotation": 0, "z": 12,
  "layer": "tokens", "hidden": false, "fogged": false, "locked": false,
  "url": "/media/table/7/mira.webp",
  "controlled_by": [5],
  "source": {"provider": "phasesix", "kind": "character", "id": "12"},
  "owner": {"user_ids": [5], "frame_user_id": 5},
  "data": {"health": {"value": 9, "max": 12}, "ext": {"pbta": {"conditions": ["angry"]}}},
  "meta": {"phasesix": {"plot_item": {"kind": "handout", "id": 3, "name": "Map", "url": "…"}}}
}
```

- `source` and `owner` replace v1's `character_id`, `foe_id`, `character_foe_id`, `character_vehicle_id` and `owner_character_id`. (SAS6 §1 #9)
- Every field above is always present. `url` (the object's file, else its source's picture), `source` and `owner` MAY be null; `owner` is null when the object has neither owners nor a frame user. `owner.frame_user_id` is the user whose token frame the token wears (`looks.frames`); null means the GM's.
- `meta.<extension>` is read-only, written only by the server through the object-shape hook `TableHost.extend_object(obj, for_gm)` (§5.8) and server extensions' `object_shape` registry (§9.3). It is not in any patch field list. (SAS6 §1 #16)
- `data` is shaped per reader by the data-key policies (§5.3).
- Kind-specific server-rendered fields keep their names: `html` of notes and GM info, `created_by_id` of markers, and `fog` of objects on the map layer or with explored fog. `fog` is null while nothing is explored, else `{cols, rows, explored}`: `explored` is the mask of cols × rows bits (row-major, bit i in byte i >> 3 at position i & 7, 1 = explored), zlib-compressed and base64-encoded.

### 6.6 Message catalogue

Core client → server (v2 keeps v1's set and adds `plugin.error`): `object.create|update|preview|delete|duplicate|convert`, `die.set|roll`, `tokens.gather`, `ping`, `presence.ping`, `view.pull`, `showcase.show|hide`, `table.update`, `saved_views.set`, `fog.reset`, `battlemap.remove`, `ruler`, `cursor`, `cursor.leave`, `combat.add|remove|roll|set_initiative|begin|next|prev|activate|end`, `plugin.error` (below), `roll`, `table.ext` (§6.4).

Core server → client: `state`, `protocol`, `error`, `object.upserted|deleted|preview|created|duplicated|converted`, `tokens.gathered`, `presence`, `presence.pong`, `cursor`, `cursor.leave`, `ping`, `ruler`, `view.pull`, `showcase`, `table.updated`, `saved_views.updated`, `looks`, `combat`, `dice.rolled`. The schema also
defines `plugins.changed` (since 1.2, below), which no server sends.

Changes from v1 in the core set (the schemas have every field):

- `object.create` takes the token's `source` (`{provider, kind, id}`, §5.4; GM only) instead of v1's four link ids, and `showcase.show` takes `{source}` or, since 0.12.0, an image object's `{id}`. The server resolves name, picture and owner. It refuses an image players don't see: hidden, in or (on the map layer) under unexplored fog, or a battlemap whose own fog isn't explored everywhere, and closes the showcase for everyone once the image is hidden, fogged, deleted or gets another file.
- `object.update` and `object.delete` take an optional `request` (since 1.11). The sender's copy of the `object.upserted` or `object.deleted` that follows carries it, no other copy does. An update that takes the object into unexplored fog is answered to a player with `object.deleted`.
- `showcase` is `{key, kind, name, image_url}` or null: `key` is new for every showcase, `kind` a plain label the host chooses, `image_url` null for a name-only card.
- `plugins.changed {plugin, change}` (in the schema since 1.2) was meant for the open tables of a
  game whose plugin the registry switched off as malware. Taflor switches no plugin off for the
  registry (§10.12), so no server sends it, and a client ignores it. It stays in the schema, which
  changes only by addition.
- `roll {request?, expression, label?, description?, actor?, token?, context?}` (new, capability `dice`) rolls through the game's dice system: the server parses `expression` with `DiceSystem.parse` (§8.5). Without a dice system the core rolls standard expressions itself (`NdS`, `NdS±M`, §5.8). `label` becomes the header (at most 200 characters) and `description` the line under it (at most 2,000).
  - `actor` MUST be a source the sender owns (any source for a GM).
  - `token` is the token the dice land on: on this table, not hidden from the sender, and for a player a token they control or one whose source is `actor`. Any other token is refused with `object.unknown`.
  - `context` (a JSON object, at most 4096 bytes encoded and 16 levels deep, like `ext`) goes to `DiceSystem.evaluate` (§8.5). It is the sender's claim: a system validates it and never trusts it. Its key `taflor` is the server's. The server drops one the sender gives and puts `{"actor", "token"}` there, the checked `SourceRef` and token id (each null when not given), so a system can look values up from the actor instead.
  - The answer is `dice.rolled`, whose copy to the sender echoes `request`. The table sends `roll` for a sheet's `roll.request` (§7.14).
- `dice.rolled` carries the roll (`roll_id`, `at`, `roll_string`, `modifier`, `total`, `classes`, `dice: [{value, sides, exploded}]`), who rolled (`roller`, `by_user_id`, `color_user_id`) and `actor`, the `SourceRef` whose sheet the roll belongs to, in place of v1's PhaseSix ids. Its `description` is at most 2,000 characters: the core cuts a longer one a host passes to `api.broadcast_roll` or `api.broadcast_game_roll`. It also carries the roller's dice preferences (`skin`, `effects`, `effect_tint`, `player_color`), `token_id` when the dice land on a token, `initiative: true` for initiative rolls and `batch` for the rolls of one request. `color_user_id` is whose colour the dice log shows: the player the rolled-for source belongs to (`SourceRecord.frame_user_id`, else its one owner), null for a source of nobody or of several players, and the roller's own for a roll without a source. Players get `token_id`, `roller`, `actor`, `color_user_id` and `ext` null for a token hidden from them (§6.7).

Documents (capability `docs`, §5.5):

```json
{"type": "doc.subscribe", "request": "r1", "query": {"type": "actor"}}
{"type": "doc.subscribed", "request": "r1", "docs": [{"id": "…", "revision": 12, "access": 2, …}], "cursor": null}
{"type": "doc.unsubscribe", "request": "r1"}
{"type": "doc.get", "request": "r5", "id": "…"}
{"type": "doc.got", "request": "r5", "doc": {"id": "…", "revision": 12, "access": 2, …}}
{"type": "doc.create", "request": "r2", "doc": {"system": "dnd5e", "type": "actor", "subtype": "npc", "name": "Goblin", "data": {}}}
{"type": "doc.update", "request": "r3", "id": "…", "base": 12, "patch": [{"op": "replace", "path": "/data/hp/value", "value": 7}]}
{"type": "doc.access", "request": "r6", "id": "…", "owner": 5, "default_access": 1, "users": {"7": 2}}
{"type": "doc.delete", "request": "r4", "id": "…"}
{"type": "doc.upserted", "doc": {"id": "…", "revision": 13, "access": 2, …}}
{"type": "doc.deleted", "id": "…"}
```

- A document goes out as `{id, revision, access, system, type, subtype, schema_version, name, data, parent, image_url}`, shaped for the reader (§5.5). `access` is the reader's level, and a `limited` reader gets only the marked keys of `data`. Owner, access rows and timestamps never go out on the socket. A viewer reads only what their access rows give them, an anonymous viewer no document at all (§5.5).
- `doc.subscribe` takes a `query` of `system`, `type`, `subtype`, `parent` and `ids` (at most 200). `doc.subscribed` answers with the matching documents the user may read, at most 500, and the server MAY cut a page earlier by size (the reference server at 256 KiB of documents, until 1.7 at 4 MiB, but never before the first). A `cursor` that isn't null says the answer was cut: `doc.subscribe` with the same `request`, the same `query` and that `cursor` sends the next part. That is the same subscription, not a new one against the limit, and a `cursor` for a `request` without an open subscription is refused with `payload.invalid`. Changes follow as `doc.upserted` and `doc.deleted` from the first answer on, until `doc.unsubscribe` with the same `request`. A client keeps the higher `revision` of a document it gets twice. A socket holds at most 20 subscriptions, and one more is refused with `payload.invalid`.
- `doc.get` reads one document once, without a subscription, and is answered by `doc.got`. The sheet proxy uses it (§7.14).
- `doc.create` MAY name a `parent` (an embedded document). Who may create what is in §5.5. The server sets `schema_version`, the owner and the access.
- `doc.update` patches `{name, data}` (§5.5). The server limits `doc.update` and `doc.create` per socket (§6.7).
- `doc.access` (GM only) sets `owner` (a user id or null), `default_access` and per-user levels (`users`, where level 0 removes the user's row). The owner and the users MUST be members of the game (§5.5). Fields it leaves out stay as they are. Its HTTP twin and the GM's read of a document's access are in §6.9.
- Creates, updates and access changes are answered by `doc.upserted` echoing `request`, a delete by `doc.deleted` echoing it. That answer goes to the writer's socket at once. The other sockets get the changes of one document at most every 250 ms, with its latest revision. Deleting a document deletes the documents embedded in it.
- A reader who loses access to a document gets `doc.deleted`. One whose level drops or rises gets the document again in the new shape.
- Refusals are those of §6.3. A table without `docs` refuses every `doc.*` with `capability.missing`, and a viewer's write gets `role.viewer`.

Namespaced messages (plugins and extensions; SAS3 L-C5, L-C11):

- Wire type `x.<id>.<name>`; `<name>` is a short name (§7.3). The server MUST refuse them unless plugin or extension `<id>` is enabled for the game (a server extension whose descriptor names a `plugin` is enabled for a game exactly when that plugin is in the game's lock; one without `plugin` is instance-wide and enabled for every game, §9.2), the message is registered (by the plugin manifest's `messages`, §7.3, or a server extension's `messages` registry entry, §9.3), the payload is valid against the declared schema (≤64 KiB) and the sender's role may send it.
- Three delivery modes, declared per message: `relay` (server validates and broadcasts to `all`, `gm` or `others`; ephemeral), `query` (request/response to the GM or one user, relayed by the server, with timeout; 1.x, §14.5), `command` (handled by the extension's server handler, which is the authority). A plugin manifest declares only `relay` and `query`; `command` needs a server extension. Until 1.x the server refuses a `query` message with `message.unregistered` (OD-29).
- The client sends `{"type": "x.<id>.<name>", "payload": …, "request": …}` with no other keys (`payload` defaults to null). A relay reaches its recipients as `{"type": "x.<id>.<name>", "payload": …, "by": <user id or null>}` (`by` is the sender, null for an anonymous viewer): `all` is every socket at the table, the sender's too, `gm` the game masters' sockets, `others` every socket but the sender's. A command's handler runs in one transaction and MAY return a reply, JSON of at most 64 KiB, or refuse with an error code (a core code or `x.<id>.<reason>`). Its changes reach the table as any change does. A message with `request` is answered with `{"type": "message.done", "request": …, "reply": …}` (`reply` only from a command that returned one) or with the refusal.
- Refusals, checked in this order: `message.unregistered` (no such message, a `query`, or a plugin that is installed but off for the game), `plugin.disabled` (a bundled plugin or an active server extension that is off for the game), `role.viewer` or `role.denied`, `payload.invalid` (unknown keys), `rate.limited`, then `payload.too_large` and `payload.invalid` for the payload.

Diagnostics:

```json
{"type": "plugin.error", "plugin": "sea-pack", "version": "1.2.0", "where": "frame", "message": "TypeError: …", "count": 3}
```

- `plugin.error` (client → server) reports errors caught by the plugin loader's guards (§7.4). `where` names the guard: `activate`, `deactivate`, `render`, `frame` (per-frame callbacks, §7.10.3), `menu`, `tool`, `message`, `hook`, or for an object kind (§7.7) `attach` (a bundled kind's attach and what it returns, D21), `offline` (its offline rules) or `dragHandle`. `count` (default 1) is the number of identical errors the loader folded into this report since its last one. Every role, viewers included, MAY send it. The server MUST rate-limit it per socket (default 10 per minute, extra reports are dropped silently), MUST truncate `message` (default 500 characters), MUST NOT broadcast it, and records it for the health screen (§11.1).
- Rate limits: per socket and message, declared as `"<n>/s"` or `"<n>/m"` (e.g. `"20/s"`), with a default ceiling the server enforces. Taflor's default is 10 a second for a message without `rate`, its ceiling 50 a second.

### 6.7 Visibility and fan-out

- The server is authoritative: every change MUST be validated, permission-checked and persisted before it is broadcast.
- Players and viewers MUST NOT receive objects hidden by the GM, objects in unexplored fog, GM info, `visible_to: gm` keys, GM-only `meta`, or documents below their access level, in `state`, in broadcasts, in previews, in combat snapshots or in roll messages (a roll MUST NOT point at a hidden token). When an object becomes hidden for them, they get `object.deleted`.
- An object is in unexplored fog when part of it lies on an unexplored part of a battlemap with fog on (the topmost battlemap there): a token or a die when its centre does, any other object when any part of its box does, so a path, measure, image or note that reaches into the fog shows players nothing of the hidden part. Map-layer objects, tokens of owned sources (§5.4) and objects with controllers are never in the fog. Players know what they control, and a player controls what they create, so their own drawings stay in sight of all players: they show nothing of the hidden map.
- A drag preview follows the same rule (since 0.12.0): a preview that would put the object in unexplored fog (a path by its previewed nodes too) goes to the GM alone, and the players get `object.deleted` once, as for a move into the fog. The first preview out of the fog gives them the object back as it is stored (`object.upserted`), then the preview. It is never thinned out. The commit tells them again, and a socket that closes in the middle of such a drag gives them the object back too.
- A path's box covers its curve (since 0.12.0), so the fog decides by the whole stroke. The client fits the box to the curve. A path created or changed through the API or a plugin with a curve that reaches more than 0.5 px out of its box gets its box grown to the curve, with the curve where it was on the table, rotation included. The box only grows.
- Broadcast groups: GM sockets, player+viewer sockets, per-user sockets. Every broadcast MUST pass the per-socket membership re-check (§4.3).
- Default throttles (MAY be configured): pings 3 per 2 s, die sets/rolls 5 per 2 s, tossed objects 24 per 2 s, cursors and rulers 20/s, object previews 25/s per socket, document updates 10/s per socket, new documents (`doc.create`, since 1.8.0) 10/s per socket, document reads (`doc.subscribe` and `doc.get` together) 10/s per socket, and the further pages of a cut `doc.subscribed` (`doc.subscribe` with a `cursor`, since 1.8.0) 160/s per socket on their own.

### 6.8 Change paths

All writes, whether from the socket, HTTP, the MCP or a host, MUST go through one operations layer (`taflor_server.api`, §9.4) that validates with the protocol's cleaners, saves, and broadcasts after the transaction commits. (SAS2 §1.5: `operations.py` already is this layer.)

### 6.9 HTTP API

- Versioned under `/api/v<n>/`, JSON, session or bearer auth, CSRF for session-authenticated writes.
- Mirrors the document store (below), uploads, table snapshot, the roll log and provider listings that are not realtime (token sources, library browsing). These move out of the realtime `Sync` interface on the client. (SAS1 §2b: 11 data methods)
- Refusals of every JSON endpoint of the core (this API and the table page's own endpoints: uploads, the cloth, the roll log, portraits, token sources, props, preferences) are `{"error": "<localised text>", "code": "<code>"}` with a code of §6.3 and a matching HTTP status: `role.viewer` or `role.denied` (403; also a missing login), `object.unknown` (404: the table, or an object hidden from the sender), `capability.missing` (404: the table lacks the capability the endpoint serves, e.g. `rolls`), `type.unknown` (405: a method the endpoint does not take), `json.invalid` (400: a body that is not JSON), `payload.invalid` (400: JSON that is not an object, or a value the server refuses), `payload.too_large` (413). A session-authenticated write that fails the CSRF check never reaches the endpoint: the host's CSRF failure view refuses it with 403. The standalone host answers a JSON request (an `/api/` path, a JSON body, or an `Accept` that names `application/json`) with `{"error": "…", "code": "csrf.failed"}`; other hosts MAY answer an HTML 403 without a code. Clients treat both as "reload the page for a new token".

#### Documents

The document store (§5.5) over HTTP, for tables with the capability `docs`. Access comes from the role on the table the URL names, and a document of another game is `object.unknown` (404), like one the user can't read. Session auth only in v1. Refusals have the shape and statuses above, plus `doc.invalid` (400, with `path`), `doc.conflict` (409, with `revision`) and `doc.forbidden` (403). "The document" in an answer is the reader's shape of §6.6, and every write reaches the sockets as on the socket.

| request | body | answer |
|---|---|---|
| `GET /api/v<api>/tables/<id>/docs/?system=&type=&subtype=&parent=&cursor=` | none | 200 `{"docs": [doc], "cursor"}` (`protocol/v3/docs-page.json`): at most 500 documents the user may read, cut earlier by size as on the socket (§6.6), `cursor` the next page or null |
| `POST …/docs/` | `doc.create`'s `doc` | 201 the document |
| `GET …/docs/<doc>/` | none | 200 the document |
| `PATCH …/docs/<doc>/` with `If-Match: <revision>` | the JSON Patch (§5.5) | 200 the document. Without `If-Match`, `payload.invalid` (400) |
| `DELETE …/docs/<doc>/` | none | 204 |
| `GET …/docs/<doc>/access/` | none | 200 (GM only) `{id, owner, default_access, users, members}` (`protocol/v3/doc-access.json`): the per-user levels and the game's members to choose from |
| `POST …/docs/<doc>/access/` | `doc.access`'s `owner`, `default_access` and `users` | 200 (GM only) the document |
| `POST …/docs/<doc>/image/` | the picture, `multipart/form-data` field `file` | 200 the document |
| `DELETE …/docs/<doc>/image/` | none | 200 the document |

#### Libraries

The GM browses the table's library providers (`TableHost.library_providers(table)`, §8.6), adds their entries to the table and keeps table objects as library content. `<provider>` is the provider's `id`. Refusals have the shape and statuses above.

| request | body | answer |
|---|---|---|
| `GET /api/v<api>/tables/<id>/library/<provider>/?q=&path=` | – | 200 `{"entries": [LibraryEntry]}`: the provider's `browse(table, user, q, path)`; `q` is cut to 100 characters, `path` to 200, an empty `path` is `None` |
| `POST …/library/<provider>/add/` | `{"entry": "<entry id>", "x": n, "y": n, "q"?: "…", "path"?: "…", "hidden"?: bool, "count"?: n}` | 201 `{"objects": [object]}`: the new objects in the GM shape (§6.5) |
| `POST …/library/<provider>/keep/` | `{"object": "<object id>", "kind": "<library kind>", "name"?: "…"}` | 200 `{"kept": {…}, "object": object}`: what `keep_as` returned, and the object in the GM shape. 409 `keep.already` with `kept` for an object the library kept before |

- Only the table's GM MAY use them, as for uploads and the token picker. The role check comes right after the table lookup and before anything else: a viewer gets `role.viewer`, everyone else who is not the GM `role.denied` (403), before the provider, the action or the body is looked at.
- Order of the remaining checks: a provider the host does not offer for this table is `object.unknown` (404), as is an unknown table; an action other than `add` and `keep` or a wrong method is `type.unknown` (405); a body that is not JSON is `json.invalid`, one that is not an object `payload.invalid` (400). So is a required field that is missing or of the wrong type: `entry`, `x`, `y`, `hidden` and `count` (when given) for `add`, `object`, `kind` for `keep`. The optional texts (`q` and `path` for `add`, `name` for `keep`) count as empty when they are not strings.
- **add:** the client names an entry, the provider makes the objects. The server MUST run the provider's `browse` again with the request's `q` and `path` and refuse an `entry` it does not list with `object.unknown` (404), so the client can never add what the GM could not browse. An entry of kind `folder` (§8.6) is refused with `payload.invalid` (400): the client opens it instead, browsing again with its `path` (its `id` without one) and an empty `q`, and offers the way back. `x`/`y` are checked like the position of a moved object.
  - `add(table, user, entry_id, at)` (`at` is `{"x", "y"}`) returns object specs. The core takes only these fields of a spec: `kind`, `name`, `width`, `height`, `data`, `source` (tokens), `hidden`, and for `image` and `map` `file` (bytes or a file) with its `content_type`. A spec with any other field, a kind no client can create, or more than 50 specs refuse the whole entry with `payload.invalid`. The core never fetches a URL from a spec.
  - Tokens snap to the grid cell under `x`/`y` and take the free cells around it, nearest first, all on that grid: when a token takes the drop cell, the first goes to the nearest free cell (within 32 cells, beyond that to the nearest free spot) (`placement.place_free_many` over the tokens layer, without a gap, so tokens of one cell stand on neighbouring cells). Without a grid there they stand side by side around `x`/`y`. Every other object is placed where it covers nothing (`api.place_free`). Each is created like the GM's own objects (§6.8): files through the upload checks of §5.6 (content, size, an image `content_type`), data through the data-key policies (§5.3), tokens with a `source` sized from the record's footprint and the grid cell (§5.4). `hidden` in the request hides them all. The new objects reach the sockets as `object.upserted`.
  - **Count:** an entry that lists a `count` (a whole number from 1 to 99, a scene's foes, §8.6) places that many tokens, or `count` of the request if the GM gives one, also from 1 to 99. Its specs MUST be tokens of one source. The core takes the first and creates it `count` times, numbered after the tokens of that source already on the table: "Ghoul 1" to "Ghoul 3", then "Ghoul 4" on, and a single one keeps the plain name while no token of the source has it or a number. A count in the request outside 1 to 99, or for an entry without a `count`, is `payload.invalid` (400). The client shows a number field for such an entry, starting at its `count`.
  - A spec of a kind that a capability gates (§6.4: `dice:die` by `dice`, `paths:path` by `paths`, `gminfo:gminfo` by `gminfo`) on a table without that capability is refused with `capability.missing`.
  - All or nothing: when one spec is refused, nothing is created and the files already stored are removed. The refusal carries the code of the failing check (§6.3).
- **keep:** `object` is an object id; one that is not a well-formed id is `payload.invalid` (400), one that names no object of this table `object.unknown` (404). The provider's `keep_as(table, user, obj, kind, name)` turns it into library content (`name` cut to 120 characters); `None`, or a provider without `keep_as`, is `payload.invalid`. The object is sent to the sockets again, with what the host now adds to its `meta`.
  - `keep_as` refuses with `api.KeepRefused(message, code="payload.invalid", status=400)`: the answer carries its text, code and status. An object the library kept before is `api.AlreadyKept(kept)`, answered with 409 `keep.already` and `kept`, what the library kept then. `kept` MAY carry `name` and `url`, and the client then names it and links to it. A provider that finds the object kept MUST NOT keep it a second time.
- **A hidden upload** (since 1.14.0): the upload (`POST …/upload`) takes `hidden`, `true` or `false`. With `true` the object is hidden from players from the start, and players and viewers MUST NOT get any message about it, its name or its file's URL, also when a library keeps it in the same step. Empty or absent is `false`, and any other value is `payload.invalid` (400) before anything is stored.
- **Keeping with an upload:** the upload (`POST …/upload`) takes `keep_library` and `keep_as` next to the file: a provider of the table and one of its `keep_kinds`. The library keeps the new object as that kind, under the object's name, in the transaction that creates it, and the answer (201, the object in the GM shape) carries `kept`. A `keep_as` that is empty or `none` keeps nothing. `keep_as` without `keep_library`, or a kind the library does not keep, is `payload.invalid` (400), a library the table does not have `object.unknown` (404), and both refusals come before anything is stored. A file the kind does not take (its `objects` do not list the new object's kind, as for audio and video when only images are kept) goes on the table without being kept, and the answer carries `notice`, a text for the GM that says so. A refusal of `keep_as` (`KeepRefused`, or `None`) leaves neither the object nor its file.
- The page configuration (§3.5) carries `host.library` for the GM when the host has libraries (left out for everyone else): `providers`, the providers as `[{"id", "label", "keep", "kept"?}]`, and `url`, the browse URL with the placeholder `{provider}`; `add/` and `keep/` follow it. `keep` is the provider's `keep_kinds` (§8.6), `[{"kind", "label", "objects"?, "preselect"?, "battlemaps"?}]`, empty when it keeps nothing: the client offers "Keep as <label>" for a table object whose kind `objects` lists (every kind without `objects`) and sends that `kind` to `keep/`. Since 0.12.0 an entry carries `preselect: false` or `battlemaps: false` when the host sets them (left out when true): the upload's keep choice starts with the first kind without `preselect: false`, else with "Don't keep" (a choice the device remembers still wins), and an object of the map layer gets no "Keep as" for a kind with `battlemaps: false`. `keep/` refuses keeping a map-layer object as such a kind with `payload.invalid` (400). `kept`, for a provider with `kept` (§8.6), is `{<object id>: {"name", "url"?}}`, what it kept of the table's objects: the client shows those objects as kept (their name and a link to `url`, only an http(s) address) and offers no keeping for them. The client adds what later keeps, uploads kept with them and `keep.already` refusals tell it, by the answers' `kept`.

### 6.10 Schemas

- `@taflor/protocol` MUST contain a JSON Schema per message (both directions), per object kind's `data`, for `state`, the plugin manifest and the extension descriptor. The server validates incoming messages against them in development and CI and MAY do so in production. The client's JSDoc types MUST be generated from them. (SAS5 §3.2)
- The conformance suite (§13.2) is part of the same package and versioned with `PROTOCOL_VERSION`.

---

## 7. Plugin model: client plugins (R3, R5)

### 7.1 Principles

1. **The core uses its own extension points.** Every catalogue, object kind, tool, menu item and
   panel that is not part of the minimal core (§7.16) MUST be registered through the same
   registries a third-party plugin uses (R3).
2. **`ctx` only.** A plugin MUST receive everything through the `ctx` object passed to
   `activate`, plus the `@taflor/api` module (types and base classes). Core classes, DOM markup
   and module internals are not API (SAS3 L-A1, L-A2).
3. **Namespaces enforced by the host.** Settings, messages, data keys, labels, CSS custom
   properties and persisted ids are prefixed with the plugin id by `ctx`. A plugin MUST NOT be able
   to write another plugin's namespace through `ctx` (SAS3 L-C5).
4. **Conflicts are found at enable time.** They are never resolved silently by load order
   (SAS3 L-A3).
5. **Per-frame work is opt-in and budgeted** (§7.10.3).

### 7.2 Plugin kinds

| kind | contains | tier (§10.4) | examples |
|---|---|---|---|
| `content` | JSON data and assets: catalogue entries without code, props (glTF), dice skins (colour-only), patterns, translations, compendium documents | T0 | cloth patterns, a prop pack, a German translation |
| `skin` | CSS custom properties, scoped CSS, fonts, optional default picks (frame, pattern), plus content data (catalogue entries without code) | T1 | `skin-phasesix` and a skin per setting [PhaseSix] |
| `client` | ES modules run in the table page, plus content and CSS | T3 | effect packs, frame packs with builders, object kinds, tools, panels |
| `system` | a game system (§8): entity schemas, declarative dice spec, sheets (iframe pages), optionally ES modules | T2 without in-page modules, else T3 | `standard`, `phasesix` [PhaseSix] |

A plugin's tier is the highest tier any of its parts needs (SAS7 §3.1). Server code is never part
of a plugin. It ships as a server extension (§9), which a plugin MAY name in `requires`.

### 7.3 Manifest

Every plugin MUST have a manifest file named **`table-plugin.json`** at its root that validates
against the published JSON Schema `manifest/v2.json` in `@taflor/protocol` (SAS3 L-C1), served at
its `$id` `https://taflor.org/schemas/manifest/v2.json`, so an editor completes a manifest that
names it in `$schema`.

Why this name and not `plugin.json`: a plugin repository usually also carries a `package.json`
and often another tool's `plugin.json` (editor, CMS and agent plugins use that name), so a generic
name invites clashes and wrong matches. `table-plugin.json` stays unambiguous, a code search by
file name finds every plugin, and it does not depend on the product name, so a later rename
breaks no manifest. The install pipeline (§10.2) MUST NOT accept any other file name.

Fields (REQUIRED: `manifestVersion`, `id`, `version`, `kind` and `title`, plus `api` and
`protocol` where the table says so). Unknown fields are refused, at the top level and inside the
fields below, with an error that names the field. A minor release may add optional fields, which a
server before it refuses. Anything else comes with a new `manifestVersion`, and the server accepts
the current one only (§3.7). Plugin-specific extras go only in
top-level fields named `x-<name>` (lower case letters, digits and `-`), which the server ignores.

| field | type | rule |
|---|---|---|
| `manifestVersion` | int | MUST be `2` |
| `id` | string | MUST match `^[a-z0-9][a-z0-9-]{1,31}$`, MUST be unique, MUST equal the install folder name. `core` is reserved: it is the core's own registry owner and namespace, and the server and the client's loader refuse a plugin with it |
| `version` | string | MUST be strict semver |
| `kind` | enum | `content` \| `skin` \| `client` \| `system` |
| `title`, `description` | `{lang: string}` | `en` MUST be present |
| `authors` | `[string \| {name, email?, url?}]` | |
| `license`, `homepage` | string, URL | `license` SHOULD be an SPDX expression, and the registry requires one (§10.12) |
| `icon` | path | a square SVG or PNG (256 px) inside the plugin, for the install dialog and the registry (since 1.2) |
| `media` | `[{type: "screenshot"\|"cover"\|"video", url, caption?}]` | at most 12, `url` a path inside the plugin or an https URL, `caption` by language (since 1.2) |
| `category` | enum | one of `system`, `dice`, `props`, `maps`, `tokens`, `ui`, `sound`, `content`, `tools`, for browsing (since 1.2) |
| `tags` | `[short name]` | free keywords, at most 8 (since 1.2) |
| `systems` | `[{id, version?}]` | the systems it is made for, `version` a range. Absent or empty means any (since 1.2) |
| `languages` | `[lang]` | the languages its texts cover (since 1.2) |
| `bugs`, `source` | URL | where to report problems, the public source (since 1.2) |
| `changelog`, `readme` | path or URL | a file inside the plugin or an https URL (since 1.2) |
| `compatibility` | `{verified?}` | `verified`: the Taflor version the author tested with, advisory, as a catalogue's `verifiedWith` (since 1.2) |
| `api` | semver range | REQUIRED for `client` and `system` |
| `protocol` | `[int]` | the `PROTOCOL_VERSION`s it works with, as in the server extension descriptor (§9.2); REQUIRED when the plugin declares `messages` |
| `requires`, `recommends`, `conflicts` | `[{id, version, reason?, type?: "plugin"\|"server-extension"}]` | enforced at enable time (SAS3 L-C4). A required server extension MUST be active on the server, at a version in the range, and enabled for the game: one whose descriptor names a `plugin` only together with that plugin (§9.2). A server extension orders nothing in the load order |
| `loadAfter` | `[id]` | ordering hint without a dependency |
| `entry` | path | the ES module with `export default {activate, deactivate?}`; REQUIRED for in-page code |
| `styles` | `[path]` | CSS files loaded with the plugin; makes the plugin at least T1 (§10.4) |
| `labels` | `{lang: path}` | flat JSON catalogs (§7.13) |
| `contributes` | object | per registry, the **short names** the plugin registers (§7.6), declared up front, as `[name]` or `{names?, data?}` with a data file for content. Unknown registry names are refused; a new registry comes with a new API minor. Short names match `^[a-z0-9][a-z0-9-]{0,31}$`. The persisted id and a kind's wire id are `<id>:<name>`, and the core adds the prefix (§7.11) |
| `contributes.objectKinds` | `{<name>: KindSpec}` | the server half of each object kind (§7.7): `dataSchema`, `playerFields`, `layer`, `snap`, `minSize`, `maxSize`, `fixedSize`, `carriedByMaps` (`true` like a token, `{"keepsSize": true}` like a measure), `unit`, `defaults`. The server enforces these except `snap`, which only the client applies (§7.7). The JS registration MUST match them (it MAY add client-only carry rules) |
| `settings` | path | JSON Schema of the plugin's settings, with a `scope` and a `visibility` per key (§7.12) |
| `permissions` | `[{name, reason}]` | what the plugin asks to do; shown on install with `reason` as the author wrote it (SAS3 L-C12). Names come from the **permission catalogue** `permissions.json` in `@taflor/protocol` (name, what it unlocks, the API version that added it): `documents` (for a system: its sheets list, read, change and create every document of the system within the user's rights, §7.14), `objects.write`, `messages`, `sound`, `network`. Named `permissions` so it does not clash with table **capabilities** (§6.4) |
| `needs` | `[capability]` | table capabilities the plugin requires (§6.4), e.g. `["combat"]`; the client does not activate it on tables without them |
| `messages` | `[{name, mode: "relay"\|"query", to?: "all"\|"gm"\|"others", roles, schema, rate?}]` | the plugin's `x.<id>.<name>` messages; the server registers them from here (§6.6). `name` is a short name, `schema` the path of the payload's JSON Schema in the plugin, `rate` `"<n>/s"` or `"<n>/m"`. `to` is for `relay` only. `command` messages need a server extension (§9.3) |
| `dataPolicies` | `[{kind, key, writable_by?, visible_to?, hidden_by?, when?}]` | policies for the plugin's keys under `data.ext.<id>` (§5.3); `key` is relative to `data.ext.<id>`; `writable_by` defaults to `controller`, `visible_to` to `all`. `writable_by: "server"` needs a server extension in `requires`, since no plugin code runs on the server (§8.1). `when` may test `source.provider` and `source.kind`. The install refuses any other field, and a dot in `key` or `hidden_by` (since 1.12.0). The server applies the policies since 1.12.0 (§5.3) |
| `csp` | `{directive: [origin]}` | extra origins the plugin needs (§10.9). Allowed directives: `frame-src` (T2 and up, for its sheet origins) and `connect-src`, `img-src`, `media-src`, `font-src` (T3 only). Values are origins (scheme, host, optional port): no wildcards, paths or keywords. Only `https`, except `http` for loopback hosts (`localhost`, `127.0.0.1`, `[::1]`) for plugin development. Never `script-src`, `style-src`, `default-src`, `worker-src`, `base-uri`, `form-action` or `frame-ancestors`. T0 and T1 plugins MUST NOT declare `csp` |
| `sheets` | `[{kind, url, origins?}]` | sheet and panel pages (§7.14, §8.3). `kind` is the source kind the sheet opens (as `sheetKinds`), for documents their type (`actor`, §7.14). `url` is relative to the plugin root and inside `frames`, with `{ref}` replaced by the URL-encoded JSON of the sheet's source reference |
| `frames` | path | the directory (e.g. `"frames/"`) holding the plugin's frame pages and everything they load (HTML, JS, CSS). Its files are served only on the frames path or origin (§10.8). REQUIRED when the plugin ships its own sheet pages |
| `types` | `{<type>: {<subtype>: {schema, schemaVersion, playerCreatable?, title?, initialData?, token?}}}` | document types (§5.5, §8.2). Kind `system`, except `plugin-state` subtypes, which a `client` plugin MAY declare for its own state. `title` (`{lang: string}`) names the subtype in the table's "New …" entry, `initialData` is what a new document starts with (§5.5). `token` is for subtypes of `actor` (§8.4) |
| `dice` | object | the declarative dice spec (§8.5), kind `system` only |
| `migrations` | `[{type, subtype, to, steps}]` | document migrations (§5.5). Kind `system`, and kind `client` for its `plugin-state` subtypes |
| `extends` | `{id, version}` | kind `system` only (§8.1) |
| `performance` | `[{key, cost: {blink, gecko}, reduced?: bool}]` | switches for the Performance tab (§7.10.3); `cost` per engine is `low`, `medium` or `high`; `reduced` defaults to `true` ("reduce effects" covers the key) |
| `manifest`, `download`, `sha256` | URL, URL, hex | update and download locations (§10.1) |

Example:

```json
{
  "manifestVersion": 2,
  "id": "sea-pack", "version": "1.2.0", "kind": "client",
  "title": {"en": "Seafaring pack", "de": "Seefahrt"},
  "license": "MIT", "api": "^1.0", "protocol": [3],
  "requires": [{"id": "dice-skins", "version": "^1.0"}],
  "entry": "dist/index.js", "styles": ["css/sea.css"],
  "labels": {"en": "i18n/en.json", "de": "i18n/de.json"},
  "contributes": {
    "tableEffects": ["seagulls", "bioluminescence", "shallows", "tradewinds"],
    "tokenFrames": ["porthole", "lifebuoy", "compassrose", "waves", "helm"],
    "fogStyles": ["seachart", "deepwater"],
    "diceSkins": {"data": "data/dice-skins.json"}
  },
  "performance": [{"key": "effects", "cost": {"blink": "high", "gecko": "high"}, "reduced": true}],
  "permissions": [{"name": "sound", "reason": "Gull cries in the seagulls effect"}],
  "manifest": "https://example.org/sea-pack/manifest.json",
  "download": "https://example.org/sea-pack/sea-pack-1.2.0.zip",
  "sha256": "…"
}
```

The entries under `contributes` are short names; a table that uses the porthole frame stores
`sea-pack:porthole`.

### 7.4 Lifecycle and loading

1. **Enable time (server).** When a GM or admin enables plugins for a game, the server resolves:
   - `requires` against the installed versions
   - `conflicts`
   - the `api` and `protocol` ranges
   - tier permissions
   - the load order: topological by `requires` and `loadAfter`; where those leave a choice, kind
     order (`system`, `client`, `skin`, `content`) and then the id break the tie

   A cycle, a missing requirement or a hard conflict MUST refuse the change, with the reason. The
   result is the game's **plugin lock** `[{id, version, url, integrity, settings}]` (§10.6).
2. **Page load (client).** The page receives the lock with the host config. The loader MUST run
   after the config is read and before `table.start()`:
   - preload every plugin module in parallel: the page has a `modulepreload` (with integrity) for
     each entry, or the plugin's bundle where the server uses one (§10.8), and each module it
     imports statically from its folder, one for each core module
     the plugins reach through `@taflor/api` that the page's own graph doesn't load, and a
     `preload` (`as="fetch"`) for each data file; so the browser fetches them with the page,
     not one import level after the other
   - register the data of every plugin in the lock (content files, skins, declared catalogue
     entries) without running code, **before any plugin is activated**, so code that requires a
     content plugin finds its entries
   - `import(entry)` every code plugin whose requirements can still run, all at once and alongside
     the data step; then `await` its import and `activate(ctx)` each **in lock order, one at a
     time**. A failed import fails only its plugin (and those that require it). The import's and
     `activate`'s time limits (5 s each) run from the plugin's turn, so the parallel download
     only adds time. A plugin that never activates (its data step or a requirement failed after
     the imports started) may still have had its module evaluated: "skipped" doesn't mean that
     none of its code ran

   The table MAY open its socket while the loader runs. It MUST then keep what the socket brings
   (its opening, the messages, a close) and send nothing until the loader is done, and then act
   on all of it in order. So no plugin misses a message, because each one reaches the table only
   after every plugin has started. What others change during the load then comes as messages
   after the state instead of as part of it.
3. **Activation contract:**

   ```js
   // a plugin's entry module
   export default {
     /** @param {import("@taflor/api").PluginContext} ctx */
     async activate(ctx) { /* register, subscribe */ },
     async deactivate() { /* optional; ctx.dispose callbacks run anyway */ },
   };
   ```

   - `activate` MUST finish within 5 s (a configurable limit).
   - Everything a plugin registers is recorded under its id.
   - If `activate` throws or times out, the loader MUST roll back all of that plugin's
     registrations (registry entries, contributions, tools, `<link>` styles) and MUST skip the
     plugins that require it, with a notice naming both (SAS7 §1.5).
4. **State.** `ctx.objects.on("state")` fires for the first `state` and after each reconnect.
   Plugin data arrives in `state.table.ext[<id>]` and in each object's `data.ext[<id>]` (§6.4,
   §7.11).
5. **Deactivation.** When a GM disables a plugin during play, or in dev reload, the loader calls
   `deactivate` and every `ctx.dispose` callback. It MUST also remove the plugin's registrations
   and re-render objects that used them. Objects fall back to defaults (§7.6). Plugins that require
   the disabled one are deactivated with it. In 1.0 a page reload MAY replace live deactivation
   (§14.5).
6. **Failure isolation.**
   - Every call from the core into plugin code (render callbacks, frame callbacks, menu builders,
     tool handlers, message handlers, hook listeners, an object kind's attach, offline rules and
     drag handle) MUST go through a guard that catches exceptions and counts them per plugin.
     The teardown a bundled kind's `attach` returns runs through a guard too, also while its
     plugin stops or fails. Each guard's place is a `where` of `plugin.error` (§6.6).
   - Past the error budget (default: 20 errors in 60 s) the plugin MUST be deactivated for this
     page load, and the GM MUST be told.
   - Errors SHOULD be reported to the server (core message `plugin.error`, rate-limited, §6.6),
     so the health screen (§11.1) lists them.
   - An object kind that fails to construct or render MUST be shown as the fallback object.
7. **Safe mode.**
   - `?safe` (GM and admin only) loads core and bundled base plugins; `?safe=all` loads core only.
   - The loader MUST detect a crash loop: `sessionStorage["table.activating"]` names the plugins
     being imported or activated (comma-separated) and is cleared when none is, and on `pagehide`
     (a normal reload or navigation is no crash). The key MUST be right at every task boundary.
     Within one run of promise callbacks it MAY still name a plugin whose activation has just
     ended, which lets the loader write it fewer times. If that key is still set on the next load, it
     MUST offer to start without those plugins.
   - An instance-wide safe mode is described in §10.11.

### 7.5 The `ctx` API

`ctx` is a frozen object created per plugin. It MUST contain only the members below (api 1.0,
`ui.imageOverlay` since api 1.1, `objects` and `table` since api 1.2). New members MAY be added in minor versions. Typed declarations are published as `@taflor/api`
(`.d.ts` generated from JSDoc) and as reference docs (§13).

```js
/** @typedef {Object} PluginContext */
{
  plugin:    { id, version, settings, assetUrl(path), t(key, vars) },   // t: own labels (§7.13)
  me:        { userId, role, isGm },                                      // read-only, live
  access:    { may(kind, what), mayEdit(obj), seesHidden, readOnly, on("change", fn) },
  host:      { tokens?, library?, sheets?, rolls?, prefs, files, theme, i18n, capabilities },
  registry:  Registries,                         // §7.6; register(id, def) → unregister()
  objects:   { get(id), all(filter?), create(kind, props), update(id, patch), delete(id),
               on("added"|"changed"|"removed"|"state", fn) },   // no per-drag "moved"; api 1.2
  table:     { info, ext(), setExt(value), on("change", fn) },  // ext(): table.ext[<id>]; api 1.2
  selection: { ids, on("change", fn) },
  camera:    { viewRect(), flyTo(rect), toWorld(x, y), toScreen(x, y), on("settle", fn) },
  frame:     { request(cb, {fps?, perfKey}) → cancel },          // §7.10.3
  ui:        { addMenu, contextMenu, hud, settings, looks, inspector, drawer, notify,
               imageOverlay },                                        // §7.9; imageOverlay: api 1.1
  tools:     { register(def) → unregister, activate(id), deactivate(id), isActive(id) }, // §7.8
  hooks:     { on(name, fn), filter(name, fn, {priority}), provide(name, impl) },   // §7.10
  messages:  { send(name, payload), query(name, payload, {to}) → Promise, on(name, fn) },
                                                                // "x.<id>.<name>", declared in the manifest (§6.6)
  prefs:     { get(key), set(key, value) },                     // per user, "<id>.<key>"
  local:     { get(key), set(key, value) },                     // per device, "<id>.<key>"
  sound:     { play(url, {volume?}) },                          // through the autoplay gate
  documents: DocumentClient,     // doc.subscribe|create|update|delete (§5.5, §6.6); needs capability "docs"
  perf:      { enabled(key), reduced, on("change", fn) },       // Performance tab state
  dispose(fn),                                                  // teardown callbacks
  log:       { warn, error },                                   // tagged with the plugin id
}
```

- `ctx` methods that write (`objects.*`, `table.setExt`, `messages.send`, `documents.*`) MUST go
  through `Sync`. The server MUST check them like any client message (role, permissions,
  enablement of the plugin for the game).
- `ctx.table.setExt(value)` replaces the plugin's whole `table.ext.<id>` (message `table.ext`,
  §6.4); null removes it. Only a GM may call it; for anyone else it rejects with `role.denied`
  without sending. When two writes cross, the last one the server receives wins, so a plugin
  that merges reads `ext()` right before it writes. The promise resolves once `ext()` gives the
  new value. It rejects with an error that has a `code`: the refusal's (§6.3), or null when there
  was no answer. Then either the message was not sent (no connection, a table that is read-only for
  the GM right now), or the connection closed or no answer came within 15 s, and the server may
  have saved the value. `ext()` and `change` tell after the reconnect. Nothing is queued.
- `ctx.table.info` is `{id, name}`, or null until the first `state`, which comes after `activate`.
  The table's settings are not in it. `ext()` is a frozen copy of the plugin's own value, or null.
  A plugin MUST NOT get another plugin's value.
- `ctx.table.on("change")` fires when `info` or the plugin's own value is another than before: with
  the first `state`, with every `table.updated` (the sender's own change too) and with the `state`
  after a reconnect. It MUST NOT fire when nothing of these changed, the order of an object's
  keys aside. The handler gets no arguments.
- Every client at the table receives the whole `table.ext`, players' and viewers' too, so a plugin
  MUST NOT keep secrets there.
- `ctx.objects.get` and `all` give frozen copies of what the user's client has, other plugins'
  `data.ext` included, and nothing more. A player's client has no keys that policies keep for the
  GM (§5.3). `filter` is a function of the copy or `{kind?, layer?}`.
  `kind` in a copy is the full id.
- `ctx.objects.create` resolves with the new id, `update` and `delete` with nothing, each once `get`
  shows the result. A player's marker in unexplored fog is the exception: players don't receive it,
  so `get` stays null for them. The answer is `object.created` for a create, and for the others the sender's
  copy of `object.upserted` or `object.deleted` with the `request` (§6.6). They reject like
  `setExt`, with the refusal's `code` or with null when there was no answer, and then the
  server may have done the write. Nothing is queued.
- `create` takes the plugin's own kinds by their short names, before a core kind of the same name,
  and every other kind by its full id. Kinds that need an upload are refused with
  `kind.unavailable`.
- Without `objects.write` in the manifest's `permissions` (§7.3) `create`, `update` and `delete` MUST
  reject with `role.denied` without sending. Reading needs no permission. The check runs in the
  browser and is no sandbox.
- `ctx.objects.create` and `update` MUST NOT accept writes to another plugin's `data.ext.<other>`:
  they reject with `role.denied` without sending.
- `ctx.objects.on` follows the rules of the `object.*` hooks (§7.10.3): nothing for an object the
  user is dragging and nothing during a full state, after which `state` fires. `changed` also
  fires for the plugin's own writes. `state` gives the handler no arguments, the others a copy.
- The context MUST NOT expose the `Table` instance, the `ObjectStore`, `Camera` internals or DOM
  nodes of core components. Plugins get DOM only from mount points they were given (§7.9).
  Rationale: today's hosts reach into `table.selection`, `table.store` and panel fields
  (SAS1 §2e); those needs are covered by `selection`, `objects`, `prefs` and `ui`.

### 7.6 Registries

Each registry has `register(id, def) → unregister`, `get(id)`, `list()`, `label(id, fallback?)`
and `on("change", fn)`. Rules:

- R-1. A plugin registers short names (`ctx.registry.tokenFrames.register("porthole", def)`);
  `ctx` stores them as `<id>:<name>` (§7.11), object kinds included. A name MUST be declared in the manifest's
  `contributes`; registering an undeclared name MUST throw (the server validates persisted ids
  from the manifests, §3.6).
- R-2. A reader MUST fall back to the registry's default for an unknown id, without changing
  stored data. The core does this today for every catalogue (`readEffect`, `pathStyle`,
  `fogStyle`, `diceSkin`, ...; SAS1 §1a).
- R-3. Labels: `def.label` is a label key resolved in the plugin's namespace (§7.13): the owner's
  labels first, then the core's, else the text as it is. Every reader that shows a label (pickers,
  menus, the inspector) resolves it that way, through `label(id, fallback?)`; `fallback` is a core
  key for an entry without a label, else the id shows. Groups are a
  `group` id plus a registered group entry with its own label and order. The `groups` registry is
  one namespace for every catalogue, so group ids are `<catalogue>-<group>` (`effect-weather`), with
  labels `<catalogue>.group.<group>`; groups that several plugins share are registered by the core.
- R-4. An animated def MUST name a `perfKey` (§7.10.3).
- R-4a. Only the registries whose defs the core checks and keeps inert (no markup, no code) take
  defs from a data file (`{names, data}`): `markerStyles`, `notePapers`, `noteFonts`, `noteInks`,
  `clothPatterns`, `trails` and `skins` (`registry.js` `DATA_DEF_REGISTRIES`, `manifests.DATA_REGISTRIES`);
  every other registry, markup registries like `cursorStyles` and `pingStyles` among them, takes
  defs from a plugin's code only, and the server refuses a manifest and the loader a plugin that
  gives one a data file (§10.4).
- R-5. Two plugins registering the same persisted id is a conflict at enable time (§7.1,
  principle 4). Because ids are `<plugin>:<name>`, that takes two plugins with the same id,
  which the loader refuses first.

| registry | def shape (api 1.0; derived from today's code, SAS1 §1a) | cost class |
|---|---|---|
| `tableEffects` | `{label, group, resolution?, fps?, tint?(intensity, layer), create(): {resize(view), frame(ctx2d, t, dt, view), still(ctx2d, view)}, perfKey}`; serves table and image effects | per frame (§7.10.3) |
| `tokenFrames` | `{label, group?, build(outline): {base: svg, anim?: svg, motion?}, css?}` | once + CSS |
| `imageFrames` | `{label, placement: "inner"\|"outer", animated, render(layer, box, source)}` | once + CSS |
| `pathStyles` | `{label, group, defaults: {color, width, spacing}, animatable, stamped?, spaced?, render(pathCtx)}`; `@taflor/api` `paths.decor` offers the stamp/decor helpers (experimental until API 1.0) | once |
| `pathMotions`, `pathMarkers` | `{label, scope, group?, stamp?(pathCtx, index, count, timing), path?(pathCtx, wrapper, timing)}` + CSS (the core plays a motion: `stamp` animates each stamp of a stamped style, `path` the whole drawing) / `{label, render(pathCtx, at, dir)}` | CSS / once |
| `markerStyles` | `{label, group: "position"\|"effect"\|<group>, art(): Element, motion?}` | once + CSS |
| `notePapers`, `noteFonts`, `noteInks` | `{label, font?, size?, align?}` + CSS / `{label}` + CSS (the font on `.table-note[data-note-font]`, with its `@font-face`) / `{label}` | once |
| `fogStyles` | `{label, paint(fogPaint), layers?: FogLayer[]}` | once + stepped CSS |
| `clothPatterns` | `{label, tile: url, size: [w, h], detail, noise?}` | once |
| `trails`, `cursorStyles`, `pingStyles` | `{label, spacing, lifetime, scatter}` + CSS / `{label, svg, hotspot, trail?}` / `{label, markup(): string}` + CSS | CSS / per frame (cursors) / once |
| `diceSkins`, `diceEffects`, `dieModels` | `DiceSkin` (colours, materials, `paint?`, `numeral?`, `pipShape?`, `family`) / `(effectCtx) => void` / `{sides, geometry()}` | once / ≤1.5 s per roll |
| `props` | `{name: {lang: string}, model?: url, procedural?: (three) => {object: Object3D, anchor: Vector3, flicker(n)}, size?, light?, credit?}`; a builder's id is what a server prop names as `procedural` (`props-basic:candle`, `props-basic:lamp`); an unknown one draws a neutral placeholder | on demand |
| `icons` | `{svgPath, evenOdd?}` (24×24); `svgPath` MUST be SVG path data only (validated against the path grammar), the core builds the element | once |
| `skins` | `{label, stylesheet?: file, tokens?: {--table-*: value}, defaults?: {frame?, pattern?}}`; only the core's skin tokens, each value in its token's grammar (`#rrggbb[aa]` colours, `R, G, B` triples, `px`/`rem`/`em` lengths, a font family list; `skinDefs.js`), so no value reaches CSS as `url()`, a declaration or markup. The page's skin (`ClientHost.theme.skin`, §3.5) sets its tokens on the table's root, which holds every part of the table, links its stylesheet and marks the root with `data-skin` (its id with `:` as `--`). It applies when it registers and comes off when its plugin stops. An unknown id keeps the core's look. `defaults` fill in what nobody chose, as the server marks it (since 0.7.0): `frame` goes on the tokens of the users in `looks.frames_unset` (§6.4) that have no frame of their own (`data.frame`), and `pattern` is the cloth's pattern while `settings.unset` names `pattern.key`, switched on while it names `pattern.enabled` too. Both name a registered id in full (`cloth-patterns:planks`); one no plugin registers changes nothing. Switching skins changes only these, and a choice made on purpose always wins | once |
| `objectKinds` | §7.7 | per kind |
| `diceSystems` | the client interpreter of the declarative dice spec (§8.5) for previews and the tray; results always come from the server | once |
| `sheetKinds` | `{kind, url(ref), origins}` (§8.3, §7.14) | once |
| `groups` | `{label, order}`: the groups that defs name in `group` (R-3) | once |
| `tokenOverlays` | `{label, render(token, element), slot?, key?, hiddenBy?, when?(token)}`; e.g. a system's rank stars or condition icons (SAS6 #8). The core draws none of its own (since 0.9.0). A plugin's def for the `key` of a core def replaces it, and each `hiddenBy` gives the GM a "Players see <label>" switch on the tokens with the key (since 0.8.0) | once per change |

Content plugins fill the same registries from JSON files named in `contributes` (dice skins
without `paint`, patterns, props, papers by CSS tokens, icons, translations).

### 7.7 Object kinds

A kind has two halves. What the server enforces is declared in the manifest, because the server
never reads plugin JS (§3.6). The manifest also declares `snap`, which only the client applies:

```json
"contributes": {
  "objectKinds": {
    "handout-card": {
      "layer": "objects", "snap": "cell",
      "carriedByMaps": true, "unit": "px",
      "minSize": 32, "maxSize": null, "fixedSize": false,
      "defaults": {"width": 240, "height": 180, "data": {}},
      "playerFields": {"create": true, "update": ["x", "y", "data.text"]},
      "dataSchema": "data/handout-card.schema.json"
    }
  }
}
```

- `layer` is one of the core layers `map`, `objects` (default) or `tokens`; plugins add no layers
  in API 1.0.
- `snap` is `cell` (default: on a battlemap with a grid, objects about a cell or larger align
  their edges with grid lines, smaller ones are centred in a cell) or `none`. Only the client
  snaps, when an object is placed or moved. The server stores the position it receives and
  doesn't check it against `snap`.
- `unit` is `px` (default) or `cell`: the unit of `minSize`, `maxSize` and the default size.
  The core kinds are all `px`; the client's `KindDef` takes `unit` with the plugin kinds (S4-E8),
  until then it has no such field.
- `dataSchema` is REQUIRED. The core kinds' data schemas come with their base plugins (§7.16).
- `playerFields.update` names top-level fields or dotted paths into `data`. While the GM doesn't
  let players edit everything (the players tab's `edit_all`), the server takes the list
  literally. `x` and `y` are fields like any other, so players move an object of the kind freely
  only when the list names both. Unlike the core kinds, a plugin kind gives a controlling player
  no transform fields of its own accord. `hidden`, `locked`, `layer` and `controlled_by` stay
  with the GM even when the list names them. With `edit_all` on, `playerFields` doesn't bind
  players: as on the core kinds, they create objects of the kind and change every other field
  of any unlocked one, bounded only by `dataSchema`, the sizes and the layer.

What only the browser needs is registered in JS:

```js
ctx.registry.objectKinds.register("handout-card", {
  Class: HandoutCard,            // extends api.TableObject: renderContent(), applyPatch?(), destroy?()
  label: "kind.handoutCard",
  frame: true,                   // replaces duck-typed getters (SAS1 §1b)
  inspector: [{ id: "text", label: "kind.handoutCard", mount(el, objects, update) {} }],  // as ui.inspector.fieldset(kind, def)
  menu: (object, selection, at, access) => [/* MenuItem */],  // a group of its own, before the credits; guarded like ui.contextMenu
  addEntry: { group: "content", icon: "note", when: (access) => access.may("handout-card", "create") },
  offline: { create(props) {…}, update(obj, patch) {…} },       // OfflineSync emulation (optional)
});
```

- The loader merges the manifest half into the registered definition. A JS registration that
  repeats a manifest field with a different value MUST throw.
- `playerFields` drives the switches in the players tab and the server's patch checks (§5.3).
- The id of a plugin kind MUST be `<plugin>:<name>` on the wire (`sea-pack:handout-card`), a
  bundled plugin's too (`markers:marker`). Core kinds are bare (`image`, `map`, `token`, `note`,
  `prop`).
- The server MUST accept a plugin kind only when the plugin is enabled for the game and its
  manifest lists the kind. It MUST validate `data` against `dataSchema`, player changes against
  `playerFields`, sizes and layer against the declared rules, and the general size and depth
  limits (§5, §6). A server extension MAY add a cleaner for the kind (§9.3).
- The core MUST route every kind-specific decision through the kind definition: layer, snapping,
  carry on maps, handles, size limits, double-click, inspector, menu and permission properties.
  Today these are 154 inline comparisons in 40 files (SAS1 §1b). Core kinds MUST be registered
  the same way.
- A bundled plugin's kind (only the server's list says which plugins are bundled) MAY use the
  core-only `KindDef` fields, which take the `Table` itself: `container`,
  `doubleClick`, `accessChanged`, `ownMenu` and `attach` (D21). The core calls `attach(table)` once
  per table while the kind is registered; the kind builds its table parts there (layer, card,
  tools, menus), and what `attach` returns takes them down when the kind goes, also when its
  plugin stops or fails. Entries that `attach` registers on the table's mount points (the Add
  menu, the context menu) MUST carry translated text, from the plugin's labels, as
  `ui.addMenu.contribute` translates a plugin's label at registration (§7.9): the menus translate
  only the core's own entries, whose labels are keys. A plugin's kind
  with one of these fields MUST be refused at registration. `TableObject` and `kinds` of
  `@taflor/api` serve these kinds and are experimental until a third-party kind plugin needs them.
- When a kind's plugin is missing or disabled, objects of that kind MUST render as the fallback
  object (name and kind label). Their data stays (SAS3: Foundry module sub-types behave the same
  way).
- Whenever a plugin's version in a game changes (it is enabled again, updated, rolled back or
  reinstalled at another version), the server MUST check the game's stored objects of that
  plugin's kinds against the new version, by the rules of a create: the kind's layer, and the
  data with the kind's default data under it against the `dataSchema` (since 0.12.0,
  `kind_recheck`). An object that passes is kept with the default data filled in. One that fails
  is kept unchanged and marked `unfit`: the wire object carries `"unfit": true`, the client
  renders it as the fallback object, and its plugin's menu entries, inspector fieldsets and other
  kind parts don't get it. Moving, hiding or deleting it still works. A data change that the kind
  takes clears the mark, and so does a later version change that it passes. The check runs in
  the lock change's transaction and shares the budget of the system's document migration
  (§5.5): a page refuses a change past it and names the CLI command (`taflor plugin enable
  <id> --version <version> --game <key>`), which runs without a limit. The game's management
  screen shows the GM how many objects of each plugin are unfit. A copy of an unfit object
  (`object.duplicate`, `api.clone_table` within the game) is unfit too. `api.clone_table` into
  another game checks a plugin kind's objects against that game's version. Objects of a kind the
  new version no longer declares lose the mark, since they render as fallbacks anyway. A version
  that changes without a lock change (one the operator forces in `taflor.toml`) is checked with
  `taflor plugin recheck <id> [--game <key>]`.

### 7.8 Tools and input

```js
ctx.tools.register({
  id: "measure-cone", label: "tool.cone", icon: "cone",
  gate: (access) => access.may("measure:measure", "create"),
  slot: "draw",                  // "modal" | "draw" | "object" | "background": order in the pointer chain
  activate(), deactivate(),      // the active tool owns pointer input until deactivated
  pointerDown(ev, at) → boolean, // true: handled, stop the chain
  pointerMove?(ev, at), pointerUp?(ev, at),
  keys?: [{key: "c", mod: "alt", run() {}}],
  escape?() → boolean,           // take part in the Escape chain
  doubleClick?({clientX, clientY, target}) → boolean, // true: took the double click or tap
  modal?: () => boolean,         // blocks table keys while true
  busy?: () => boolean,          // a paste of copied objects does nothing while true
  readOnlyCancel: true,          // cancelled when the table becomes read-only
});
```

- The core MUST replace its fixed pointer, key and Escape chains (SAS1 §1c: 17, 8 and 8 steps)
  with an ordered tool list. Core tools (select, pan, ruler, path, marker) MUST be registered
  through the same API.
- A tool's `id` is a short name. `ctx.tools` stores it as `<plugin>:<name>`, the bundled plugins'
  tools included (the ruler of the plugin `measure` is `measure:ruler`), and refuses a bare id,
  which only the core's own tools have.
- The chain asks the tools by slot (`modal`, `draw`, `object`, `background`), then in
  registration order (the core's come first): a press until a `pointerDown` returns true, a key
  until a binding takes it, Escape until an `escape` returns true (a menu, picker or dialog that
  took Escape before ends it). No key reaches the chain while a `modal` is true, a `ui.modal` is
  open or a text field has the focus.
- A double click or a finger's double tap on the table (not on its controls) goes to the tools'
  `doubleClick` in the same order before the object under it has it (§7.7 `doubleClick`); the
  first that returns true ends it (the pen finishes the drawn path). While any tool's `busy`
  returns true, pasting copied objects does nothing (the pen while it draws or edits a path).
- One tool is active at a time; activating one deactivates the other (the ruler is one). A tool
  with `activate` gets presses, moves and releases only while it is active; `ctx.tools.activate`
  and `deactivate` switch it, and a tool with a `label` also gets a HUD button in the `tools`
  group. Without `gate` a plugin's tool takes part while the table is not read-only; a tool whose
  gate turns false is deactivated, and one with `readOnlyCancel` too when the table turns
  read-only. Every callback of a plugin's tool goes through its guard (`tool`); a throwing
  `doubleClick` or `busy` counts as false. A plugin's tool with `activate` gets Escape and double
  clicks only while active too, and one in the `modal` slot, which comes
  before the core's tools, MUST have `activate` when it takes presses or Escape.
- A binding is `{key, mod?, run}`: `key` as `KeyboardEvent.key`, `mod` one of `ctrl` (⌘ too),
  `alt`, `shift`, combined with `+`, or `any`; without `mod` the key counts without Ctrl/⌘ and
  Alt, with or without Shift. `run` returning false leaves the key to the chain; otherwise its
  default is prevented.
- Key bindings are checked for conflicts at enable time. A conflict MUST be shown in the
  management UI (§11) and resolved by the GM. It MUST NOT be resolved by load order. Until that
  UI exists (M2, D12) a plugin's binding that takes a key another owner's binding takes stays off
  (the core keeps its keys; of two plugins neither gets it) and the conflict is reported to each
  plugin in it as `plugin.error` and in the console.

### 7.9 UI contributions (mount points)

| mount point | API | contract |
|---|---|---|
| Add menu | `ui.addMenu.contribute({id, label, icon, group, when?(access), run(at)})` | groups are registered (the core's: `pieces`, `content`, `mark`, `sources`); entries of an unknown group come last; without `when` an entry shows while the table is not read-only |
| Context menu | `ui.contextMenu.contribute(where, build, {group, order})` | `where`: `"object"`, `"selection"` (a menu acting on two or more objects), `"table"`, or a kind id. `build(target, selection, at, access) → MenuItem[]`. Items: `{label, action, danger?, checked?, separator?}`. Groups in menu order: `sheet`, `dice`, `marker`, `visibility`, `arrange`, `library`, `view`, `combat`, `light`, `plugin` (default), `credits`, `showcase`, `delete`; a contribution's first item starts with a line. No menu opens on a read-only table |
| HUD | `ui.hud.button({id, label, icon, group?, gate?, toggle?, run})` | the HUD orders buttons by group (`create`, `settings`, `panels`, `tools`, `find`; default `tools`), then by registration; plugins get a slot, never markup; without `gate` a button shows while the table is not read-only |
| Settings dialog | `ui.settings.tab({id, label, gate, mount(el) → dispose})` | plugin tabs come after the core tabs; `mount` runs the first time the tab shows |
| Looks section | `ui.looks.section({id, label, mount(el, prefs) → show?})` | per-user appearance, after the token frames; `show(prefs)` runs whenever the stored preferences are shown again |
| Modal | `ui.modal({id, isOpen})` | while `isOpen()` is true the table's keys stay off; the plugin's overlay handles its own Escape |
| Inspector | `ui.inspector.fieldset(kindOrStar, {id, label, when?(objects, access), mount(el, objects, update) → show?})` | after the core's fieldsets; shows while a selected object is of its kind and `when` says so (default: the user may edit all of them); `mount` runs once, `show(objects)` with every update; `update(patch, final?)` patches the shown objects the user may edit |
| Drawer | `ui.drawer.open({id, label, gate?, mount(el) → dispose})` | the side drawer the token and prop pickers use, one open at a time; it closes with its button, when another opens, when `gate` turns false (default: not read-only) and with the plugin |
| Image overlay (api 1.1) | `ui.imageOverlay({id, kinds?, match?(object), mount(el, overlay) → {update?, click?, hover?, dispose?}})` | an element on each image and map that `match` takes, above the picture and below its effect, grid, fog and frame (below) |
| Toast | `ui.notify(message, level)` | |

- A plugin MUST NOT insert DOM outside the element it was given. CSS from plugins MUST be scoped
  (§7.11). The client SHOULD warn in dev mode when a stylesheet targets core class names.
- Every mounted component MUST take part in access gating (`gate`), Escape and modal handling
  through the mount API. Each call returns what removes its entry, and everything a plugin mounted
  goes when it stops. Ids are short names, and `ctx` stores them as `<plugin>:<name>` like registry
  ids (§7.6), the bundled plugins' included. A bare id is the core's own, and the mount points
  refuse a bare id from a plugin. A label is one of the plugin's label keys (§7.13) or text. The
  core registers its own entries through the same mount points (owner `core`). A teardown or `show`
  that `mount` returned is contained like the plugin's other callbacks: a teardown that throws is
  reported and its tab still goes. A `mount` MUST be synchronous: what a promise brings is not used
  (no teardown, no `show`), and the client warns about it. The core MUST NOT call plugin components
  by name (today `_applyAccess` calls about 20 panels by name, SAS1 §1c).

**Image overlays** (`ui.imageOverlay`, api 1.1, `ImageOverlays.js`). A view of one browser: nothing
of it is stored or sent.

- The element lies in the object's content, so it moves, zooms and turns with it. It is clipped to
  the picture, inert, and nothing in it takes the pointer. Overlays of several plugins lie in the
  order they were registered.
- `match` and `mount` MUST run only for objects the user sees. They get a frozen copy of the object's
  data without the explored area of its fog. `match` is asked again when data other than the box
  change. A new `url` ends the overlay and mounts a new one.
- `update(view)` MUST NOT run per frame (§7.10.3 P-1): it runs after `mount`, when the camera settled,
  when the viewport or the pixel ratio changed and when the object changed and came to rest, and
  only if the view differs from the last one. `view`: `{object, width, height, scale, pixelRatio,
  visible}`, `visible` in fractions of the object before its rotation, null when out of view.
- `overlay.setPoints(points)` names what can be clicked: `{id, x, y, radius?, boxes?, label?}` in
  fractions of the object, at most 2000 points and 16 boxes per point. The core does the hit test
  (P-5). Points are compared by `id` between lists. With `boxes` the radius doesn't count. Boxes are
  cut at the object's edge.
- Which point is hit: an exact hit before a finger's near miss, the upper overlay before the lower one,
  a box before a radius, the first box in the list, the nearest centre. A finger may miss a box by
  10 CSS px and a centre by at least 22.
- A user who doesn't see through the fog of war MUST hit a point only where both its `x`, `y` and the
  spot under the pointer are explored.
- A press on a point still selects, drags or pans as elsewhere. Only its release, when it was neither
  dragged, held nor a pinch and no tool took it, is a `click`, also on a read-only table. It leaves
  the selection as it is unless the press itself had selected a movable object.
- An error in `match` leaves the object without the overlay until its data change, one in `mount`
  until it gets a new file (or `match` said no in between).
  An error in `update` keeps the overlay. When the overlay ends, `overlay.signal` is aborted, `dispose`
  runs and the element goes; what `update` rejects with after that is not reported.

### 7.10 Hooks and events

#### 7.10.1 Roles (SAS3 L-C10)

The client uses the same three roles as the server hooks (§9.3). Client hook names are dotted
(`object.changed`), server hook names snake_case (`object_changed`); the two catalogues are
separate, because client hooks run per browser and server hooks once per change.

| role | API | semantics |
|---|---|---|
| listener | `ctx.hooks.on(name, fn)` | observes; return value ignored; MUST NOT throw into the caller (guarded) |
| filter | `ctx.hooks.filter(name, fn, {priority})` | receives a value, returns the (possibly changed) value; chained by ascending priority, ties broken by lock order |
| provider | `ctx.hooks.provide(name, impl)` | exclusive slot (e.g. `dice.roller`, `token.healthBar`); a second provider is a conflict at enable time |

- A hook name outside the catalogue (§7.10.2), or a hook used in another role, is refused when
  the plugin adds it.
- Filters of equal priority run the core's first, then the plugins' in lock order, then in the order they were added.
- A filter that throws, or returns `undefined` or a promise, is skipped: the chain goes on with
  the value that filter was given. Like a listener's error, this is reported with the plugin id.
- Until the server checks providers at enable time, `provide` on a taken slot throws, naming
  both plugins. The second plugin's activation then fails and is rolled back (§7.4).
- Listener payloads are read-only copies, built only when someone listens.
- The object hooks don't fire while a full state is applied; `table.state` follows it.

#### 7.10.2 Catalogue (api 1.0, initial)

The catalogue MUST be published as data (`hooks.json` in `@taflor/protocol`), with these fields
for every hook: name, role, payload schema, sync/async, the API version that added it, and
whether it may be called per frame.

| hook | role | payload | notes |
|---|---|---|---|
| `table.state` | listener | `{me, table, first}` | after every full state |
| `object.added` / `object.changed` / `object.removed` | listener | `ObjectView` (read-only) | not during drags (§7.10.3) |
| `object.create` | filter | `{kind, props}` → props | before sending; the server validates again |
| `selection.changed` | listener | `ids` | |
| `access.changed` | listener | access view | |
| `camera.settled` | listener | view rect | after pan or zoom ends |
| `menu.object` / `menu.table` | filter | `MenuItem[]` | an alternative to `ui.contextMenu.contribute` for reordering |
| `dice.rolled` | listener | roll payload (§8) | the tray plays it; plugins may add effects |
| `dice.classify` | provider | `(die, roll) → class[]` | the classes of single dice for the tray's chips and the dice log, on frozen copies of the die and the roll (with its `ext`); the classes of the roll as a whole come only with `RollResult.classes` (§8.5) |
| `dice.summary` | provider | `(roll) → string \| null` | one line about the roll under its total on the tray's card and in the dice log (e.g. "Successes: 2 (on 5+)"), on a frozen copy of the roll with its `ext` (§8.5); plain text, never HTML, cut to 200 characters; asked when the roll is shown, so in the reader's language; a provider that throws shows nothing. Without a provider, or when it gives no line (null, empty, a throw), the roll's own `summary` shows (§8.5) |
| `token.overlays` | filter | overlay list per token: `{id, label, slot, key, hiddenBy}` | context: the token; called when a token renders (since 0.8.0) |
| `sheet.message` | listener | sheet protocol message (§7.14) | |

#### 7.10.3 Per-frame rules

- P-1. Plugins MUST NOT subscribe to per-frame events: camera change during pan or zoom, and
  object moves during drags and glides. These events are not part of `ctx` (SAS1 §3: 18 camera
  listeners already run per frame; Firefox with software rendering pans at 3-5 fps on a busy
  table).
- P-2. Per-frame drawing MUST use `ctx.frame.request(cb, {fps, perfKey})`.
  - One shared scheduler runs all callbacks in one animation frame.
  - It pauses while the page is hidden and when the `perfKey` is switched off or effects are
    reduced; then it calls a `still()` callback once if the def has one.
  - It caps each callback at its `fps`.
  - It measures every callback's time and reports plugins that exceed the budget (default 2 ms
    per frame, averaged) in the Performance tab and the health screen.
- P-3. Animations SHOULD run on the compositor (CSS transform and opacity, stepped animations
  sharing one timeline) rather than per-frame style changes. A style change per frame
  re-layerizes the whole page (about 30 ms on busy tables, SAS1 §3).
- P-4. Every animated contribution MUST declare a `performance` key in the manifest. The
  Performance tab lists it with its cost, and "reduce effects" covers it unless `reduced: false`.
- P-5. A plugin MUST NOT add work to the paths that stay hot even without animation: object
  rendering per move, transformer updates, pointer handling. Kinds get `applyPatch` for
  transform-only updates.
- P-6. Every core step (§14.2 S1-S5) and every base-plugin extraction MUST pass the T24 perf
  harness (Chrome and Firefox, the busy scenes) before and after the change; a regression beyond
  the run-to-run noise blocks the merge (§13.4, SAS5 §4.2).
- P-7. Hot-path design rule: the core resolves an object's kind definition once per object
  and caches it on the instance, never per frame or per pointer event; no hook filter runs on
  move, drag or pointer paths. Reviews of the core steps check this rule.

### 7.11 Namespacing and plugin state

| what | namespace | stored |
|---|---|---|
| wire messages | `x.<id>.<name>` | declared in the manifest; the server checks enablement, registration, schema (≤64 KiB), role and rate; never a protocol bump (§6.2, §6.6) |
| data on core objects | `object.data.ext.<id>` | inside the object's data budget; policies from the manifest's `dataPolicies` (§5.3) |
| objects of plugin kinds | kind `<id>:<name>` | own `data`, schema-validated |
| table data | `table.ext.<id>` | via `ctx.table.setExt` |
| game data and larger state | documents `system=<id>`, `type="plugin-state"` (§5.5) | via `ctx.documents` |
| user prefs | `prefs["<id>.<key>"]` | server, per user |
| device settings | localStorage `"<id>.<key>"` | client |
| labels | `"<id>.<key>"` | §7.13 |
| CSS | classes `.p-<id>-*`, custom properties `--<id>-*`, optionally `@layer plugins.<id>` | linted, not enforced |
| persisted catalogue ids | `<id>:<entry>` | for every plugin, the bundled ones included. Bare ids are the core's |

`ctx` MUST add the prefixes itself, so plugin code uses short names (`ctx.prefs.get("trail")`).

When entries move or are renamed, a migration renames what is stored, by kind and JSON path.
Readers keep no aliases. Browser-local data gets a one-time conversion that is removed in a named
release: the conversion of N1's renames (migration `0003_plugin_ids`) went in 0.8.0, a release
after PhaseSix's switch. Since then an old id in a browser is an unknown one.

### 7.12 Settings scopes

Plugin settings are declared in the manifest's `settings` JSON Schema. Each key carries one scope
and one visibility. 1.0 implements the scopes `game`, `user` and `device`; `instance`, `table`
and `overridable` follow in 1.x (§14.5).

| scope | who sets | where stored | rendered in |
|---|---|---|---|
| `instance` | admin | DB (or locked by config) | management UI (§11) |
| `game` | GM of the game | the game's plugin lock in `Game.settings` (§5.1) | management UI, game screen |
| `table` | GM | `table.ext.<id>` | the table's settings dialog |
| `user` | each user | `UserPrefs` per game or instance (§5.1) | the table's looks section |
| `device` | each browser | localStorage | the Performance or looks tab |

Visibility (`visibility` per key, default `all`): `all` keys go to every member in
`state.plugins[].settings`; `gm` keys only to GMs; `server` keys never leave the server (for
server extensions; a client-only plugin has no use for them). Secrets such as API keys MUST be
`server`. A plugin MUST NOT assume that settings stay hidden from players unless they are marked.

The server MUST validate every write against the schema. Inner scopes override outer defaults
(`device` > `user` > `table` > `game` > `instance`) only where the schema marks a key
`overridable`. Changing a key marked `requiresReload` MUST tell the affected clients to reload
the plugin.

### 7.13 Internationalization

- Every label is a key resolved by `t(key, vars)` with `{name}` placeholders (as today). Core
  labels live in JSON catalogs `i18n/<lang>.json` in the package. They replace the hand-copied
  `labels.py` and its regex test (SAS1 §2d: 1,049 keys). [PhaseSix] German core translations
  move from `locale/de` into the core catalog; PhaseSix-specific strings move into the PhaseSix
  plugin (SAS6 #21).
- A plugin's labels are loaded from its `labels` files and prefixed with its id. `ctx.plugin.t`
  resolves the plugin's own keys. Registry `label` fields are resolved in the registering plugin's
  namespace.
- Fallback order: the user's language → `en` → the key itself. A missing `en` entry in a bundled
  plugin MUST fail its CI.
- The page sends only the catalogs of the user's language and `en` for the enabled plugins.

### 7.14 Sheet and panel protocol v1

Sheets (character, foe, item, vehicle, ...) and other plugin panels MAY run as pages in an iframe
(tier T2). They talk to the table only through this protocol, which §8.3 refers to
(SAS1 §4.5, SAS6 #10):

- **Origins.**
  - The table MUST accept messages only from frames it created, whose origin is in the allowed
    list (the host's `sheets.origins`, the plugin manifest's `sheets[].origins`, or the instance's
    frames origin, §10.8).
  - For opaque-origin sandboxed frames (`origin === "null"`) the table MUST check `event.source`
    against its own frame.
  - The page MUST check that messages come from `window.parent` and from the origin announced in
    `hello`.
- **Envelope:** `{proto: "taflor-sheet", v: 1, id?: string, re?: string, type: string, ...payload}`.
  `id` and `re` pair requests with responses. Messages without a matching `re` are events.
  - The page's requests are `roll.request`, `doc.get`, `doc.update` and, where `hello.caps` names
    `content`, `content.get`; they MUST carry `id`.
  - The table answers each with `<type>.result` carrying `re`: `roll.request.result {roll}` (the
    `dice.rolled` message it received), `doc.get.result {doc}`, `doc.update.result {doc}` and
    `content.get.result {plugin, path, data}`. A
    refusal is `error {re, code, message}` with the codes of §6.3.
  - `ref` and `actorRef` are source references `{provider, kind, id}` (§5.4); document-backed
    sheets use `{provider: "docs", kind: <type>, id: <document id>}`, e.g. `kind: "actor"`. The
    subtype isn't part of the reference: a sheet reads it from the document.
- **Handshake:**
  1. The table sends `hello {versions: [1], origin, lang, theme, ref, token?, caps?, content?, docs?}` once
     the frame loads.
     `token` is the id of the token the frame was opened for, absent for a sheet opened from its
     source.
     `caps` (since 1.8.0) lists the requests the table answers for this frame beyond the first
     three: `content` and `docs`. With `content`, `content` holds the game's packs,
     `[{id, version, title}]`. With `docs`, `docs` is `{gm, creatable: [{type, subtype, title}]}`:
     whether the user is a game master of the table, and the subtypes they may create. Both are
     hints as of the load, and the server decides about each request. All of these are absent on an
     older table and for any frame but a sheet of the game's system, and `docs` also for a system
     without the permission `documents` (§7.3). A page ignores caps it doesn't know.
     `hello` carries nothing secret, so it MAY be posted with `targetOrigin "*"` to an
     opaque-origin frame.
  2. The page answers `ready {v: 1, caps: [...]}`. `caps` lists the table → page events it
     handles (`refresh`, `token.changed`, `theme`); the table skips the others.
  3. Only if the frame has a concrete origin (not sandboxed to an opaque origin), that origin is
     in the allowed list, and `ready` came from it, the table MAY send `auth {token}`, posted with
     that origin as `targetOrigin`, never `"*"`. Sandboxed T2 frames never get a token; they use
     the `doc.*` proxy below.
  4. A page that does not answer within 10 s is shown as is, without the protocol (today's
     same-origin pages degrade this way).
- **Table → page:** `hello`, `auth`, `refresh {reason, docs?}`, `token.changed {id, patch}` (the token's changed fields in
  the object shape of §6.5, as the reader sees them; not a JSON Patch),
  `theme {skin, tokens}` (`tokens`: the active skin's `--table-*` custom properties, §7.6), `close`.
  `hello.theme` has the shape of the `theme` payload.
  - `refresh` goes out when a mirrored value of the frame's `ref` changes (e.g. health), and for a
    frame opened for a token whenever that token's data outside `data.ext` changes, throttled.
    Since 1.8.0 it also goes out when a document the frame may read with `doc.get` is changed,
    added or deleted, however the frame was opened (reason `document`), and after the table's
    connection was lost (`reconnect`). The table subscribes to these documents for the frame
    (`doc.subscribe`, §6.6), since the server sends their changes to subscribers only. Changes
    that come together are one `refresh`, and one the page has got meanwhile in an answer to its
    own request brings none, so the page's own `doc.update` doesn't either. The exception is a
    write that changes the token the frame was opened for, such as its mirrored health. The
    reason is informational: the page reloads what it mirrors. `docs` (with the reason `document`)
    holds the ids of the documents that changed, are new or are gone. It is absent when there are
    more than 200 or when something else changed as well. After `ready` with `refresh` in
    `caps` the table sends only this message, never the legacy `table-panel-refresh` as well.
- **Page → table:**
  - `ready`
  - `key {key}` (only `Escape` in v1)
  - `notice {message}` (at most 300 characters)
  - `portrait {actorRef, name, imageUrl}` (http(s) URLs only; `actorRef` MUST be the frame's
    `ref`)
  - `roll.request {spec, label, actorRef, description?, token?, context?}`: the table rolls
    through its own connection and the game's dice system (§8), instead of the host's own socket.
    The table sends it as the socket message `roll` (§6.6), with `spec` as the expression and
    `description` (at most 2,000 characters) and `context` as they are. `actorRef` MUST be the frame's `ref`, so a sheet
    can't roll in another actor's name, and `token` MUST be the token of `hello`. The server
    checks both again, and `context.taflor` is the server's. The server answers every `roll` while
    the connection stands, without a limit in time, so the dice may have fallen although the answer
    is late. Since 1.9.0 the table waits 120 s for it. It refuses with `internal.error` at once
    when its connection closes, and within about 40 s when the connection is dead (§6.3). A page
    SHOULD wait longer than 120 s before it gives up
  - `resize {height}` (the content height in CSS pixels; the table may cap the frame)
  - `open {ref}`: ask to open another sheet; only for documents embedded in the frame's `ref`
    (an actor's items), else ignored
  - `doc.get {doc}`, `doc.update {doc, base, patch}` (cap `docs`, `doc` the document's id since
    the envelope's `id` is the request's, `patch` over `{name, data}` as in §5.5): proxied by the table over its
    socket (§6.6) for sheets that have no API access of their own (§8.3). The table MUST limit
    them to the frame's `ref` and the documents embedded in it, plus `plugin-state` documents of
    the sheet's own plugin; any other id is refused without asking the server. Within that set
    the user's access level applies (§5.5). Rationale: for a GM the access level alone covers
    every document of the game, and a catalogue plugin's frame must not get that. The cap
    `docs` widens the set for a system that asks for it at install.
  - `doc.list {query, fields?, cursor?, follow?}`, `doc.create {doc}`, and `doc.get` and
    `doc.update` of other documents (since 1.8.0, cap `docs` in `hello`): the documents of the
    sheet's system. `query` is `{type, subtypes?, ids?, parent?}`, and the answer `{docs, cursor}`.
    The page asks again with the same query and the `cursor` until it is null, and a page of the
    list may be empty. `fields` (JSON Pointers below `/data`) cuts `data` to these parts. `follow`
    has `refresh` tell of changes to the list. `doc` is `{type, subtype, name, data?, parent?}`, and
    `data` goes over the subtype's starting data. Everything goes over the socket of whoever has the
    sheet open, so the server checks it like their own actions (§5.5). The sheet is untrusted, and
    the table MUST hold to these rules on top:
    - Only documents of the sheet's system. The table sets `system` itself and refuses any key it
      doesn't know with `payload.invalid`, `system`, `owner` and access fields included. It MUST know
      a document's system before it sends a change of it. `plugin-state` can't be listed or created.
    - There is no request to delete a document or to change its owner or access.
    - A document that doesn't exist, one the user can't read and one of another system or game have
      the same answer, `object.unknown` with the same text. `doc.list` leaves them out.
    - Nothing of the user's rights is kept: `doc.get`, `doc.update` and each `doc.list` are checked
      by the server when they are made, so a right taken away counts at once.
    - The socket is the table's as well. For these documents a page gets 5 reads and 5 writes a second
      (the further pages of an answer the server cut are part of the same read), 20 more requests
      wait, and beyond that and beyond 60 new documents a minute the table refuses with
      `rate.limited`. The frame's own documents (`ref`, those embedded in it and the plugin's
      state) don't count here, and only the server's limits (§6.7) apply to them. The page follows at
      most 4 queries, where each subtype is one. When it reloads or its frame goes, the table drops
      what waits, also a change whose document it still checks, and ends the subscriptions.
  - `content.get {plugin, path}` (since 1.8.0, cap `content`): a file of a content pack, by the
    pack's id and the file's path inside it. The table page fetches it with the user's session, so
    a pack installed into one game (§10.5) reaches the sheets of those who may open its tables, and
    nobody else. `data` is the file's bytes as an `ArrayBuffer`, transferred and not copied. The
    page parses them, so a large file costs the table page no parsing. The sheet is untrusted, so
    the table MUST hold to these rules:
    - `plugin` MUST be one of `hello.content`, else `object.unknown`.
    - `path` MUST name a `.json` or `.bin` file by plain segments. An empty segment, one that starts
      with a dot (`..`, `.install.json`), a backslash, `%`, `?`, `#` and control characters are
      refused with `payload.invalid`, before anything is fetched. The table builds the URL from the
      pack's folder itself and encodes each segment. A page never names a URL.
    - A redirect is an error, also one inside the pack, and so is an HTML answer:
      `internal.error`. A missing file is `object.unknown`.
    - A file over 8 MiB is refused with `payload.too_large`, whatever its `Content-Length` says.
    - The downloads share the table page's connections. A page gets two at a time, up to 100 more
      requests wait in order, and beyond that the table refuses with `rate.limited`. When the page
      reloads or its frame goes, the table aborts its downloads and drops what waits.
- **Auth across sites.** When the page is on another site than the table, cookies MUST NOT be
  relied on.
  - The table passes a token in `auth` (step 3), obtained from the host's `sheets` provider:
    short-lived, and bound to the frame's origin and `ref` (§4.4).
  - The page MUST use it for its own requests and MUST NOT persist it.
- **Sandbox.** Frames of T2 plugins MUST be created with
  `sandbox="allow-scripts allow-forms allow-popups"` and never with `allow-same-origin`, also on
  a separate frames origin. Their responses carry the same flags as a CSP `sandbox` header
  (§10.8); the effective sandbox is the intersection of both, so both lists MUST be equal. Sheets
  of a trusted host (not T2 plugins) MAY be unsandboxed frames, same-origin or cross-site.
- **Mapping today's messages** [PhaseSix]: `table-panel-key` → `key`, `table-panel-notice` →
  `notice`, `table-panel-portrait` → `portrait`, `table-panel-refresh` → `refresh`. A host's
  existing sheets keep rolling over their own socket until they send `roll.request` (SAS1 §2c).
  The table sends `hello` to a host's frames only when the page configuration sets
  `host.sheets.v1: true` (§3.5). Without it a host frame gets the legacy messages only, and the
  table accepts the legacy messages from it with or without the flag.
  (`table-panel-loading` and `table-panel-page` in today's code are CSS animation names, not
  messages.)

### 7.15 Client test kit

Every bundled plugin MUST have tests that run with `@taflor/testkit`. The kit provides:
- `fakeHost()`
- `mountPlugin(manifest, {host, sync, settings, bundle})` → `{ctx, registry, emit, messages}`.
  With `bundle: true` it imports the plugin's bundle (`_bundle/`, §10.8) instead of its source
  entry
- `fakeTable()` and `memorySync()` as listed in §13.3
- `imageOverlayBench()`, one image or map with a plugin's overlays on it (§7.9)
- registry and namespace assertions
- the manifest validator
- the perf probe for animated contributions

The kit is public, so third-party plugin repositories use the same checks (SAS5 §2.3, §13).

Every bundled code plugin MUST also pass the equivalence test of the release build: mounted from
its sources and from its bundle, it registers the same names in every registry, the same tools,
mounts, hooks and Performance switches, and `activate` gives the same result. Its own unit tests
keep importing the source modules.

### 7.16 Base plugins and extraction order

**The core keeps:**
- the Table shell, Camera, ObjectStore, Selection, Transformer, Access
- `Sync` and its implementations
- the plugin loader and the registries
- the HUD frame, the menu renderers, the Add menu, the Inspector shell and the Settings shell
- the image, map, token and note object kinds, with the grid and the fog engine
- uploads, presence, saved views, pings and the ghost cursor transport, showcase
- the combat tracker shell (initiative comes from the dice system), the autoplay gate

**Base plugins** ship in the repository as bundled plugins. They are extracted in this order;
each step is an ordinary refactoring in Taflor after the cut (§14.2 S4):

| # | base plugin(s) | from (today) | why at this position |
|---|---|---|---|
| 1 | `effects-weather`, `effects-magic`, `effects-water`, `effects-wonders` (the sea's effects go to `sea-pack`, D18) | `TableEffects.js`, `tableEffects/*` | the cleanest interface already (`EffectDef`); proves `frame.request` and perf keys |
| 2 | `cloth-patterns` | `clothPatterns.js`, `patterns/*.svg` | pure content; proves the `content` kind |
| 3 | `dice-skins`, `dice-effects` | `diceSkins.js` (5k lines), `DiceEffects.js` | large and self-contained |
| 4 | `token-frames`, `image-frames`, `markers`, `papers`, `fog-styles`, `trails`, `cursors`, `pings` | the catalogues | one registry each; the CSS moves with them |
| 5 | `paths` (styles, motions, end markers) | `objects/path*` | needs the path decor helpers in `@taflor/api` |
| 6 | `props-basic` (candle, lamp) | `props/*.js`, the `PropLayer` builder chain | introduces procedural prop builders |
| 7 | `standard` (system: dN, sums, no explosion) | `diceResult.js` split | the dice system interface (§8) |
| 8 | object kinds `measure:measure`, `paths:path`, `markers:marker`, `gminfo:gminfo`, `dice:die`, `media:audio`, `media:video` | `objects/*Object.js` | proves `objectKinds` with full kind definitions |
| 9 | tools `ruler`, `path-tool`, `marker-tool` | `Ruler.js`, `PathTool.js`, `MarkerTool.js` | proves the tool chain |
| 10 | [PhaseSix] `phasesix` system (exploding d6, crit 11 / megacrit 17, success counting, initiative, foe badges and token overlays as plugins of its host, dice events), the skin `skin-phasesix` and one skin per setting, host providers (tokens, adventure and world library, sheets, roll log), master lock panel, preview veil kind | TokenPicker, AdventurePicker, WorldPicker, CharacterPanel, MasterLock, `diceResult.js`, `brand.py`, `preview/*` | the PhaseSix module of Taflor; lives in the PhaseSix repo. It leaves the Taflor core in S1-S4; the PhaseSix team writes it as plugins of its host adapter for the switch (§14.2 SW) |

Release builds ship each bundled code plugin as one bundle next to its sources, and the server
serves the bundle in production (§10.8, plugin bundles).

The seafaring content of 15 catalogues is one cross-catalogue plugin, the bundled `sea-pack`
(D18): on in every game, but no base plugin. Its ids are `sea-pack:<name>`, as every plugin's (§7.11). It is
the reference for authors who contribute to several registries at once (SAS1 §1a).

---

## 8. Systems: entities, sheets, dice (R8)

### 8.1 What a system is

- A system is a plugin of kind `system` (§7.2). It MAY contain: entity schemas (manifest `types`), sheets (`sheets`), a dice specification (`dice`), an initiative rule, token-source settings, data-key policies (`dataPolicies`), content, schema migrations (`migrations`) and client code. Server code is never part of a plugin: a system that needs it requires a server extension (§9) through `requires` with `type: "server-extension"` (§7.3).
- `Game.system` is a free id. A plugin of kind `system` with that id in the game's lock supplies the game's document types, dice and sheets. Any other id is a host system: empty, a host's own such as `phasesix`, or one whose plugin is of another kind. The core reads nothing from a plugin for it, and the host brings what the game needs through `TableHost` (§5.8). A host's `DiceSystem` comes before a system plugin's dice. The core ships `standard` (no entity schemas, standard dice, manual initiative), the system of a new standalone game unless its creator picks another. Bundled systems declare no `types` in 1.0.
- A system MAY declare `extends: {"id": "<system>", "version": "<range>"}`. In 1.0 the server checks it when the system is enabled (the target is installed and its version meets the range) and merges nothing: overriding the target's schema fragments, sheet regions or roll types by id waits until a system needs it. (SAS3 L-C8)

### 8.2 Entities

- A system declares its document types in the manifest's `types` (§7.3): per type and subtype the path of the data's JSON Schema, its `schemaVersion`, whether players may create such documents (`playerCreatable`), its title (`title`), the data a new one starts with (`initialData`, §5.5) and, for subtypes of `actor`, the token mapping (`token`, §8.4). Every document has a subtype. The document store validates against these schemas (§5.5).

```json
"types": {
  "actor": {
    "character": {"schema": "schemas/character.json", "schemaVersion": 2, "playerCreatable": true,
                  "token": {"health": {"value": "/harm/value", "max": "/harm/max"},
                            "initiative": "1d20+@{/abilities/dex}"}}
  },
  "item": {"weapon": {"schema": "schemas/weapon.json", "schemaVersion": 1}}
}
```
- Derived values (totals, modifiers) SHOULD be declared as a serialisable result in `data.derived` that the sheet writes and that can be recomputed from the rest of the document. Writing it needs owner access to the document (level 3, §5.5), like any other key; data-key policies (§5.3) apply to table objects, not to documents. The server runs no system JavaScript in v1, so it does not recompute derived values itself (OD-7, §1 N6; SAS3 L-C7).

### 8.3 Sheets

- A sheet is a page loaded in an iframe from a URL the system or host declares. Same-origin sheets MAY use the session; cross-origin sheets MUST use the token handed over in `hello` (§4.4).
- Sheets are declared in the manifest's `sheets` (`[{kind, url, origins?}]`, §7.3), which the loader registers in the client's `sheetKinds` registry (§7.6), or by the host's `SheetProvider` (§3.5), which the table reads from the page configuration next to that registry.
- Sheets talk to the table only through the versioned sheet protocol (`proto: "taflor-sheet", v: 1`, §7.14). The table MUST check `event.origin` against the allowed origins of the system or host, and `event.source` against its iframe.
- A sheet reads and writes its actor through the document store API: HTTP (§6.9) when it has API access of its own, else the `doc.get`/`doc.update` proxy of the sheet protocol (§7.14), which the table limits to the sheet's own actor, its embedded documents and the `plugin-state` documents of the sheet's plugin, and forwards as `doc.*` (§6.6) with the user's access level. It asks the table to roll with `roll.request` (§7.14, §8.5). A host-provided sheet (PhaseSix) MAY keep its own storage and roll path (§12).

### 8.4 Token sources

```python
@dataclass
class SourceRef:
    provider: str
    kind: str
    id: str

@dataclass
class SourceRecord:
    ref: SourceRef
    name: str
    image_url: str | None
    footprint: tuple[int, int] = (1, 1)            # grid cells, rectangular allowed
    data: dict = field(default_factory=dict)       # initial token data (health, …)
    mirrored_keys: tuple[str, ...] = ()
    owner_user_ids: tuple[int, ...] = ()
    frame_user_id: int | None = None
    initiative: "InitiativeSpec | None" = None
    reveals_fog: bool = True                       # owned tokens explore the fog

@dataclass
class SourceEntry:                                 # a line of the token picker
    ref: SourceRef
    name: str
    image_url: str | None = None
    group: str = ""                                # the SourceKind id it is listed under
    detail: str = ""
    type: str = ""                                 # e.g. a foe's creature type
    health: tuple[int, int] | None = None          # (value, max)
    badges: tuple["SourceBadge", ...] = ()         # since 0.8.0, in their order

@dataclass(frozen=True)
class SourceBadge:                                 # since 0.8.0: a badge on a picker line
    label: str                                     # text, at most 60 characters
    title: str = ""                                # tooltip; what screen readers hear for a meter badge
    meter: tuple[int, int] | None = None           # (value, max): max bars (1 to 10), value filled

class TokenSourceProvider(Protocol):
    id: str
    def kinds(self, table) -> list[SourceKind]: ...                       # labels, groups, filters
    def list(self, table, user, query: str, kind: str | None, filters: dict) -> list[SourceEntry]: ...
    def resolve(self, table, ref: SourceRef) -> SourceRecord: ...         # LookupError if not in this game
    def image(self, table, ref: SourceRef, user, size: int) -> str | None: ...  # portraits, permission-checked
    def apply_token_patch(self, token, patch: dict) -> dict: ...          # write-back of mirrored keys
    def policies(self) -> list[DataKeyPolicy]: ...                        # §5.3
```

- The core ships the `docs` provider: actors in the document store are token sources. Hosts add their own (§12).
- The `docs` provider lists the actors of the game's system that the user may read. Their reference is `{provider: "docs", kind: "actor", id: <document id>}` (§7.14). The picker lists them by subtype: the provider's `kinds` are the actor subtypes, and an entry's `group` names its subtype. The token mapping of the subtype (`types.actor.<subtype>.token`, §8.2) decides the rest. `health` names the places of value and max in the actor's data as JSON Pointers, mirrored both ways (`mirrored_keys` is `health`, written back with the user's access level). `initiative` is an expression of the system's dice spec whose modifiers MAY name whole numbers of the actor's data (`@{/abilities/dex}`, 0 for anything else). Nothing else is mirrored in v1. The owners of the token are the document's owner and the users with a level-3 row, and its picture is the document's. The provider is opt-in: a host adds it to `token_providers`, and `DefaultHost` lists none.
- `resolve` MUST refuse references outside the table's game. (SAS2 §1.5: today's `resolve_source` never leaves the campaign)
- Tokens of an owned source (`owner_user_ids`) are never fogged. They reveal fog while `reveals_fog` is true, the default. A host sets it false for sources that belong to a player but explore nothing for them, such as pets or vehicles.
- The token picker shows the provider's kinds under their labels, a new `SourceKind.group` starting a section, and the chosen kind's filters. The search, the kind and the filters go to `list` (`?q=`, `?kind=`, `?filter.<id>=`), and the client narrows nothing itself. With a kind, the core asks only the providers whose `kinds` list it, so a kind that no provider lists gives no sources. A line shows the entry's `type` and `detail`, its `badges` and its `health`. The core draws a badge's `label` and `title` as text and its `meter` as `max` rising bars with `value` filled, read out as the badge's `title`, or without one as its `label` and "value of max"; the host chooses and translates the texts, and the core knows no roles or tiers. A badge the picker can't draw is left out with a warning in the server's log. (The fields of 0.7 for a foe's role and tier were removed in 0.9.0.)
- `SourceRef.kind` is the provider's own kind of record, and only the provider interprets it. The ids of `kinds()` are the picker's groups and may differ from it: an entry names both (`kind` for the reference, `group` for the picker), so a provider can list NPCs as a group of their own and still reference them as `character`. The core and the client never derive one from the other.
- What a host adds to an object lives under `meta.<host id>` (§6.5). The host id is the host's `id` (default `host`), and the table page passes it to the client as `host_id` in the page configuration. The core names no host: neither the server nor the client hard-codes `phasesix` or any other host id.

### 8.5 Dice

The server draws every random number that matters; rules therefore exist on both sides. (SAS2 slide p. 10, SAS3 L-C7)

```python
class DiceSystem(Protocol):
    id: str
    spec: dict                                          # the declarative spec, also sent to the client
    def parse(self, expression: str) -> RollPlan: ...  # ValueError on bad input
    def evaluate(self, plan: RollPlan, context: dict, rng) -> RollResult: ...   # context: the roll's, plus "taflor"
    def initiative(self, record: SourceRecord | None, token) -> InitiativeSpec | None: ...
    manual_rolls: str                                   # optional: the least its games roll by hand

@dataclass
class RollResult:
    expression: str
    dice: list[DieFace]          # every face drawn, with explosions/rerolls marked
    total: int | None
    classes: list[str]           # "fail", "success", "crit", "megacrit", … (system-defined, for the tray)
    detail: dict
    ext: dict                    # the system's own data for its plugin, by system id: {"phasesix": {"minimum": 5}}
    summary: dict | None = None  # since 0.11: the line under the total, {"en": "Miss", "de": "Fehlschlag"}

class RollLog(Protocol):
    def record(self, game, table, user, actor: SourceRef | None, result: RollResult, visibility: str, entry: dict) -> RollRecord | None: ...
    def history(self, game, user, cursor: str | None, limit: int) -> RollLogPage: ...
```

- **One roll, one id.** The core gives every roll its `roll_id` (text) and `at` (server time, ms) when it builds the `dice.rolled` message. `RollLog.record` receives the roll's log entry `entry`: the fields of its `dice.rolled` that the dice log shows, as the GM gets them (`roll_id`, `at`, `roller`, `actor`, `color_user_id`, `by_user_id`, `header`, `description`, `roll_string`, `modifier`, `total`, `classes`, `summary`, `dice`, `ext`, and `initiative: true` for an initiative roll, so a host can keep a character's latest initiative), plus `hidden: true` when the roll was for a token hidden from the players. The host stores the entry as given.
- **The history.** `RollLog.history` returns a `RollLogPage`, `{"records": [entry, …], "cursor": <text> | null}`. The records are the entries `record` got, the rolls `user` may see, newest first (by `at`), at most `limit`. `cursor` is the host's own text for the next older page, and `null` on the last one. `history` with `cursor=None` answers the newest page. The core passes the page on and shapes it per reader (§6.7). Other readers than the GM get `roller`, `actor`, `color_user_id` and `ext` null for a `hidden` entry, and never see `hidden`. Fields outside the entry are dropped. The table's dice log endpoint (`GET …/dice-log/[?cursor=<cursor>]`, capability `rolls`) answers this page (`protocol/v3/roll-log.json`). The client keys its rows by `roll_id`, so a roll that arrived live and comes again in a page shows once, and orders them by `at`. A row names who rolled by `roller`. Without it, a roll of a player's own (`actor` null, `color_user_id` equal to `by_user_id`) names that player of the table, and any other roll says "GM": the GM's own, a host's without a user and one for a token hidden from the reader, so a hidden roll doesn't name its player. The tray's card and the dice log list a roll's dice highest first, each run of dice of one size on its own (the `3d6` and the `1d20` of `3d6+1d20`; `dice` has no term boundaries, so `2d6+3d6` sorts as one run), an exploded die by its sum, equal values in the order thrown. `dice` keeps the order of the throw, and so do the 3D dice. A host that maps rolls it stored before log entries existed leaves `roller` and `actor` null where it can't tell whether the roll's token was hidden (or sets `hidden: true` where it can).
- **The system's own data.** `RollResult.ext` is a JSON object keyed by dice system ids (the system's own `id`, e.g. `phasesix`), at most 4096 bytes encoded and 16 levels deep; the core refuses anything else (`ValueError`). A `RollLog` stores `entry["ext"]` (the checked copy, in the entry it stores as given), never the raw `result.ext`. It goes with the roll as `ext` in `dice.rolled` and in its log entry, and the client passes it, inside a frozen copy of the roll, to the system plugin's `dice.classify` and `dice.summary` (§7.10.2). It is shaped like the roll's identity: players get `ext` null for a roll on a token hidden from them, live and in the history, because a system's data (a skill's minimum) may tell whose roll it was. Rolls from older servers have no `ext`; clients read it as `{}`.
- **The line under the total.** `RollResult.summary` is that line in every language the system has, `{lang: text}` with `en`, or `None`. A declarative spec gives the label of the first of the roll's classes that has one (§8.5 below), a host's `DiceSystem` may give its own and gives none by default. The core checks it (`ValueError` for anything else), collapses whitespace and cuts each text to 200 characters. It goes with the roll as `summary` in `dice.rolled` and in its log entry, for every reader: it tells the roll's outcome, not whose roll it was. The client shows it in the reader's language (else its base language, else English) on the tray's card and in the dice log when the system's `dice.summary` provider (§7.10.2) gives no line. Rolls from older servers have none.
- **Rolls from outside the table.** `api.broadcast_roll(..., record=True)` logs the roll through `RollLog.record` like a table roll. A host that logs such rolls itself stores `api.roll_log_entry(message, token)` of the `dice.rolled` message it returns, with the same `token`: the entry with the message's `roll_id` and `at`, and `hidden` for a token hidden from the players.
- **The context.** `evaluate` gets the `context` of the `roll` (§6.6) as the sender gave it, without a key `taflor`, plus `context["taflor"] = {"actor", "token"}`, the `SourceRef` and token id the server checked (each null when the roll names none). A system validates the sender's part and never trusts it: a minimum a player sends is the player's claim, the actor's is in the host's records. Other rolls (initiative, `api.broadcast_roll`) get `{}`.
- **The core's log.** `RollRecord` (§5.1) stores the log entries of games whose host keeps no log of its own. `api.rolls.record_log()` returns a `RollLog` over it, which the standalone hosts return from `roll_log`. The core records only through `TableHost.roll_log(table)`, so a game has exactly one log and no roll is recorded twice. A host with its own log (PhaseSix) returns that, and the core's table stays empty for its games. Overriding `roll_log` is the switch, with no setting: `None` from an override means that the game keeps no log, never that the core's applies. `DefaultHost` returns `None`. A `RollRecord` is deleted with its game, and its `user` and `table` become null when theirs are deleted.
- **When `record` runs.** The core calls `RollLog.record` once per roll, before the roll is broadcast: for a dice tray roll (`roll`), for each token's initiative roll of a `combat.roll`, for `api.broadcast_roll(..., record=True)`, and for `api.broadcast_game_roll(..., record=True)` once, with the first of the tables by name. Placed dice (`die.roll`, a toss), initiative entered by hand and rolls a host shows with `record=False` are not recorded by the core. Of two racing initiative rolls for one token both are recorded and shown, and the combat keeps the first. `visibility` is always `"all"`: the core has no rolls for the GM alone. Tray and initiative rolls come from the websocket's sync consumer, which has no atomic block, so `record` runs in autocommit there. `api.broadcast_roll` and `api.broadcast_game_roll` run in the caller's transaction, if any. `record` runs before the broadcast, on the websocket on the thread all sync consumers of a process share, so it MUST return fast: slow side effects (a chat webhook) go to a queue, not into `record`.

- Dice systems SHOULD be declarative (OD-23): a system's manifest field `dice` (§7.3) holds the spec (`protocol/schemas/dice/v1.json`), which one interpreter in Python (the server) and one in JS (the client, for previews and the tray) read alike. Python dice systems are server extensions (§9) and MAY implement anything. Such a `DiceSystem` belongs to a plugin of kind `system` and is the Python form of its dice: `DefaultHost.dice_system` gives it in place of the plugin's declarative spec, for a game whose `system` is that plugin. A host that overrides `dice_system` keeps its own, so the slot has one provider per game. (SAS3 L-C7)
  - An expression is one dice term `[N]dS` (`w` as well as `d`), its suffixes, then whole-number modifiers (`+M`, `-M`). The suffixes: `!` explodes on the highest face (at most 10 extra rolls per die), `khK` and `klK` keep the K highest or lowest dice, `>=T` counts the faces at or above T and makes the count the result.
  - The spec gives the defaults for all rolls (`explode`, `success`), named rolls (`rolls`), the initiative expression (`initiative`) and classes of a result by range (`classes`, e.g. `{"name": "strong", "total": {"min": 10}}`). A roll gets every class whose range holds, and the label of the first of them with a `label` is the line under the total: the roll's `summary`, which the server sends with it (§8.5 above), so the tray, the dice log and its history show it without a client plugin. A label text of only whitespace is refused at install. Should one get past that (a dev link), the roll drops it, and has no line without an English text.
  - The schema caps what an interpreter has to handle: dice per term, sides, modifiers, explosions.
- The game's dice are what `TableHost.dice_system(table)` returns (§5.8): a host's own `DiceSystem`, by default the spec of the game's system plugin, else the core's plain `NdS±M`.
- Rolling physical dice is a game setting (`manual_rolls`: `none`, `initiative` or `all`). The core reads `Game.settings["manual_rolls"]` through `TableHost.manual_rolls(table)`, which a host overrides when it keeps the setting itself (PhaseSix: a campaign's "roll on site"), and reads it afresh for every roll, so a switch takes effect during a session. A dice system MAY force it with a `manual_rolls` attribute, which only ever adds to the game's setting. With `initiative` or `all` a `combat.roll` rolls nothing and answers one `error` with code `combat.manual` and no `id`: the client asks for every result. With `all` a `roll` answers `error` with code `roll.manual`, and the client shows the refusal. The roll log only logs: `RollLog.record` returning `None` means "not logged", and `TableHost.roll_log()` returning `None` means the game keeps no log (§5.8).
- The roll field (since 0.12.0): where the host switches it on (`host.dice.roller`, §3.5, §5.8; on in the standalone host, off in `DefaultHost`), the dice log has a field at its bottom for the GM and the players. The key `T` opens the log with the cursor in it, and Escape in the log closes it. What is typed is split into the roll and its label: the roll is the first word and each following word that goes on with it (one that starts with `+`, `-`, `kh`/`kl`, `>=` or `!`, or a number after `+`, `-` or `>=`), the rest is the label, cut to 200 characters. With `notation` `spec` or `standard` the client reads the roll as the server will and sends only one it can read; with `host` it sends what was typed, and a refusal shows in the field. The game's named rolls are buttons that roll `@<name>` labelled with their label. The last ten typed rolls stay in the browser per game (`localStorage`). With exactly one token selected that has a source the user may roll for (the GM any, a player their own, as `roll` checks), the roll is for that source, on that token (`actor` and `token`), unless the user chooses to roll as themselves. With `manualRolls` `all` the field is a line that says the game rolls real dice. Every roll goes to everyone: the field sends the socket's `roll` (§6.6) like a sheet, so its limit, validation and the host's dice system apply unchanged.
- Rolls made outside the table (a sheet, another page of the host) reach the table through `api.broadcast_roll(table, result, user, …, token=None, record=False)` (§9.4). (SAS6 §1 #12)
- `dice.rolled` carries the result shaped per reader (§6.7).
- Placed dice (`dice:die` objects) are table state: drawn with the server RNG, no roll record, no system rules.
- Initiative: `InitiativeSpec = {expression, tiebreak: list[int], manual: bool, label: str}`; the combat tracker sorts by total, then the tiebreak list, then chance. A combatant whose spec says `manual`, who has no spec, or whose expression can't be rolled gets an `error` `combat.manual` with its token's `id`, and the others of the request still roll. `label` is the roll's `description` ("Initiative (*Quickness*d6)"), the header stays "Initiative". `{"who": "npcs"}` takes every unrolled combatant that no player controls (no `controlled_by`, no owner of its source), those without a spec too.

### 8.6 Library providers and content packs

```python
class LibraryProvider(Protocol):
    id: str
    label: str
    keep_kinds: list[KeepKind]   # optional: what keep_as makes, [{"kind", "label", "objects"?, "preselect"?, "battlemaps"?}]
    def browse(self, table, user, query: str, path: str | None) -> list[LibraryEntry]: ...
    def add(self, table, user, entry_id: str, at: Point) -> list[ObjectSpec]: ...   # the core places and creates them
    def keep_as(self, table, user, obj, kind: str, name: str) -> dict | None: ...   # optional: turn an object into library content
    def kept(self, table, object_ids: list[str]) -> dict[str, dict]: ...   # optional: what it kept of these objects
```

- A `LibraryEntry` is `{"id", "name", "kind", "image_url"?, "path"?, "count"?, "icon"?, "label"?, …}`. `kind` is the provider's own machine word for what the entry adds, except the reserved kind `folder`: a level of the library that the client opens by browsing with the entry's `path` (its `id` without one), never adds (§6.9). `count` (1 to 99) makes the entry countable: the GM chooses how many tokens it places, starting at `count` (§6.9). `label` is the text the GM reads for the kind, in their language; without it the client shows `kind`. `icon` is the picture of an entry without `image_url`, one of `image`, `text`, `foe`, `map`, `handout`, `location`, `folder`, `note`, `token`, `generic` (`taflor_server.host.LIBRARY_ICONS`); without it the client guesses from English words in `kind`, and it draws an unknown icon as the generic one. The server leaves out an `icon` outside the list and a `label` that is not text or is empty, and cuts a `label` to 100 characters.
- `keep_kinds` (optional) announces what `keep_as` makes: per entry the `kind` the client sends, the `label` the GM reads, and `objects`, the table object kinds it takes (any without it). Since 0.12.0 two optional switches, both true when left out: `preselect: false` makes the upload dialog start with "Don't keep" instead of this kind, for a kind most uploads aren't (the standalone server's characters), and `battlemaps: false` keeps objects of the map layer out of it (a battlemap is no character). The page config passes it on as the library's `keep` (§6.9). Without it the client offers no keeping. The core leaves out a malformed entry (not an object, no `kind` text, a `label` that is not text, `objects` that are not a list of texts, `preselect` or `battlemaps` that are not booleans) and logs it, so a host's mistake never breaks the table page.
- `kept` (optional, since 0.7.0) says what the library kept of a table's objects, so the table knows it after a reload. The core asks it once per provider when it builds the GM's table page, with the ids of all the table's objects, hidden ones included, and never for players or viewers. The answer maps the ids of objects it kept to what `keep_as` returned for them. The core keeps only ids it asked about and, of each value, a text `name` and a `url` that is a path or an http(s) URL, and passes them on as the library's `kept` (§6.9). It leaves out and logs a malformed answer, entry or link, and logs an error the method raises and shows nothing as kept, so the page still loads. Without the method the page config has no `kept`, and the table learns what is kept only from keeps and `keep.already` refusals.
- `add` returns object specs (images, notes, tokens with sources). The core places them, tokens on and around the drop cell, the rest where it covers nothing, and creates them. For a countable entry it places the first token spec as many times as the GM asks, numbered (§6.9). (SAS6 §1 #15)
- The GM reaches the providers over HTTP (§6.9, "Libraries"): browse, add and keep, and keeps with an upload. `at` is `{"x", "y"}`. The core only adds entries the provider's own `browse` lists, takes a fixed set of spec fields, at most 50 specs per entry, and never fetches a URL from a spec. `keep_as` returns `None` for what it does not keep, raises `api.KeepRefused` for what it refuses with a reason (a file it cannot read, a table it has no place for) and `api.AlreadyKept(kept)` for an object it kept before (§6.9). It runs inside the core's transaction when it keeps an upload, so what it stores goes with the object when the transaction rolls back.
- Content packs (plugins of kind `content`) are pure data that name their system and version range and are validated against its schemas on import. GMs MAY install them into their own game (game-scoped, §10.5, OD-17); they need no admin. (SAS3 L-C9)

---

## 9. Server extensions (R9)

### 9.1 Definition and trust

- A server extension is a Django app installed into the server's Python environment. It runs with the server's full rights and cannot be sandboxed. (SAS3 L-A8)
- Only an instance admin MAY install, update or remove server extensions. Hosted instances (preconfigured mode) MUST NOT install extensions from user-supplied sources.
- Installing or updating an extension needs `migrate` and a process restart (§9.5). The management interface (§11) MUST say so before it starts.

### 9.2 Descriptor

```python
# pbta_table/apps.py
class PbtaConfig(AppConfig):
    name = "pbta_table"
    table_extension = {
        "id": "pbta",                    # same namespace as plugin ids
        "version": "1.2.0",
        "api": ">=1.0,<2",               # taflor_server.api range
        "protocol": [3],                 # PROTOCOL_VERSIONs it works with
        "plugin": "pbta",                # optional: the client/system plugin it belongs to; then
                                         #   enabled per game with that plugin, else instance-wide (§6.6)
        "urls": "pbta_table.urls",       # mounted at /x/pbta/
        "capabilities": ["docs"],        # capabilities it needs
    }

    def ready(self):
        from taflor_server import api
        api.registry.dice_systems.register(PbtaDice(), extension="pbta")
        api.registry.messages.register("x.pbta.move", handle_move, mode="command", roles={"gm", "player"}, schema="schemas/move.json", extension="pbta")
        api.registry.object_kinds.register("pbta:clock", {"defaults": {"data": {"segments": 4}}}, schema=CLOCK_SCHEMA, clean=clean_clock, extension="pbta")
```

- `api` uses PEP 440 range syntax here and npm semver syntax in plugin manifests (`"^1.2"`, §7.3), each the native syntax of its ecosystem. Both mean the same versions of `API_VERSION`s on their side.
- Required: `id`, `version`, `api` and `protocol`. Unknown fields are refused with an error naming the field; extension-specific extras go only in fields named `x-<name>`, which the core ignores (§3.7). The JSON Schema is `extension/v1.json` in `@taflor/protocol`. A `descriptorVersion` field comes with the first change of the descriptor.
- At startup the core MUST check `api` and `protocol` for every extension. An incompatible extension is not activated, and the management interface shows why. The process keeps running. (SAS3 L-C2)
- The registries are reached through `api` (`api.registry`), the only module an extension imports (§9.4). An extension's `ready()` runs whether or not the check passed, because Django loads every app in `INSTALLED_APPS`, so a registry MUST refuse or ignore what an inactive extension registers.
- Every registration names its extension (`extension="<id>"`), and the entry belongs to it. A name the core or another extension has already is a conflict, and so is a name outside the extension's own (`<id>:<name>` for kinds, `<id>.<name>` for capabilities, where `<id>` is the extension's id or its descriptor's `plugin`). A conflict fails the extension that registers it: all it registered goes again, and the management interface shows why. An `extension` that names no extension raises at startup.
- Its `urls` are mounted at `x/<id>/` below the core's URLs (`taflor_server.urls`), so a host that includes those under a prefix gets them under the same prefix.

### 9.3 Registries

| registry | registers | notes |
|---|---|---|
| `messages` | `x.<id>.<name>` handlers with mode, roles, schema, rate | §6.6 |
| `object_kinds` | `<id>:<name>` server half: cleaner, defaults, schema, player fields, carry/placement rules | §5.2 |
| `data_policies` | data-key policies | §5.3 |
| `token_providers`, `library_providers` | providers. A table's list is the host's (`TableHost.token_providers(table)`, `library_providers(table)`) followed by the extensions' enabled for its game, in `INSTALLED_APPS` order. Provider ids are unique: an extension's provider with an id an earlier extension uses is refused at registration, and one with an id the host's list for a table has is left out of that table's list. It never overrides | §8.4, §8.6 |
| `dice_systems` | dice systems, a provider slot per game (below) | §8.5 |
| `roll_logs` | roll logs. 1.x (§14.5): in 1.0 the host's `TableHost.roll_log` is the only one | §8.5 |
| `doc_types` | server-side validators beyond JSON Schema, migration steps. 1.x (§14.5): in 1.0 the declarative schemas and steps of the system plugins (§5.5) | §5.5 |
| `auth_methods` | `AuthMethod`, ids `<id>:<name>`. A catalogue: the login pages offer the enabled ones | §4.2 |
| `capabilities` | named capabilities and the checks that enable them | §6.4 |
| `object_shape` | `extend_object(obj, for_gm) -> dict` under `meta.<id>` | §6.5 |
| `hooks` | listeners, filters and providers on core events | below |
| `doc_kinds` | document kinds for the docs/MCP layer (OD-3) | §12.3 |
| `urls` | mounted at `/x/<id>/` | descriptor |

An extension with a descriptor `plugin` counts only in the games that use the plugin (§9.2): its object kinds, `object_shape` and `data_policies` apply only there. `capabilities` and `doc_kinds` are catalogues and the same in every game.

Hooks follow three roles (SAS3 L-C10):

- **listeners** observe after commit: `table_created`, `table_deleted`, `object_created`, `object_changed`, `object_deleted`, `combat_changed`, `roll_recorded`, `doc_changed`, `member_joined`. `member_joined` is presence: a logged-in user's first socket at a table, not a new member of the game.
- **filters** receive a value and return it, ordered by declared priority: `object_patch` (before validation), `state_for` (before sending `state`), `roll_result`. Filters are 1.x (§14.5): they change the order of validation and the `state` path, where a regression costs every table.
- **providers** fill an exclusive slot, such as the dice system of a game. A second provider for one slot is a conflict that blocks enabling, not a silent override (L-A3).

Every hook has a name, a payload schema, sync/async, whether it can cancel, and the API version that added it. The catalogue is published as JSON and in the reference docs. In 1.0 the listeners are Django signals in `api.hooks`, sent after the commit with `send_robust`, so a receiver that raises is logged and the others still run. Their catalogue is `server-hooks.json` in `@taflor/protocol`, with the schema `hooks/server/v1.json`.

### 9.4 Public API

- `taflor_server.api` is the only module server extensions and hosts may import. It is versioned with semver: `api.API_VERSION`, `"1.4.0"` since 1.10 (`"1.3.0"` in 1.7 to 1.9, `"1.2.0"` in 1.4 to 1.6, `"1.1.0"` in 1.1 to 1.3, `"1.0.0"` in 1.0), separate from the client plugin API's `API_VERSION` of `@taflor/protocol`. The `api` range of an extension's descriptor is checked against it (§9.2). Anything not exported there is private, and the docs say so. (SAS3 L-A2; SAS6 §1 #27: PhaseSix's MCP uses 102 internal names today)
- Minimum surface: operations (`create_table`, `update_table`, `delete_table` (since 0.12.0), `get_object`, `create_object`, `create_objects`, `create_file_object`, `replace_file` (since API 1.4.0), `update_object`, `change_die`, `delete_object`, `reset_fog`, `remove_battlemap`, `keep_from_table`, with `require_gm` and `max_upload_bytes`), the combat tracker (`add_combatant`, `set_initiative`, `remove_combatant`, since 0.7.0, and `initiative_of` since 0.7.1), `place_free`, `snapshot(table, as_role)`, `clone_table(table, to_game, remap, keep)`, `sync_source`, `rename_source` (since API 1.2.0), `source_removed`, `object_changed`, `broadcast_roll`, `roll_log_entry`, `show(game, showcase)`, `people(table)`, `tables_with_people(game)`, `table_lock(table)` (§5.7), the declarative dice of §8.5 as a class a host may subclass (`SpecSystem`, `SpecPlan`, since API 1.1.0), document store functions, registries and the testing helpers (§13.3).
- The operations run the protocol's validation and broadcasts, act as the game master and check no role: a host checks it with `require_gm` first. Their signatures are smaller than the private `operations` functions behind them (no player path). Errors are `ProtocolError`, `UploadError` and Django's `ValidationError`, all importable from `api`.
- Hosts link their records to the models by foreign keys to `"table.Game"`, `"table.Table"` and `"table.TableObject"` and never import `taflor_server.models`. `api` replaces the model queries a host needs: `create_game`, `tables(games)`, `source_of(obj)`, `objects_with_source(ref, table=None)`, `objects_with_sources(provider, kind=None, ids=None, *, games=None, tables=None)` and the `KIND_*` constants. Stable for reading are `Game` `pk`, `key`, `name`, `system`, `Table` `pk`, `game`, `name`, and `TableObject` `pk`, `table`, `kind`, `name`, `x`, `y`, `width`, `height`, `hidden`, `data`, `file`, `created_by`, and on all three `created_at` and `modified_at` (`modified_at` changes on `save()` only), plus the deletion signals of `Table` and `TableObject`. Everything else on the models is private (docs/extending/reference/server-api.md).
- `sync_source(ref, values, *, keys=None, for_table=None, dry_run=False)` lets a host vary what each table's tokens get: `keys` limits the write but always fills a key a token lacks, `for_table(table, values)` gives one table's values, `dry_run` only finds the tokens that would change. The signal `objects_duplicated` (`table`, `copies` as `(original, copy)` pairs, `user`) is sent inside the duplicate's transaction, so a host copies its link rows with the copies.
- Hosts also repoint tokens to another source (`repoint_sources(mapping, tables=None)`), send outside rolls in a batch or as initiative (`broadcast_roll(..., batch=, initiative=)`), send one roll with one `roll_id` to every table of a game and log it once (`broadcast_game_roll(game, ...)`), ask whether a user has one of some tables open (`user_at_any_table`) and build the config of pages without a socket: `offline_config(user, skin=, labels=)` for a sandbox, `preview_config(request, table, portrait_url=, skin=, labels=)` for a preview. Both carry the skin as `theme.skin`, the table page's `host.theme.skin` by default for a preview. `note_html(text)` (since API 1.3.0) renders a note's or GM info's text as the object's `html`, for the notes a host puts in a sandbox's scene.
- A token's owners come from its source, so `repoint_sources`, `source_removed` and `object_changed` (after a record's owners changed) refresh whether it is fogged. A host sets controllers through `update_object`'s `controlled_by`. `GAME_NAME_MAX_LENGTH` bounds the name of `create_game` and `update_game(game, name=, public_view=)`, and the socket reads `public_view` afresh at each role check, so viewers of a game that stops being public lose access at their next heartbeat. `preview_config` gives the GM's view and is for visitors who may see everything.
- Deprecated API MUST keep working for at least one minor release, log a warning with `since` and `until`, and appear in the API changelog. (SAS3 L-C13)

### 9.5 Configuration and installation

```toml
# taflor.toml (operator-owned, optional; extensions listed here are locked in the UI, §2.1)
[extensions]
enabled = ["pbta_table"]
ui_install = true                      # false: installs and removals only from the CLI (§10.10)

[extensions.sources]
pbta_table = "pip:pbta-table==1.2.0"   # or "git+https://github.com/…/pbta-table@v1.2.0", "path:/srv/ext/pbta"
```

- The standalone settings read the operator file and the UI-owned `extensions.lock` (§2.3) and append the enabled extensions of both to `INSTALLED_APPS`. Packages MAY announce themselves through the entry-point group `taflor.extensions`, so the management interface lists what is importable.
- Installing resolves the source to an exact version (git sources to a tag and commit). A git or path source is first built into a wheel, stored under `/data/extensions/wheels/`, because pip's `--require-hashes` mode refuses VCS requirements; PyPI sources are downloaded as wheels. The wheels and their dependencies are recorded in `extensions.lock` with sha256 hashes (one `ExtensionRecord` per extension, §10.2).
- The standalone image ships uv for this (decided 2026-12-08). An extension's dependencies MUST come as wheels (`--only-binary :all:`), so the image needs no compiler. The extension itself MAY be built from a git or path source with `uv build` in the install job, which suits pure-Python extensions. Hosts keep installing extensions into derived images (OD-19).
- An extension MUST NOT rely on Django static files in 1.0: `collectstatic` runs at image build time, and the image's `STATIC_ROOT` is read-only. Its client side is a plugin (descriptor `plugin`), with the plugin pipeline's serving, CSP and cache rules. Pages under `x/<id>/` use templates and the plugin's files. Static files of extensions are 1.x (§14.5).
- The standalone image installs extensions into a virtual environment layered on the image's own (`/data/extensions/venv`, whose site-packages the settings put after the core's on `sys.path`, since the core itself lives in a venv), with `--require-hashes` and a constraints file of the core's locked dependency versions, so an extension can neither replace nor shadow Django, Channels or any other package of the core. A dependency conflict with the constraints refuses the install. Not `pip --target`: it ignores the installed packages and can drop a second Django into the path.
- After installing, the server runs `migrate` and restarts the process (§10.7). `taflor serve` supervises hypercorn and restarts it when the management interface asks, so a restart needs no container restart policy. With several replicas, or a server not started by `taflor serve`, the "restart required" banner asks the operator to restart every process. In a container, the entrypoint MUST reinstall the locked set at start, so a new container has the same extensions.
- `ui_install = false` in `[extensions]` leaves installs and removals to the CLI. The default is `true` on a standalone instance and `false` in the `hosted` preset.
- The management interface installs from fewer sources than the CLI: `pip:` requirements from the configured package index, and git sources over https from a host that `[extensions] git_hosts` lists (default `github.com`, `gitlab.com`, `codeberg.org`), at public addresses only, cloned from the checked address without redirects. `path:` sources come only from the CLI. It says what an install means and asks for a confirmation before the install job starts.
- The venv records the Python version and the core version it was built for. When a new image changes either, the entrypoint MUST rebuild the venv from `extensions.lock` under the new constraints. An extension that no longer fits them is marked `incompatible` with the reason (`ExtensionRecord.status`, §10.2) and skipped; the server still starts, and the management UI shows it (§11.1).
- Preconfigured instances (§2.5, §12) list their extensions in settings and install them at image build time; the management interface shows them read-only (§10.5, OD-19).

---

## 10. Installation, distribution, versioning, security (R4)

### 10.1 Sources

All sources MUST feed one pipeline: **fetch → validate → stage → review → commit** (§10.2-10.5).

| source | fetch | version identity | update check |
|---|---|---|---|
| bundled | inside the `taflor-server` package | package release | with the product |
| local folder | a server path (UI or `taflor plugin install ./dir`) | manifest `version` + tree hash | manual |
| dev link | `taflor plugin link ./dir` (DEBUG only): served with `no-cache`, reloaded on change, version `0.0.0-dev+<mtime>` | none | none |
| zip upload | management UI or CLI, size-capped | manifest `version` + archive sha256 | via manifest `manifest` if present |
| GitHub | `owner/repo[@tag]` → a release (latest or the given tag) → asset `*.zip` containing `table-plugin.json`; without an asset, the tag's source archive. MUST NOT install a branch head, except a dev install flagged "track branch" | tag + commit sha + archive sha256 | latest release tag (semver) |
| manifest URL | GET `manifest` (always the latest), then `download` (an immutable zip of exactly that version), then `sha256` (SAS3 L-C3) | manifest `version` + sha256 | re-fetch `manifest` |
| catalogue | a static JSON index, `catalogue/v1.json`: `{plugins: [{id, versions: [{version, manifest, sha256, api, tier}]}]}`, named in config. The official registry is one (§10.12) | as manifest URL | as manifest URL |

Every network fetch MUST:
- use https only
- refuse hosts that resolve to non-public addresses (a LAN catalogue can be allowlisted), and
  connect to exactly the address it checked (resolve once, check, connect to that IP with the
  host name for TLS SNI and certificate checks). A second lookup at connect time reopens
  the DNS-rebinding window. Tests MUST cover it with a resolver stub that answers differently on
  the second lookup
- check every redirect hop
- enforce a size cap and an overall deadline
- send a generic User-Agent that carries no instance details

The GitHub source is for third-party plugins and stays supported although Taflor itself is hosted
on Forgejo (OD-13).

`taflor_server/prop_import/fetch.py`, inherited from the table app, is a starting point, not a
finished guard: it has https only, the address check, redirect checks and the size cap, but it
documents a DNS-rebinding window (requests resolves the name again when it connects), which it
mitigates only with a host allowlist that plugin sources can't have. That MUST change before it
serves plugin installs. A GitHub token for API rate limits MAY be
configured.

### 10.2 Validation

| check | rule |
|---|---|
| archive | compressed ≤ `plugins.max_archive_mb` (default 50); uncompressed ≤ 200 MB; ≤ 2,000 entries; per-entry compression ratio ≤ 100 |
| paths | NFC-normalized; refuse absolute paths, `..`, backslashes, drive letters, NUL and control characters, symlinks and hardlinks, device files, duplicates and case-folded collisions; one top-level folder MAY be stripped |
| file types | an allowlist per tier. T0: `json svg png webp jpg avif woff2 glb gltf bin ogg mp3 webm md txt` (no CSS); T1 adds `css`; T2 adds `html js mjs` inside the `frames` directory only (§7.3); T3 adds `js mjs map` outside it. Python files MUST be refused (server code is a server extension, §9) |
| manifest | the file is named `table-plugin.json` (§7.3) and schema-valid; `id` equals the folder; `api`, `protocol` and `manifestVersion` supported; every `contributes` entry is a valid short name (charset and length, no `.` or `:`, §7.3); `csp` only with the directives and tiers §7.3 allows; `sheets` names each `kind` once (since 1.8.0: the table registers one sheet per kind and refuses the plugin over a second one). What is installed already isn't checked again |
| content data | every data file validates against its registry's schema, `content/v1/<registry>.json` in `@taflor/protocol`, which the client's registry checks agree with. SVG files MUST NOT contain `<script>`, `<foreignObject>`, event-handler attributes, `javascript:` URLs, external references or `<style>` (a lint, not the security boundary). The security rule: plugin SVG files are only ever used through `<img>`, CSS `url()` or SVG `<image>`, never inlined into the DOM. Inline SVG comes only from T3 code (frame builders and the like) |
| hash | the archive sha256 MUST match the catalogue or manifest value when one is given. Otherwise it is computed and recorded, and the install is marked **unverified** (trust on first use) |
| immutability | the same `id@version` with different bytes MUST be refused within one namespace: the instance, or one game for game-scoped installs (§10.5) |

A code plugin SHOULD ship its entry as one ES module, with `@taflor/api` and `@plugin/*` left
external, because every module is one more request on each table load. A bundler's output does
that, and the guide for plugin authors has an esbuild recipe. The host never bundles or rewrites
installed code: the archive's sha256, its immutability and the T3 review cover the author's bytes,
and a host has no node.

Files MUST be extracted into `plugins/.staging/`, made read-only, and renamed into
`plugins/<id>/<version>/` (game-scoped installs: `plugins/g/<game>/<id>/<version>/`, §10.5) only
after the review (§10.5). `.install.json` next to the manifest
records the source, the archive and file hashes, who installed it, and when. `taflor plugin verify`
MUST re-check the file hashes.

The database keeps the records §5.1 leaves to this section:

```python
class PluginRecord(Model):          # one row per installed id@version
    plugin_id, version, kind, tier            # tier computed (§10.4)
    source = JSONField()                      # {"type": "github", "repo": …, "tag": …, "commit": …} etc.
    sha256, verified = BooleanField()         # verified: hash matched a catalogue or manifest value
    manifest = JSONField()                    # the validated manifest, for the review and diff screens
    game = ForeignKey(Game, null=True)        # set for game-scoped content installs (§10.5)
    installed_by, installed_at, bundled = BooleanField()

class ExtensionRecord(Model):       # one row per server extension in extensions.lock or [extensions] enabled (§9.5)
    app_name, app_label, ext_id, version, source, lock_hash
    origin                                    # "ui" (extensions.lock) or "operator" (taflor.toml)
    status                                    # "pending-restart", "active", "incompatible", "failed"
    detail                                    # why it is not active (§9.2 compatibility check)
```

### 10.3 Signatures

Single plugins and entries carry no signatures. The trust anchors are the sha256 hashes plus the
catalogue (OD-16). The official registry's index MAY be signed as a whole (§10.12), in the
`signatures` field OD-16 reserved, and other catalogues stay unsigned.

### 10.4 Trust tiers

| tier | runs | can do | containment |
|---|---|---|---|
| **T0 content** | nothing; no CSS, no `styles`, no `csp` | add data to registries | server validation, MIME allowlist, sandbox headers on SVG and HTML, SVG never inlined (§10.2) |
| **T1 skin** | CSS, no `csp` | restyle the table (including hiding or spoofing UI); without extra CSP origins, CSS can't send data out | reviewed like content |
| **T2 iframe** | JS in a sandboxed frame | what the sheet protocol (§7.14) allows, as the current user | the browser's origin isolation |
| **T3 module** | JS in the table page | everything the user's browser can do there, a GM's session included | none beyond CSP; trusted code |
| **T4 extension** | Python in the server | everything | none; instance admin only (§9) |

The tier is computed from the plugin's contents, not taken from what the plugin declares. The
highest matching rule wins:

| contents | tier |
|---|---|
| `entry`, or any `js`/`mjs` file outside the `frames` directory | T3 |
| `sheets`, or any file inside the `frames` directory | T2 |
| `styles`, or any `css` file | T1 |
| data and assets only | T0 |

A `csp` field needs T2 (only `frame-src`) or T3 (§7.3); a T0 or T1 plugin with `csp` is refused.
The data a T0 or T1 plugin adds goes only to the registries that keep it inert (§7.6 R-4a), so it
never reaches the page as markup or code.
An `html` file outside the `frames` directory is refused. JS inside it counts as frame code (T2),
never as page code, because the table page loads only `entry` and what `entry` imports, all of
it outside `frames`.

### 10.5 Who may install and enable

| action | standalone | preconfigured / hosted |
|---|---|---|
| install T0 into one game | the game's GM (content packs, §8.6), unless `gm_may_install` drops `content`; game-scoped (below), counted against the game's quota | the same, within the host's quota |
| install T1 into one game | the game's GM only if `gm_may_install` includes `skin`; game-scoped | as configured |
| install T0, T1 instance-wide | admin | admin, from allowed sources |
| install T2 | admin | admin, from a catalogue; frames on the separate frames origin |
| install T3 | admin, after confirming "I trust this code" on the review screen | off: the `hosted` preset and PhaseSix's preset MUST NOT allow installing T3 plugins, and code ships only bundled in the image (Taflor's bundled plugins and the host's own, §2.3) |
| install T4 | admin via UI or CLI; restart | the operator only, at image build time; the UI is read-only |
| enable per game | the game's GM, from the installed and allowed set | the same; `required` plugins cannot be disabled |
| settings | per §7.12 | `locked` keys are read-only |

**Game-scoped installs** (OD-17) are isolated from the instance and from other games:
- storage `plugins/g/<game>/<id>/<version>/`, URL `/plugins/g/<game>/<id>/<version>/…`, served
  only to members of that game (`Cache-Control: private, immutable`), always from the app
  origin, never from a separate static origin or CDN, because the members check needs the session
- their own immutability namespace (§10.2): another game or the admin may install a different
  `foo@1.0`, and a refusal never reveals what other games installed
- an id that the game also enables from the instance set is a conflict at enable time
- lock entries carry `scope: "instance" | "game"`
- only T0, or T1 where allowed; never `csp`, never code

The review screen MUST show:
- the tier
- the `api` range and `requires`
- what the plugin `contributes`
- its permissions with their reasons, and the table capabilities it needs
- extra CSP origins, per directive
- for a code plugin, how many modules its entry's static graph loads, with a warning above 10
  (§10.2)
- size, source and hash, and whether the hash is verified

On updates it MUST show what changed. An increase in permissions, CSP origins or tier MUST be
confirmed again (SAS3 L-C12).

### 10.6 Pinning and locks

- A game's plugin lock (§7.4) pins exact versions. Installing a new version MUST NOT change any
  lock.
- A game moves to a new version on an explicit update: by its GM, or by the admin through
  "update all games".
- Tables inherit their game's lock. A table MAY switch a plugin off; it MUST NOT add one (OD-18).
- The instance SHOULD keep the last two versions of each plugin. Re-pinning an older version is
  the rollback. A system whose schema migrations are not reversible MUST say so, and the UI MUST
  NOT offer the rollback then (§8).

### 10.7 Updates, uninstall, data left behind

- **Update check:** an on-demand check per source; a daily background task in 1.x (§14.5). "Update
  available" lists version, compatibility and the permission diff.
- **Uninstall:**
  - It MUST be refused while a game enables the plugin. The UI lists those games and offers
    "disable everywhere".
  - Before removing files, the UI MUST report the data left behind per namespace (§7.11):
    objects of its kinds, `data.ext.<id>`, `table.ext.<id>`, documents, prefs, persisted ids.
  - It offers **keep** (the default: fallbacks render, data returns on re-install) or **delete**
    (one transaction, after a backup).
  - Bundled plugins can only be disabled.
- **Server extensions** differ: one version per instance, installed from a hash-locked
  requirements list (`extensions.lock`), taking effect after `migrate` and a process restart.
  Removing one MUST first unapply its migrations (`migrate <app> zero`, after a backup). The UI
  MUST show a persistent "restart required" banner listing pending changes (SAS7 §2.5; §9).

### 10.8 Serving and origins

| files | URL | origin | caching |
|---|---|---|---|
| core client modules | `/static/table/js/...?v=<hash>` | site or static origin (with CORS) | `no-cache` + ETag, or immutable when versioned |
| plugin modules, CSS, assets | `/plugins/<id>/<version>/<path>` | site or static origin (with CORS) | MUST be `immutable` (the version is in the path; §10.2 immutability makes this safe) |
| bundled base plugins (§7.16) | `/static/table/plugins/<id>/<path>?v=<asset version>` | site or static origin (with CORS) | as the core client modules |
| T2 frame pages | a separate frames origin or `/plugin-frames/<id>/<version>/` | SHOULD be separate; a different **site** (registrable domain) wherever the host shares session cookies across subdomains (§12.5) | every response MUST carry `Content-Security-Policy: sandbox allow-scripts allow-forms allow-popups; frame-ancestors <table origin>`, the same flags as the iframe attribute (§7.14) |

Bundled base plugins ship with the server in `taflor_server/plugins/<id>/` and are served like the core client: a staticfiles finder (`taflor_server.bundled.BundledPluginsFinder`, which the host lists in `STATICFILES_FINDERS`) and `collectstatic` put them under `table/plugins/<id>/`; the `/plugins/` route is for installed plugins. A host's own plugins (`TABLE_HOST_PLUGIN_DIRS`, §2.3) are served the same way, from the host's directories, and `bundle-plugins.mjs --plugins <directory>` builds their bundles.

**Compression** (since 1.9.0).
- The text files of installed plugins (JavaScript, CSS, HTML, JSON, SVG, glTF, Markdown and text,
  from 500 bytes to 5 MB) go out with gzip to a client that accepts it. The other headers are the same
  for both forms, and `Vary` names `Accept-Encoding`. The files of a dev link go out as they are.
- Each file is compressed once, at its first request. The copies are kept in `.compressed/` of the
  plugin storage, outside the install folders, so a game's quota doesn't count them.
  `taflor plugin verify` compares them with the files' hashes too. They go with the plugin, and MAY
  be deleted at any time. A file whose copy can't be written goes out as it is.
- In the standalone host `collectstatic` writes the copies of the static files. A file and its copy
  have different ETags, and a range is one of the form the client gets. Another host serves its
  static files itself and decides about their compression.
- Pages and API answers MUST NOT be compressed by the server: they can hold a secret next to
  something a person sent, and the length would tell about the secret (BREACH).

**Plugin bundles.**
- The release job bundles each bundled code plugin with a pinned esbuild
  (`scripts/bundle/`, `npm ci --ignore-scripts --prefix scripts/bundle`, then
  `node scripts/bundle/bundle-plugins.mjs`) into `plugins/<id>/_bundle/`. The checks run the
  bundler too, in CI and on developer machines; `--ignore-scripts` keeps esbuild's install script
  from running, and esbuild finds its binary through its pinned platform package. Hosts and
  development without the checks need neither node nor esbuild. A plugin without
  `entry` gets no bundle. The folder (format 1) holds:
  - the bundle's entry module, named like the manifest's entry file, such as `main.js` (an entry
    in a subfolder keeps only its file name)
  - a `chunk-<hash>.js` for each dynamic `import()` of the plugin's own modules
  - a linked source map (`.map`) next to each module, without the sources' content: its `sources`
    point at the shipped source files (`../main.js`)
  - `bundle.json`, written with two-space indents, its keys in this order and a final newline:

    ```json
    {
      "format": 1,
      "plugin": "dice",
      "entry": "main.js",
      "sources": "<sha256, 64 hex digits>",
      "bundler": "esbuild@0.28.2",
      "files": ["main.js", "main.js.map"]
    }
    ```

    `entry` and `files` are relative to `_bundle/`. `files` is sorted, includes the entry and the
    maps and leaves out `bundle.json`. `bundler` is informational.
- `sources` is the sha256 over the plugin's files outside `_bundle/`, by the scheme of the asset
  version, without truncation:
  - every regular file under `plugins/<id>/`, except the top-level `tests/` and `_bundle/`, any
    path with a `__pycache__` part and any dotfile or file in a dot folder (the packages and
    `collectstatic` leave those out, and the server doesn't serve them)
  - sorted by their POSIX relative path, compared as UTF-8 bytes
  - for each file: the length of its name in UTF-8 bytes (4 bytes, big-endian), the name, the
    length of its content (8 bytes, big-endian), the content

  Test vector: `main.js` = `import { x } from "./lib/x.js";\n`, `lib/x.js` =
  `export const x = 1;\n`, `table-plugin.json` = `{"id": "demo"}\n` and `labels/en.json` =
  `{}\n` give `792e4ffc1696758b78c74d79301564adec0a31bbd09d1d3f971badfda860b2c9`.
- The modules are ES modules, not minified, with the syntax left as written and names kept
  (`keepNames`). Each starts with a two-line banner: the SPDX licence line, and a line that names
  `scripts/bundle`, the esbuild version and the plugin folder and says to edit the sources. The
  same esbuild version and the same sources give the same bytes.
- `@taflor/api` and `@plugin/<id>/<entry>` of other plugins stay external, exactly as written:
  `@taflor/api` must be the same instance as the core's, which holds the registries and classes.
  Relative imports between the bundle's own files stay too.
- `_bundle/` is not in git. `bundle-plugins.mjs --check` fails unless every `_bundle/` equals a
  fresh build, and `--out DIR` builds elsewhere.
- The build refuses, with file and line, what would make a bundle behave differently from the
  sources:
  - `import.meta`, whose base would move to `_bundle/`
  - `require()` and other CommonJS
  - bare specifiers other than `@taflor/api` and another plugin's entry: another plugin's inner
    modules, the plugin's own `@plugin/<id>/…` name, a plugin that doesn't exist or has no entry,
    npm packages
  - relative imports that leave the plugin's folder or point into its `tests/` or `_bundle/`
    (in any letter case), or to a dotfile or into a dot folder
  - relative imports that name no existing `.js` or `.mjs` file exactly as the browser would load
    it: a path without extension, a directory, a missing file, or a `?query` or `#fragment`
    (which makes a second module instance in the browser). The bundler resolves relative imports
    itself, so no `package.json` field redirects them
  - absolute paths and URLs, such as a core module by `/static/table/js/…`
  - imports of anything other than `.js` and `.mjs`, such as JSON or CSS modules, and imports with
    attributes (`with { type: "json" }`)
  - a dynamic `import()` whose specifier isn't a string literal, including a template literal
    with a substitution, which esbuild would expand into a map of files
  - a direct `eval`, which would see the bundle's renamed scope
  - a symbolic link in the plugin's folder, or a plugin folder that is one

  After the build, every file that went into the bundle must be a `.js` or `.mjs` module of the
  plugin's folder outside `tests/` and `_bundle/`, and no dotfile.
- The server uses a plugin's bundle only when all of these hold:
  - the setting `TAFLOR_PLUGIN_BUNDLES` allows it: `"auto"` (the default) when `DEBUG` is off,
    `"on"` always, `"off"` never
  - `bundle.json` has `format` 1 and the folder's id as `plugin`
  - its `sources` equals the hash of the plugin's current files, so a bundle older than an edit is
    never served
  - every file in its `files` exists in `_bundle/`

  Otherwise the plugin runs from its source modules. That covers `DEBUG`, a checkout without a
  build, an install from git (`pip install git+…@tag` builds without node) and dev-linked plugins.
  Where the setting allows bundles (`"auto"` with `DEBUG` off, or `"on"`), a code plugin that runs
  from its sources raises the Django check warning `taflor_server.W001`, which names the reason: no
  bundle, or the freshness condition its bundle fails. With `"off"` the sources are the host's
  choice, and W001 stays silent.
- While the server uses a bundle, the lock entry's `url` and `integrity` name the bundle's entry
  (§6.4), and the loader doesn't change. The asset version covers the bundle and the sources, so
  a new esbuild version changes `?v` even when the sources didn't.
- The wheel and the sdist ship `_bundle/` and the sources, which `DEBUG`, the source maps and the
  testkit use. A wheel built from the sdist needs no node.
- The offline pages (the dev harness, the website demo) keep loading the sources.

One rule for every HTML and SVG response from plugin storage, on any path and for any tier: it
MUST carry a `sandbox` CSP (`sandbox; default-src 'none'` outside the frames path, the T2 header
above on it) and `X-Content-Type-Options: nosniff`. HTML files are served as documents only from
the frames path or origin; under `/plugins/` they are served as `text/plain` or refused. So an
untrusted page opened as a top-level URL never runs on the table origin.

The frames origin MUST NOT be listed in `CSRF_TRUSTED_ORIGINS` (a host that derives that list
from `ALLOWED_HOSTS` needs an explicit exclusion). If the same Django
process serves it, a host-based middleware MUST restrict that host name to the frames path.

**Import map.**
- The page MUST carry one import map, generated by the server from the core module set and the
  game's lock.
- `@taflor/api` is the only core specifier a plugin may use. A plugin's modules (`.js`, `.mjs`,
  `.json`) are named `@plugin/<id>/<path>`, each mapped exactly to its versioned URL; there is no
  bare `@plugin/<id>/` prefix, which could only lead to unversioned URLs. A game's lock pins one
  version per id, so 1.0 needs no per-dependency `scopes`.
- A plugin MUST import another plugin only through that plugin's entry, `@plugin/<id>/<entry>`.
  That name resolves to the module the loader activates, the bundle's entry or the source entry.
  The plugin's other modules are not API: against a bundled plugin their paths would load a second
  instance of the module next to the copy inside the bundle, with its own state. A plugin that
  shares helpers exports them from its entry.
- While the server uses a plugin's bundle, the plugin's part of the map lists only the bundle's
  modules (its entry and chunks), each by its URL (they import each other relatively) and the entry
  also as `@plugin/<id>/<entry>`. `<entry>` is the manifest's entry path, also when the entry sits in
  a subfolder and the bundle's entry is `_bundle/<its file name>`. The integrity section covers the
  same modules. The source maps
  get no entries in either, but count in the plugin's asset version like any served file.
- Integrity: an `integrity` section in the import map listing every module (JS and JSON) of every
  plugin in the lock (the server knows them from the install), where the browser supports it; else
  `modulepreload` with `integrity`, which covers the modules the page preloads (each entry and its
  static imports inside the plugin's folder, or a bundle's entry and chunks). On such browsers a
  plugin's other imports are unverified, which is acceptable because they come from the same
  immutable storage as the verified entry.
- Core internals MUST NOT get bare specifiers. A plugin can still import a core URL directly,
  which is why T3 is a trusted tier.

### 10.9 Content Security Policy

The table page MUST send a CSP, with a report endpoint. The setting `TABLE_CSP` chooses the mode:

- `"enforce"` (the default since 0.9) sends the policy as `Content-Security-Policy`: browsers
  block violations and still report them to `report-uri`.
- `"report-only"` sends the same policy as `Content-Security-Policy-Report-Only`: browsers report
  violations and block nothing. It is the way back for a host whose page needs an origin it
  hasn't named yet.
- `False` sends no policy. `True`, the value of earlier versions, means `"report-only"`.

Any other value stops the start. Switching back from `"enforce"` is a settings change, with no
new code to deploy. Baseline:

```
default-src 'self';
script-src 'self' <static-origin> 'nonce-<per request>';
style-src 'self' <static-origin> 'unsafe-inline';
img-src 'self' <static-origin> <media-origin> data: blob:;
media-src 'self' <media-origin> blob:;
font-src 'self' <static-origin>;
connect-src 'self' wss://<host> <static-origin> <media-origin> blob:;
frame-src <frames-origin> <sheet origins of enabled plugins and the host>;
worker-src 'self' blob:;
object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self';
report-uri <report endpoint>
```

- `connect-src` names the media origin because the client fetches 3D props from there, and
  `blob:` because three.js fetches the `blob:` URLs it makes of loaded models.
- Reports go to `report-uri` only. With `report-to` next to it, Chromium switches to the
  Reporting API and ignores `report-uri`, and that API delivers nothing for pages on plain
  http. The report endpoint logs violations, rate-limited, and answers 204 without echoing the
  body.

- `<frames-origin>` is the configured frames origin (`frames_origin`, §10.10). Without one
  (OD-15 (b), frames under `/plugin-frames/` on the table's host) it is
  `https://<host>/plugin-frames/`, so same-host frames are not blocked.
- The inline import map, the module preloads and the entry module script MUST carry the
  request's nonce.
- `style-src 'unsafe-inline'` stays until an audit shows that generated SVG and HTML markup no
  longer needs inline style attributes.
- The `<static-origin>` placeholder is the separate static origin when there is one (a host
  that serves its static files from another origin with CORS).
- A plugin's manifest `csp` origins are merged into the CSP of the tables whose game enables it,
  unless the instance sets `plugin_csp = "deny"`. Only the directives §7.3 allows are merged:
  `frame-src` from T2 and T3 plugins; `connect-src`, `img-src`, `media-src` and `font-src` from T3
  plugins. Nothing is ever added to `script-src`, `style-src`, `default-src`, `worker-src`,
  `base-uri`, `form-action` or `frame-ancestors`, so nothing runs from a remote URL (G4).
- The management UI and the setup wizard MUST use a stricter policy without plugin origins
  (§11.3).
- Plugin bundles (§10.8) need no change: they are static files from the same origins as the
  sources. Their source maps are fetched by the browser's developer tools, not by the page, so
  `script-src` and `connect-src` don't apply to them.

### 10.10 Lockdown configuration

```toml
[plugins]
sources        = ["bundled", "folder", "zip", "github", "manifest_url", "catalog"]  # allowed sources
catalogs       = ["https://plugins.example.org/index.json"]
allow_tiers    = ["content", "skin", "iframe", "module"]
gm_may_install = ["content"]        # game-scoped content packs (§10.5); add "skin" to allow skins
max_archive_mb = 50
preinstalled   = []                 # "id@range", installed on first start
required       = []                 # cannot be disabled per game
locked         = []                 # no changes except by the operator: on/off, version, settings
plugin_csp     = "allow"            # or "deny"
frames_origin  = ""                 # e.g. "https://example-frames.net": another site (§10.8)
github_token   = ""

[security]
safe_mode = false
```

Defaults for standalone are as shown. The `hosted` preset MUST default to `sources = ["bundled",
"catalog"]`, `allow_tiers = ["content", "skin", "iframe"]`, `plugin_csp = "deny"`.
A preconfigured host sets these keys in its Django settings (`TABLE_PLUGINS`, a dict in this file's
shape, or a callable returning one). Keys it leaves out default to `sources = ["bundled"]`,
`allow_tiers = ["content", "skin", "iframe"]` and `gm_may_install = []`, so a host that sets nothing
installs no plugins and never a module plugin.

### 10.11 Instance safe mode

`taflor safe-mode on`, or `TABLE_SAFE_MODE=1`, MUST disable every non-bundled plugin on every
table. After a restart it MUST also skip the server extensions installed through the UI
(`extensions.lock`); those the operator lists in host settings or `taflor.toml` stay. The management UI MUST keep
working in safe mode, which it can because it never loads plugins (§11.3).

### 10.12 Registry

The registry is Taflor's own catalogue (§10.1): a static JSON index that the registry service on
taflor.org writes from its database, and from which instances install plugins and systems. It is
no marketplace (N3): it has no shop and no payments, and instances only read the static index.
Decided 2026-12-11 (OD-39 to OD-43), simplified 2026-12-14.

**The index.** `https://taflor.org/registry/index.json`, in the format `catalogue/v1.json` of
`@taflor/protocol`. The same schema describes every catalogue an instance reads (§10.1). The
registry service, the folder `registry/` of the Taflor repository, keeps the listings and their
versions in its database and writes the index again after every decision of a maintainer. It
validates the file against `catalogue/v1.json` and replaces the served file in one step (a
temporary file, then a rename), so the web server keeps serving the last index while the service
is down. An admin or a game master browses the index in the install dialog (§11.1), and taflor.org
renders it as the pages under `/plugins/`.

- The index carries `catalogueVersion` `1`, `generated` and `plugins`. It has no `extensions`
  (below) and no `signatures` (Trust, below).
- Each version gives `download`, the author's https URL of the archive, `sha256` and `size` as the
  registry computed them when it checked the version, `api`, `tier` (computed by the registry,
  §10.4, and again by the instance at install), `status`, `published`, and `reason` and
  `reasonType` where its status has them. It gives no `manifest`, so Taflor before 1.2, which
  needs one, installs nothing from the official index.
- A blocked version MUST NOT give `download`, so no instance installs it from the index. An
  instance still matches it by id, version and sha256. A yanked version keeps its `download`.
- Each listing gives `id`, `kind`, `title`, `description`, `category`, `tags`, `systems`, `license`,
  `source` and `owner`. The texts come from the manifest (§7.3), `owner` and `source` from the
  maintainer's Accept of the first version. The index lists no `icon` and no `media`.
- The registry keeps no copy of the archives. An instance downloads a version from the author's
  host and refuses it when its hash isn't the index's sha256 (§10.2), which wins over every other
  value, as in any catalogue. A release that is replaced or deleted upstream can't be installed
  from the registry any more.

**Trust.** The official index MAY be signed, and for now it isn't (decided 2026-12-14). An
instance that trusts no registry key reads it unsigned over https, like any other catalogue: the
sha256 of each version is the trust anchor (§10.3), and `signatures`, `generated` and `expires`
are ignored. Other catalogues stay unsigned, and an instance ignores `signatures` in them. A
signature that is only checked when present would protect nothing, as stripping it is enough, so
an instance either requires it or ignores it. The rules below apply to an instance that trusts a
key.

- The signature is ed25519 (RFC 8032, not minisign's prehashed form) over the canonical bytes of
  the index: the index object without its `signatures` member, serialised as RFC 8785 (JCS). The
  official index MUST hold no floating-point numbers, no integers beyond ±(2^53 − 1) and only
  ASCII object keys, and an instance refuses an index that does, NaN and Infinity included. For
  such data JCS equals JSON with sorted keys, no whitespace and UTF-8 text. The serialised bytes on the server
  don't matter: an instance parses the index, drops `signatures` and canonicalises it again.
- `signatures` lists one envelope `{algorithm: "ed25519", keyId, value}` per key. `keyId` is the
  key's id as minisign prints it: the 8 id bytes of the key file read as a little-endian number,
  in 16 upper-case hex digits. The key files are minisign-compatible. An instance treats `keyId`
  as a hint only and tries every key it trusts on every signature.
- The keys an instance trusts are those `taflor-server` ships (none in this release) or those the
  operator sets in `TABLE_REGISTRY_KEYS`. With at least one, an instance MUST accept the official
  index only when a signature verifies with one of them. It MUST also refuse an index whose
  `expires` has passed, whose `generated` is more than 5 minutes in the future, or whose
  `generated` is older than the newest it has accepted (a cache that serves an old index). A
  refused index leaves the last accepted one in use until its `expires` (its blocks longer, below), and the management
  interface says why.
- A signed index is signed again at least daily, with `expires` at most 14 days after
  `generated`, so it never gets near its expiry while the registry runs.
- A new key ships in a Taflor release before the index is signed with it, and a release that ships
  keys requires the signature from then on. Releases that ship none keep reading the index
  unsigned. During a rotation the
  index carries both signatures. Removing a key from the trust list takes a release, so a leaked
  key is a security release.
- New instances list the official index in `plugins.catalogs` by default. An operator can remove
  it, and the install policy (`plugins.sources`, §10.10) applies to it like any catalogue.

**When the index is out of reach.** An index that can't be fetched, has expired or is refused
changes nothing on the instance. Installed plugins keep running as they are, and
nothing is switched off or on: only browsing the registry and new status warnings stop. The
blocks of the last accepted official index stay in force until a newer accepted index replaces
them, past the `expires` of a signed one, since a block only restricts. The yanks of a signed
index lapse with its `expires`. An unsigned index has no expiry, so its yanks stay. An exact
pin (a lock, a game import) still installs from its recorded source and sha256 without the index.
An instance that is offline for good, with the official index in `plugins.catalogs`, shows the
failure in the install dialog's catalogue tab, never as a standing warning on the dashboard.

**Version status.** Each version has a `status`. Absent means `stable`.

| status | new installs and updates | an exact pin (a lock, an import) | installed copies |
|---|---|---|---|
| `stable` | offered | installs | run |
| `yanked` + `reason` | not offered, and never the target of an update | installs, with a warning that shows the reason | run, with a note on the plugin's page |
| `blocked` + `reason` + `reasonType` | refused | refused | run with a warning (below) |

In a catalogue that sets them, a listing may be `deprecated` with a reason (shown, still
installable) or `blocked` (every version counts as blocked). The official index sets statuses on
versions only. `yanked` is the retraction a maintainer makes for the author, `blocked` the
takedown. A block MUST carry a `reasonType`: `malware`, `license` (a licence or rights violation),
`broken` or `other`. A maintainer can lift a yank or a block, and the next index lists the version
as `stable` again. An instance applies the statuses of every catalogue it reads, signed or not,
and matches them by id, version and sha256.

**Blocked installs.** The server checks the installed plugins (`PluginRecord`) against each index
it accepts, and reads its catalogues again once a
day: when an admin opens the dashboard, or when the operator runs `taflor_catalogues_check`. For
each installed version that an index blocks:

- the management interface MUST show a warning with the reason on the dashboard, the plugin list,
  the plugin's page and the status count of the icon bar, and the games that enable
  it say so to their game masters on the game page
- the server MUST refuse to install it again from any source, and MUST refuse to enable it in a
  game that doesn't have it on yet
- a game import doesn't pin it
- the server MUST NOT switch it off by itself, whatever the `reasonType`, `malware` included: a
  switch-off in the middle of a session can break a game, and an unsigned index gets no control
  over running instances. The warning offers "Disable everywhere" and "Uninstall", and the admin
  decides

**Submissions and review.** Every version reaches the registry through the form at
`https://taflor.org/registry/submit/`, the first version of a listing and each one after it. The
form takes the https URL of the release zip, the kind (plugin or system), a mail address and a
note, and the submitter confirms by mail. The service downloads the zip and computes its sha256
and size. Its checks run Taflor's own install validator (§10.2), compute the tier and diff the
archive against the newest version of the listing the registry accepted.

- Every version waits for a maintainer's Accept, whatever its tier. A T3 version gets a read of
  its code. The Accept of a listing's first version records its owner and source.
- The registry doesn't poll the authors' forges, and no version goes live without an Accept.
- Maintainers yank, block and lift versions, with a reason, and a `reasonType` for a block. The
  service records every decision with who made it, when and why, and writes the index again.
- An author has a version yanked by asking the maintainers, in an issue on `taflor/taflor`.

Nothing installs by itself on an instance: an update still takes the admin or a game master
(§10.6, §10.7), with the review screen and its diff (§10.5).

Taflor's own plugins live in one repository, `taflor/plugins`, with tags `<id>@<version>` and one
archive per tag. A maintainer submits each release zip through the form, and the registry lists
them like everyone else's.

**Server extensions.** The registry lists no server extensions (decided 2026-12-14), until an
author asks for it. `extensions` stays optional in `catalogue/v1.json`, and an instance ignores
it. A server extension installs from `pip:`, `git+https:` or `path:` (§9.5).

**Listing.** To be listed, a plugin or system needs:

- a public source repository on any forge and a licence as an SPDX expression in `license`
- the release zip at an https URL that keeps serving the same bytes, as instances download it
  from there
- the licence's text in the archive (`LICENSE.md`, `LICENSE.txt` or `LICENSES/<spdx-id>.txt`, as the
  validator refuses a file without a suffix) where the licence demands that its text ships with
  the work, as MIT, BSD, MPL and GPL do. CC0 and the like need none
- the rights to every asset in it: art and rule text of commercial games only with permission or
  under their community licence (ORC, a CC-BY SRD and the like), and no whole pages of a rulebook
- an English `title` and `description` (German welcome)
- a clean install on the current Taflor release, through the validator
- no minified code without its source, no tracking, and no requests to third parties without a
  `csp` entry in the manifest and a note in the description
- at most 20 MB per version

---

## 11. Management interface (R7)

### 11.1 Screens

| screen | contents | instance admin | GM | locked by host config |
|---|---|---|---|---|
| Dashboard and health | versions (Taflor, api, protocol), process model, DB, channel layer, cache and disk checks, pending migrations, "restart required", recent plugin errors (§7.4), safe mode | ✓ | – | – |
| Installed plugins | tier, versions, source, hash verified or not, games using it, updates; update, rollback, disable everywhere, uninstall (§10.7) | ✓ | read | sources and tiers |
| Browse and install | catalogue browser (search, kind, tier, compatibility badge: min and max enforced, "verified with" advisory, SAS3 L-C2); install from URL, GitHub, zip or folder as allowed; the review screen (§10.5) | ✓ | content and skins if allowed | ✓ |
| Server extensions | from `extensions.lock` and the importable entry points; install and remove with the restart banner | ✓ (standalone) | – | read-only |
| Systems | installed systems, their entity schemas, document counts, migration status (§8) | ✓ | read | |
| Games | create, archive, export and import `.taflor.zip`; **plugin enablement and version pins** with dependency and conflict feedback; key-binding conflicts (§7.8); default system; skin | ✓ | own games | `required` and `locked` |
| Plugin settings | forms generated from each plugin's settings schema, per game (§7.12); the `instance` and `table` scopes in 1.x (§14.5) | instance (1.x) | game; table (1.x) | locked keys |
| Users and auth | users; game accounts and invites per game (§4.1, §4.5); auth methods and OIDC providers; sessions | ✓ | accounts and invites of own games | auth methods |
| Security | allowed sources and tiers, catalogues, plugin CSP additions, frames origin, safe mode | ✓ | – | locked |
| Backups | per-game export (§11.4); snapshot download and restore of `/data` in 1.x (§14.5; the CLI covers it in 1.0) | ✓ | own games (export) | |
| Audit log | installs, updates, enable changes, setting changes, logins: who, when, what, which hash | ✓ | own games | |

Roles:
- The **instance admin** has the instance role `admin` (§4.3): a Django superuser, or the
  permission `table.manage_instance`.
- A **GM** has the membership role `gm` in a game (§4.3; `TableHost.role_for`, §12.2).
  [PhaseSix]: the host decides through `role_for`.

Every change MUST be a POST with CSRF protection and MUST write an audit row.

An audit row keeps the actor's name as `TableHost.display_name(user)` gave it when the row was
written (§5.8), so the row still names them after the account is gone. The standalone host
names a game account with its game, `Anna (Nordlicht)`. Game names aren't unique, so two games
of the same name give the same text, and the row's game tells them apart while it exists. A row
from before 1.1.0 whose game is gone names it by number, `Cleo (game 12)`.

### 11.2 Technology

- The management UI MUST be server-rendered with Django templates. It SHOULD use htmx for partial
  updates and long-running jobs (polling a job row or a server-sent progress stream), with its own
  small stylesheet and no build step.
- It MUST NOT be built on the table client or load any plugin.
- Rationale:
  - it must work when plugins are broken (safe mode)
  - Django forms give validation, CSRF and accessible errors for free
  - the table client is a canvas workspace, not a forms UI
- Plugin settings forms MUST be generated server-side from the settings JSON Schema. The subset
  v1 supports: string, number, integer, boolean, enum, colour, and arrays of enum. The same schema
  validates on save.
- Every screen action MUST call the same service functions as the CLI
  (`taflor_server.installs.services.*`), so the UI, the CLI and a future API share one validation
  path.
- GMs SHOULD also reach their game's plugin screen from the table's settings dialog, through a
  link or an embedded page.
- **Django admin** stays as the fallback for raw records (users, games, documents, install
  records). It MUST NOT be a path for installing or enabling plugins, because those need the
  validation and review pipeline.
- [PhaseSix] A host keeps its own admin. The management screens mount under the table's URL prefix
  and MAY extend the host's base template through a configured template name.

- The management UI MUST meet WCAG 2.2 AA (keyboard use, labels, contrast, focus order). Its
  strings use Django's gettext catalogs, because it is server-rendered; the table client uses the
  JSON catalogs of §7.13. Plugin settings labels come from the plugin's catalogs.

### 11.3 Separation

The management UI and the setup wizard:
- are served by `taflor_server.manage`
- never include plugin JS or CSS
- send a strict CSP: `script-src 'self'` with a nonce for htmx config if needed, `frame-src 'none'`,
  no plugin origins

### 11.4 Game export and import

A game export `<game>.taflor.zip` is the unit of backup and transfer between instances.

- Contents: `export.json` (format version, Taflor and protocol version, the game record, its
  system and plugin lock as references `id@version` and sha256, and the list of parts), the parts
  `tables/<n>.json` (one table with its objects and its combat each) and `documents/<n>.json` (at
  most 5,000 documents each), and `media/` with the files the records name. Every JSON file is at
  most 32 MiB, so no part grows without bound. The schemas are `protocol/schemas/export/v1/`
  (`export.json`, `table.json`, `documents.json`). Records keep their ids, so the import can remap
  references. Plugins are referenced, never bundled. Users, memberships, game accounts, invites,
  saved views, document access rows and the roll log are not exported.
- Export: the game's GMs and admins. Import creates a new game: users with the game-creation
  permission (§4.3). A host offers them only as `TableHost.game_transfer()` says (§5.8), which the core
  default (`DefaultHost`) answers with `"none"`, since an imported game has none of the host's own links.
- An import is untrusted input. It MUST pass the path, entry-type and compression-ratio rules of
  §10.2, with size limits of its own, because games with maps outgrow the plugin limits:
  `import.max_archive_mb` (default 2,000), `import.max_uncompressed_mb` (default 4,000) and
  `import.max_entries` (default 20,000). It MUST validate every
  record against the schemas of `@taflor/protocol` and the systems' document schemas, re-check
  every media file like an upload (§5.6), assign new ids and remap references, drop source
  references to providers the instance does not have (tokens keep their data), and report
  missing plugins (their objects keep their data and render as fallbacks, §7.7). An object whose
  plugin kind (in the game's lock, or installed but left out) refuses its data or layer, while
  every other check passes, is stored marked `unfit` and counted in the report as `id@version`,
  since the game it came from could keep it so (§7.7). Enabling the plugin later checks it again.
- Documents of a system: an archive with documents of a system the instance hasn't installed, or
  only in a version that declares their `(type, subtype)` at a lower `schemaVersion` or not at
  all, is refused before anything is written, naming `id@version`. Documents at an older
  `schema_version` run through the installed version's migrations (§5.5), and the import is refused
  when a step is missing.
- User references: the export carries no users, so the import MUST map owner fields
  (`Document.owner`, `created_by`) to the importing user, MUST clear `controlled_by`,
  `DocumentAccess` rows and object `owner` data, and MUST drop saved views (they belong to a
  user). The GM reassigns control after inviting the players (§4.5).

---

## 12. Hosts and modules

### 12.1 Roles

A host uses Taflor in up to four roles. PhaseSix, Taflor's first host, uses all four. All host code lives in the host's own repository: Taflor contains no PhaseSix code and no PhaseSix names. The PhaseSix team writes PhaseSix's parts for the switch (§14.2 SW), against interfaces both teams agree on before they are final. Until then a stand-in host in Taflor's tests (`taflor_server.testing.standin`, a game platform with campaigns, plots and characters) exercises the same interfaces.

| role | what | where |
|---|---|---|
| **host** (preconfigured mode) | a Django app with the host's `TableHost`, link tables, providers, panels and MCP specifics | the host's repo, depending on `taflor-server` |
| **system** | a system plugin: dice spec, success classes, initiative, token overlays, dice panel events, sheet panels | the host's repo (static files of its host app). Data-only parts MAY also be published for standalone instances |
| **skins** | the host's table skins, for example one per setting | the host's repo |
| **identity provider** | OAuth2/OIDC issuer for "Log in with <host>" (§12.4) | the host's repo |

### 12.2 A game-platform host

What a host for a game platform does, as PhaseSix's adapter and the stand-in host do it:

- It is configured as `TABLE_HOST = "<app>.host.<class>"` (the preset of §2.5).
- Games: the host links each of its own records that owns tables (a campaign, a master plot) to exactly one game, in a link table of its own. The game's system is the host's system plugin.
- Roles: `gm` is the campaign's owner (for a master plot, whoever may edit it), `player` is whoever owns a character in the campaign, `viewer` is anyone, anonymous visitors included, on a publicly visible campaign. Roles are re-checked while connected (§4.3).
- Capabilities: master tables drop `players`, `combat` and `view-pull` (§6.4), and open locked.
- Host id: `extend_object` writes `meta.<host id>`, and the host's table pages set the same `host_id` in the page configuration (§8.4).
- Providers: a `TokenSourceProvider` whose picker groups (characters, NPCs, pets, foes, vehicles) differ from the kinds its references carry, so an NPC MAY be referenced as a `character` (§8.4), with filters, vehicle footprints, mirrored keys, write-back of a mirrored key (a pet's health) and data-key policies. `LibraryProvider`s for the adventure (plot elements, scene foes, keep as handout or location) and the world (wiki pages). A `RollLog` over the host's own roll records, and the host's own prop library.
- Object links: the host keeps the link from a table object to its own records in its own table, with its own foreign keys and cascades. What a plot item adds to an object comes from the object-shape hook.
- Hooks: `table_created` seeds the default layout. Copying a master plot's tables into a campaign uses `api.clone_table` with a remap of the source references. The host's signals call `api.sync_source` and `api.object_changed` when its records change.
- Pages: the table page, preview (`api.snapshot`, client `SnapshotSync`), sandbox and dice log MAY stay host pages that render the Taflor client with the host's `ClientHost` configuration (§3.5).
- Stability: the host interface (`TableHost`, the providers, `DiceSystem`, `RollLog`, page config v1 and the host settings) is frozen with 0.5, and `taflor_server.api` (every name in `__all__`) with 0.6.0. Changes to them after that come only as announced, versioned breaks, marked in the changelog of the MINOR release that brings them (docs: Host interface).
- SAS6 §1 mapped every table feature of PhaseSix onto these interfaces. §5-§9 contain the eight additions it found missing: capabilities, snapshot/clone, provider filters and footprints, token-patch write-back, data-key policies, object-shape hook and `object_changed`, inbound rolls and broadcasts, the docs layer.

### 12.3 MCP

PhaseSix's MCP exposes tables as Markdown documents (read, write, delete) and uses many table internals today. Decided by OD-3: Taflor ships `taflor_server.docs` (tables and objects as documents through `api`, a doc-kind registry for extensions, optionally its own MCP endpoint), and a host's MCP mounts it and adds the host's specifics (sources, plots). The standalone instance's own MCP endpoint comes in 1.x with the personal access tokens it needs (§4.4, §14.5).

### 12.4 Log in with a host (OIDC provider)

A host MAY act as an OAuth2/OIDC provider, so that standalone instances offer "Log in with <host>" through an `oidc:<name>` method (§4.2). PhaseSix is the first such provider: one issuer for all its sites, and any logged-in user registers their own Taflor instances as clients (OD-10). How a provider stores clients, consents and tokens is its own business. What Taflor relies on, and what a provider for Taflor MUST offer:

- the authorization code flow with PKCE (`S256` only) for public clients without a secret
- a `sub` that stays the same for one user and one client, because Taflor keys identities on `(issuer, sub)` (§4.2). A provider that issues pairwise `sub` values per client gives a re-registered client new identities, and every user of that instance links their account again.
- exact redirect URIs: `https`, and loopback for local test instances
- the scopes `openid profile`, optionally `email`. Scopes for the host's own data (reading characters, opening sheets) are the host's and need the user's consent.

A provider that lets users register clients MUST show such a client on the consent screen as "registered by a user, not verified", so nobody mistakes it for the host's own. Quotas, rate limits, name checks, revocation and an audit log are up to the provider (MAY).

### 12.5 The table on a subdomain of the host

When the host's own deployment also serves the table on a subdomain (`table.example.org`), it MAY use the `host-session` method. The session cookie domain then covers the host's site and the subdomain (only for that site's host names, if the deployment serves other domains too). A separate deployment with its own database MUST use OIDC instead of sharing sessions or databases. (SAS2 §2b) Because the cookie covers every subdomain of the site, a T2 frames origin MUST NOT be a subdomain of that site (§10.8).

---

## 13. Documentation, testing, conformance and CI (R6)

### 13.1 Documentation

- Docs MUST live as Markdown in the repo (`docs/`) and be built with MkDocs (Material theme, `website/mkdocs.yml`). They are organised by reader in four parts, as built since the docs rewrite (decided 2026-12-08, replacing a Diátaxis folder tree): `using/` (players and game masters), `hosting/` (operators), `extending/` (plugin, system and extension authors) and `integrating/` (hosts), plus the glossary and the changelog. Within the parts, each page has one Diátaxis kind in its frontmatter (`tutorial`, `how-to`, `reference`, `explanation`). The tutorials include "first plugin" and "first server extension" (M4). Writing a system is the how-to "Systems" (`docs/extending/systems.md`), built on the example `pbta-system`, and the how-tos include "OIDC login" (M4). (SAS5 §3.2)
- Generated, from the source of truth: the table of bundled plugins (from their manifests), the client hook catalogue (from `hooks.json`), the release notes (from `CHANGELOG.md`), and the JSON Schemas, published at their `$id`. The plugin API and server API reference pages are written by hand, and drift checks hold them to the code (`website/docs_hooks.py` for the registries and manifest fields, the code-reference linter below). TypeDoc and mkdocstrings are not used. (SAS3 L-C15, L-A9)
- Agent-friendly output MUST include: `llms.txt` (one line per page) and `llms-full.txt`, every page also served as raw `.md`, YAML frontmatter per page (`id`, `summary`, `kind`, `since`, `applies_to`), explicit stable anchors, no content hidden in tabs, a static search index. Docs MUST be readable without a browser (no bot blocking). An instance SHOULD ship them for local reading: 1.x (§14.5). In 1.0 the instance links to the public docs.
- "Documented in the reference" is part of done for every public API, protocol, manifest or hook change.
- Drift checks, both in CI (§13.4): a code-reference linter fails when a file path or symbol named in the docs does not exist (Python through its AST, JavaScript through its exports), and the tutorials "first plugin" and "first server extension" run as tests from the docs' own code blocks (`test_first_plugin.py` since 1.0.0, `test_first_server_extension.py`). The other tutorials, of `integrating/`, and the how-to "Systems" show tested code through snippets of their examples (`--8<--`), which the strict build resolves, and the examples' tests run in the client and server tests (`test_docs_examples.mjs`, `test_docs_generated.py`). The code-reference linter is `scripts/doc_refs.py`, a quick check. The link check: internal links and anchors fail the strict build, external links are fetched nightly (`.forgejo/workflows/docs-links.yml`).

### 13.2 Conformance suite

- `@taflor/protocol` MUST contain the conformance suite: scenarios as YAML (fixture with seats and objects, steps `send`, `expect`, `never`, `expectClose`), a matcher (partial deep match, `@ref` ids, wildcards, ordering per recipient), grouped by capability and versioned with `PROTOCOL_VERSION`. Every message in a scenario MUST also validate against the schemas. (SAS5 §2.2)
- Three runners: in-process Python (fast, against `taflor_server`), network Node (against any server started with `TABLE_CONFORMANCE=1`, which exposes a fixture endpoint that MUST be off by default; 1.x, §14.5), in-process JS (against `OfflineSync` and later P2P authorities).
- A server or host claims a capability only if it passes that capability's scenarios.
- A scenario MUST pass in every runner whose target claims its capability. A runner lists the scenarios its target can't run (for `OfflineSync`, one user's authority: data-key policies, the handshake) with a reason, and such an entry counts as not claiming them (decided 2026-12-08).
- Content for 1.0: about 50 to 60 scenarios, a few per capability plus the areas where a leak or a wrong permission costs most (hidden objects never leak, fog, GM info, permissions, protocol version). The earlier estimate of 150 to 250 (SAS5 §2.2) counted a port of every multi-client test, which adds little over the Python tests that run anyway (decided 2026-12-08).

### 13.3 Test kits

- `taflor_server.testing`: `FakeHost`, an in-thread socket harness (today's `TableSockets`), `make_table(seats=…, objects=…)` without game models, the conformance runner, schema validators.
- `@taflor/testkit` (§7.15): `fakeHost()`, `fakeTable()` (real prototype without DOM), `memorySync()` (`OfflineSync` as authority), `mountPlugin(manifest, …)`, manifest validator, browser smoke and perf probe helpers.
- Every base plugin MUST have tests written with the testkit; they double as examples.

### 13.4 CI

CI runs on Forgejo Actions on lorebase (OD-13). Releases are built there and published to PyPI
with project-scoped API tokens kept as Forgejo secrets (PyPI's trusted publishing does not
cover Forgejo). This loses the PyPI provenance attestations that trusted publishing from
GitHub would add; release artefacts get published sha256 sums instead. Nothing is published to
npm from 0.8.0 on: the `@taflor` scope stays reserved there with the versions published before,
and no new ones follow. A plugin author without Python runs Taflor from its container image
(§2.6) and validates manifests against the schemas on taflor.org. Milestone M4 decides again whether
the JavaScript packages go to npm (§14.5). (NPM0, 2026-12-07) The repository on lorebase
MUST be publicly readable and is mirrored read-only to a public forge (§3.1). Outside
contributors send changes as pull requests on lorebase (an account there) or as patches by
e-mail, under the DCO of §3.1. The plugin checks for third-party repositories ship as a container image and a
CLI (`taflor plugin check`), so they run in Forgejo Actions, GitHub Actions or locally alike.

| job | matrix | when |
|---|---|---|
| lint and types | ruff, type check, `tsc --checkJs` strict, schema validation of all manifests, `reuse lint`, DCO sign-off check | every push |
| API surface | a diff of the public surface against the last release: the generated `.d.ts` of `@taflor/api`, `hooks.json`, the JSON Schemas of `@taflor/protocol`, the exports of `taflor_server.api`. A change fails the job unless it comes with a changelog entry and the matching semver bump | every push |
| Python tests | Python 3.14 (the floor, OD-24) and the latest; Django 6.1 and the latest × PostgreSQL (the only database, OD-2) | every push (reduced), full nightly |
| process model | in-memory layer + local cache vs. Redis layer + Redis cache | Redis every push, rest nightly |
| conformance | in-process Python, network runner against a real server process, `OfflineSync` | every push; network on main |
| client | Node LTS `node --test` | every push |
| browsers | Chromium and Firefox smoke tests: GM, player and viewer contexts, create/move/hide, reconnect, version-mismatch reload, no console errors | Chromium every push, both nightly. Firefox on every push is 1.x |
| plugins | testkit tests and manifest checks of every base plugin; the reusable check image and `taflor plugin check` for plugin repos (above, 1.x) | every push |
| performance | the T24 gate of §7.10.3 P-6, required on core-step (§14.2 S1-S5) and extraction PRs. T24 harness (Chrome CDP, Firefox BiDi, hidden-animation census): the change against its merge base on the same runner, relative budgets (idle main-thread busy ≤ +5 %, pan/drag p95 ≤ +10 %, load to the first rendered state p50 ≤ +10 % with JS module count and bytes reported but not gated, a plugin's per-frame hook ≤ 0.5 ms on the reference scene, no endless hidden animations), 3 runs, medians; one command runs it (`server/taflor_server/tools/perf/ab.mjs <rev>`). This is the build-time budget; the runtime warning of §7.10.3 P-2 (2 ms per frame on the user's device) is separate | by hand on the reference machine, one gate per release, in 1.0. Nightly and by PR label in 1.x |
| docs | generation diff (`make docs-gen && git diff --exit-code`), code-reference linter, the tutorials run as tests (§13.1), doc tests, `mkdocs build --strict` with its internal link check, changelog fragment required for schema/API changes | every push (external links: nightly) |
| packaging | wheel and sdist, clean install, standalone start, network conformance smoke, container image | main and tags |
| downstream | PhaseSix main + this change: the tests of PhaseSix's host adapter and conformance against its host. Starts with the switch (§14.2 SW); before it, the PhaseSix-like stand-in host runs in the Python tests job instead | every PR (needs a runner with PostgreSQL) |

What blocks 1.0 (decided 2026-12-08): lint and types with `tsc --checkJs`, the API surface diff, the
Python tests on the floor and the latest Python and Django, the Redis process model on every push,
the conformance runners in process, the client tests, the Chromium smoke, the base plugins' tests,
the docs job with the tutorials as tests, the code-reference linter and the link check, and the
packaging smoke. To 1.x: Firefox smoke on every push (nightly in 1.0), the network conformance
runner, the plugin check image and CLI, T24 in CI, and the downstream job, which starts with the
switch. Until T24 runs in CI, it runs by hand on the reference machine, with one gate per release.
For 1.0 that is two runs on the release candidate, against 0.12.2 and against 0.10.0 (the last
full gate), both with the budgets above.

### 13.5 Maintenance and releases

- Taflor is published as maintained alongside PhaseSix, **without a support promise**. The README
  and `SECURITY.md` say so; issues are open and triaged when time allows; security reports go
  only to the contact in `SECURITY.md`, by e-mail.
- Releases are automated: a tag starts the release job (build, test, publish to PyPI,
  container image, changelog from fragments, reference docs). Dependency updates come as
  automated pull requests. No release step is done by hand.

---

## 14. Migration path from apps.table

### 14.1 Principles

- **Cut early, build in Taflor** (user, 2026-12-05; OD-1). The cut comes first: the history of
  `apps.table` moves into the Taflor repository. The generic core, the docs layer and the
  milestones M1-M4 are then built in Taflor, not inside PhaseSix. PhaseSix switches to Taflor once,
  at the end (the switch, §14.2 SW).
- From the cut point on, PhaseSix's `apps.table` is **frozen for features**: bug fixes only. The
  PhaseSix team reports every `apps/table` commit after the cut point. Taflor ports it and
  records it next to the cut point.
- Until the switch, PhaseSix no longer runs the table code under development. A PhaseSix-like
  stand-in host with fixtures and the standalone host take its place in Taflor's tests.
- The adapter interfaces (`TableHost`, the providers, the `ClientHost` configuration, the system
  and skin plugin APIs and the target schema of the data migration, §14.3) MUST be agreed with
  the PhaseSix team before they are final.
- Downtime is fine (OD-11, user: "a barely used project, not an enterprise site"). The
  switch (data migration and dependency change) is **one release with one downtime**: no
  expand/contract sequence, no rolling-deploy constraint for it.
- Keep the app label `table`, the database table names and the media paths. No file moves.

### 14.2 Steps

The steps run in the order of the table. Their ids keep the numbers of the first plan (seams S1-S5
inside PhaseSix, then the cut S6), so references elsewhere (§15, SAS6) stay valid.

| step | content | where |
|---|---|---|
| S6 | **the cut, first** (done 2026-12-05): on a fresh clone of the PhaseSix repository (never in a working checkout or its worktrees), `git filter-repo --path phasesix/apps/table/` with a path rename to `server/taflor_server/` (keeps history; three assets of unknown source were left out, `docs/assets.md`); imports became `taflor_server` (label `table`) and the history was merged into the Taflor repository. Only `phasesix/apps/table` was kept: the T24 harness was never committed in PhaseSix and was copied in without history to `server/taflor_server/tools/perf/`, and the table tests need PhaseSix as a whole until S1-S2. The cut point (PhaseSix commit `5150f653`), the date and the filter-repo commands are recorded in `CUT_POINT.md`. No release; the code still imports PhaseSix apps until S1-S2 | Taflor |
| S1 | `TableHost` and the providers (§12.2 lists what PhaseSix needs) inside `taflor_server`, without PhaseSix imports; `sources.py`, `signals.py`, `plot_items.py`, `world_items.py`, `defaults.py`, `cloning.py`, `preview.py`, `brand.py`, the panel views and `sync_character_tokens` leave the core (the PhaseSix team writes their counterparts in its host adapter in SW); the PhaseSix-like stand-in host and fixtures (§14.1) and a first standalone host | Taflor |
| S2 | no PhaseSix imports left (at the cut: 41 import lines in 18 modules and 9 string model references, SAS2 §1.2); an import contract in CI (`import-linter`) keeps the core free of host, system, plugin and extension code (§3.2) | Taflor |
| S3 | the rest of protocol v2 (§6.5): data-key policies and capabilities; `UserPrefs`; the generic schema (`Game`, `Table.game`, `TableObject.source`, `TableProp.names`, `UserPrefs`, no PhaseSix FKs) frozen as `0001_taflor_initial`, which the switch migration targets (§14.3) | Taflor |
| S4 | client registries, `ClientHost` and the extraction of base plugins (§3.5, §7.16), JSON Schemas and conformance suite, CSP in Report-Only on the table page (OD-20) | Taflor |
| S5 | the MCP on the docs layer / public API (OD-3) | Taflor |
| S7 | standalone host, accounts and invites, document store, plugin loader, management interface, docs site; split into milestones M1-M4 (§14.5) | Taflor |
| SW | **the switch**, once Taflor reaches parity with the frozen `apps.table` (every feature of SAS6 §1 through the interfaces): the PhaseSix team writes its host adapter (host, link tables, providers, system, skins, panels, MCP specifics, the OIDC provider; §12) and the pass-1 migrations (§14.3), pins a `taflor-server` release and ships the switch together with the data migration in one release with one downtime (§14.3). No replay script | PhaseSix, with Taflor |

Removing the PhaseSix FKs pulls part of S3 forward. Once `Table` and `TableObject` lose them, the
server can only send the v2 object shape (`source`, `owner`, `meta`, §6.5), so the v2 object shape,
`Game` and `Table.game` move into S1/S2. Capabilities, the data-key policy registry and `UserPrefs`
stay in S3.

S1-S5 are each gated by T24 (§7.10.3 P-6) in Taflor. The harness came along with the cut (S6).
Until Taflor runs on the stand-in host, there is no merge base to measure against: the baseline for
S1 and S2 is the existing T24 report from PhaseSix, `server/taflor_server/tools/perf/report-T24.md`
(user decision, 2026-12-05). Once Taflor runs, every step is measured against its merge base.

### 14.3 Data migration for a host with the previous table app

This is what a host that ran the previous table app (`apps.table`, frozen at the cut, §14.1) does when it switches to Taflor (§14.2 SW). PhaseSix is the first such host. In the previous app the tables `table_table` and `table_tableobject` hold foreign keys into the host's own models (the record a table belongs to, the record a token stands for, plot items), each set guarded by a check constraint. `table_tableprop` has translated name columns and a many-to-many link to a host model. The other models have no such keys and keep their data as it is. Media under `table/<table_id>/` and `table_props/` stay where they are.

**One release, one downtime** for the whole migration (OD-11): the data migration and the switch (§14.2 SW) ship together. The cut (S6) only moved history, so the host's database stays on the frozen previous app until the switch. Inside the downtime the migrations run in two passes, because the data migration still runs as migrations of the previous app and the switch then replaces that app.

*Pass 1* runs with the pass-1 image: the host's last image on the frozen previous app, plus one migration set that the host writes for the switch (the only change to the previous app after the cut that is not a bug fix), plus the models and migrations of the host's adapter app (its host code imports `taflor_server` and is not loaded in this pass). The set MUST bring the schema to exactly Taflor's frozen `0001_taflor_initial` (S3, agreed with the adapter interfaces, §14.1). Its steps:

- **P1-a** Create `table_game` exactly as in `0001_taflor_initial` (columns, lengths, constraint and index names) and the host's link tables. Add `Table.game` (nullable), `TableObject.source` (null) and `TableProp.names`.
- **P1-b** One `Game` per host record that owns tables (for example a campaign or a master plot), linked in the host's link table, with `settings = {}`. Taflor builds the plugin lock from the host's preset (§2.5).
- **P1-c** `Table.game` from the old foreign keys, through the host's links.
- **P1-d** One host link per object that has any of the old foreign keys, and `TableObject.source` from it: exactly `provider`, `kind` and `id`, all three strings (§5.4).
- **P1-e** `TableProp.names` from the translated name columns, one key per language, empty languages left out.
- **P1-f** Contract: `Table.game` NOT NULL. Drop the old foreign-key columns, their check constraints, the translated name columns and the two old preference tables (after P1-i). `kind` becomes `varchar(80)`. Add the check `table_object_source_ref` and the partial index `table_object_source`, copied verbatim from Taflor's models.
- **P1-g** Move the many-to-many link of `TableProp` to the host's app **without copying**: two state-only migrations (`SeparateDatabaseAndState` with no database operations), one per app. `table` removes the field from `TableProp`, and the host's app creates a model on the same `db_table` that depends on the `table` one. The model state MUST match the existing table exactly: the FK column names (`db_column`), the `id` column's type and the unique constraint on the pair under its existing name (read from the database, not guessed).
- **P1-h** `controlled_by`: no data change.
- **P1-i** Preferences (OD-9): create `table_userprefs` exactly as in `0001_taflor_initial`, both constraints verbatim. Then write one instance-wide row (`game` NULL) per user who has an old table or dice preferences row, with `values` keyed per plugin: `token_frame` becomes `token-frames.frame`, `ping_style` becomes `pings.style`, `color` becomes `core.color` (left out when blank, the automatic colour), `cursor_style` becomes `cursors.style`, `trail_style` becomes `trails.style`, the dice `skin` becomes `dice-skins.skin`, `effects` becomes `dice-effects.effects` and `effect_tint` becomes `dice-effects.tint`. Unknown or retired values MAY be copied as they are, since reads fall back to the defaults.

*Pass 2* runs with the switch image and changes no data. `INSTALLED_APPS` swaps the previous app for `"taflor_server"` (label `table`). The host lists the previous app's migrations (up to the cut point, those of post-cut fixes and the pass-1 set) in the setting `TABLE_ADOPTED_MIGRATIONS`. Before `migrate`, the host runs `manage.py taflor_adopt_tables`, which records `0001_taflor_initial` as applied. This is a step of the host's deployment, run through its own `manage.py`, not a command of the `taflor` CLI. The command records nothing unless every listed migration is recorded as applied, no other migration of the app `table` is apart from Taflor's own, and every table of `0001_taflor_initial` exists with exactly its columns (the same names, types and nullability, none missing and none left over). Otherwise it fails and names what is missing or different. Where `0001_taflor_initial` is already recorded, or no migration of the app `table` is (a fresh Taflor install), it does nothing. `migrate` then runs Taflor's migrations after `0001_taflor_initial` as usual. Migrations of the host's other apps that depend on the previous app's migrations are repointed by the host. Precondition, checked by a schema diff in the rehearsal, which also covers the constraints and indexes the command doesn't compare: the schema after pass 1 equals `0001_taflor_initial`.

**Taflor's initial migration.** The previous app's migrations depend on the host's own apps, so Taflor can't migrate a database of its own with them. When the host's foreign keys left the schema (S1/S2), Taflor removed those migrations (they stay in git history) and started its history with one squashed migration, `0001_taflor_initial`. It was regenerated in place until the end of S3, while no Taflor database existed outside tests, and is frozen from then on: stand-in test databases and every Taflor install apply it directly, a host's pass 1 targets it, and later schema changes are new migrations. It doesn't declare the previous app's migrations as replaced: Django counts a replacing migration as applied only where every migration it replaces is recorded, so every install that applied it directly would run it again. A database that the previous app brought to its schema adopts it with `taflor_adopt_tables` (pass 2). A post-cut fix to the previous app that changes the schema is folded into `0001_taflor_initial` if it is ported before the freeze. After the freeze it needs its own handling, agreed with the host, so that pass 2 does not apply it a second time.

The release (the switch image) reads everything through `TableHost` and the links and sends `source`/`owner`/`meta` (the current protocol, open tabs reload once).

**Runbook.** The host prepares and tests a runbook before the release and does not use a rolling deploy for it, because no process that runs the old code may write to the table models while the passes run:
- a rehearsal on a restored production dump: run both passes, time them, compare the counts (every token and table that had a link before has one after, the props keep their links) and run the schema diff against `0001_taflor_initial` and `taflor_adopt_tables`
- right before the release: a fresh backup, and a restore of it tested on another database. The rollback is that restore, written down step by step.
- stop every process that runs the old code and writes to the table models, and show a maintenance page meanwhile
- run the migrations with the pass-1 image, then with the switch image, then start the switch image and check `/healthz`. Both images are built, and the `taflor-server` release published, before the downtime starts.

Tables open in browsers reconnect afterwards.

### 14.4 Two-repo workflow after the cut

Between the cut and the switch:
- The host runs its frozen copy of the previous app and takes no `taflor-server` dependency yet.
  Each commit to that app after the cut point is reported to the Taflor team and ported (§14.1).
  A fix with a migration is added to the host's `TABLE_ADOPTED_MIGRATIONS` list (§14.3), and its
  schema change lands as §14.3 describes.
- Interface changes that touch the adapter are agreed with the host's team (§14.1).

After the switch:
- The host pins an exact `taflor-server` version in its lock file (a PyPI release with hashes, or a git tag or commit on lorebase). PhaseSix's repository lives on the same Forgejo, so the downstream job (§13.4) checks out PhaseSix main directly. The image build installs Taflor like any dependency, and `collectstatic` picks up its static files.
- Development: sibling checkouts, with the host installing the local Taflor checkout editable (`uv pip install -e` and `uv run --no-sync`, or a uv source restricted to a dev group, to be verified with uv 0.13).
- A change touching both lands table-first (backwards compatible, released by the automated release job, §13.5), then the host bumps its lock and adapts. Breaking API changes need a major release and a deprecation window (§9.4).
- The new repo's CI runs the downstream job against PhaseSix main (§13.4).
- A host that runs several processes keeps the multi-process model (§2.2), so a Redis channel layer and cache stay required there.

### 14.5 Version 1 scope and milestones

Decided with OD-27 (2026-12-05): the user took this plan as proposed; SQLite drops out of it
(OD-2).
Release names: Taflor ships 0.x releases until 1.0, the first standalone release. The cut (S6)
ships no release. PhaseSix switches (§14.2 SW) to the release that reaches parity with the frozen
`apps.table`; the teams agree its date.

Milestones after the generic core (S1-S5; S7 split):

| milestone | content | done when |
|---|---|---|
| M1 standalone host | `Game`, `Membership`, `GameAccount`, invites (§4.5); `password` and `game-account` auth; setup wizard (§2.4); Docker image, single process, PostgreSQL; CLI basics | a GM starts the image, runs the wizard, invites two players and plays a table with the base plugins |
| M2 plugins | install pipeline with all sources of §10.1, validation (§10.2), tiers (§10.4), review screen, game locks (§10.6), game-scoped content installs (§10.5); CSP enforced (§10.9); management screens dashboard, plugins, games, users, security, audit (§11.1) | a third-party T3 plugin and a T2 sheet plugin install, pin, update and roll back; the perf scenes run without CSP violations |
| M3 systems | document store and `doc.*` (§5.5, §6.6), `standard` with declarative options (OD-23), sheet protocol v1 (§7.14), the `docs` token provider (§8.4), game export and import (§11.4) | an example system with one actor type, one sheet and one roll works end to end |
| M4 extensions and docs | server extensions (§9.5), namespaced messages `relay` and `command` (§6.6, `ctx.messages`, added 2026-12-08), `oidc:<name>` (§4.2), docs site with `llms.txt` (§13.1), a new decision on npm publishing for `@taflor/testkit`, `@taflor/protocol` and perhaps `@taflor/client` (decided 2026-12-07: none from 0.8.0 on, the `@taflor` scope stays reserved, §13.4), in-process conformance runners (§13.2) | an example extension installs through the UI; the "first plugin" tutorial works as written |
| 1.0 | release | M1-M4 done; T24 shows no regression (§13.4); every conformance scenario passes |

Deferred to 1.x (the sections keep the full design; their MUSTs apply from 1.x):

| item | section | 1.0 instead |
|---|---|---|
| `query` message mode | §6.6 | `relay` and `command` |
| settings scopes `instance` and `table`, `overridable` | §7.12 | `game`, `user`, `device` |
| live deactivation with re-render | §7.4 step 5 | a page reload |
| per-table plugin switch | §10.6, OD-18 | the game's lock only |
| network Node conformance runner | §13.2 | the in-process Python and JS runners |
| backup and restore of `/data` in the UI | §11.1 | the CLI |
| daily update check | §10.7 | the on-demand check |
| signatures | §10.3, OD-16 | hashes and catalogues |
| hook filters (`object_patch`, `state_for`, `roll_result`) | §9.3 | listeners as signals, provider slots |
| `roll_logs` and `doc_types` registries | §9.3 | the host's `roll_log`, the system plugins' declarative schemas and steps |
| Django static files of server extensions | §9.5 | the extension's plugin carries its client side |
| RP-initiated logout at an OIDC provider | §4.2 | logout ends the Taflor session |
| self-registration with e-mail activation | §4.2 | accounts from the admin and from invites |
| personal access tokens and the standalone MCP endpoint | §4.4, §12.3 | session auth, a host's own MCP |
| the docs shipped with an instance for local reading | §13.1 | the public docs |
| Firefox smoke on every push | §13.4 | Firefox nightly |
| T24 in CI | §13.4 | by hand on the reference machine, one gate per release |
| plugin check image and `taflor plugin check` | §13.4 | the testkit and the manifest schemas |

GM content installs (OD-17) stay in 1.0 as recommended. Their game-scoped storage is the part of
M2 that can move to 1.1 first if M2 runs late, without changing any interface.

---

## 15. Decisions

One list for both halves: the server half's OD-1 to OD-13, the client half's C1-C10 and SAS7's six
decisions (which are the same as C1-C6), plus what merging turned up. All were decided on
2026-12-05: the user decided the items only the user can make, four of them differently from the
recommendation (OD-2, OD-10, OD-11, OD-13); the team took the recommendation for all others. Later
the user overrode OD-24 (Python 3.14 floor) and simplified OD-11 to one migration release. In the
handoff from the PhaseSix team (2026-12-05) the user changed the migration order of OD-1 to "cut
early"; OD-9, OD-12 and OD-20 follow from it. §0-§14 follow the decisions; "affects" names the
sections each one shaped. The "recommendation" column is kept as the record of what was proposed.
OD-28 to OD-38 are the decisions of the plan to 1.0 (2026-12-08), taken from the gap analyses of
M4 and of the 1.0 gates. OD-39 to OD-44 come from the registry plan (2026-12-11).

| id | question | options | recommendation | affects | decides |
|---|---|---|---|---|---|
| OD-1 | Relation to PhaseSix after the split | (a) PhaseSix runs Taflor as a dependency, PhaseSix as host + system + skins + OIDC provider; (b) PhaseSix keeps `apps.table` as a fork | **(a)**, seams first inside PhaseSix without a freeze (S1-S5), one short freeze for the cut (S6, 2-4 working days in a quiet week). Every fix reaches both products; PhaseSix exercises the interfaces daily (SAS6, slides p. 2) | §1 G1, §3.1, §12, §14 | **Decided 2026-12-05 (user): (a) dependency, as recommended; the freeze sizing of S6 was dropped later (§14.2). Order changed 2026-12-05 (user, handoff from the PhaseSix team): cut early, build in Taflor. The cut (S6) comes first, on a fresh clone with `git filter-repo` (history kept), the cut point recorded in the repository; PhaseSix's `apps.table` is then frozen for features (bug fixes only, each ported to Taflor); the generic core (S1-S4), the docs layer (S5) and M1-M4 are built in Taflor against a PhaseSix-like stand-in host; the PhaseSix team writes its host adapter and ships the switch with the data migration in one release with one downtime (§14.1-§14.3)** |
| OD-2 | Database in standalone mode | (a) PostgreSQL only, as PhaseSix today; (b) also SQLite for single-process self-hosting | **(b) only with conditions**: PostgreSQL stays the reference; SQLite only single-process, behind the lock interface (§5.7), `IMMEDIATE` transactions and its own CI job; without that job, (a). PhaseSix keeps its PostgreSQL-only rule | §2.2, §2.3, §5.7, §13.4 | **Decided 2026-12-05 (user): (a) PostgreSQL only, permanently (differs from the recommendation)** |
| OD-3 | Where the MCP lives | (a) stays in PhaseSix, the core exposes ~100 API names; (b) `taflor_server.docs` in the new project (tables and objects as documents, doc-kind registry, optional MCP endpoint), mounted by PhaseSix | **(b)**: a smaller stable API, and the standalone product gets an MCP (slides p. 12) | §9.3, §9.4, §12.3, §14.2 S5 | **Decided 2026-12-05 (user): (b) MCP in Taflor, as recommended** |
| OD-4 | Licence | (a) GPL-3.0 for everything, as today; (b) GPL-3.0-or-later server + MPL-2.0 (or LGPL-3.0) client, protocol schemas and testkit; (c) GPL with a plugin exception | **(b)**: client plugins may use any licence; server extensions import the server and stay GPL-compatible. No legal review was done. `git log` shows one author for `apps/table` (645 commits, two spellings of the user's name), so relicensing that code needs no third-party consent; contributions after the split need a DCO or CLA choice | §3.1, §7, §9, §10 | **Decided 2026-12-05 (user): (b) GPL-3.0-or-later server + MPL-2.0 client/schemas/testkit, as recommended** |
| OD-5 | Accounts that are not site users (R1) | per **game** (scoped Django users, §4.1) vs. per **table** as R1 literally says; and scoped Django users vs. a separate principal type | **per game, as scoped Django users**: a game holds the group's tables, so one account serves them all; no FK, group or presence changes (SAS2 §2c). Merge note: R1 says "per-table", the halves say "game account" | §1 G7, §4.1, §4.5, §11.1 | **Decided 2026-12-05 (user): per game, scoped Django users, as recommended; R1 reworded** |
| OD-6 | Document schema migrations | declarative JSON steps only; also JS steps run on the server; client-side migration on load | **declarative steps on the server** in v1 (SAS3 L-C6); revisit JS steps with OD-7 | §5.5, §8.2, §10.6 | **Decided 2026-12-05 (team, recommendation)** |
| OD-7 | System JS on the server (derived values, rules) | no; QuickJS/WASM sandbox; Node sidecar | **no in v1** (§1 N6): declarative dice specs, declared derived values, Python dice systems as server extensions | §1 N6, §3.3, §8.2, §8.5 | **Decided 2026-12-05 (team, recommendation)** |
| OD-8 | Prop library | DB model (`TableProp`, admin) vs. prop packs as `content` plugins | **content plugins** for the core; uploaded props as documents; PhaseSix keeps its editorial library behind its host | §5, §7.6 `props`, §12.2 | **Decided 2026-12-05 (team, recommendation)** |
| OD-9 | User preferences | fixed-column models vs. generic namespaced `UserPrefs` | **generic `UserPrefs`**; PhaseSix's two preference models migrate in S3 | §5.1, §7.12, §14.2 | **Decided 2026-12-05 (team, recommendation); with cut early (OD-1) `UserPrefs` is built in S3 and the two models are copied into it in pass 1 of the switch migration (§14.3)** |
| OD-10 | OIDC issuer and client registration on PhaseSix | one issuer for all of PhaseSix's sites or one per site; static clients vs. dynamic registration | **one issuer for all sites**, static public PKCE clients created by instance admins; dynamic registration later | §4.2, §12.4 | **Decided 2026-12-05 (user): one issuer for all of PhaseSix's sites, but self-service client registration by logged-in users (differs: no admin-only clients)** |
| OD-11 | Downtime for the data migration | strict expand/contract (R1-R4, four releases) vs. R3+R4 merged with a short downtime | **strict expand/contract**: it costs releases, not work | §14.3 | **Decided 2026-12-05 (user): short downtime allowed, R3+R4 merged (differs from the recommendation); now release D3, the cut is D4 (§14.3); later: the whole migration, cut included, is one release with one downtime (§14.3); with cut early (OD-1) that one release is the switch (§14.2 SW), and the cut ships no release** |
| OD-12 | When protocol v2 ships | inside PhaseSix before the cut (S3) vs. in the new project after it | **before the cut**, so the cut moves code without changing behaviour | §6.2, §14.2 | **Decided 2026-12-05 (team, recommendation); superseded the same day by cut early (OD-1): protocol v2 is built in Taflor (S3) and reaches PhaseSix with the switch (open tabs reload once, §14.3)** |
| OD-13 | Where the repository is hosted | Forgejo (lorebase) vs. GitHub | open; CI YAML changes little, but public plugin authors and PyPI/npm publishing favour a public forge | §3.1, §13.4, §14.4 | **Decided 2026-12-05 (user): Forgejo (lorebase)** |
| OD-14 | Product name | shortlist in the naming investigation SAS4 (~115 names checked: domains, npm/PyPI, USPTO, TMview) | top 3 there: **Taflor** (top pick: Old Swedish "boards, tablets", all domains and packages free, no live mark), **Tablorum** (strong second; a French class-9 mark TABLOLUM is one letter away, needs a lawyer's look), **Tablaris** (EU/DE marks not checked yet). R10: the spec moves to the new repo once the name is chosen | everywhere the former `<name>` placeholder appeared | **Decided 2026-12-05: Taflor** (user) |
| OD-15 | Origin of iframe-tier (T2) frames (C1, SAS7 1) | (a) require a separate frames origin; (b) accept the opaque-origin sandbox on the same host | **(b)** for single-domain standalone installs, **(a)** required by the `hosted` preset. Unchanged by the review; in both options T2 frames never get `allow-same-origin` (§7.14), so a separate origin is defence in depth. Where a host shares session cookies across subdomains, a separate frames origin MUST be another site (§10.8, §12.5) | §7.14, §10.8, §10.10, §12.5 | **Decided 2026-12-05 (team, recommendation)** |
| OD-16 | Signatures on catalogue entries (C2, SAS7 2) | hashes only in v1; Sigstore or minisign later | **hashes + catalogue in v1**, a reserved `signatures` field in the catalogue schema | §10.1-10.3 | **Decided 2026-12-05 (team, recommendation)** |
| OD-17 | GMs installing content packs (C3, SAS7 3) | admin only; GMs, game-scoped | **GMs, game-scoped, on by default**, per-game quota, one switch turns it off (matches §8.6). Recommendation kept, with the restrictions the review required (M6): T0 only (T1 only where `gm_may_install` includes `skin`), so no CSS, no `styles`, no `csp`, no code; own storage, URL and immutability namespace per game; served to members only (§10.5) | §8.6, §10.4, §10.5, §10.10, §14.5 | **Decided 2026-12-05 (team, recommendation)** |
| OD-18 | Per-table plugin switch on top of the game's lock (C4, SAS7 4) | game only; a table may disable | **a table may disable, never add**: the game stays the unit of compatibility | §6.4, §10.6 | **Decided 2026-12-05 (team, recommendation)** |
| OD-19 | Server extensions in Docker (C5, SAS7 5) | lock + volume installed at start (UI-driven); derived images only | **both**: lock + volume for standalone, derived images for hosts | §2.6, §9.5, §10.5, §10.7 | **Decided 2026-12-05 (team, recommendation)** |
| OD-20 | CSP rollout in PhaseSix before the extraction (C6, SAS7 6) | yes; no | **yes**, Report-Only on the table pages as a "seams first" step (S4) | §10.9, §14.2 | **Decided 2026-12-05 (user): yes, Report-Only on the table pages first, as recommended; with cut early (OD-1) Report-Only starts on Taflor's table page in S4 and reaches PhaseSix with the switch** |
| OD-21 | Management UI stack (C7) | Django templates + htmx; the table client; a SPA | **Django templates + htmx** (§11.2) | §11.2, §11.3 | **Decided 2026-12-05 (team, recommendation)** |
| OD-22 | Bare ids of base plugins (C9) | keep bare; migrate to `<plugin>:<id>` | **keep bare** for bundled base plugins (no data migration); namespaced for everything else | §3.6, §7.6, §7.11 | **Decided 2026-12-05 (team, recommendation). Reversed 2026-12-06 by N1 (user):** no legacy exceptions. Bare means core, every plugin's ids and kinds are `<plugin>:<name>`, and migration `0003_plugin_ids` renames what is stored (§6.2). The same holds for the mount entries and tools a plugin registers (§7.8, §7.9) |
| OD-23 | What the core `standard` system covers (C10) | sums only; sums plus declarative options (explode, success threshold) | **the options**, so many systems need no code | §7.16 #7, §8.1, §8.5 | **Decided 2026-12-05 (team, recommendation)** |
| OD-24 | Python and Django floor | (a) PhaseSix's versions only (Python 3.14, Django 6.1); (b) Django 6.1 with the oldest Python it supports (3.12, to verify for 6.1); (c) Django 5.2 LTS. Cost of a floor below 3.14 ((b), (c)): the table code is written and tested on 3.14 only; ruff targets py313 on purpose. Whether any of it relies on 3.14's lazy annotations (PEP 649, unquoted forward references that fail on 3.12) was a risk to check. **Static check done** (2026-12-05): `ruff check --target-version py312 --select F821` passes on `apps/table`, and no 3.13/3.14-only syntax or stdlib APIs are used. **Still pending:** a test run of `apps/table` on Python 3.12, which shows runtime and dependency differences. A lower floor needs ruff `target-version = "py312"` and a 3.12 CI job on the table code from the cut (S6) on, not only in the new repo | **(b)**, if the check finds the cost small, then raise the Django floor to the 6.2 LTS once it ships and stay on LTS floors. PhaseSix keeps running its own newer versions; standalone users on Debian/Ubuntu Python 3.12 can still `pip install`. CI tests the floor and the latest (§13.4). If the check finds much 3.14-only code, (a) costs nothing and only shuts out older system Pythons (the Docker image is unaffected) | §2.6, §13.4, §14.4 | **Decided 2026-12-05 (user, overrides the team): (a) Python 3.14 floor**, no py312 target, no 3.12 CI job |
| OD-25 | ASGI server of the standalone image | hypercorn; daphne; uvicorn | **hypercorn**, which the table app already ran in production, so that experience carries over; daphne stays for `runserver` in development | §2.2, §2.6 | **Decided 2026-12-05 (team, recommendation)** |
| OD-26 | OIDC relying-party library | mozilla-django-oidc (one provider per settings); authlib (several providers, own Django views, no own crypto); django-allauth generic OpenID Connect (several providers, account connect built in, but its own account, sign-up and e-mail flows overlap with `password`, `game-account` and invites) | **authlib**: several `oidc:<name>` from config and the explicit "connect account" step (§4.2) fit in a few views. Revisit allauth if self-registration and e-mail flows grow | §4.2, §12.4 | **Decided 2026-12-05 (team, recommendation)** |
| OD-27 | Version 1 scope and milestones | the proposal of §14.5; another cut | **§14.5** (M1-M4, the 1.x list) | §14.2 S7, §14.5 | **Decided 2026-12-05 (user): take the §14.5 proposal (SQLite drops out per OD-2)** |
| OD-28 | Which §9.3 registries ship in 1.0 (D1) | all of them or a core set | **a core set**: `messages`, `object_kinds`, `data_policies`, `capabilities`, `object_shape`, the token and library providers, `dice_systems`, `auth_methods`, `urls`, `doc_kinds`, listeners as signals. Filters, `roll_logs` and `doc_types` in 1.x | §9.3, §14.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-29 | Namespaced messages in 1.0 (D2) | `relay` and `command` in 1.0 or all modes in 1.x | **in 1.0**, `query` stays 1.x: `command` makes an extension useful to its plugin | §6.6, §7.5, §14.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-30 | How the standalone image installs extensions at run time (D3) | uv in the image or wheels by upload only or derived images only | **uv in the image**, dependencies as wheels only, the extension built with `uv build` from git or a path. Derived images stay the way for hosts | §9.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-31 | How the management interface restarts the server (D4) | exit and rely on the restart policy or `taflor serve` supervises hypercorn or the operator restarts | **`taflor serve` supervises**, and the banner asks the operator where that doesn't reach (several replicas) | §9.5, §10.7 | **Decided 2026-12-08 (user): as recommended** |
| OD-32 | Django static files of extensions in 1.0 (D5) | yes or no | **no**: the client side is a plugin. 1.x | §9.5, §14.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-33 | Who may get an account on a first OIDC login (D6) | nobody but invites or a per-provider switch or anyone the provider knows | **a per-provider switch, default off**, and an invite always admits | §4.2 | **Decided 2026-12-08 (user): as recommended** |
| OD-34 | Conventions for M4 (D7-D10) | the gap analysis's defaults or other conventions | **the defaults**, all four taken: D7 `api.API_VERSION` `"1.0.0"`, separate from the client's. D8 OIDC providers on the Users and auth screen with a `taflor.toml` lock, secrets only from env or the file. D9 logout ends the Taflor session only. D10 `[extensions] ui_install`, off in the `hosted` preset | §4.2, §9.4, §9.5 | **Decided 2026-12-08 (team, conventional defaults, the user did not object)** |
| OD-35 | Self-registration and personal access tokens (§4.2, §4.4) | in 1.0 or 1.x | **1.x**, the tokens together with the standalone MCP endpoint | §4.2, §4.4, §12.3, §14.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-36 | Conformance for 1.0 (Q1, Q2) | every multi-client test as a scenario or a set per capability | **about 50 to 60 scenarios**, and a scenario passes in every runner whose target claims its capability | §13.2 | **Decided 2026-12-08 (user, Q1, team default, Q2)** |
| OD-37 | CI and T24 for 1.0 (Q3, Q4) | every §13.4 row or a set | **the set of §13.4**, Firefox on every push, T24 in CI, the plugin check image and downstream in 1.x. T24 on the release candidate against 0.12.2 and 0.10.0 | §13.4, §14.5 | **Decided 2026-12-08 (user): as recommended** |
| OD-38 | Docs as built (Q5-Q7) | §13.1 as written or §13.1 to what was built | **to what was built**: four parts by reader, hand-written API reference with drift checks, local docs in 1.x. 1.0 is shown by a manual acceptance run on the release candidate plus the Chromium smoke | §13.1, §14.5 | **Decided 2026-12-08 (team, conventional defaults, the user did not object)** |
| OD-39 | A registry of plugins, systems and server extensions (§10.12) | none; a list of links; a signed index with mirrored files | **a signed index with mirrored files**: one TOML file per listing in `taflor/registry`, CI validates, mirrors, builds and signs `index.json`, ed25519 with a shipped key and an expiry | §10.1, §10.3, §10.12 | **Decided 2026-12-11 (user). Revised 2026-12-14 (user): the registry service writes the index from its database, with no TOML files, CI or mirror, and the versions point at the authors' downloads. The index MAY be signed and isn't for now, an instance without a trusted key reads it unsigned, and the registry lists no server extensions** |
| OD-40 | How plugins get listed | pull requests only; a form | **a form on taflor.org** with a review queue, whose Accept commits to the registry repository. Pull requests stay possible | §10.12 | **Decided 2026-12-11 (user). Revised 2026-12-14 (user): the form is the only way in, and an Accept writes to the service's database** |
| OD-41 | Who reviews new versions | every version by hand; none; by risk | **by risk**: T0-T2 versions of a listed plugin go live after the automatic checks, T3 versions and every server extension version wait for a manual Accept | §10.12 | **Decided 2026-12-11 (user). Revised 2026-12-14 (user): every version waits for a maintainer's Accept, and the registry polls nothing** |
| OD-42 | Where Taflor's own plugins live | one repository each; one monorepo | **one monorepo** `taflor/plugins`, tags `<id>@<version>`, one archive per tag | §10.12 | **Decided 2026-12-11 (user)** |
| OD-43 | Server extensions in the registry | plugins only; extensions too | **extensions too**: a version is a mirrored wheel plus sha256, installed with `pip --require-hashes`. The dependency list is reviewed, the dependencies are not | §9.5, §10.12 | **Decided 2026-12-11 (user). Revised 2026-12-14 (user): no server extensions in the registry until an author asks for it** |
| OD-44 | What an instance does with an installed version the index blocks | warn; switch it off | **warn**, refuse installs and new enables, never switch off by itself (§10.12) | §10.12 | **Decided 2026-12-11 (user): a block carries a `reasonType`. For `malware` the instance switches the version off in every game at once, keeps it installed with its data, refuses to switch it on again and tells the admin on the dashboard, the plugin list and in the audit log. For `license`, `broken` and `other` it warns and refuses new installs and enables. Revised 2026-12-14 (user): no switch-off, a `malware` block warns and refuses like the others** |

Settled while merging (both halves agreed, no decision left):
- Plugin object kind ids on the wire are `<plugin>:<name>` with an open `kind` string (client C8; §5.2 and §7.7 both require it).
- The manifest file is `table-plugin.json` (§7.3). The server half had left the name to §7; no conflict.
- Two performance budgets coexist on purpose: the CI budget of §13.4 (0.5 ms per frame on the reference scene) and the runtime warning of §7.10.3 P-2 (2 ms per frame on the user's device).

---

## Appendix A. Sources

The spec was built from these internal documents. They are not part of this repository, and the
labels in the rationale lines refer to them.

| source | content |
|---|---|
| the November 2026 evaluation | slides and PDF that started the project (the original STANDALONE-TABLE.MD is lost) |
| SAS1 | client inventory, seams, plugin surface (`ctx`, manifest, registries, sheet protocol, base plugins) |
| SAS2 | server inventory, auth today, generic storage, server extensions, `TableHost` |
| SAS3 | prior art: Foundry VTT, Owlbear Rodeo, Fantasy Grounds Unity, Roll20, TaleSpire, Alchemy, with lessons L-C1-L-C15 and L-A1-L-A9 |
| SAS4 | product name shortlist with domain, package and trademark checks |
| SAS5 | tests today, conformance suite, documentation, CI |
| SAS6 | PhaseSix features through the interfaces, data migration, two-repo workflow, freeze |
| SAS7 | plugin loading, install sources, trust tiers, setup modes, management interface |
| client and server drafts | the two halves merged into this document (2026-12-05) |
| SAS10, SAS11 | reviews of this spec |

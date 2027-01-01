// @ts-check
import { GMINFO_KIND } from "./objects/kindIds.js";

/**
 * Shared JSDoc types of the table client, plus the one runtime constant they describe (`LAYERS`).
 */

/**
 * @typedef {"image" | "map" | "token" | "note" | "prop" | string} ObjectKind  a core kind, or a plugin's `<plugin>:<name>` (`objects/kindIds.js`)
 * @typedef {"map" | "objects" | "tokens"} Layer
 */

/**
 * What happened to a die, sent with its upsert (`die.set`, `die.roll`, a rolling toss); `value` is
 * what it shows.
 * @typedef {{action: "set" | "roll", value: number}} DieAction
 */

/**
 * The hint that makes an `object.update` a toss of a die or 3D object (README, "Tossing"): `ms`
 * (a whole number, 0 to 1500) is how long the clients let it fly, `roll: true` rolls a die on the
 * way. The patch then holds only `x`, `y` and `rotation`. The upsert carries `{ms}` back.
 * @typedef {{ms: number, roll?: true}} Fling
 */

/**
 * The serialized table object, exactly as the server sends it.
 * @typedef {Object} ObjectData
 * @property {string} id
 * @property {ObjectKind} kind
 * @property {string} name
 * @property {number} x
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation  degrees, around the object's centre
 * @property {number} z
 * @property {Layer} layer
 * @property {boolean} hidden
 * @property {boolean} locked
 * @property {string | null} url
 * @property {number | null} [created_by_id]  a marker's creator (whose colour it shows when it keeps none)
 * @property {number[]} controlled_by
 * @property {SourceRef | null} [source]  what a token stands for (a character, pet, vehicle or foe of
 *   the host); read it through `objectSource.js`
 * @property {ObjectOwner | null} [owner]  who owns the token through its source and whose frame it wears
 * @property {Record<string, any>} data
 * @property {string} [html]  notes: `data.text` as the server renders it (Markdown, cleaned); clients never send it
 * @property {FogWire | null} [fog]  map-layer objects: the explored part of their fog of war (server-owned, see
 *   `objects/fog.js`), null while nothing is explored
 * @property {boolean} [fogged]  the object lies in unexplored fog; only the GM receives such objects
 * @property {boolean} [unfit]  its plugin kind refused its data or layer after the plugin's version in
 *   the game changed (SPEC §7.7): shown as a fallback object, without its plugin's parts
 * @property {Record<string, any>} [meta]  read-only, by extension: the host's part is `meta[host_id]`
 */

/**
 * A token source provider's reference (SPEC §5.4): `provider` names the provider, `kind` and `id`
 * (a string) are the provider's.
 * @typedef {{provider: string, kind: string, id: string}} SourceRef
 */

/**
 * The users who own a token through its source (they control it, and players among them open its
 * sheet), and the user whose token frame it wears (SPEC §6.5).
 * @typedef {{user_ids: number[], frame_user_id: number | null}} ObjectOwner
 */

/**
 * What an upload brings besides the file: the object's name, and the library and kind that keep
 * it in the same step (SPEC §6.9). `hidden` (since 1.14): the object is hidden from players from
 * the start, so they never get it or its file's URL.
 * @typedef {{name?: string, keep?: {library: string, kind: string} | null, hidden?: boolean}} UploadOptions
 */

/**
 * A battlemap's explored area as the server sends it: a `cols × rows` bitmask, zlib-compressed and
 * base64-encoded (`objects/fog.js`).
 * @typedef {{cols: number, rows: number, explored: string}} FogWire
 */

/**
 * A partial object change as sent in `object.update` / `object.preview`.
 * @typedef {Partial<Omit<ObjectData, "id" | "kind" | "url">>} ObjectPatch
 */

/**
 * @typedef {Object} Transform
 * @property {number} x
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation
 */

/**
 * @typedef {Object} Me
 * @property {number | null} user_id
 * @property {boolean} is_gm
 * @property {"gm" | "player" | "viewer" | "preview"} [role]  "viewer": sees what players see,
 *   changes nothing; "preview": sees everything, changes nothing (access.js)
 * @property {string} [presence_key]  this socket's `Person.key` in the presence list
 */

/**
 * Someone at the table right now (`presence.py`): a user with all their sockets, or one
 * visitor without an account (`user_id` and `name` null).
 * @typedef {Object} Person
 * @property {string} key  stable per user ("u12"), random per visitor
 * @property {number | null} user_id
 * @property {string | null} name
 * @property {"gm" | "player" | "viewer"} role
 * @property {string | null} color  a viewer's chosen colour, if any; the GM's and the players' is in the `looks`
 * @property {number | null} rtt  best round trip time in ms, null until measured
 * @property {number} count  their open sockets (tabs)
 */

/**
 * Who the page is for (`identity.me` of the page config): a viewer gets the read-only table, a
 * preview the read-only table with all of its content, "denied" only the access dialog. `userId`
 * is null for anonymous visitors. `locked`: the table opens locked for this user (the GM of a
 * master plot's table, see MasterLock.js), from the page load on.
 * @typedef {{userId: number | null, role: "gm" | "player" | "viewer" | "preview" | "denied",
 *   name: string, locked?: boolean}} ConfigMe
 */

/**
 * The table (`state.table`, `table.updated`; SPEC §6.4, `common.json#/$defs/table`): its name,
 * its core settings and what plugins keep on it. Whether it is a master plot's table is no field:
 * the state's capabilities lack `players` then (`ObjectStore.isMaster`).
 * @typedef {Object} TableInfo
 * @property {number | string} id
 * @property {string} name
 * @property {TableSettings} settings
 * @property {Record<string, Record<string, any>>} ext  per plugin id, what the plugin keeps on the
 *   table (`table.ext`)
 */

/**
 * The table's core settings, complete (`common.json#/$defs/tableSettings`).
 * @typedef {Object} TableSettings
 * @property {string} background_color  the table cloth's colour, `#rrggbb` (may be empty)
 * @property {string | null} [cloth_image_url]  the table cloth's image; read-only, uploaded over
 *   HTTP (`FilesProvider.setCloth`)
 * @property {import("./clothPatterns.js").PatternSettings} [pattern]  the cloth's pattern; with the
 *   key "image" the cloth image is repeated as the pattern, else it fills the screen behind it
 * @property {import("./objects/grid.js").GridDefaults} [grid_defaults]  for new battlemaps
 * @property {StartView | null} [start_view]  where the camera starts; null shows everything
 * @property {TableEffectSetting} [effect]  the animated effect over the table
 * @property {import("./permissions.js").PlayerPermissions} [player_permissions]  what players may
 *   create and change (see permissions.js)
 * @property {boolean} [cursors]  whether everyone's ghost cursors are shared (on unless the GM
 *   switched them off)
 * @property {string[]} [unset]  the settings the table never set (`"pattern.<key>"`, since 0.7.0):
 *   the page's skin may fill them in (`tablePattern`); without it every value counts as chosen
 */

/**
 * The table's animated effect (TableEffects.js): which one, below the objects or above
 * everything, and how strong (0.1–1).
 * @typedef {{kind: string, layer: "below" | "above", intensity: number}} TableEffectSetting
 */

/**
 * The view a table opens with: the world point in the middle of the viewport and the zoom.
 * @typedef {{x: number, y: number, scale: number}} StartView
 */

/**
 * A view a user saved for themselves (`state.saved_views`, `saved_views.updated`): a start view
 * with the client's id (1–32 of [0-9A-Za-z_-], unique in the user's list) and a name (1–60
 * characters). Each user has up to 24 per table; viewers have none.
 * @typedef {{id: string, name: string, x: number, y: number, scale: number}} SavedView
 */

/**
 * A change of the table (`table.update`, GM only): its name and some of its settings. An unknown
 * key at either level refuses the whole patch (`payload.invalid`).
 * @typedef {{name?: string, settings?: TableSettingsPatch}} TablePatch
 */

/**
 * A change of the table's settings (`common.json#/$defs/tableSettingsPatch`): pattern, grid
 * defaults, effect and permissions merge key by key, the start view is replaced (null clears
 * it). The cloth image is no part of it: it is uploaded.
 * @typedef {Partial<{background_color: string,
 *   pattern: Partial<import("./clothPatterns.js").PatternSettings>,
 *   grid_defaults: Partial<import("./objects/grid.js").GridDefaults>,
 *   start_view: StartView | null, effect: Partial<TableEffectSetting>,
 *   player_permissions: Record<string, Record<string, boolean> | boolean>, cursors: boolean}>} TableSettingsPatch
 */

/**
 * Replace what a plugin keeps on the table, `table.ext[plugin]`; null removes it (GM only, the
 * plugin enabled for the game, at most 64 KiB). Everyone gets `table.updated`, the sender's copy
 * with the `request` (`Sync.setTableExt`).
 * @typedef {{type: "table.ext", plugin: string, value: Record<string, any> | null,
 *   request?: string}} TableExtRequest
 */

/**
 * Messages the server sends to the client.
 * @typedef {{type: "state", me: Me, table: TableInfo, objects: ObjectData[], server_time?: number,
 *     capabilities?: string[],
 *     showcase?: ShowcaseData | null, combat?: Combat | null, props?: Record<string, PropDef>,
 *     looks?: TableLooks, presence?: Person[], saved_views?: SavedView[],
 *     plugins?: Record<string, any>[], extensions?: Record<string, string>}
 *   | {type: "presence", people: Person[]}
 *   | {type: "presence.pong", t: number}
 *   | {type: "showcase", showcase: ShowcaseData | null}
 *   | {type: "looks", looks: TableLooks}
 *   | {type: "combat", combat: Combat | null}
 *   | {type: "object.upserted", object: ObjectData, by?: number, die?: DieAction, fling?: {ms: number}, request?: string}
 *   | {type: "object.preview", id: string, patch: ObjectPatch, by: number}
 *   | {type: "object.deleted", id: string, request?: string}
 *   | {type: "object.duplicated", request: string, ids: string[]}
 *   | {type: "object.created", request: string, id: string}
 *   | {type: "object.converted", request: string, ids: string[]}
 *   | {type: "tokens.gathered", moved: number, locked: number}
 *   | {type: "error", message: string, id?: string, code?: string}
 *   | {type: "ping", x: number, y: number, by: number, name: string, gm: boolean, style?: string}
 *   | {type: "ruler", by: number, name: string, gm: boolean, from?: {x: number, y: number},
 *       to?: {x: number, y: number}, clear?: boolean}
 *   | {type: "cursor", x: number, y: number, by: number, name: string, gm: boolean, style?: string}
 *   | {type: "cursor.leave", by: number}
 *   | {type: "view.pull", rect: Rect, by: number}
 *   | {type: "table.updated", table: TableInfo}
 *   | {type: "saved_views.updated", saved_views: SavedView[]}
 *   | {type: "message.done", request: string, reply?: unknown}
 *   | DiceRoll} ServerMessage
 */

/**
 * One die of a roll as the tray and the log show it (diceResult.js `rolledDice`): its value and
 * the faces it threw, an exploded one and its follow-ups (6 + 5 → 11).
 * @typedef {Object} RolledDie
 * @property {number} value
 * @property {number[]} chain
 * @property {number} [sides]
 */

/**
 * One face of a roll as the dice system sent it (`RollResult.dice`, SPEC §8.5): `exploded`
 * marks a face whose die rolls again, so the next face belongs to it. A log entry stored before
 * the faces were sent may name a die's `chain` instead.
 * @typedef {Object} WireDie
 * @property {number} value
 * @property {number} [sides]
 * @property {boolean} [exploded]
 * @property {number[]} [chain]
 */

/**
 * One logged roll as the dice log shows it: an entry of a roll log page (SPEC §8.5,
 * `protocol/v3/roll-log.json`), and the same fields of a live `dice.rolled`, which shares its
 * `roll_id`.
 * @typedef {Object} DiceLogEntry
 * @property {number | string} roll_id  the roll's id, any text (v2: a hex id)
 * @property {number} at  server time, ms; the log's order
 * @property {string | null} roller  who rolled as the log shows it (a token's name); null for the
 *   user themselves, or a token hidden from the reader
 * @property {SourceRef | null} [actor]
 * @property {number | null} [color_user_id]  the player whose colour the row shows; null for none
 * @property {number | null} [by_user_id]
 * @property {string | null} [pet]  the name of the pet the roll is for (browser rolls)
 * @property {string} header
 * @property {string} description
 * @property {string} roll_string
 * @property {number} modifier
 * @property {number | null} total
 * @property {string[]} [classes]  the dice system's classes of the roll
 * @property {WireDie[]} dice
 * @property {Record<string, unknown> | null} [ext]  the dice system's own data by its id
 *   (`RollResult.ext`); null for a token hidden from the reader, missing from older servers
 * @property {Record<string, string> | null} [summary]  the line under the total by language
 *   (`RollResult.summary`); missing from older servers
 * @property {true} [hidden]  GM only: the roll was for a token hidden from the players
 */

/**
 * A roll of the campaign roller, broadcast to every table of the campaign (`taflor_server`, D1):
 * its `DiceLogEntry` plus what the dice tray needs. Skin and effects are the roller's dice
 * preferences.
 * @typedef {Object} DiceRoll
 * @property {"dice.rolled"} type
 * @property {number | string} roll_id
 * @property {number} at  server time, ms
 * @property {string | null} roller
 * @property {string | null} [pet]  a pet's name, the dice log's title for a roll without a header (the server sends none)
 * @property {number | null} by_user_id
 * @property {number | null} [color_user_id]  the player whose colour the roll shows; null for none
 * @property {SourceRef | null} actor  whose roll it is: a character, or a pet (rolled as its owner's
 *   character); null for a foe's roll, or when the actor's tokens are hidden from the user
 * @property {string | null} [foe_token_id]  the foe token a foe's roll is for (rolled as the campaign)
 * @property {string} header
 * @property {string} description
 * @property {string} roll_string
 * @property {number} modifier
 * @property {number | null} total
 * @property {WireDie[]} dice  the faces drawn (`RollResult.dice`)
 * @property {string[]} [classes]  the dice system's classes of the roll as a whole (`RollResult.classes`)
 * @property {Record<string, unknown> | null} [ext]  the dice system's own data by its id
 *   (`RollResult.ext`), for its plugin's `dice.classify` and `dice.summary`; null for a token
 *   hidden from the reader
 * @property {Record<string, string> | null} [summary]  the line under the total by language
 *   (`RollResult.summary`): shown when the system's `dice.summary` provider gives none
 * @property {string} skin
 * @property {Partial<Record<"one" | "six" | "explode" | "crit" | "megacrit", string>>} effects
 * @property {"event" | "player"} [effect_tint]  the effects in the events' colours (also when
 *   missing) or in the roller's colour
 * @property {string | null} [player_color]  the roller's chosen colour (#rrggbb) for a "player"
 *   tint; null: their automatic colour, from `by_user_id`
 * @property {string} [token_id]  the token an initiative or pet roll belongs to (never a hidden one for players)
 * @property {boolean} [initiative]  an initiative roll of the combat tracker
 * @property {string} [batch]  shared by the rolls of one request; the tray sums them up in one card
 */

/**
 * The running combat (`state.combat`, `combat`), filtered per group: players never get hidden
 * tokens' combatants, and `active` is `"hidden"` while one of them has the turn.
 * @typedef {Object} Combat
 * @property {number} round  from 1
 * @property {boolean} started  the order is fixed; before that, initiative is being collected
 * @property {string | null} active  the token whose turn it is, or "hidden"
 * @property {Combatant[]} combatants  in order: by initiative once started, else in join order
 */

/**
 * @typedef {Object} Combatant
 * @property {string} token_id
 * @property {number | null} initiative  null until rolled or entered
 * @property {boolean} rolled
 */

/**
 * What the client asks of the combat (GM, or a player for the tokens they control).
 * @typedef {{type: "combat.add" | "combat.remove", token_ids: string[]}
 *   | {type: "combat.roll", token_ids: string[]} | {type: "combat.roll", who: "npcs"}
 *   | {type: "combat.set_initiative", token_id: string, value: number}
 *   | {type: "combat.activate", token_id: string}
 *   | {type: "combat.begin" | "combat.next" | "combat.prev" | "combat.end"}} CombatRequest

/**
 * A world rectangle.
 * @typedef {{x: number, y: number, width: number, height: number}} Rect
 */

/**
 * @typedef {"connecting" | "open" | "closed" | "offline" | "denied" | "outdated"} SyncStatus
 */

/**
 * A library of the host as the page config names it (SPEC §6.9): `keep` lists what it keeps the
 * table's objects as, each `objects` the object kinds it takes (any without).
 * `preselect: false`: the upload dialog starts with "Don't keep"; `battlemaps: false`: not for an
 * object of the map layer (both since 0.12.0, left out when true).
 * @typedef {{kind: string, label: string, objects?: string[], preselect?: false, battlemaps?: false}} LibraryKeepKind
 * `kept`: what the library kept of the table's objects, by object id (the GM's page config,
 * `LibraryProvider.kept`), without the field when the host doesn't say.
 * @typedef {{id: string, label: string, keep: LibraryKeepKind[],
 *   kept?: Record<string, {name: string, url: string | null}>}} LibraryInfo
 */

/**
 * An entry a library lists (SPEC §8.6): `kind` is the provider's word for it, except "folder", a
 * level that is opened with its `path`; `count` (1 to 99) how many tokens it places, which the GM
 * may change before placing them.
 * @typedef {Object} LibraryEntry
 * @property {string} id
 * @property {string} name
 * @property {string} kind
 * @property {string | null} [image_url]
 * @property {string} [path]
 * @property {number} [count]
 * @property {string} [icon]  one of the server's `LIBRARY_ICONS`, for an entry without a picture
 * @property {string} [label]  what the GM reads for its kind, in their language
 */

/**
 * Add a library entry near x/y, `hidden` from the players; `q` and `path` are those it was
 * listed under. `count` (1 to 99) places that many tokens of an entry with a `count`.
 * @typedef {{entry: string, x: number, y: number, q?: string, path?: string, hidden?: boolean, count?: number}} LibraryAddRequest
 */

/**
 * What the GM shows everyone: a token source's whole image, or an image object of the table.
 * @typedef {SourceRef | {object: string}} ShowcaseTarget
 */

/**
 * The image the GM shows everyone (`showcase.show`); the server resolves name and image.
 * @typedef {Object} ShowcaseData
 * @property {string} key  new for every showcase
 * @property {string} kind  a token source's kind ("character", "pet", "vehicle", "foe"), or "handout" or
 *   "location" from the campaign page's "Show to players"
 * @property {string} name
 * @property {string | null} image_url  the whole image, or null: a name-only card
 */

/**
 * The page config the server renders into `#table-config` (SPEC §3.5, `page-config/v1.json` in
 * `@taflor/protocol`): what `clientHost.readClientHost` builds the `ClientHost` from. A denied
 * user's page has only `table_id`, `identity` (`me`, `loginUrl`), `labels` and `debug`.
 * @typedef {Object} TableConfig
 * @property {number | string} table_id
 * @property {string} ws_url
 * @property {string} csrf_token
 * @property {boolean} [debug]  settings.DEBUG: expose the client as `#table-root.tableClient`
 * @property {Record<string, string>} [labels]  translated UI strings, see i18n.js
 * @property {string} [host_id]  the key of the host's additions in object shapes (`meta[host_id]`)
 * @property {PageIdentity} identity
 * @property {PageHost} [host]  the providers; a missing optional one hides its feature
 * @property {PluginLockEntry[]} [plugins]  the enabled plugin lock (SPEC §10.6)
 */

/**
 * @typedef {Object} PageIdentity
 * @property {ConfigMe} me
 * @property {Member[]} [members]  the table's members (empty for viewers)
 * @property {number[]} [gmIds]  the users whose role here is GM (whose markers are the GM's)
 * @property {OwnCharacter[]} [myActors]  the user's own characters, from the host
 * @property {string} [loginUrl]  where an anonymous visitor logs in, coming back here
 * @property {string} [backUrl]  the host's way back to its pages
 * @property {string} [backLabel]  the back link's text
 */

/**
 * The provider parts of the page config: URLs and initial values. `{id}` and `{provider}` are
 * placeholders.
 * @typedef {Object} PageHost
 * @property {{sourcesUrl: string, portraitUrl: string}} [tokens]  token sources (GM) and a visible
 *   token's whole image
 * @property {{url: string, providers: LibraryInfo[]}} [library]  the GM's libraries; `add/` and
 *   `keep/` follow `url` (SPEC §6.9)
 * @property {{character?: string, foe?: string, pet?: string, vehicle?: string, origins: string[]}} [sheets]
 *   sheet and panel pages (gm and players)
 * @property {{url: string}} [rolls]  the roll log, with the capability `rolls`
 * @property {Record<string, any>} [dice]  the roll field's switch, the game's real dice and how
 *   rolls are read (since 0.12.0, `diceRoller.readDiceConfig`)
 * @property {{url: string}} [props]  the table's 3D props (GM)
 * @property {{url: string, initial: TablePreferences,
 *   dice: {url: string, initial: DicePreferences}}} [prefs]  the user's preferences (GET, POST a partial update)
 * @property {{uploadUrl: string, clothUrl: string, maxUploadMb: number}} [files]  uploads and the
 *   cloth's image (GM)
 * @property {{skin: string}} [theme]  a `skins` entry; empty: the core's look
 * @property {{lang: string}} [i18n]
 * @property {{url: string}} [manage]  the game's page of the management screens (GM)
 * @property {Record<string, any>} [hints]  what empty pickers say (since 1.1.0, GM and players,
 *   `hints.readHints`)
 */

/**
 * A hint in an empty picker (`TableHost.empty_hints`): a text and links that open in a new tab.
 * @typedef {{text: string, links: {url: string, label: string}[]}} EmptyHint
 */

/**
 * The host's hints in empty pickers (since 1.1.0), as `hints.readHints` reads them: the token
 * picker's for all kinds and by kind, a library's by id and any library's, the prop picker's.
 * @typedef {{tokens: EmptyHint | null, tokenKinds: Map<string, EmptyHint>, library: EmptyHint | null,
 *   libraries: Map<string, EmptyHint>, props: EmptyHint | null}} EmptyHints
 */

/**
 * A member of the table (`TableHost.members`).
 * @typedef {{userId: number, name: string, role: "gm" | "player" | "viewer"}} Member
 */

/**
 * An entry of the plugin lock (`state.plugins`, SPEC §6.4, §10.6). In the page config it may carry
 * the manifest fields the loader needs (`manifest`), so it fetches no `table-plugin.json`. An
 * installed plugin's entry has its `scope` ("instance" or "game", §10.5) and the URL of its
 * folder (`base`, ending in "/"); a bundled plugin's has neither. An installed instance plugin
 * with frame pages has its folder on the frames route too (`frames_url`), where its manifest's
 * `sheets` are. A content plugin made for the game's system has `content`, with its title in the
 * page's language: the system's sheets may read its files (`sheets/content.js`). The game's system
 * has `documents` when its manifest has that permission: its sheets may use the other documents of
 * the system (`sheets/systemDocs.js`).
 * @typedef {{id: string, version: string, url: string | null, integrity: string | null,
 *   settings: Record<string, any>, scope?: "instance" | "game", base?: string,
 *   asset_version?: string, frames_url?: string, content?: {title: string}, documents?: boolean, manifest?: {kind: "content" | "skin" | "client" | "system",
 *   requires?: {id: string, version: string, type?: "plugin" | "server-extension"}[], contributes?: Record<string, any>,
 *   performance?: Record<string, any>[], styles?: string[],
 *   labels?: Record<string, string>, entry?: string,
 *   sheets?: {kind: string, url: string, origins?: string[]}[],
 *   messages?: {name: string, mode: "relay" | "query", to?: "all" | "gm" | "others", roles: string[],
 *     schema: string, rate?: string}[],
 *   permissions?: {name: string, reason: string}[]}}} PluginLockEntry
 */

/**
 * What the page's host offers the table (SPEC §3.5), built by `clientHost.readClientHost` (live)
 * or `clientHost.offlineClientHost` (a table without a server). Every provider but `identity`,
 * `theme`, `i18n` and `capabilities` is optional, and a missing one hides its feature; `prefs` and
 * `files` are null where there is nothing to save or upload (a denied user's page, a preview). The
 * providers have methods; the URLs behind them stay in `clientHost.js`.
 * @typedef {Object} ClientHost
 * @property {ClientIdentity} identity
 * @property {TokensProvider} [tokens]
 * @property {LibraryProvider} [library]
 * @property {SheetsProvider} [sheets]
 * @property {DocsProvider} [docs]
 * @property {RollsProvider} [rolls]
 * @property {import("./diceRolls.js").DiceConfig} [dice]  the dice log's roll field and the
 *   game's real dice (since 0.12.0), for the GM and the players of a table with dice
 * @property {PropsProvider} [props]
 * @property {PrefsProvider | null} prefs
 * @property {FilesProvider | null} files
 * @property {{skin: string}} theme
 * @property {{lang: string}} i18n
 * @property {{url: string}} [manage]  the game's page of the management screens, for the GM
 * @property {EmptyHints} [hints]  what empty pickers say, the host's (since 1.1.0); none: the
 *   core's neutral texts
 * @property {Set<string>} capabilities  the table's (`state.capabilities`, SPEC §6.4), fed by the
 *   table with every state; empty before the first
 */

/**
 * Who the user is at this table and who else is (SPEC §3.5 `identity`).
 * @typedef {{me: ConfigMe, members: Member[], gmIds: number[], myActors: OwnCharacter[],
 *   loginUrl: string | null, backUrl: string | null, backLabel: string}} ClientIdentity
 */

/**
 * What the token picker asks the provider for: a name search, one kind and that kind's filters.
 * @typedef {{q?: string, kind?: string, filters?: Record<string, string>}} SourcesQuery
 */

/**
 * A filter of a source kind (`SourceFilter`): `choices` as `[value, label]` pairs.
 * @typedef {{id: string, label: string, choices: [string, string][]}} SourceFilterInfo
 */

/**
 * A kind the token picker lists (`SourceKind`): `kind` is the picker group its entries name in
 * `group`, `group` the id of the heading that gathers several kinds.
 * @typedef {{provider: string, kind: string, label: string, group: string, filters: SourceFilterInfo[]}} SourceKindInfo
 */

/**
 * Token sources and token portraits.
 * @typedef {Object} TokensProvider
 * @property {(where?: SourcesQuery) => Promise<{kinds: SourceKindInfo[], sources: TokenSource[]}>} list
 *   what can become a token (GM only), and the kinds the provider lists them under (none offline)
 * @property {(tokenId: string) => Promise<string | null>} portrait  the whole image of a token the
 *   user sees, null without one
 */

/**
 * The host's libraries (SPEC §6.9): the GM's; a page without one has no `library`.
 * @typedef {Object} LibraryProvider
 * @property {LibraryInfo[]} providers  the libraries, with what each keeps
 * @property {(library: string, where?: {q?: string, path?: string}) => Promise<LibraryEntry[]>} browse
 *   a library's entries for a search and a folder path
 * @property {(library: string, request: LibraryAddRequest) => Promise<ObjectData[]>} add  add an
 *   entry; the server places its objects where they cover nothing, answers with them and
 *   broadcasts them
 * @property {(library: string, request: {object: string, kind: string, name: string}) =>
 *   Promise<{object: ObjectData | null, kept: {name: string, url: string | null}}>} keep
 *   keep an object of the table in a library as one of its `keep` kinds; resolves with the object
 *   as it is now and what the library kept (`keptInfo`)
 */

/**
 * The host's sheet pages, shown in the character panel's frame: a character's always, a foe's,
 * pet's and vehicle's where the host has them. Their messages come from `origins`.
 * The host's sheet pages (SPEC §7.14): the four keys (`has`, `page`, the alias of its own
 * sources, `clientHost.SHEET_ALIAS`) and its sheets by provider and kind (`kinds`).
 * @typedef {Object} SheetsProvider
 * @property {(kind: "character" | "foe" | "pet" | "vehicle") => boolean} has
 * @property {(kind: "character" | "foe" | "pet" | "vehicle", id: string | number) => string | null} page
 *   the sheet page of a character (its id) or of a foe, pet or vehicle token (the token's id)
 * @property {string[]} origins
 * @property {boolean} [v1]  the host's frames speak the sheet protocol v1 (`host.sheets.v1`)
 * @property {HostSheetKind[]} [kinds]  the host's sheets by provider and kind, looked up first
 */

/**
 * A host's sheet by provider and kind (`host.sheets.kinds`): `url` with `{id}`, the source's id
 * (`by` "source") or the token's (`by` "token").
 * @typedef {{provider: string, kind: string, url: string, by: "source" | "token"}} HostSheetKind
 */

/**
 * What the table's own screens need of documents (`host.docs`, on a table with docs).
 * @typedef {Object} DocsProvider
 * @property {CreatableType[]} creatable  the subtypes the user may create (SPEC §5.5): the "New …"
 *   entries of the Add menu
 * @property {(id: string) => Promise<DocAccess>} [access]  the GM's only: who owns a document and
 *   who may read or write it, and the game's members (`protocol/v3/doc-access.json`)
 * @property {boolean} [characters]  whether the table has the "Characters" drawer, the actors of
 *   `system` (since 1.4.0, the host's `host.docs.characters`)
 * @property {string} [system]  the game's system, with `characters`
 */

/**
 * A subtype of the game's system the user may create, with its title by language (empty
 * without one).
 * @typedef {{system: string, type: string, subtype: string, title: Record<string, string>}} CreatableType
 */

/**
 * @typedef {{id: string, owner: number | null, default_access: number,
 *   users: {user_id: number, level: number}[],
 *   members: {user_id: number, name: string, role: string}[]}} DocAccess
 */

/**
 * The roll log (capability `rolls`): its pages, newest first.
 * @typedef {Object} RollsProvider
 * @property {(cursor?: string) => Promise<import("./DiceLog.js").RollLogPage>} page  the newest
 *   page, or the one after `cursor` (`{records, cursor}`, SPEC §8.5)
 */

/**
 * @typedef {Object} PropsProvider
 * @property {() => Promise<PropDef[]>} list  the table's 3D props for the picker (GM only)
 */

/**
 * The user's preferences: the table's (`TablePreferences`) and, in `dice`, the dice's. Without
 * `save` they apply to this page and are stored nowhere (the sandbox, the demo).
 * @typedef {Object} PrefsProvider
 * @property {TablePreferences | null} initial
 * @property {() => Promise<TablePreferences>} [load]
 * @property {(change: Partial<TablePreferences> & Record<string, unknown>) => Promise<TablePreferences>} [save]
 *   a partial change; resolves with all of them
 * @property {DicePrefsProvider | null} dice
 */

/**
 * @typedef {Object} DicePrefsProvider
 * @property {DicePreferences | null} initial
 * @property {() => Promise<DicePreferences>} [load]
 * @property {(change: Record<string, unknown>) => Promise<DicePreferences>} [save]
 */

/**
 * Uploads and the cloth's image (GM, and players where they may add files).
 * @typedef {Object} FilesProvider
 * @property {number} maxUploadMb
 * @property {(file: File, x: number, y: number, options?: UploadOptions) => Promise<{object: ObjectData, notice?: string, kept?: unknown}>} upload
 *   a file as a new object; apart from it the server's `notice` (an audio file not kept) and
 *   `kept`, what the library kept
 * @property {(id: string, file: File) => Promise<ObjectData>} [replace]  a new version of the file of
 *   an image or map (GM only, since 1.10)
 * @property {(file: File | null) => Promise<TableInfo>} [setCloth]  set or (null) remove the table
 *   cloth's image (GM only)
 */

/**
 * What `SyncClient` needs of the page config: the socket's URL.
 * @typedef {Object} SyncConfig
 * @property {string} ws_url
 */

/**
 * A user's table preferences (`taflor_server.preferences`).
 * @typedef {Object} TablePreferences
 * @property {string} token_frame
 * @property {string} ping_style
 * @property {string} color  #rrggbb, blank: automatic (userColors.js)
 * @property {string} cursor_style
 * @property {string} trail_style  behind the tokens the user moves (userTrails.js)
 */

/**
 * Who chose which token frame (`preferences.table_looks`): the frame of the GM's tokens (`gm_id`:
 * whose it is, with several game masters on a master plot's table) and, by user id, the frame each
 * member chose for the tokens whose `owner.frame_user_id` they are; and the colours and the
 * movement trails the members chose, by user id (a member without an entry has the automatic
 * colour, the default trail). `frames_unset` (since 0.7.0) lists the members in `frames` who chose
 * no frame: the page's skin's default frame goes on their tokens (`TokenLooks.setSkinFrame`).
 * @typedef {{gm: string, gm_id?: number | null, frames: Record<string, string>,
 *   colors?: Record<string, string>, trails?: Record<string, string>, frames_unset?: number[]}} TableLooks
 */

/**
 * A user's dice skin and an effect name per dice event (`taflor_server.dice`).
 * @typedef {Object} DicePreferences
 * @property {string} skin
 * @property {Record<string, string>} effects
 * @property {"event" | "player"} [effect_tint]  missing: the events' colours
 */

/**
 * @typedef {Object} OwnCharacter
 * @property {number} id
 * @property {string} name
 * @property {string | null} [image_url]  cropped portrait for the "my character" badge
 * @property {string | null} [full_image_url]  whole portrait for the private viewer
 */

/**
 * @typedef {Object} Player
 * @property {number} user_id
 * @property {string} name
 */

/**
 * A campaign character, NPC, plot foe, pet or vehicle that can be placed as a token. `provider`,
 * `kind` and `id` make the token's `source` (`objectSource.sourceRef`): `kind` is the provider's
 * own (`objectSource.SOURCE_KINDS`: an NPC is a "character", a plot foe a "foe"), `group` the
 * token picker's.
 * @typedef {Object} TokenSource
 * @property {string} provider  the token source provider that lists it
 * @property {string} kind  "character", "pet", "vehicle" or "foe"
 * @property {"character" | "npc" | "pet" | "vehicle" | "plot_foe" | string} [group]  the picker group;
 *   missing: the kind
 * @property {number | string} id  the provider's id of the character, pet, vehicle or foe (every placed foe
 *   token has its own health)
 * @property {string} name
 * @property {string | null} image_url
 * @property {number | null} owner_user_id
 * @property {number} [cells]  a vehicle's cells across by its kind and catalog size (1 to 6)
 * @property {number} [cells_down]  a vehicle's cells down by its catalog size (1 to 3)
 * @property {{value: number, max: number} | null} health
 * @property {string} [detail]  a line of text the provider adds
 * @property {string} [type]  e.g. a foe's creature type
 * @property {SourceBadge[]} [badges]  the line's badges in their order (`SourceEntry.badges`, since 0.8.0)
 * @property {{expression: string, tiebreak?: number[]} | null} [initiative]  how the source rolls
 *   initiative on the pages that roll in the browser (`SourceRecord.initiative`); missing: by hand
 */

/**
 * A badge on a token picker line (`host.SourceBadge`): its text, tooltip and an optional meter of
 * `max` bars (1 to 10) with `value` filled.
 * @typedef {Object} SourceBadge
 * @property {string} label
 * @property {string} [title]
 * @property {{value: number, max: number} | null} [meter]
 */

/**
 * A 3D prop of the table's library ("3D props" in README.md): a `.glb` model or one of the client's
 * procedural meshes, `size` metres across, maybe giving light.
 * @typedef {Object} PropDef
 * @property {string} identifier
 * @property {string} name
 * @property {string | null} model_url  set iff `procedural` is null
 * @property {string | null} procedural  a `props` registry id (`props/procedural.js`), like "candle"
 * @property {string | null} preview_url
 * @property {number} size  metres, the longest horizontal extent
 * @property {PropLight | null} light
 * @property {PropCredit | null} [credit]  who made the model and under which licence
 */

/**
 * @typedef {Object} PropLight
 * @property {string} color  #rrggbb
 * @property {number} radius  metres
 * @property {number} intensity
 * @property {boolean} flicker
 */

/**
 * Every field but `license` may be empty.
 * @typedef {Object} PropCredit
 * @property {string} [author]
 * @property {string} [author_url]
 * @property {string} [source]
 * @property {string} [source_url]
 * @property {string} license
 * @property {string} [license_url]
 */


/**
 * The interface shared by SyncClient (websocket) and OfflineSync (in memory): the table's
 * transport. What the host provides (uploads, listings, libraries, preferences) is the
 * `ClientHost`'s.
 * @typedef {Object} Sync
 * @property {(options?: {held?: boolean}) => void} connect  open the connection; `held` (SyncClient
 *   only): keep what it brings until `release`
 * @property {() => void} [release]  act on what a held connection brought, in order, and from
 *   then on at once (SyncClient only)
 * @property {boolean} [held]  whether the connection is held (SyncClient only)
 * @property {(id: string, patch: ObjectPatch, fling?: Fling) => void} update  persisted change; cancels a
 *   pending preview; with `fling` a toss (all or nothing, see `Fling`)
 * @property {(id: string, patch: ObjectPatch) => void} preview  live drag feedback, throttled
 * @property {(kind: ObjectKind, props: Record<string, any>) => Promise<string | null>} create  the new
 *   object's id once it is broadcast; null if refused, queued offline or unanswered (a token of a
 *   source: `props.source`, a `SourceRef`)
 * @property {(id: string) => void} delete
 * @property {(ids: string[], x: number, y: number) => Promise<string[]>} duplicate  copy objects
 *   of this table centred on x/y; resolves with the copies' ids after they arrived (none when
 *   refused), rejects when not connected
 * @property {(ids: string[], to: "gminfo:gminfo" | "note") => Promise<string[]>} convert  notes to GM
 *   info or back, same ids; resolves with them after their upserts (none when refused), rejects
 *   when not connected
 * @property {(x: number, y: number) => void} ping  show a world position to everyone else
 * @property {(from: {x: number, y: number}, to: {x: number, y: number}) => void} ruler  show a
 *   measurement in progress to everyone else
 * @property {() => void} rulerClear  end it
 * @property {(x: number, y: number) => void} cursor  show the user's pointer (a world position) to
 *   everyone else
 * @property {() => void} cursorLeave  the pointer left the table: others drop it
 * @property {(rect: Rect, center: {x: number, y: number}) => boolean} pullView  move every
 *   player's camera to this rect, centred on `center` (GM only); false when nothing went out
 * @property {(patch: TablePatch) => void} updateTable  change the table's settings (GM only);
 *   everyone gets `table.updated`
 * @property {(plugin: string, value: Record<string, any> | null) => Promise<void>} [setTableExt]
 *   replace what a plugin keeps on the table (`table.ext`), null removes it (GM only): resolves
 *   once `table.updated` is here, rejects with the refusal (`plugins/messages.js` `MessageError`).
 *   Not queued while offline: it rejects
 * @property {(kind: ObjectKind, props: Record<string, any>) => Promise<string>} [createObject]  `create`
 *   for a plugin: resolves with the id once the object is here, rejects with the refusal
 *   (`MessageError`) and, not queued, while offline
 * @property {(id: string, patch: ObjectPatch) => Promise<void>} [updateObject]  `update`, likewise
 * @property {(id: string) => Promise<void>} [deleteObject]  `delete`, likewise
 * @property {(report: Record<string, any>) => boolean} [reportPluginError]  a `plugin.error` report;
 *   whether it went out (SyncClient only)
 * @property {(views: SavedView[]) => void} setSavedViews  replace this user's own saved views
 *   (not viewers); all of this user's sockets get `saved_views.updated` (dropped while offline)
 * @property {(target: ShowcaseTarget | null) => void} showcase
 *   show a token source's image (`showcase.show` with `source`) or an image object players see
 *   (`{object: id}`, `showcase.show` with `id`) to everyone, or hide it with null (GM only;
 *   dropped while offline)
 * @property {(request: CombatRequest) => void} combat  change the combat; everyone gets the new
 *   snapshot (dropped while offline)
 * @property {(readOnly: boolean) => void} [setReadOnly]  the table became read-only for the user,
 *   or is no longer (`Access.readOnly`): a sync that sends to a server drops everything meanwhile
 * @property {(point: {x: number, y: number}) => boolean} [gatherTokens]  live GM request to
 *   place existing character and companion tokens at a world point; absent in offline demos
 * @property {(id: string) => void} fogReset  cover a battlemap's explored area with fog again; the
 *   character tokens on it explore around them anew (GM only; dropped while offline)
 * @property {(id: string) => void} removeBattlemap  make a battlemap a plain image again: the
 *   objects layer, no grid, no fog of war; the tokens on it stay (GM only; dropped while offline)
 * @property {(id: string, action: "set" | "roll", value?: number) => boolean} [die]  set a die
 *   (`die.set`) or roll it (`die.roll`); everyone who sees it gets its upsert with the action.
 *   Live only: false when it could not be sent
 * @property {(message: Record<string, any>, options?: {request?: string, timeout?: number}) => Promise<Record<string, any>>} [request]
 *   send a message tagged with a `request` and resolve with the first message that echoes it (the
 *   answer or its `error`); rejects when it can't be sent or nothing answers (SyncClient only)
 * @property {(message: Record<string, any>) => boolean} [send]  send a message that needs no
 *   answer, live only (SyncClient only)
 * @property {(type: string, payload: unknown) => Promise<unknown>} [sendMessage]  a namespaced
 *   message `x.<id>.<name>` (SPEC §6.6): resolves with a command's reply (undefined for a relay)
 *   once the authority took it, rejects with its refusal (`plugins/messages.js` `MessageError`).
 *   Not queued while offline: it rejects
 * @property {<K extends keyof SyncEvents>(event: K, handler: (payload: SyncEvents[K]) => void) => () => void} on
 */

/**
 * @typedef {{message: ServerMessage, status: SyncStatus, queued: number, protocol: {matches: boolean, lost: boolean}}} SyncEvents
 *   `queued`: number of changes waiting for the connection after one was queued; `protocol`:
 *   whether the server speaks this JavaScript's protocol version (`protocolVersion.js`), and on
 *   a mismatch whether changes that waited for the connection are lost with it
 */

/**
 * The kinds the server keeps from players by their wire name (`models.hidden_from_players`): GM
 * info. The client treats them as the GM's alone by that name too, so they stay so without their
 * plugin (a preview's seal, OfflineSync's player view); with it their kind says `gmOnly`.
 */
export const GM_ONLY_KINDS = Object.freeze([GMINFO_KIND]);

/** The three drawing layers, bottom to top. */
export const LAYERS = /** @type {Layer[]} */ (["map", "objects", "tokens"]);

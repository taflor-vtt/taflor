// @ts-check
import { AUDIO_KIND, DIE_KIND, MARKER_KIND, MEASURE_KIND, PATH_KIND, VIDEO_KIND } from "./objects/kindIds.js";
import { IMAGE_PATTERN, patternDef, readPattern } from "./clothPatterns.js";
import { readDie } from "./diceModels.js";
import { Emitter } from "./Emitter.js";
import { roll as specRoll } from "./diceSpec.js";
import { DEFAULT_DICE_SYSTEM, rollExpression, rollFields } from "./diceSystems.js";
import { ERROR, refusal } from "./errorCodes.js";
import { t } from "./i18n.js";
import { OfflineCombat } from "./OfflineCombat.js";
import { activeFog, decodeMask, emptyMask, encodeMask, isFogged, maskSize, revealCapsule, revealRangePx, revealsFog } from "./objects/fog.js";
import { battlemapAt, carriedPatch, carryChange, keptOnGridChange, readGridDefaults, toLocal, tokensOn } from "./objects/grid.js";
// The core kinds, for carrying objects along with a battlemap (`grid.js` asks their defs).
import { kindDef } from "./objects/registry.js";
import { PATH_LIMITS } from "./objects/pathData.js";
import { GM_ONLY_KINDS } from "./types.js";
import { FOE_KINDS, isOwner, isPcSource, SOURCE_KINDS, sameSource, sourceIdOf, sourceRef } from "./objectSource.js";
import { DEFAULT_BORDER } from "./objects/token.js";
import { PERMISSION_KINDS, PERMISSION_PROPERTIES, playerMay, readPermissions } from "./permissions.js";
import { MAX_SAVED_VIEWS, MAX_VIEW_NAME } from "./SavedViewsMenu.js";
import { isEffectKind, knownEffect, readEffect } from "./TableEffects.js";
import { shortName } from "./plugins/ids.js";
import { registries } from "./plugins/registry.js";
import { DEFAULT_SKIN } from "./diceSkins.js";
import { MessageError } from "./plugins/messages.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").Fling} Fling */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./types.js").TokenSource} TokenSource */
/** @typedef {import("./errorCodes.js").Refusal} Refusal */
/**
 * What an object's upsert carries besides the object, like the server's `broadcast_upserted`:
 * who changed it, and for a toss `fling` and a roll's `die`.
 * @typedef {{by?: number, fling?: {ms: number}, die?: import("./types.js").DieAction}} UpsertExtras
 */
/** @typedef {import("./objects/fog.js").FogMask} FogMask */

const MAX_IMAGE_SIDE = 1024;
/** What flies when tossed, and what a toss may change (`protocol.FLING_KINDS`, `FLING_FIELDS`). */
const FLING_KINDS = [DIE_KIND, "prop"];
const FLING_FIELDS = ["x", "y", "rotation"];
/** The longest flight a toss names (`protocol.FLING_MAX_MS`). */
const FLING_MAX_MS = 1500;
/** The fields of an object a patch may name (`protocol.TRANSFORM_FIELDS`, `UPDATE_FIELDS`, ...). */
const TRANSFORM_FIELDS = ["x", "y", "width", "height", "rotation"];
const UPDATE_FIELDS = [...TRANSFORM_FIELDS, "z", "name", "data"];
const GM_FIELDS = [...UPDATE_FIELDS, "hidden", "locked", "layer", "controlled_by"];
/** Fields someone may send (`CREATE_FIELDS` and the toss's hint): any other is no field at all. */
/** The kinds whose name and data players change within the table's switches (`PLAYER_*_FIELDS`). */
/**
 * The data a player's new note, measure or path is checked against (`permissions.CREATE_DEFAULTS`,
 * `protocol.MEASURE_DEFAULTS` and `PATH_DEFAULTS`; test_js_clients.py compares them).
 * @type {Record<string, Record<string, unknown>>}
 */
export const CREATE_DATA_DEFAULTS = {
  note: { text: "" },
  [MEASURE_KIND]: { shape: "line", color: "#e8b04a" },
  [PATH_KIND]: { closed: false, style: "paths:solid", opacity: 1, start: "none", end: "none", label: "", label_side: "above", motion: "none", motion_speed: 1 },
};
/** A plain token's box and layer (`protocol.CREATE_DEFAULTS`; test_js_clients.py compares them). */
export const TOKEN_DEFAULTS = { layer: "tokens", width: 100, height: 100 };
const PLAYER_DATA_KINDS = [MEASURE_KIND, PATH_KIND, "note", DIE_KIND, MARKER_KIND];
/** How many objects one `object.duplicate` copies (`protocol.MAX_DUPLICATE`). */
const MAX_DUPLICATE = 50;
/** At most this many objects go in one `object.convert` (the server's `convert.MAX_CONVERT`). */
const MAX_CONVERT = 50;
/** The largest namespaced message payload, as JSON (`plugin_messages.PAYLOAD_MAX_BYTES`). */
const MESSAGE_PAYLOAD_MAX_BYTES = 64 * 1024;
/** What a plugin may keep on the table, as JSON (`table_settings.MAX_EXT_BYTES`), and its id. */
const EXT_MAX_BYTES = 64 * 1024;
const PLUGIN_ID_RE = /^[a-z0-9][a-z0-9-]{1,31}$/;
/** The server's words for a text its database can't store (`protocol.check_storable`). */
const UNSTORABLE = "texts can't contain NUL characters or broken Unicode";
/** A message's rate without one (`plugin_messages.DEFAULT_RATE`), and its ceiling a second. */
const MESSAGE_DEFAULT_RATE = "10/s";
const MESSAGE_RATE_CEILING = 50;

/**
 * An object's data after a patch, like the server's `set_fields`: `ext` one plugin at a time, null
 * removes its part.
 * @param {Record<string, any>} stored
 * @param {Record<string, any>} data
 */
function mergedData(stored, data) {
  const merged = { ...stored, ...data };
  if (data.ext) merged.ext = Object.fromEntries(Object.entries({ ...stored.ext, ...data.ext }).filter(([, value]) => value !== null));
  return merged;
}

/** @param {unknown} data  whether its `ext` maps plugin ids to their data (`protocol.clean_ext`) */
function extFits(data) {
  const ext = /** @type {any} */ (data)?.ext;
  return ext === undefined || (ext !== null && typeof ext === "object" && !Array.isArray(ext) && Object.keys(ext).every((key) => PLUGIN_ID_RE.test(key)));
}

/**
 * Whether no text and no key of a JSON value has a NUL character or half a surrogate pair.
 * @param {unknown} value
 * @returns {boolean}
 */
function storable(value) {
  if (typeof value === "string") return !/[\0\p{Surrogate}]/u.test(value);
  if (!value || typeof value !== "object") return true;
  return Object.entries(value).every(([key, item]) => storable(key) && storable(item));
}

/**
 * A namespaced message the offline table knows (SPEC §6.6), as a plugin manifest's `messages`
 * entry declares it: `mode` (`relay`; `query` is refused until 1.x), `to`, `roles` and `rate`.
 * `check(payload)` gives what is wrong with a payload, or null: the page's check of the
 * declared schema (none: every payload passes, since an offline page checks its own plugins).
 * A server extension's `command` needs a server: offline it is unregistered.
 * @typedef {{mode: "relay" | "query", to?: "all" | "gm" | "others", roles: string[], rate?: string,
 *   check?: (payload: unknown) => string | null}} OfflineMessage
 */

/** The ghost cursor's style without a user's preference (`preferences.DEFAULT_CURSOR_STYLE`). */
const CURSOR_STYLE = "arrow";

/**
 * What the offline table offers (`state.capabilities`): like the server's `DefaultHost`, every
 * capability of the catalogue but `docs` and `rolls`. A master plot's table leaves out `players`.
 */
export const OFFLINE_CAPABILITIES = Object.freeze(["core", "players", "fog", "combat", "dice", "paths", "gminfo", "presence", "cursors", "view-pull"]);
/** What a `table.update` patch may hold (`table_settings.clean_table_patch`). */
const TABLE_PATCH_KEYS = ["name", "settings"];
/** The settings a patch may change: all but the cloth image, which is uploaded. */
const SETTINGS_PATCH_KEYS = ["background_color", "pattern", "grid_defaults", "start_view", "effect", "player_permissions", "cursors"];
/** The dice effects of a user without preferences (`dice.DEFAULT_EFFECTS`). */
const DEFAULT_DICE_EFFECTS = Object.freeze({ one: "none", six: "dice-effects:glow", explode: "dice-effects:burst", crit: "dice-effects:glow", megacrit: "dice-effects:flash" });

/**
 * A message's rate as `[count, seconds]` (`plugin_messages.parse_rate`): `"<n>/s"` or
 * `"<n>/m"`, capped at the ceiling a second; the default for none or another text.
 * @param {string | undefined} text
 * @returns {[number, number]}
 */
function messageRate(text) {
  const match = /^([1-9][0-9]{0,5})\/([sm])$/.exec(text ?? MESSAGE_DEFAULT_RATE) ?? /^(\d+)\/(s)$/.exec(MESSAGE_DEFAULT_RATE);
  const count = Number(match?.[1]);
  const seconds = match?.[2] === "m" ? 60 : 1;
  return count / seconds > MESSAGE_RATE_CEILING ? [MESSAGE_RATE_CEILING, 1] : [count, seconds];
}

/**
 * A user's saved views cleaned like `saved_views.clean_saved_views`, or null if they are invalid.
 * @param {any} list
 * @returns {import("./types.js").SavedView[] | null}
 */
function readSavedViews(list) {
  if (!Array.isArray(list) || list.length > MAX_SAVED_VIEWS) return null;
  const round = (/** @type {number} */ value, /** @type {number} */ digits) => Number(value.toFixed(digits));
  const views = [];
  for (const view of list) {
    if (!view || typeof view !== "object") return null;
    const { id, x, y, scale } = view;
    const name = typeof view.name === "string" ? view.name.trim() : "";
    if (typeof id !== "string" || !/^[0-9A-Za-z_-]{1,32}$/.test(id) || !name || name.length > MAX_VIEW_NAME) return null;
    if (![x, y, scale].every(Number.isFinite) || Math.abs(x) > 1e6 || Math.abs(y) > 1e6) return null;
    if (scale < 0.1 || scale > 6) return null;
    views.push({ id, name, x: round(x, 2), y: round(y, 2), scale: round(scale, 4) });
  }
  return new Set(views.map((view) => view.id)).size === views.length ? views : null;
}

/**
 * In-memory stand-in for the server with the same interface as SyncClient. It answers like the
 * consumer would (asynchronously), so the dev harness exercises the real message flow.
 *
 * It keeps the fog of war like the server: player characters' tokens (sources of kind
 * `character`; NPCs don't count) explore the battlemaps they are placed, moved or shown on,
 * switching fog on or growing its range (in cells) explores around them, `fogReset` starts over,
 * and a player never receives objects in unexplored fog (`fogged`). Copies explore nothing. Maps
 * keep the explored fog they come with (`fog`, as the server sends it), and those that start
 * with fog on are explored as if it had just been switched on. `removeBattlemap` makes
 * a battlemap a plain image again, and what its fog hid comes out.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class OfflineSync extends Emitter {
  /**
   * @param {{table: TableInfo, me?: Me, objects?: Partial<ObjectData>[], sources?: TokenSource[],
   *   combat?: import("./OfflineCombat.js").CombatSeed | null, rollOnSite?: boolean,
   *   props?: import("./types.js").PropDef[], looks?: import("./types.js").TableLooks,
   *   capabilities?: readonly string[], name?: string | null, diceSpec?: Record<string, any> | null,
   *   diceSystem?: string, messages?: Record<string, OfflineMessage>}} options
   *   `messages`: the namespaced messages the page's plugins declare, by type (`x.<id>.<name>`);
   *   `diceSpec`: the game's declarative dice spec, whose named rolls (`@name`) `roll` rolls as
   *   the server's `SpecSystem` does; `diceSystem`: the `diceSystems` entry every other roll
   *   rolls with, initiative too (`<plugin>:<name>`; until it registers, `standard:standard`);
   *   `capabilities`: what the
   *   table offers (`OFFLINE_CAPABILITIES`, without `players` for a master plot's table); `name`:
   *   the user's name in the presence list (null: shown as a visitor; always null without a
   *   `user_id`, as the server's anonymous entries); `props`: the
   *   campaign's 3D props; `looks`: the members' token frames; `combat`: a running combat;
   *   `rollOnSite` false: initiative is entered by hand, as with `campaign.roll_on_site` off.
   *   An offline table has no library (SPEC §6.9).
   */
  constructor({
    table,
    me = { user_id: 1, is_gm: true },
    objects = [],
    sources = [],
    combat = null,
    rollOnSite = true,
    props = [],
    looks = { gm: "classic", frames: {} },
    capabilities = OFFLINE_CAPABILITIES,
    name = null,
    diceSpec = null,
    diceSystem = DEFAULT_DICE_SYSTEM,
    messages = {},
  }) {
    super();
    this.diceSpec = diceSpec;
    /** The `diceSystems` entry this page rolls with. */
    this.diceSystem = typeof diceSystem === "string" && diceSystem ? diceSystem : DEFAULT_DICE_SYSTEM;
    /** The namespaced messages, by type. @type {Record<string, OfflineMessage>} */
    this.namespaced = { ...messages };
    /** When this user sent each message type (`sendMessage`'s rate). @type {Map<string, number[]>} */
    this._messageTimes = new Map();
    this.capabilities = [...capabilities];
    // The server's table always has its settings complete and `ext` (SPEC §6.4).
    /** @type {Partial<import("./types.js").TableSettings>} */
    const settings = table.settings || {};
    table = {
      ...table,
      // Like `table_settings.table_settings`: every key, with the server's defaults.
      settings: {
        background_color: "#1b1d22",
        cloth_image_url: null,
        start_view: null,
        ...settings,
        pattern: readPattern(settings.pattern),
        // Like `table_settings.pattern_unset`: what the page says, else the keys it left out.
        unset: readUnset(settings),
        grid_defaults: readGridDefaults(settings.grid_defaults),
        effect: readEffect(settings.effect),
        player_permissions: readPermissions(settings.player_permissions),
        cursors: typeof settings.cursors === "boolean" ? settings.cursors : true,
      },
      ext: table.ext || {},
    };
    this.sources = sources;
    /** The player characters among the sources: only their tokens explore the fog. */
    const pcs = sources.filter(isPcSource).map(refOf);
    /** @type {import("./objects/fog.js").IsPc} */
    this.isPc = (source) => pcs.some((pc) => sameSource(pc, source));
    this.props = props;
    // Complete like `preferences.table_looks`: no GM known, nobody chose a colour or trail.
    this.looks = { gm_id: null, colors: {}, trails: {}, ...looks };
    this.table = table;
    // Complete like the server's `state.me`: the role, and the key of this user in the presence
    // list ("u<id>", "a<hex>" for an anonymous viewer).
    /** @type {Me & {role: NonNullable<Me["role"]>, presence_key: string}} */
    this.me = { ...me, role: me.role ?? (me.is_gm ? "gm" : "player"), presence_key: me.presence_key ?? presenceKey(me.user_id) };
    /** The user's name in the presence list; none without an account, as on the server. */
    this.name = me.user_id == null ? null : name;
    /** @type {Map<string, ObjectData>} */
    this.objects = new Map();
    for (const object of objects) {
      const full = this._complete(object);
      this.objects.set(full.id, full);
    }
    /**
     * The explored samples of each fog map, like the server's `fog_explored`.
     * @type {Map<string, FogMask>}
     */
    this.fogMasks = new Map();
    /**
     * While the explored fog the maps came with (their `fog`) is read: `connect` sends the state
     * after it. Null once it is read, and when no map came with explored fog.
     * @type {Promise<void> | null}
     */
    this._fogLoading = null;
    const explored = [...this.objects.values()].filter((map) => map.layer === "map" && map.fog);
    if (explored.length) this._fogLoading = this._loadFog(explored);
    else this._exploreAtStart();
    /** @type {import("./types.js").ShowcaseData | null} */
    this.currentShowcase = null;
    this.combatRules = new OfflineCombat({ me, objects: this.objects, sources, rollOnSite, seed: combat, diceSystem: this.diceSystem });
    /** This user's own saved views, kept in memory only. @type {import("./types.js").SavedView[]} */
    this.savedViews = [];
    /** Counters for the dev harness and checks. */
    this.stats = { previews: 0, updates: 0 };
    /** The objects this user's previews took into unexplored fog, away from the players. */
    this._previewFogged = new Set();
    /**
     * Where `_forCaller` collects the refusals of the write it runs.
     * @type {{message: string, code: string}[] | null}
     */
    this._refused = null;
    /** Whether this user's ghost cursor is shown to the others (`cursor.leave` ends it). */
    this._cursorShown = false;
  }

  /**
   * The presence list (`presence.people`): only the user is at an offline table, with one socket
   * and no latency; empty without `presence`, as the server sends it. A preview (no role of the
   * protocol) is nobody at the table.
   */
  _presence() {
    if (!this.capabilities.includes("presence") || this.me.role === "preview") return [];
    const { presence_key: key, user_id: userId, role } = this.me;
    return [{ key, user_id: userId, name: this.name, role: /** @type {"gm" | "player" | "viewer"} */ (role), color: null, rtt: null, count: 1 }];
  }

  connect() {
    this.emit("status", "offline");
    // The state waits for the explored fog the maps came with.
    if (this._fogLoading) this._fogLoading.then(() => this._sendState());
    else this._sendState();
  }

  /** The state of the table, as the server sends it on connecting. */
  _sendState() {
    this._reply({
      type: "state",
      // Same shape as the server; the in-memory "server" shares the client's clock.
      server_time: Date.now(),
      me: this.me,
      capabilities: [...this.capabilities],
      // No plugin loader and no server extensions offline, like the server until M2.
      plugins: [],
      extensions: {},
      table: this.table,
      objects: [...this.objects.values()].filter((object) => this._visible(object)).map(wireObject),
      showcase: this.currentShowcase,
      combat: this.combatRules.snapshot(),
      props: Object.fromEntries(this.props.map((def) => [def.identifier, structuredClone(def)])),
      looks: structuredClone(this.looks),
      presence: this._presence(),
      saved_views: this.me.role === "viewer" ? [] : structuredClone(this.savedViews),
    });
  }

  /**
   * Like the consumer: a fresh snapshot after every change, `error` (code `combat.manual` when
   * dice are rolled by hand) otherwise.
   * @param {import("./types.js").CombatRequest} request
   */
  combat(request) {
    if (this._notOffered("combat")) return;
    const answer = this.combatRules.handle(request);
    if (answer.error) {
      this._reply({ type: "error", ...answer.error });
      return;
    }
    for (const roll of answer.rolls || []) this._reply(roll);
    if (answer.combat !== undefined) this._reply({ type: "combat", combat: answer.combat });
    if (answer.manual) this._reply({ type: "error", ...answer.manual });
  }

  /**
   * Like the consumer, but with the picker's (cropped) image: there is no whole image offline.
   * An image object shows its own picture while players see it.
   * @param {import("./types.js").ShowcaseTarget | null} ref
   */
  showcase(ref) {
    if (this._viewerRefused()) return;
    /** @type {import("./types.js").ShowcaseData | null} */
    let showcase = null;
    if (ref && "object" in ref) {
      const image = this.objects.get(ref.object);
      if (!image || image.kind !== "image" || !image.url) {
        this._reply({ type: "error", ...refusal("unknown object", ERROR.objectUnknown) });
        return;
      }
      if (image.hidden || image.fogged) {
        this._reply({ type: "error", ...refusal("players don't see all of this image: reveal it to them first", ERROR.roleDenied) });
        return;
      }
      showcase = { key: crypto.randomUUID(), kind: "image", name: image.name, image_url: image.url };
    } else if (ref) {
      const source = this._sourceFor(ref);
      if (!source) {
        this._reply({ type: "error", ...refusal("Unknown token source") });
        return;
      }
      showcase = { key: crypto.randomUUID(), kind: source.kind, name: source.name, image_url: source.image_url };
    }
    this.currentShowcase = showcase;
    this._reply({ type: "showcase", showcase });
  }

  /**
   * Like the consumer's `roll`: through the browser's dice system (`diceSystems.js`, the
   * `standard` plugin's `NdS±M`), else the core's standard expressions as the server rolls them
   * without one (`dice.roll_expression`), with the label as the header. A player rolls
   * for a source they own, the GM for any; without `actor` the roll is the user's own. Everyone
   * gets `dice.rolled` (here: this client), in the default dice look (the sandbox puts in the
   * visitor's). The server's throttle (`DIE_LIMIT`) is not mirrored: there is no one else here.
   * @param {{expression: string, label?: string, actor?: import("./types.js").SourceRef}} request
   */
  roll({ expression, label = "", actor }) {
    if (this._notOffered("dice")) return;
    /** @type {string | null} */
    let name = null;
    if (actor !== undefined) {
      const source = this._sourceFor(actor);
      if (!this.me.is_gm && (!source || source.owner_user_id !== this.me.user_id)) {
        this._reply({ type: "error", ...refusal("you may not roll for this character", ERROR.roleDenied) });
        return;
      }
      if (!source) {
        this._reply({ type: "error", ...refusal("unknown token source") });
        return;
      }
      name = source.name;
    }
    // A named roll of the game's spec as the server's SpecSystem rolls it; the rest by the
    // browser's dice system.
    const named = typeof expression === "string" && expression.trim().startsWith("@") && this.diceSpec;
    const result = typeof expression !== "string" ? null : named ? specRoll(this.diceSpec ?? {}, expression) : rollExpression(expression, Math.random, {}, this.diceSystem);
    if (!result) {
      this._reply({ type: "error", ...refusal("this cannot be rolled") });
      return;
    }
    const userId = this.me.user_id;
    this._reply({
      type: "dice.rolled",
      roll_id: crypto.randomUUID().replaceAll("-", ""),
      at: Date.now(),
      roller: name,
      actor: actor === undefined ? null : structuredClone(actor),
      color_user_id: userId,
      header: label,
      description: "",
      ...rollFields(result),
      by_user_id: userId,
      skin: this._dieSkin(),
      effects: { ...DEFAULT_DICE_EFFECTS },
      effect_tint: "event",
      player_color: null,
    });
  }

  /**
   * A viewer changes nothing: like the consumer, every change of theirs is refused with
   * `role.viewer` (with the object's id where the message names one). Whether it was refused.
   * @param {string} [id]
   */
  _viewerRefused(id) {
    if (this.me.role !== "viewer") return false;
    this._reply({ type: "error", ...refusal(VIEWER_REFUSAL, ERROR.roleViewer), ...(id === undefined ? {} : { id }) });
    return true;
  }

  /**
   * The consumer's first checks of a message in their order: a viewer's change is refused
   * (`_viewerRefused`), then a message of a capability the table doesn't offer
   * (`capability.missing`, SPEC §6.4). Whether it was refused.
   * @param {string} capability  the capability the message needs
   * @param {string} [id]  the object the message names
   */
  _notOffered(capability, id) {
    if (this._viewerRefused(id)) return true;
    if (this.capabilities.includes(capability)) return false;
    this._reply({ type: "error", ...refusal("this table does not offer this", ERROR.capabilityMissing), ...(id === undefined ? {} : { id }) });
    return true;
  }

  /**
   * Like the consumer's `object.update`, checked in its order, all or nothing (`_updateRefusal`).
   * With `fling` a toss: the hint, then the same checks with the toss's kind and patch
   * (`protocol.check_fling`) and a roll's permission. The server's toss budget (`FLING_LIMIT`
   * per socket) is not mirrored: there is no one else here.
   * A rolling toss draws the value here; the upsert carries `by`, `fling: {ms}` and, for a roll,
   * `die`, like the server's. `fling` is not stored.
   * @param {string} id
   * @param {ObjectPatch} patch
   * @param {Fling} [fling]
   */
  update(id, patch, fling) {
    this.stats.updates += 1;
    if (this._viewerRefused(id)) return;
    const flingRule = fling === undefined ? "" : flingRefusal(fling);
    if (flingRule) {
      this._reply({ type: "error", ...refusal(flingRule), id });
      return;
    }
    // A player can't tell an object hidden from them from a missing one (`object.unknown`).
    const object = this.objects.get(id);
    if (!object || !this._visible(object)) {
      this._reply({ type: "error", ...refusal("unknown object", ERROR.objectUnknown), id });
      return;
    }
    const rule = this._updateRefusal(object, patch, fling);
    if (rule) {
      this._reply({ type: "error", ...rule, id });
      return;
    }
    /** @type {UpsertExtras} */
    const extras = this.me.user_id == null ? {} : { by: this.me.user_id };
    if (fling !== undefined) {
      const roll = "roll" in fling;
      extras.fling = { ms: fling.ms };
      if (roll) {
        const value = 1 + Math.floor(Math.random() * readDie(object.data).sides);
        patch = { ...patch, data: { value } };
        extras.die = { action: "roll", value };
      }
    }
    const visibility = this._visibility();
    const before = structuredClone(object);
    const { data, ...rest } = patch;
    Object.assign(object, rest);
    if (data) object.data = mergedData(object.data, data);
    // What the server's cleaner of the kind changes too (a die's value, GM info's fixed box:
    // `KindOffline.update`). A rule that fails takes the whole update back, as a refusal.
    try {
      kindDef(object.kind).offline?.update?.(object, patch);
    } catch (error) {
      for (const key of Object.keys(object)) delete object[/** @type {keyof ObjectData} */ (key)];
      Object.assign(object, before);
      this._reply({ type: "error", ...refusal(error instanceof Error ? error.message : String(error)), id });
      return;
    }
    const changed = [object.id];
    // Like the consumer: a battlemap whose box or grid size changed carries its tokens.
    const change = carryChange(before, object);
    if (change) {
      const table = [...this.objects.values()].map((other) => (other.id === object.id ? before : other));
      for (const token of tokensOn(table, before)) {
        // Hidden tokens move with the GM only; locked ones only when the map's box changed.
        if ((token.hidden && !this.me.is_gm) || (keptOnGridChange(token) && !change.box)) continue;
        const { data, ...box } = carriedPatch(token, before, object);
        Object.assign(token, box);
        if (data) token.data = { ...token.data, ...data };
        changed.push(token.id);
      }
    }
    // Fog that became active or a range that grew in cells explores around the player
    // characters on the map (after the carry). A moved PC token explores the way it went, one
    // the GM shows only where it stands; carried tokens explore nothing.
    const fogBefore = activeFog(before);
    const fogAfter = activeFog(object);
    if (fogAfter && (!fogBefore || fogAfter.cells > fogBefore.cells) && this._revealAround(object)) {
      this._storeFog(object);
    }
    const moved = (/** @type {const} */ (["x", "y", "width", "height", "rotation"])).some((key) => before[key] !== object[key]);
    if (moved || before.hidden) {
      const map = this._revealBy(object, before.hidden ? null : { x: before.x + before.width / 2, y: before.y + before.height / 2 });
      if (map) changed.push(map.id);
    }
    // Players get a fresh snapshot when a combatant's token is hidden or shown.
    this._publishFogged(changed, visibility, { [object.id]: extras }, before.hidden !== object.hidden && this.combatRules.includes([object.id]) ? "players" : null);
  }

  /**
   * Like the consumer's `fog.reset` (GM only, map-layer objects only): the map's explored area
   * is cleared and made for its size now, then the player characters' tokens on it explore
   * around them again, also while its fog is off.
   * @param {string} id
   */
  fogReset(id) {
    if (this._notOffered("fog", id)) return;
    const map = this.objects.get(id);
    if (!this.me.is_gm || !map || map.layer !== "map") {
      const answer = !this.me.is_gm
        ? refusal("only the game master may do this", ERROR.roleDenied)
        : map
          ? refusal("only battlemaps have fog of war")
          : refusal("unknown object", ERROR.objectUnknown);
      this._reply({ type: "error", ...answer, id });
      return;
    }
    const visibility = this._visibility();
    this.fogMasks.delete(id);
    this._revealAround(map);
    this._storeFog(map);
    this._publishFogged([id], visibility);
  }

  /**
   * Like the consumer's `battlemap.remove` (GM only, images and maps): the battlemap goes to the
   * bottom of the objects layer, without its grid, fog settings and explored area. The tokens on
   * it stay where they are, and what its fog hid comes out of it.
   * @param {string} id
   */
  removeBattlemap(id) {
    if (this._viewerRefused(id)) return;
    const map = this.objects.get(id);
    const image = !!map && (map.kind === "image" || map.kind === "map");
    const battlemap = image && (map.layer === "map" || "grid" in map.data || "fog" in map.data || !!map.fog);
    if (!this.me.is_gm || !map || !battlemap) {
      const answer = !this.me.is_gm
        ? refusal("only the game master may do this", ERROR.roleDenied)
        : !map
          ? refusal("unknown object", ERROR.objectUnknown)
          : refusal(image ? "this image is no battlemap" : "only images can be battlemaps");
      this._reply({ type: "error", ...answer, id });
      return;
    }
    const visibility = this._visibility();
    const others = [...this.objects.values()].filter((other) => other.layer === "objects" && other.id !== id);
    const bottom = Math.min(...others.map((other) => other.z));
    if (others.length && bottom <= map.z) map.z = bottom - 1;
    map.layer = "objects";
    const { grid: _grid, fog: _fog, ...data } = map.data;
    map.data = data;
    // The server sends `fog` only for map-layer objects and explored fog.
    delete map.fog;
    this.fogMasks.delete(id);
    this._publishFogged([id], visibility);
  }

  /**
   * Like the consumer's `object.preview`: refused like a move (`_moveRefusal`), a box change or,
   * for a path, its nodes alone. What passes goes to everyone else at the table (`_share`), to
   * players only while they see the object. The first preview into unexplored fog takes the
   * object from the players, the first one out gives it back as it is stored. The server's
   * throttle is not mirrored.
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  preview(id, patch) {
    this.stats.previews += 1;
    if (this._viewerRefused(id)) return;
    const object = this.objects.get(id);
    const answer =
      !object || !this._visible(object)
        ? refusal("unknown object", ERROR.objectUnknown)
        : ((this.me.is_gm ? null : this._moveRefusal(object, this._permissions())) ?? previewRefusal(object, patch));
    if (answer || !object) {
      this._reply({ type: "error", ...(answer ?? refusal("unknown object", ERROR.objectUnknown)), id });
      return;
    }
    const hidden = !this._visibleToPlayers(object);
    const objects = [...this.objects.values()];
    const moved = { ...object, ...patch, data: object.data };
    const fogged = !hidden && isFogged(objects, moved, (mapId) => this.fogMasks.get(mapId), this.isPc);
    const wasFogged = this._previewFogged.has(id);
    if (fogged && !wasFogged) {
      this._previewFogged.add(id);
      this._share({ type: "object.deleted", id }, { gm: false });
    } else if (wasFogged && !fogged) {
      this._previewFogged.delete(id);
      this._share({ type: "object.upserted", object: wireObject(object) }, { gm: false });
    }
    this._share({ type: "object.preview", id, patch, by: this.me.user_id ?? 0 }, { players: !hidden && !fogged });
  }

  /**
   * Whether players see `object` (the server's `hidden_from_players`, fog aside).
   * @param {ObjectData} object
   */
  _visibleToPlayers(object) {
    return !object.hidden && !object.fogged && !(kindDef(object.kind).gmOnly || GM_ONLY_KINDS.includes(object.kind));
  }

  /**
   * A message for everyone else at the table, like the server's group sends that leave out the
   * sender: the GMs (`gm`) and the players (`players`). Nobody else is at an offline table, so it
   * goes nowhere; a table of several users (the conformance target) delivers it.
   * @param {import("./types.js").ServerMessage} _message
   * @param {{gm?: boolean, players?: boolean}} [_to]
   */
  _share(_message, _to) {}

  /**
   * A namespaced message `x.<id>.<name>` (SPEC §6.6), checked as the server checks it
   * (`plugin_messages.handle`): declared (`namespaced`, the option `messages`), the sender's role, the rate, the payload's
   * size and `check`. A relay goes to everyone at the table (the sender too), the GMs or the
   * others. Resolves (with no reply) once it went out, rejects with the refusal, which is also
   * sent as the error.
   * @param {string} type
   * @param {unknown} payload
   * @returns {Promise<unknown>}
   */
  async sendMessage(type, payload) {
    const refused = this._messageRefusal(type, payload);
    if (refused) {
      this._reply({ type: "error", ...refused });
      throw new MessageError(refused.message, refused.code);
    }
    const declared = this.namespaced[type];
    const to = declared.to ?? "all";
    const message = /** @type {any} */ ({ type, payload: payload ?? null, by: this.me.user_id ?? null });
    if (to === "all" || (to === "gm" && this.me.is_gm)) this._reply(message);
    this._share(message, { gm: true, players: to !== "gm" });
    return undefined;
  }

  /**
   * Learn the namespaced messages the page's plugins declare (`offlineMessages` of their lock
   * entries), next to those the option `messages` gave.
   * @param {Record<string, OfflineMessage>} messages
   */
  declareMessages(messages) {
    Object.assign(this.namespaced, messages);
  }

  /**
   * Why the namespaced message is refused, in the server's order, or null.
   * @param {string} type
   * @param {unknown} payload
   * @returns {Refusal | null}
   */
  _messageRefusal(type, payload) {
    const declared = Object.hasOwn(this.namespaced, type) ? this.namespaced[type] : null;
    if (!declared) return refusal("no such message", ERROR.messageUnregistered);
    if (declared.mode !== "relay") return refusal("query messages come with a later version", ERROR.messageUnregistered);
    if (!declared.roles.includes(this.me.role)) {
      return this.me.role === "viewer" ? refusal("viewers cannot send this", ERROR.roleViewer) : refusal("your role may not send this", ERROR.roleDenied);
    }
    const [count, seconds] = messageRate(declared.rate);
    const now = Date.now();
    const times = (this._messageTimes.get(type) ?? []).filter((time) => now - time < seconds * 1000);
    if (times.length >= count) {
      this._messageTimes.set(type, times);
      return refusal("Not so fast: wait a moment before you send this again.", ERROR.rateLimited);
    }
    times.push(now);
    this._messageTimes.set(type, times);
    if (new TextEncoder().encode(JSON.stringify(payload ?? null)).length > MESSAGE_PAYLOAD_MAX_BYTES) {
      return refusal("the payload is larger than 64 KiB", ERROR.payloadTooLarge);
    }
    const problem = declared.check?.(payload ?? null);
    return problem ? refusal(problem, ERROR.payloadInvalid) : null;
  }

  /**
   * Like the consumer's `ping`: refused for a player while the GM has switched pings off, else
   * shown to everyone else at the table (`_share`). Offline the local ripple is all there is.
   * @param {number} x
   * @param {number} y
   */
  ping(x, y) {
    if (this._viewerRefused()) return;
    if (!this.me.is_gm && !this._permissions().ping) {
      this._reply({ type: "error", ...refusal("The game master has switched pings off.", ERROR.roleDenied) });
      return;
    }
    this._share({ type: "ping", x, y, by: this.me.user_id ?? 0, name: this.name ?? "", gm: !!this.me.is_gm });
  }

  /**
   * Nobody else sees rulers offline.
   * @param {{x: number, y: number}} _from
   * @param {{x: number, y: number}} _to
   */
  ruler(_from, _to) {}

  rulerClear() {}

  /**
   * Like the consumer's `cursor`: everyone else at the table gets the pointer (`_share`), unless
   * the GM switched ghost cursors off. There is no one else offline, and the table sends the
   * pointer only while online. The server's throttle is not mirrored, and with no preferences
   * of its own the style is the arrow.
   * @param {number} x
   * @param {number} y
   */
  cursor(x, y) {
    if (this._notOffered("cursors") || this.table.settings.cursors === false) return;
    this._cursorShown = true;
    this._share({ type: "cursor", x, y, by: this.me.user_id ?? 0, name: this.name ?? "", gm: !!this.me.is_gm, style: CURSOR_STYLE });
  }

  /** Like the consumer's `cursor.leave`: only a pointer that was shown leaves. */
  cursorLeave() {
    if (this._notOffered("cursors") || !this._cursorShown) return;
    this._cursorShown = false;
    this._share({ type: "cursor.leave", by: this.me.user_id ?? 0 });
  }

  /**
   * Like the consumer's `view.pull` (GM only): the players get the rectangle, centred on
   * `center` (`_share`). Nobody else is at an offline table, so nothing goes out: false.
   * @param {import("./types.js").Rect} rect
   * @param {{x: number, y: number}} center
   */
  pullView(rect, center) {
    if (this._notOffered("view-pull")) return false;
    if (!this.me.is_gm) {
      this._reply({ type: "error", ...refusal("only the game master may do this", ERROR.roleDenied) });
      return false;
    }
    const { width, height } = rect;
    this._share({ type: "view.pull", rect: { x: center.x - width / 2, y: center.y - height / 2, width, height }, by: this.me.user_id ?? 0 }, { gm: false });
    return false;
  }

  /**
   * Like the consumer's `object.convert` (GM only, all or nothing): notes become GM info or GM
   * info notes, keeping their ids, by the rules of the kind that converts (`KindOffline.convert`
   * of the target's kind or the objects', the server's rules). A player who saw a converted note
   * loses it. Resolves with the ids after their upserts, none when refused.
   * @param {string[]} ids
   * @param {"gminfo:gminfo" | "note"} to
   * @returns {Promise<string[]>}
   */
  async convert(ids, to) {
    if (this._viewerRefused()) return [];
    const objects = ids.map((id) => this.objects.get(id));
    const conversion = kindDef(to).offline?.convert ?? objects.map((object) => object && kindDef(object.kind).offline?.convert).find(Boolean) ?? null;
    const answer = !this.me.is_gm
      ? refusal("only the game master may do this", ERROR.roleDenied)
      : (idsRefusal(ids, conversion?.max ?? MAX_CONVERT, (id) => this.objects.has(id)) ??
        (conversion
          ? objects.map((object) => conversion.refusal(/** @type {ObjectData} */ (object), to)).find(Boolean)
          : refusal(`nothing converts to ${to}`)));
    if (answer || !conversion) {
      if (answer) this._reply({ type: "error", ...answer });
      return [];
    }
    const visibility = this._visibility();
    for (const object of /** @type {ObjectData[]} */ (objects)) this.objects.set(object.id, conversion.converted(object, to));
    this._publishFogged(ids, visibility);
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return ids;
  }

  /**
   * Like the consumer's `object.create`; resolves with the new id after its upsert (null when
   * refused).
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string | null>}
   */
  async create(kind, props) {
    const id = this._viewerRefused() ? null : this._create(kind, props);
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return id;
  }

  /**
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {string | null} the new object's id
   */
  _create(kind, props) {
    // The kind's own rules first (`KindOffline.create`: GM info is the GM's, a fixed square): the
    // props to go on with, or a refusal.
    if (!storable(props)) {
      this._reply({ type: "error", ...refusal(UNSTORABLE) });
      return null;
    }
    if (!extFits(props.data)) {
      this._reply({ type: "error", ...refusal("ext maps plugin ids to their data") });
      return null;
    }
    if (props.data?.ext) props = { ...props, data: mergedData({}, props.data) };
    const own = kindDef(kind).offline?.create?.(structuredClone(props), { is_gm: !!this.me.is_gm, user_id: this.me.user_id ?? null, dice_skin: this._dieSkin() });
    if (own && "refused" in own) {
      this._reply({ type: "error", ...own.refused });
      return null;
    }
    if (own) props = own;
    // A token of a source; a GM's (or an editing player's) without one is a plain token.
    if (kind === "token" && props.source != null) return this._createToken(props);
    if (kind === "prop") return this._createProp(props);
    /** @type {Record<string, any>} */
    let extra = {};
    const permissions = this._permissions();
    // Like the server: everyone at the table places markers, whatever the permissions say.
    if (kind !== MARKER_KIND && !this.me.is_gm && !permissions.edit_all && !playerMay(permissions, kind, "create")) {
      this._reply({ type: "error", ...refusal("only the game master may do this", ERROR.roleDenied) });
      return null;
    }
    // Like the server's `kind_creatable`: a core kind but images, or a registered plugin's. A bare
    // name of a plugin's kind (`die`) is nobody's (N1).
    if (kind === "image" || !registries.registry("objectKinds").has(kind)) {
      this._reply({ type: "error", ...refusal("unknown kind", ERROR.kindUnavailable) });
      return null;
    }
    // Like the server's `permissions.check_create`: a player who doesn't edit everything keeps the
    // switched-off values of a new note, measure or path at the kind's defaults. Drawing one is
    // choosing its shape.
    const defaults = CREATE_DATA_DEFAULTS[kind];
    if (!this.me.is_gm && !permissions.edit_all && defaults) {
      const before = /** @type {ObjectData} */ ({ kind, name: "", data: defaults });
      const guarded = guardRefusal(permissions, before, { name: props.name ?? "", data: props.data ?? {} }, ["shape"]);
      if (guarded) {
        this._reply({ type: "error", ...guarded });
        return null;
      }
    }
    if (!this.me.is_gm) {
      // Like the server: what a player creates (measures; notes and paths if the GM allows, or
      // any kind while players edit everything) is visible and theirs.
      const z = Math.max(0, ...[...this.objects.values()].map((other) => other.z)) + 1;
      extra = { ...extra, hidden: false, locked: false, controlled_by: kind === MARKER_KIND ? [] : [this.me.user_id], z };
    }
    // A plain token's box and layer, like the server's `CREATE_DEFAULTS`.
    const box = kind === "token" ? TOKEN_DEFAULTS : {};
    const object = this._complete({ ...box, ...props, ...extra, kind });
    this._insert(object);
    return object.id;
  }

  /** The skin of a die the user places without naming one; the sandbox takes the visitor's. */
  _dieSkin() {
    return DEFAULT_SKIN;
  }

  /**
   * Like the consumer's `die.set` and `die.roll`: the GM any die, a player the unlocked ones they
   * control (or every one while players edit everything) while the value switch is on. A roll
   * draws the value here. Everyone (here: this client) gets the upsert with the action.
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]
   */
  die(id, action, value) {
    if (this._notOffered("dice", id)) return true;
    const object = this.objects.get(id);
    if (!object || !this._visible(object) || object.kind !== DIE_KIND) {
      const answer = object && this._visible(object) ? refusal("only dice can be set or rolled") : refusal("unknown object", ERROR.objectUnknown);
      this._reply({ type: "error", ...answer, id });
      return true;
    }
    const rule = this._dieRefusal(object);
    if (rule) {
      this._reply({ type: "error", ...rule, id });
      return true;
    }
    const { sides } = readDie(object.data);
    const shown = action === "roll" ? 1 + Math.floor(Math.random() * sides) : Number(value);
    if (!Number.isInteger(shown) || shown < 1 || shown > sides) {
      this._reply({ type: "error", ...refusal(`a d${sides} shows a whole number from 1 to ${sides}`), id });
      return true;
    }
    const visibility = this._visibility();
    object.data = { ...object.data, value: shown };
    this._publish([id], visibility, { [id]: { by: this.me.user_id ?? undefined, die: { action, value: shown } } });
    return true;
  }

  /**
   * Why this user may not set or roll the die `object`, null when they may
   * (`TableConsumer.check_die_change`): the GM any; a player an unlocked one they control while
   * the value switch is on, or, while players edit everything, every unlocked one whatever the
   * switch says.
   * @param {ObjectData} object
   * @returns {Refusal | null}
   */
  _dieRefusal(object) {
    if (this.me.is_gm) return null;
    const permissions = this._permissions();
    if (object.locked) return refusal("This die is locked.", ERROR.objectLocked);
    if (!permissions.edit_all && !object.controlled_by.includes(/** @type {number} */ (this.me.user_id))) {
      return refusal("Only the game master and whoever controls a die may set or roll it.", ERROR.roleDenied);
    }
    if (!permissions.edit_all && !playerMay(permissions, DIE_KIND, "value")) {
      return refusal(guardRefusalText(DIE_KIND, "value"), ERROR.roleDenied);
    }
    return null;
  }

  /**
   * Why the user may not change the visible `object` with `patch` (with `fling`: toss it), null
   * when they may. In the consumer's order (`update_object`, `operations.update_object`): who may
   * move it (`check_player_may_move`), a toss's kind and patch (`protocol.check_fling`), the fields
   * the user may send (`clean_patch`), GM info's visibility, the table's permission switches
   * (`permissions.check_update`), a roll's permission.
   * @param {ObjectData} object
   * @param {any} patch
   * @param {Fling} [fling]
   * @returns {Refusal | null}
   */
  _updateRefusal(object, patch, fling) {
    const permissions = this.me.is_gm ? null : this._permissions();
    const move = permissions && this._moveRefusal(object, permissions);
    if (move) return move;
    const plain = !!patch && typeof patch === "object" && !Array.isArray(patch);
    if (fling !== undefined) {
      if (!FLING_KINDS.includes(object.kind)) return refusal("only dice and 3D objects can be tossed");
      const keys = plain ? Object.keys(patch) : [];
      if (!keys.length || keys.some((key) => !FLING_FIELDS.includes(key))) return refusal("a toss changes only x, y and rotation");
      if ("roll" in fling && object.kind !== DIE_KIND) return refusal("only dice can be set or rolled");
    }
    if (!plain) return refusal("patch must be an object");
    const fields = permissions ? playerFields(object.kind, permissions) : GM_FIELDS;
    const forbidden = Object.keys(patch).filter((key) => !fields.includes(key)).sort();
    if (forbidden.length) {
      // A field the GM may change is a matter of rights, one no update may change invalid.
      const code = forbidden.every((key) => GM_FIELDS.includes(key)) ? ERROR.roleDenied : ERROR.payloadInvalid;
      return refusal(`not allowed to change ${forbidden.join(", ")}`, code);
    }
    if (!storable(patch)) return refusal(UNSTORABLE);
    if (!extFits(patch.data)) return refusal("ext maps plugin ids to their data");
    const refused = kindDef(object.kind).offline?.refuse?.(object, patch);
    if (refused) return refusal(refused);
    if (permissions && object.kind !== MARKER_KIND && !permissions.edit_all) {
      const guarded = guardRefusal(permissions, object, patch);
      if (guarded) return guarded;
    }
    return fling !== undefined && "roll" in fling ? this._dieRefusal(object) : null;
  }

  /**
   * Why a player may not move `object`, null when they may (`check_player_may_move`): their own
   * unlocked markers; else unlocked objects they control or own through its source, or every
   * unlocked one while players edit everything.
   * @param {ObjectData} object
   * @param {import("./permissions.js").PlayerPermissions} permissions
   * @returns {Refusal | null}
   */
  _moveRefusal(object, permissions) {
    const me = this.me.user_id;
    const locked = refusal("not allowed to move this object", ERROR.objectLocked);
    const denied = refusal("not allowed to move this object", ERROR.roleDenied);
    if (object.kind === MARKER_KIND) return !object.locked && me !== null && object.created_by_id === me ? null : object.locked ? locked : denied;
    if (object.locked) return locked;
    if (me !== null && (object.controlled_by.includes(me) || isOwner(object, me))) return null;
    return permissions.edit_all ? null : denied;
  }

  /**
   * Like the consumer (`saved_views.replace_saved_views`): the whole list, cleaned, back as
   * `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  setSavedViews(views) {
    if (this._viewerRefused()) return;
    const cleaned = readSavedViews(views);
    if (!cleaned) {
      this._reply({ type: "error", ...refusal("invalid saved views") });
      return;
    }
    this.savedViews = cleaned;
    this._reply({ type: "saved_views.updated", saved_views: structuredClone(cleaned) });
  }

  /** What players may create and change, complete (`table.settings.player_permissions`). */
  _permissions() {
    return readPermissions(this.table.settings.player_permissions);
  }

  /**
   * Like the consumer's `table.update` (GM only, then `table_settings.clean_table_patch`): `{name?, settings?}`,
   * where an unknown key at either level, the read-only cloth image or an empty part refuses the
   * whole patch; pattern, grid defaults, effect and permissions merge key by key, the start view
   * is replaced. Everyone gets `table.updated`.
   * @param {import("./types.js").TablePatch} patch
   */
  updateTable(patch) {
    if (this._viewerRefused()) return;
    const answer = this.me.is_gm ? tablePatchRefusal(patch) : refusal("only the game master may do this", ERROR.roleDenied);
    if (answer) {
      this._reply({ type: "error", ...answer });
      return;
    }
    const table = { ...this.table, settings: { ...this.table.settings } };
    const settings = table.settings;
    const change = patch.settings || {};
    if (typeof patch.name === "string" && patch.name.trim()) table.name = patch.name.trim().slice(0, 80);
    if (typeof change.background_color === "string" && /^#[0-9a-f]{6}$/i.test(change.background_color)) {
      settings.background_color = change.background_color;
    }
    const patternChange = change.pattern;
    if (patternChange) {
      settings.pattern = mergePattern(settings.pattern, patternChange);
      // A key the change names is set now (the server stores it), valid or not.
      settings.unset = (settings.unset ?? []).filter((path) => !Object.hasOwn(patternChange, path.slice("pattern.".length)));
    }
    if (change.grid_defaults) settings.grid_defaults = readGridDefaults({ ...settings.grid_defaults, ...change.grid_defaults });
    // Like `table_settings.clean_effect`: an id nothing registered becomes none, a legacy one its new id.
    if (change.effect) settings.effect = knownEffect({ ...settings.effect, ...change.effect });
    if (change.player_permissions) {
      const current = readPermissions(settings.player_permissions);
      /** @type {Record<string, any>} */
      const merged = { ...current };
      for (const [key, value] of Object.entries(change.player_permissions)) {
        merged[key] = value && typeof value === "object" ? { ...merged[key], ...value } : value;
      }
      settings.player_permissions = readPermissions(merged);
    }
    if (typeof change.cursors === "boolean") settings.cursors = change.cursors;
    if (change.start_view === null) settings.start_view = null;
    else if (change.start_view) {
      const { x, y, scale } = change.start_view;
      if ([x, y, scale].every(Number.isFinite) && scale >= 0.1 && scale <= 6) settings.start_view = { x, y, scale };
    }
    this.table = table;
    this._reply({ type: "table.updated", table: structuredClone(table) });
  }

  /**
   * Like `table_settings.set_ext`: replace what a plugin keeps on the table, or remove it with
   * null. Everyone gets `table.updated`, then the promise resolves. A refusal only rejects it, as
   * the page's SyncClient keeps the error for its caller. An offline page has no plugin lock, so
   * no plugin is refused as disabled.
   * @param {string} plugin
   * @param {Record<string, any> | null} value
   * @returns {Promise<void>}
   */
  async setTableExt(plugin, value) {
    const refused = this._extRefusal(plugin, value);
    if (refused) throw new MessageError(refused.message, refused.code);
    const ext = { ...this.table.ext };
    if (value === null) delete ext[plugin];
    else ext[plugin] = structuredClone(value);
    this.table = { ...this.table, ext };
    this._reply({ type: "table.updated", table: structuredClone(this.table) });
    await new Promise((resolve) => window.setTimeout(() => resolve(undefined), 0));
  }

  /**
   * `create` for a plugin, like SyncClient's `createObject`: the refusal goes to the caller alone.
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string>}
   */
  async createObject(kind, props) {
    return /** @type {string} */ (await this._forCaller(() => this.create(kind, props)));
  }

  /**
   * `update`, likewise.
   * @param {string} id
   * @param {ObjectPatch} patch
   * @returns {Promise<void>}
   */
  async updateObject(id, patch) {
    await this._forCaller(() => this.update(id, patch));
  }

  /**
   * `delete`, likewise.
   * @param {string} id
   * @returns {Promise<void>}
   */
  async deleteObject(id) {
    await this._forCaller(() => this.delete(id));
  }

  /**
   * Run a write whose refusals reject instead of being sent; resolves once its answers are
   * delivered. The write replies before it awaits anything, so no other write's refusal gets in.
   * @template T
   * @param {() => T | Promise<T>} write
   * @returns {Promise<T>}
   */
  async _forCaller(write) {
    /** @type {{message: string, code: string}[]} */
    const refused = [];
    let written;
    this._refused = refused;
    try {
      written = write();
    } finally {
      this._refused = null;
    }
    const result = await written;
    if (refused.length) throw new MessageError(refused[0].message, refused[0].code);
    await new Promise((resolve) => window.setTimeout(() => resolve(undefined), 0));
    return result;
  }

  /**
   * Why `setTableExt` is refused, in the server's order, or null.
   * @param {unknown} plugin
   * @param {unknown} value
   * @returns {Refusal | null}
   */
  _extRefusal(plugin, value) {
    if (this.me.role === "viewer") return refusal(VIEWER_REFUSAL, ERROR.roleViewer);
    if (!this.me.is_gm) return refusal("only the game master may do this", ERROR.roleDenied);
    if (typeof plugin !== "string" || !PLUGIN_ID_RE.test(plugin)) return refusal("unknown plugin");
    if (value === null) return null;
    if (typeof value !== "object" || Array.isArray(value)) return refusal("value must be an object or null");
    // The server measures it with every character beyond ASCII written as \uXXXX.
    const size = JSON.stringify(value).replace(/[\u007f-\uffff]/g, "\\uXXXX").length;
    if (size > EXT_MAX_BYTES) return refusal("value is too large", ERROR.payloadTooLarge);
    return storable(value) ? null : refusal(UNSTORABLE);
  }

  /**
   * The cloth image as an object URL, or none.
   * @param {File | null} file
   * @returns {Promise<TableInfo>}
   */
  async setCloth(file) {
    if (this.me.role === "viewer") throw new Error(VIEWER_REFUSAL);
    if (file && !file.type.startsWith("image/")) throw new Error(t("upload.unsupported", { type: file.type || "?" }));
    this.table = { ...this.table, settings: { ...this.table.settings, cloth_image_url: file ? URL.createObjectURL(file) : null } };
    this._reply({ type: "table.updated", table: structuredClone(this.table) });
    return structuredClone(this.table);
  }

  /**
   * Like the consumer's `object.duplicate`: the copies keep their offsets around the sources'
   * bounding box centre, which moves to x/y, and go on top in the sources' order. File objects
   * share the object URL (there is no storage to copy). A player copies the visible, unlocked
   * measures they control (any visible, unlocked object while players edit everything), and
   * controls the copies.
   * @param {string[]} ids
   * @param {number} x
   * @param {number} y
   * @returns {Promise<string[]>}
   */
  async duplicate(ids, x, y) {
    if (this._viewerRefused()) return [];
    const sources = ids.map((id) => this.objects.get(id));
    // Like the server: a player copies the measures they control, and those of a kind they may
    // create (notes, paths, dice). What they don't see (hidden, fogged, GM info) is unknown to them.
    const known = (/** @type {string} */ id) => {
      const object = this.objects.get(id);
      return !!object && this._visible(object);
    };
    const objects = /** @type {ObjectData[]} */ (sources);
    const answer =
      idsRefusal(ids, MAX_DUPLICATE, known) ?? (this.me.is_gm ? null : objects.map((object) => this._copyOrDeleteRefusal(object)).find(Boolean) ?? null);
    if (answer) {
      this._reply({ type: "error", ...answer });
      return [];
    }
    const left = Math.min(...objects.map((object) => object.x));
    const top = Math.min(...objects.map((object) => object.y));
    const right = Math.max(...objects.map((object) => object.x + object.width));
    const bottom = Math.max(...objects.map((object) => object.y + object.height));
    const dx = x - (left + right) / 2;
    const dy = y - (top + bottom) / 2;
    const maxZ = Math.max(0, ...[...this.objects.values()].map((other) => other.z));
    const byZ = [...objects].sort((a, b) => a.z - b.z);
    const copies = objects.map((source) => {
      // A copied map starts unexplored.
      const { id: _id, fog: _fog, ...rest } = structuredClone(source);
      return this._complete({
        ...rest,
        x: source.x + dx,
        y: source.y + dy,
        z: maxZ + 1 + byZ.indexOf(source),
        ...(this.me.is_gm ? {} : { controlled_by: [this.me.user_id ?? 0] }),
      });
    });
    for (const copy of copies) this._insert(copy, false);
    const request = "offline";
    this._reply({ type: "object.duplicated", request, ids: copies.map((copy) => copy.id) });
    // Answered after the copies' upserts, like the server.
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return copies.map((copy) => copy.id);
  }

  /**
   * Why a player may not copy or delete `object`, null when they may (`player_may_copy_or_delete`,
   * then `check_player_may_move`): the kind (measures, markers, the kinds they may create, every
   * kind while they edit everything), then the move.
   * @param {ObjectData} object
   * @returns {Refusal | null}
   */
  _copyOrDeleteRefusal(object) {
    const permissions = this._permissions();
    const kind = object.kind === MEASURE_KIND || object.kind === MARKER_KIND || permissions.edit_all || playerMay(permissions, object.kind, "create");
    return kind ? this._moveRefusal(object, permissions) : refusal("only the game master may do this", ERROR.roleDenied);
  }

  /**
   * Like the consumer's `object.delete`: the GM any object, a player one they may copy or delete
   * (`_copyOrDeleteRefusal`). What a player doesn't see is unknown to them, and so is an object
   * that is gone.
   * @param {string} id
   */
  delete(id) {
    if (this._viewerRefused(id)) return;
    const object = this.objects.get(id);
    const answer =
      !object || !this._visible(object) ? refusal("unknown object", ERROR.objectUnknown) : this.me.is_gm ? null : this._copyOrDeleteRefusal(object);
    if (answer) {
      this._reply({ type: "error", ...answer, id });
      return;
    }
    const visibility = this._visibility();
    this.objects.delete(id);
    this.fogMasks.delete(id);
    this._reply({ type: "object.deleted", id });
    this._publishFogged([], visibility, {}, this.combatRules.dropToken(id) ? "all" : null);
  }

  /**
   * Images, audio and video become objects backed by an object URL; other files are rejected
   * like on the server. A given name is the object's.
   * @param {File} file
   * @param {number} x
   * @param {number} y
   * @param {import("./types.js").UploadOptions} [options]
   * @returns {Promise<{object: ObjectData}>}
   */
  async upload(file, x, y, { name = "" } = {}) {
    if (this.me.role === "viewer") throw new Error(VIEWER_REFUSAL);
    const prefix = ["image", "audio", "video"].find((type) => file.type.startsWith(`${type}/`));
    const kind = prefix && { image: "image", audio: AUDIO_KIND, video: VIDEO_KIND }[prefix];
    // What an audio or video upload makes is its kind's (`KindOffline.upload`, the media plugin's):
    // without it, like an unknown file.
    const made = kind && kind !== "image" ? kindDef(kind).offline?.upload : null;
    if (!kind || (kind !== "image" && !made)) throw new Error(t("upload.unsupported", { type: file.type || "?" }));
    const url = URL.createObjectURL(file);
    const { width, height } = made ?? (await imageSize(url));
    const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(width, height));
    const w = Math.round(width * scale);
    const h = Math.round(height * scale);
    // Centred on the paste / drop position.
    const object = this._complete({
      kind,
      name: name.trim() || file.name,
      url,
      x: Math.round(x - w / 2),
      y: Math.round(y - h / 2),
      width: w,
      height: h,
      data: made ? structuredClone(made.data) : {},
    });
    this._insert(object);
    return { object: structuredClone(object) };
  }

  /** The campaign's props, like the server's `table:props`. */
  async fetchProps() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.props);
  }

  /**
   * Like the server: an available prop, square, `size` metres on the grid under the drop point
   * (feet converted, at least 24 px; 64 px off the maps), centred on it.
   * @param {Record<string, any>} props
   * @returns {string | null}
   */
  _createProp(props) {
    const def = this.props.find((candidate) => candidate.identifier === props.data?.prop);
    if (!def || !(this.me.is_gm || this._permissions().edit_all)) {
      this._reply({ type: "error", ...(def ? refusal("only the game master may do this", ERROR.roleDenied) : refusal("unknown prop")) });
      return null;
    }
    const x = Number(props.x) || 0;
    const y = Number(props.y) || 0;
    const grid = battlemapAt(this.objects.values(), x, y)?.grid;
    const metres = grid?.unit === "ft" ? def.size / 0.3048 : def.size;
    const size = grid ? Math.max(24, Math.round((metres / grid.amount) * grid.size * 100) / 100) : 64;
    const object = this._complete({
      kind: "prop",
      name: def.name,
      layer: "objects",
      x: x - size / 2,
      y: y - size / 2,
      width: size,
      height: size,
      data: { prop: def.identifier, ...(props.data.ext ? { ext: props.data.ext } : {}) },
    });
    this._insert(object);
    return object.id;
  }

  /** @returns {Promise<TokenSource[]>} */
  async fetchSources() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.sources);
  }

  /**
   * Like the server: name, image and health from the source, one grid cell of the map under the
   * drop point (else 100), centred on it; PCs and their pets are controlled by their owner.
   * @param {Record<string, any>} props  `source`: the token source's reference
   * @returns {string | null}
   */
  _createToken(props) {
    const source = this._sourceFor(props.source);
    if (!source) {
      this._reply({ type: "error", ...refusal("Unknown token source") });
      return null;
    }
    const object = this._tokenObject(source, Number(props.x) || 0, Number(props.y) || 0);
    if (props.data?.ext) object.data = { ...object.data, ext: props.data.ext };
    this._insert(object);
    return object.id;
  }

  /**
   * A new token of a source, centred on x/y, one grid cell of the map there (else 100) large.
   * @param {TokenSource} source
   * @param {number} x
   * @param {number} y
   * @returns {ObjectData}
   */
  _tokenObject(source, x, y) {
    // A vehicle spans `source.cells` cells across and `source.cells_down` down (sources.vehicle_footprint).
    const vehicle = source.kind === "vehicle";
    const cell = battlemapAt(this.objects.values(), x, y)?.grid.size ?? 100;
    const width = cell * (vehicle ? source.cells ?? 1 : 1);
    const height = cell * (vehicle ? source.cells_down ?? source.cells ?? 1 : 1);
    const owned = OWNED_KINDS.has(source.kind) ? source.owner_user_id : null;
    return this._complete({
      kind: "token",
      name: source.name,
      url: source.image_url,
      layer: "tokens",
      x: x - width / 2,
      y: y - height / 2,
      width,
      height,
      source: refOf(source),
      // A player's character, pet or vehicle is theirs: they control it and it wears their frame.
      owner: owned ? { user_ids: [owned], frame_user_id: owned } : null,
      controlled_by: owned ? [owned] : [],
      data: {
        border: { ...DEFAULT_BORDER },
        shape: source.kind === "vehicle" ? "square" : "round",
        ...(source.health ? { health: { ...source.health } } : {}),
      },
    });
  }

  /**
   * The token source a create or showcase message names: one of the sources.
   * @param {unknown} ref
   * @returns {TokenSource | undefined}
   */
  _sourceFor(ref) {
    if (!ref || typeof ref !== "object") return undefined;
    const wanted = /** @type {import("./types.js").SourceRef} */ (ref);
    return this.sources.find((candidate) => sameSource(refOf(candidate), wanted));
  }

  /**
   * Add a new object like the server: a player character's token explores around it, a map
   * with fog on explores around the tokens on it, and players get it only outside unexplored
   * fog. Copies (`reveal` false) explore nothing, like the consumer's `object.duplicate`.
   * @param {ObjectData} object
   * @param {boolean} [reveal]
   */
  _insert(object, reveal = true) {
    const visibility = this._visibility();
    this.objects.set(object.id, object);
    const ids = [object.id];
    if (reveal && activeFog(object) && this._revealAround(object)) this._storeFog(object);
    const map = reveal ? this._revealBy(object, null) : null;
    if (map) ids.push(map.id);
    this._publishFogged(ids, visibility);
  }

  /**
   * Whether this client receives an object: players get no hidden or fogged ones, and nothing of
   * a GM-only kind (GM info).
   * A preview's state carries everything, like the GM's.
   */
  _visible(/** @type {ObjectData} */ object) {
    // A GM-only kind by its def and by its wire name, like the server, also without its plugin.
    const gmOnly = kindDef(object.kind).gmOnly || GM_ONLY_KINDS.includes(object.kind);
    return this.me.is_gm || this.me.role === "preview" || (!object.hidden && !object.fogged && !gmOnly);
  }

  /** Who sees what before a change, for `_publish`. */
  _visibility() {
    return new Map([...this.objects.values()].map((object) => [object.id, this._visible(object)]));
  }

  /**
   * Send changed objects like the server's broadcasts: an upsert while this client may see one,
   * a deletion when it just went out of sight (into the fog). Each id once, in order.
   * @param {string[]} ids
   * @param {Map<string, boolean>} visibility  from before the change
   * @param {Record<string, UpsertExtras>} [extras]  what an object's upsert carries besides it
   *   (the updated object's `by`, a toss's `fling` and `die`); a deletion carries none
   */
  _publish(ids, visibility, extras = {}) {
    for (const id of new Set(ids)) {
      const object = this.objects.get(id);
      if (!object) continue;
      if (this._visible(object)) this._reply({ type: "object.upserted", object: wireObject(object), ...extras[id] });
      else if (visibility.get(id)) this._reply({ type: "object.deleted", id });
    }
  }

  /**
   * Read the explored fog the maps came with (`fog`, the server's wire, as a scene from a real
   * table has it) into `fogMasks`, then explore as at the start. A wire that doesn't decode
   * counts as nothing explored.
   * @param {ObjectData[]} maps
   */
  async _loadFog(maps) {
    await Promise.all(maps.map(async (map) => {
      try {
        const mask = await decodeMask(/** @type {import("./types.js").FogWire} */ (map.fog));
        // Like the server's mask, it keeps its own size when the map's box changed since.
        if (this.objects.get(map.id) === map && !this.fogMasks.has(map.id)) this.fogMasks.set(map.id, mask);
      } catch (error) {
        console.warn(`[table] the explored fog of ${map.id} is not readable: it starts unexplored`, error);
        map.fog = null;
      }
    }));
    this._exploreAtStart();
    this._fogLoading = null;
  }

  /**
   * Maps that start with fog on are explored around the player characters on them, as if it
   * had just been switched on, and every object's `fogged` is worked out.
   */
  _exploreAtStart() {
    for (const map of this.objects.values()) {
      if (activeFog(map) && this._revealAround(map)) this._storeFog(map);
    }
    this._refreshFogged();
  }

  /**
   * A fog map's explored mask, made on first use.
   * @param {ObjectData} map
   * @returns {FogMask}
   */
  _mask(map) {
    let mask = this.fogMasks.get(map.id);
    if (!mask) {
      mask = emptyMask(maskSize(map.width, map.height));
      this.fogMasks.set(map.id, mask);
    }
    return mask;
  }

  /**
   * Put a map's explored area into its `fog` (null while nothing is explored).
   * @param {ObjectData} map
   */
  _storeFog(map) {
    const mask = this.fogMasks.get(map.id);
    map.fog = mask?.bits.some((byte) => byte !== 0) ? encodeMask(mask) : null;
  }

  /**
   * A character token explores the fog map under its centre: the capsule from `from` (where its
   * centre was, if that is on the same map) to its centre, as wide as the map's range plus half
   * the token.
   * @param {ObjectData} token
   * @param {{x: number, y: number} | null} from
   * @returns {ObjectData | null} the map, when more of it is explored now
   */
  _revealBy(token, from) {
    if (!revealsFog(token, this.isPc)) return null;
    const objects = [...this.objects.values()];
    const skip = (/** @type {ObjectData} */ other) => other.id === token.id;
    const centre = { x: token.x + token.width / 2, y: token.y + token.height / 2 };
    const map = battlemapAt(objects, centre.x, centre.y, skip)?.map;
    const active = map && activeFog(map);
    if (!map || !active) return null;
    const start = from && battlemapAt(objects, from.x, from.y, skip)?.map.id === map.id ? from : centre;
    const a = toLocal(map, start.x, start.y);
    const b = toLocal(map, centre.x, centre.y);
    if (!revealCapsule(this._mask(map), map.width, map.height, a, b, active.rangePx + token.width / 2)) return null;
    this._storeFog(map);
    return map;
  }

  /**
   * Explore around every visible player character's token on a battlemap (fog switched on, a
   * longer range, a reset), like `fog.reveal_present`. It doesn't ask whether fog is on.
   * @param {ObjectData} map
   * @returns {boolean} whether more of it is explored now
   */
  _revealAround(map) {
    const rangePx = revealRangePx(map);
    if (rangePx === null) return false;
    const objects = [...this.objects.values()];
    let changed = false;
    for (const token of objects) {
      if (!revealsFog(token, this.isPc)) continue;
      const x = token.x + token.width / 2;
      const y = token.y + token.height / 2;
      if (battlemapAt(objects, x, y)?.map.id !== map.id) continue;
      const centre = toLocal(map, x, y);
      changed = revealCapsule(this._mask(map), map.width, map.height, centre, centre, rangePx + token.width / 2) || changed;
    }
    return changed;
  }

  /**
   * `_publish` the objects `ids` and those whose fog changed (`_refreshFogged`). Like the
   * server, a fresh combat follows: for the players when the fog took a combatant in or out
   * (they see no combatant in the fog) or `combat` is "players" (a combatant's token was hidden
   * or shown), for everyone when it is "all" (a combatant left with its token).
   * @param {string[]} ids
   * @param {Map<string, boolean>} visibility  from before the change
   * @param {Record<string, UpsertExtras>} [extras]
   * @param {"players" | "all" | null} [combat]
   */
  _publishFogged(ids, visibility, extras = {}, combat = null) {
    const fogChanged = this._refreshFogged();
    this._publish([...ids, ...fogChanged], visibility, extras);
    if (combat === "all") this._reply({ type: "combat", combat: this.combatRules.snapshot() });
    else if (combat === "players" || this.combatRules.includes(fogChanged)) this._refreshPlayersCombat();
  }

  /**
   * A fresh combat for the players alone, as the server sends it with `groups=("players",)`:
   * only their copy leaves out hidden and fogged combatants, so a GM's page gets none.
   */
  _refreshPlayersCombat() {
    if (!this.me.is_gm) this._reply({ type: "combat", combat: this.combatRules.snapshot() });
  }

  /**
   * Work out `fogged` for every object again.
   * @returns {string[]} the objects whose `fogged` changed
   */
  _refreshFogged() {
    const objects = [...this.objects.values()];
    /** @type {string[]} */
    const changed = [];
    for (const object of objects) {
      const fogged = isFogged(objects, object, (id) => this.fogMasks.get(id), this.isPc);
      if (fogged !== !!object.fogged) changed.push(object.id);
      object.fogged = fogged;
    }
    return changed;
  }

  /** @param {ServerMessage} message */
  _reply(message) {
    if (this._refused && message.type === "error") {
      this._refused.push({ message: message.message, code: message.code ?? ERROR.payloadInvalid });
      return;
    }
    window.setTimeout(() => this.emit("message", message), 0);
  }

  /**
   * @param {Partial<ObjectData>} object
   * @returns {ObjectData}
   */
  _complete(object) {
    const z = Math.max(0, ...[...this.objects.values()].map((other) => other.z)) + 1;
    return {
      id: crypto.randomUUID(),
      kind: "note",
      name: "",
      x: 0,
      y: 0,
      width: 200,
      height: 200,
      rotation: 0,
      z,
      layer: "objects",
      hidden: false,
      locked: false,
      url: null,
      controlled_by: [],
      source: null,
      owner: null,
      ...object,
      data: { ...(object.data || {}) },
    };
  }
}

/** The consumer's refusal of a viewer's change. */
const VIEWER_REFUSAL = "viewers cannot change the table";

/**
 * A user's key in the presence list (`presence.person`): "u<id>", "a<hex>" without an account.
 * @param {number | null | undefined} userId
 */
function presenceKey(userId) {
  return userId == null ? `a${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}` : `u${userId}`;
}

/**
 * An object as the server sends it (`TableObject.shape`): with `meta`, notes and GM info with
 * their `html` and map-layer objects with their `fog`. Offline there is no host or extension to
 * write `meta` and no markup renderer, so `html` stays "" (the note shows its text as typed).
 * @param {ObjectData} object
 * @returns {ObjectData}
 */
function wireObject(object) {
  const shape = structuredClone(object);
  shape.meta ??= {};
  if ((shape.kind === "note" || kindDef(shape.kind).offline?.html) && typeof shape.html !== "string") shape.html = "";
  if (shape.layer === "map" && shape.fog === undefined) shape.fog = null;
  return shape;
}

/**
 * @param {string} url
 * @returns {Promise<{width: number, height: number}>}
 */
function imageSize(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ width: img.naturalWidth || 256, height: img.naturalHeight || 256 });
    img.onerror = () => reject(new Error(t("upload.unreadable")));
    img.src = url;
  });
}

/** The sources a player owns through `owner_user_id`: tokens of the others have no owner. */
const OWNED_KINDS = /** @type {ReadonlySet<string>} */ (new Set([SOURCE_KINDS.character, SOURCE_KINDS.pet, SOURCE_KINDS.vehicle]));

/**
 * A token source's reference, as its tokens carry it.
 * @param {TokenSource} source
 */
function refOf(source) {
  return sourceRef(source.provider, source.kind, source.id);
}

/** The pattern's keys, as `table_settings.PATTERN_DEFAULTS` orders them. */
const PATTERN_KEYS = ["enabled", "key", "color", "opacity", "scale"];

/**
 * What a table never set (`settings.unset`): the page's list when it has one, else the pattern's
 * keys its settings leave out. A server's complete settings without the list (before 0.7.0)
 * leave out none, so every value counts as chosen.
 * @param {Record<string, any>} settings
 * @returns {string[]}
 */
function readUnset(settings) {
  const paths = PATTERN_KEYS.map((key) => `pattern.${key}`);
  if (Array.isArray(settings.unset)) return paths.filter((path) => settings.unset.includes(path));
  const stored = settings.pattern && typeof settings.pattern === "object" ? settings.pattern : {};
  return PATTERN_KEYS.filter((key) => !Object.hasOwn(stored, key)).map((key) => `pattern.${key}`);
}

/**
 * A pattern change merged over the current pattern, invalid values dropped (like
 * `table_settings.clean_pattern`, which refuses them instead).
 * @param {import("./clothPatterns.js").PatternSettings | undefined} current
 * @param {Partial<import("./clothPatterns.js").PatternSettings>} patch
 */
function mergePattern(current, patch) {
  const pattern = readPattern(current);
  if (typeof patch.enabled === "boolean") pattern.enabled = patch.enabled;
  if (typeof patch.key === "string" && (patternDef(patch.key) || patch.key === IMAGE_PATTERN)) pattern.key = patch.key;
  if (patch.color === null || (typeof patch.color === "string" && /^#[0-9a-f]{6}$/i.test(patch.color))) pattern.color = patch.color;
  if (typeof patch.opacity === "number" && patch.opacity >= 0 && patch.opacity <= 1) pattern.opacity = patch.opacity;
  if (typeof patch.scale === "number" && patch.scale >= 0.25 && patch.scale <= 4) pattern.scale = patch.scale;
  return pattern;
}

/**
 * Why a list of object ids is refused, null when it is valid (`protocol.clean_object_ids`, then the
 * lookup): 1 to `limit` ids, none twice, of objects the user knows.
 * @param {unknown} ids
 * @param {number} limit
 * @param {(id: string) => boolean} known
 * @returns {Refusal | null}
 */
function idsRefusal(ids, limit, known) {
  if (!Array.isArray(ids) || !ids.length) return refusal("ids must be a list of object ids");
  if (ids.length > limit) return refusal(`at most ${limit} objects at once`, ERROR.payloadTooLarge);
  if (new Set(ids).size !== ids.length) return refusal("ids must not repeat");
  if (!ids.every(known)) return refusal("unknown object", ERROR.objectUnknown);
  return null;
}

/**
 * The fields a player may send for an object of `kind` (`TableConsumer.update_object`).
 * @param {string} kind
 * @param {import("./permissions.js").PlayerPermissions} permissions
 */
function playerFields(kind, permissions) {
  if (kind !== MARKER_KIND && permissions.edit_all) return UPDATE_FIELDS;
  return PLAYER_DATA_KINDS.includes(kind) ? [...TRANSFORM_FIELDS, "name", "data"] : TRANSFORM_FIELDS;
}

/**
 * Why a player's change of a guarded value is refused, null when every changed value's switch is
 * on (`permissions.check_update`): the name and the data keys that differ after the change, in
 * sorted order, each against the property that guards it; a key no switch guards is the GM's.
 * @param {import("./permissions.js").PlayerPermissions} permissions
 * @param {ObjectData} object
 * @param {Record<string, any>} patch
 * @param {string[]} [free]  properties a player sets whatever their switch says
 * @returns {Refusal | null}
 */
function guardRefusal(permissions, object, patch, free = /** @type {string[]} */ ([])) {
  const kind = /** @type {import("./permissions.js").PermissionKind} */ (object.kind);
  if (!PERMISSION_KINDS.includes(kind)) return null;
  /** @type {Record<string, string>} */
  const guard = {};
  for (const [property, keys] of Object.entries(PERMISSION_PROPERTIES[kind])) for (const key of keys) guard[key] = property;
  const before = object.data || {};
  const after = { ...before, ...(patch.data || {}) };
  const changed = new Set([...Object.keys(before), ...Object.keys(after)].filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key])));
  if ("name" in patch && patch.name !== object.name) changed.add("name");
  for (const key of [...changed].sort()) {
    const property = guard[key];
    if (free.includes(property)) continue;
    if (!property || !playerMay(permissions, kind, property)) return refusal(guardRefusalText(kind, property), ERROR.roleDenied);
  }
  return null;
}

/** How the refusals name the properties (`permissions.REFUSALS`). */
const PROPERTY_NAMES = /** @type {Record<string, string>} */ ({
  shape: "shape", color: "colour", label: "label", text: "text", style: "style", font: "font", size: "text size",
  align: "alignment", width: "width", spacing: "spacing", opacity: "opacity", markers: "start and end markers",
  motion: "motion", skin: "skin",
});

/**
 * The server's refusal of a change that `property`'s switch guards (`permissions.REFUSALS`);
 * without a property, of a key that no switch guards.
 * @param {string} kind
 * @param {string | undefined} property
 */
export function guardRefusalText(kind, property) {
  if (kind === DIE_KIND && property === "value") return "Players may not set or roll a die.";
  if (!property) return `Players may not change this on a ${shortName(kind)}.`;
  return `Players may not change the ${PROPERTY_NAMES[property]} of a ${shortName(kind)}.`;
}

/**
 * Why a `table.update` patch is refused, null when its keys are valid (`clean_table_patch`, in
 * its order): a non-empty `{name?, settings?}`, a name with text, settings without the read-only
 * cloth image or unknown keys.
 * @param {unknown} patch
 * @returns {Refusal | null}
 */
function tablePatchRefusal(patch) {
  const filled = (/** @type {unknown} */ value) =>
    !!value && typeof value === "object" && !Array.isArray(value) && Object.keys(value).length > 0;
  if (!filled(patch)) return refusal("patch must be a non-empty object");
  for (const [field, value] of Object.entries(/** @type {Record<string, unknown>} */ (patch))) {
    if (!TABLE_PATCH_KEYS.includes(field)) return refusal(`unknown field ${field}`);
    if (field === "name") {
      if (typeof value !== "string" || !value.trim()) return refusal("name must not be empty");
      continue;
    }
    if (!filled(value)) return refusal("settings must be a non-empty object");
    for (const key of Object.keys(/** @type {object} */ (value))) {
      if (key === "cloth_image_url") return refusal("cloth_image_url is read-only");
      if (!SETTINGS_PATCH_KEYS.includes(key)) return refusal(`unknown field ${key}`);
      const invalid = settingRefusal(key, /** @type {Record<string, unknown>} */ (value)[key]);
      if (invalid) return refusal(invalid);
    }
  }
  return null;
}

/** The ranges of `table_settings.py` (and `protocol.clean_unit`, `clean_amount`). */
const SETTING_LIMITS = Object.freeze({
  gridSize: { low: 8, high: 1000 },
  gridAmount: 1000,
  patternScale: { low: 0.25, high: 4 },
  viewCoord: 1e6,
  viewScale: { low: 0.1, high: 6 },
  effectIntensity: { low: 0.1, high: 1 },
});

/**
 * Why a setting's value is refused, "" when it is valid: `table_settings.clean_settings_patch`
 * value by value, with its texts (payload.invalid). The table keeps what it had.
 * @param {string} key
 * @param {unknown} value
 */
function settingRefusal(key, value) {
  const isObject = (/** @type {unknown} */ item) => !!item && typeof item === "object" && !Array.isArray(item);
  const number = (/** @type {string} */ field, /** @type {unknown} */ item, /** @type {{low: number, high: number}} */ { low, high }) => {
    if (typeof item !== "number") return `${field} must be a number`;
    return Number.isFinite(item) && item >= low && item <= high ? "" : `${field} is out of range`;
  };
  const color = (/** @type {string} */ field, /** @type {unknown} */ item) =>
    typeof item === "string" && /^#[0-9a-f]{6}$/i.test(item) ? "" : `${field} must be a colour like #1a2b3c`;
  const boolean = (/** @type {string} */ field, /** @type {unknown} */ item) => (typeof item === "boolean" ? "" : `${field} must be a boolean`);
  /** @param {Record<string, unknown>} parts @param {(field: string, item: unknown) => string | null} check */
  const each = (parts, check) => {
    for (const [field, item] of Object.entries(parts)) {
      const why = check(field, item);
      if (why === null) return `unknown field ${field}`;
      if (why) return why;
    }
    return "";
  };
  const limits = SETTING_LIMITS;
  switch (key) {
    case "background_color":
      return color("background_color", value);
    case "cursors":
      return boolean("cursors", value);
    case "pattern":
      if (!isObject(value)) return "pattern must be an object";
      return each(/** @type {Record<string, unknown>} */ (value), (field, item) => {
        if (field === "enabled") return boolean("enabled", item);
        if (field === "key") return typeof item === "string" && (item === IMAGE_PATTERN || patternDef(item)) ? "" : "unknown pattern";
        if (field === "color") return item === null ? "" : color("color", item);
        if (field === "opacity") return number("opacity", item, { low: 0, high: 1 });
        if (field === "scale") return number("scale", item, limits.patternScale);
        return null;
      });
    case "start_view": {
      if (value === null) return "";
      const fields = isObject(value) ? Object.keys(/** @type {object} */ (value)).sort().join() : "";
      if (fields !== "scale,x,y") return "start_view must be an object with x, y and scale";
      const view = /** @type {Record<string, unknown>} */ (value);
      const coord = { low: -limits.viewCoord, high: limits.viewCoord };
      return number("x", view.x, coord) || number("y", view.y, coord) || number("scale", view.scale, limits.viewScale);
    }
    case "effect":
      if (!isObject(value)) return "effect must be an object";
      return each(/** @type {Record<string, unknown>} */ (value), (field, item) => {
        // `table_settings.clean_effect_kind`: a registered effect or none, a legacy id as its new
        // one (the change hunk writes it). An id without its plugin stays stored, but isn't set.
        if (field === "kind") return typeof item === "string" && isEffectKind(item) ? "" : "unknown effect";
        if (field === "layer") return item === "below" || item === "above" ? "" : "layer must be below or above";
        if (field === "intensity") return number("intensity", item, limits.effectIntensity);
        return null;
      });
    case "player_permissions": {
      if (!isObject(value)) return "player_permissions must be an object";
      const defaults = /** @type {Record<string, any>} */ (readPermissions(null));
      return each(/** @type {Record<string, unknown>} */ (value), (field, item) => {
        if (/** @type {readonly string[]} */ (PERMISSION_KINDS).includes(field)) {
          if (!isObject(item)) return `${field} must be an object`;
          return each(/** @type {Record<string, unknown>} */ (item), (name, toggle) => (name in defaults[field] ? boolean(name, toggle) : null));
        }
        if (field === "ping" || field === "edit_all") return boolean(field, item);
        return null;
      });
    }
    case "grid_defaults":
      if (!isObject(value)) return "grid_defaults must be an object";
      return each(/** @type {Record<string, unknown>} */ (value), (field, item) => {
        if (field === "size") return number("size", item, limits.gridSize);
        if (field === "color") return color("color", item);
        if (field === "opacity") return number("opacity", item, { low: 0, high: 1 });
        if (field === "unit") return item === "m" || item === "ft" ? "" : "unit must be m or ft";
        if (field === "amount") {
          if (typeof item !== "number") return "amount must be a number";
          const rounded = Math.round(item * 100) / 100;
          return Number.isFinite(item) && rounded > 0 && rounded <= limits.gridAmount ? "" : "amount is out of range";
        }
        return null;
      });
    default:
      return "";
  }
}

/**
 * Why a preview's patch is refused, null when it may go out (`TableConsumer.preview_object`): box
 * fields only, and a path's nodes (2 to 200) as its only data, so others see a vertex drag.
 * @param {ObjectData} object
 * @param {any} patch
 * @returns {Refusal | null}
 */
function previewRefusal(object, patch) {
  if (!patch || typeof patch !== "object" || Array.isArray(patch)) return refusal("patch must be an object");
  const { data, ...box } = patch;
  if (data !== undefined && object.kind === PATH_KIND) {
    if (!data || typeof data !== "object" || Object.keys(data).join() !== "nodes") return refusal("previews may only change a path's nodes");
    const count = Array.isArray(data.nodes) ? data.nodes.length : 0;
    if (count < PATH_LIMITS.minNodes || count > PATH_LIMITS.maxNodes) return refusal(`a path has ${PATH_LIMITS.minNodes} to ${PATH_LIMITS.maxNodes} nodes`);
  }
  const forbidden = Object.keys(data !== undefined && object.kind !== PATH_KIND ? patch : box).filter((key) => !TRANSFORM_FIELDS.includes(key)).sort();
  return forbidden.length ? refusal(`not allowed to change ${forbidden.join(", ")}`) : null;
}

/**
 * Why a toss's hint is refused, "" when it is valid (`protocol.clean_fling`): an object with a
 * whole `ms` from 0 to `FLING_MAX_MS` and, at most, `roll: true`.
 * @param {any} fling
 */
function flingRefusal(fling) {
  const keys = fling && typeof fling === "object" && !Array.isArray(fling) ? Object.keys(fling) : [];
  if (!keys.length || keys.some((key) => key !== "ms" && key !== "roll")) return "fling must be an object with ms and optionally roll";
  if (!Number.isInteger(fling.ms) || fling.ms < 0 || fling.ms > FLING_MAX_MS) {
    return `fling ms must be a whole number from 0 to ${FLING_MAX_MS}`;
  }
  if ("roll" in fling && fling.roll !== true) return "fling roll may only be true";
  return "";
}

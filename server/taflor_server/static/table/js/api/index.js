// @ts-check
/**
 * `@taflor/api` (SPEC §7.1, §7.5, §10.8): the one core module a plugin may import, by that name
 * through the page's import map. Every export is API surface (§13.4), so the list stays short
 * (decision D5); helpers come with the base plugins that need them (`effects` for the table
 * effects, `frames` for the token and image frames and `paths.decor` for the path styles, all
 * experimental), nothing of three.js.
 *
 * ```js
 * // @plugin/sea-pack/index.js
 * import { Emitter } from "@taflor/api";
 *
 * /** @type {import("@taflor/api").Plugin} *\/
 * export default {
 *   async activate(ctx) { ctx.registry.tableEffects.register("seagulls", def); },
 * };
 * ```
 */

export { Emitter } from "../Emitter.js";
/**
 * The id of a registry entry as a class or data attribute holds it (SPEC §7.11, D6): a plugin's
 * `<plugin>:<name>` written `<plugin>--<name>`, so its CSS selects it without escapes
 * (`[data-frame="token-frames--crystal"]`).
 */
export { cssId } from "../plugins/ids.js";
/**
 * The shared parts of the table effects (`tableEffects`, §7.6) that the bundled effect plugins
 * draw with. **Experimental:** it may change within API 1.x until a third-party effect plugin
 * needs it (§13.4).
 */
export * as effects from "./effects.js";
/**
 * The base class of a kind's objects (§7.7) and the helpers the bundled kind plugins import
 * (D21), and `frames` and `pings`, the helpers the bundled frame and ping plugins (sea-pack's
 * frames and pings among them) share with the core. **Experimental:** they may change within
 * API 1.x until a third-party plugin of their kind needs them (§13.4).
 */
export * as frames from "./frames.js";
export * as pings from "./pings.js";
export { TableObject } from "../objects/TableObject.js";
export * as kinds from "./kinds.js";
export * as paths from "./paths.js";

/** @typedef {import("./effects.js").EffectDef} EffectDef  a `tableEffects` def (§7.6), experimental */
/** @typedef {import("./effects.js").EffectView} EffectView  experimental (`effects`) */
/** @typedef {import("./effects.js").TableEffect} TableEffect  experimental (`effects`) */
/** @typedef {import("./effects.js").PatternLayer} PatternLayer  experimental (`effects`) */
/** @typedef {import("./tokenFrames.js").Outline} TokenFrameOutline  what a `tokenFrames` builder draws along, experimental */
/** @typedef {import("./tokenFrames.js").Spot} TokenFrameSpot  experimental (`frames`) */
/** @typedef {import("./tokenFrames.js").FrameMarkup} TokenFrameMarkup  what a `tokenFrames` builder returns, experimental */
/** @typedef {import("./imageFrames.js").ImageFrameDef} ImageFrameDef  an `imageFrames` def (§7.6), experimental */
/** @typedef {import("./imageFrames.js").FrameBox} ImageFrameBox  experimental (`frames`) */
/** @typedef {import("./imageFrames.js").FrameSource} ImageFrameSource  experimental (`frames`) */
/** @typedef {import("./paths.js").PathRenderContext} PathRenderContext  experimental (`paths`) */
/** @typedef {import("./paths.js").PathStyle} PathStyle  a `pathStyles` def, experimental */
/** @typedef {import("./paths.js").PathMotion} PathMotion  a `pathMotions` def, experimental */
/** @typedef {import("./paths.js").PathMarker} PathMarker  a `pathMarkers` def, experimental */
/** @typedef {import("./paths.js").Stamp} Stamp  experimental */
/** @typedef {import("../Ping.js").PingStyleDef} PingStyleDef  a `pingStyles` def (§7.6) */
/** @typedef {import("../cursorStyles.js").CursorStyleDef} CursorStyleDef  a `cursorStyles` def (§7.6) */
/** @typedef {import("../userTrails.js").TrailStyleDef} TrailStyleDef  a `trails` def (§7.6) */
/** @typedef {import("./imageOverlays.js").ImageOverlayDef} ImageOverlayDef  a `ctx.ui.imageOverlay` def (§7.9), since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayHandle} OverlayHandle  since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayHandlers} OverlayHandlers  since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayView} OverlayView  since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayPoint} OverlayPoint  since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayBox} OverlayBox  since 1.1 */
/** @typedef {import("./imageOverlays.js").OverlayObject} OverlayObject  since 1.1 */

/** The plugin API this client implements (`api` of a manifest is a range over it, §7.3). */
export const API_VERSION = "1.3.0";

/**
 * The `ctx` a plugin's `activate` gets (§7.5): frozen, made per plugin by the loader. Members of
 * §7.5 that are missing here come with later versions of the client.
 * @typedef {Object} PluginContext
 * @property {{id: string, version: string, settings: Readonly<Record<string, unknown>>,
 *   assetUrl: (path: string) => string, t: (key: string, vars?: Record<string, unknown>) => string}} plugin
 * @property {{readonly userId: number | null, readonly role: string, readonly isGm: boolean}} me
 * @property {{may: (kind: string, what: string) => boolean, mayEdit: (object: any) => boolean,
 *   readonly seesHidden: boolean, readonly readOnly: boolean,
 *   on: (event: "change", handler: () => void) => () => void}} access
 * @property {Readonly<Record<string, any>>} host  the page's host providers (§3.5)
 * @property {Readonly<Record<string, PluginRegistry>>} registry  one per registry of §7.6
 * @property {{request: (callback: (time: number, dt: number) => void,
 *   options?: {fps?: number, perfKey?: string, still?: () => void}) => () => void}} frame
 * @property {{enabled: (key: string) => boolean, readonly reduced: boolean,
 *   on: (event: "change", handler: () => void) => () => void}} perf
 * @property {{get: (key: string) => unknown, set: (key: string, value: unknown) => Promise<unknown>}} prefs
 * @property {{get: (key: string) => unknown, set: (key: string, value: unknown) => void}} local
 * @property {PluginUi} ui
 * @property {PluginTools} tools
 * @property {PluginObjectsApi} objects  since 1.2
 * @property {PluginTableApi} table  since 1.2
 * @property {(fn: () => void | Promise<void>) => void} dispose
 * @property {{warn: (...args: unknown[]) => void, error: (...args: unknown[]) => void}} log
 */

/**
 * An object of the table as `ctx.objects` gives it (§6.5), since 1.2: a frozen copy of what this user's
 * client has. `kind` is the full id (`note`, `sea-pack:buoy`), `data` the kind's own values with the
 * plugins' parts under `data.ext.<plugin id>`. Since 1.3 a player's client gets only the keys that the
 * manifest's `dataPolicies` show players, and no part of a plugin the game doesn't load. Only a game master's client has `hidden` and `fogged` objects. Fields that
 * aren't listed here are the core's and may change.
 * @typedef {Object} ObjectView
 * @property {string} id
 * @property {string} kind
 * @property {string} name
 * @property {number} x  the left edge before the rotation, in world px, `y` the top one
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation  degrees, around the centre
 * @property {number} z
 * @property {"map" | "objects" | "tokens"} layer
 * @property {boolean} hidden
 * @property {boolean} locked
 * @property {string | null} url  the picture, audio or video of a kind with a file
 * @property {readonly number[]} controlled_by  user ids
 * @property {Readonly<Record<string, any>>} data
 * @property {Readonly<{provider: string, kind: string, id: string}> | null} [source]  what a token stands for
 * @property {string} [html]  a note's text as the server renders it
 * @property {boolean} [fogged]  in unexplored fog
 * @property {Readonly<Record<string, any>>} [meta]  what the host adds, by its id
 */

/**
 * `ctx.objects` (§7.5), since 1.2: the table's objects. Reading needs no permission. `create`, `update`
 * and `delete` need `objects.write` in the manifest's `permissions`, and the server checks them like the
 * user's own changes. They reject with an error whose `code` is the refusal's, or null without an
 * answer: the write was not sent, or the connection was lost and the server may have done it. Nothing
 * is queued while the table is offline.
 * @typedef {Object} PluginObjectsApi
 * @property {(id: string) => ObjectView | null} get  the same copy until the object changes
 * @property {(filter?: {kind?: string, layer?: string} | ((object: ObjectView) => unknown)) => ObjectView[]} all
 * @property {(kind: string, props?: Record<string, any>) => Promise<string>} create  resolves with the new
 *   id once `get()` gives the object (which stays null for a player's marker in unexplored fog: players
 *   don't receive it). A kind of the plugin's own goes by its short name, before a core
 *   kind of the same name
 * @property {(id: string, patch: Record<string, any>) => Promise<void>} update  only the fields to change;
 *   `data` merges key by key, `data.ext` plugin by plugin. Another plugin's `data.ext` is refused
 * @property {(id: string) => Promise<void>} delete
 * @property {((event: "added" | "changed" | "removed", handler: (object: ObjectView) => void) => () => void)
 *   & ((event: "state", handler: () => void) => () => void)} on  quiet during a full state, after which
 *   `state` fires, and for an object this user is dragging
 */

/**
 * `ctx.table` (§7.5), since 1.2: the table, and what the plugin keeps on it (`table.ext.<id>`, its
 * own only). Everyone at the table receives that value, players and viewers too.
 * @typedef {Object} PluginTableApi
 * @property {Readonly<{id: number | string, name: string}> | null} info  live and read-only; null until
 *   the table's first state arrived, which is after `activate`
 * @property {() => Readonly<Record<string, any>> | null} ext  what the plugin keeps, a frozen copy, or
 *   null for nothing; the same copy until the value changes
 * @property {(value: Record<string, any> | null) => Promise<void>} setExt  replaces the whole value, null
 *   removes it, at most 64 KiB as JSON. Resolves once `ext()` gives the new value. Rejects with an
 *   error whose `code` is the refusal's (`role.denied` for anyone but a GM, `payload.invalid`,
 *   `payload.too_large`, `plugin.disabled`), or null without an answer: it was not sent, or the
 *   connection was lost and the server may have saved the value (`ext()` tells after the reconnect)
 * @property {(event: "change", handler: () => void) => () => void} on  `info` or `ext()` changed, through
 *   whomever: with the first state, after a reconnect and for the sender too
 */

/**
 * A tool of the table's tool chain (§7.8). The chain asks the tools by `slot` (modal, draw,
 * object, background), then in registration order: a press until one returns true, a key until
 * a binding takes it, Escape until one `escape` returns true. A tool with `activate` gets
 * presses, moves and releases only while it is the active one (one at a time; activating one
 * deactivates the other, the ruler included), and Escape too; a tool in the "modal" slot (before
 * the core's tools) must have `activate` when it takes presses or Escape. With a `label` it also gets a HUD button in the
 * "tools" group that switches it. Without `gate` it takes part while the table is not
 * read-only. Every callback goes through the plugin's guard.
 * @typedef {Object} PluginToolDef
 * @property {string} id
 * @property {"modal" | "draw" | "object" | "background"} slot
 * @property {string} [label]
 * @property {string} [icon]
 * @property {(access: any) => boolean} [gate]
 * @property {() => void} [activate]
 * @property {() => void} [deactivate]
 * @property {(event: PointerEvent, at: {x: number, y: number}) => boolean} [pointerDown]  `at`: the world point
 * @property {(event: PointerEvent, at: {x: number, y: number}) => void} [pointerMove]
 * @property {(event: PointerEvent, at: {x: number, y: number}) => void} [pointerUp]
 * @property {{key: string, mod?: string, run: (event: KeyboardEvent) => boolean | void}[]} [keys]
 *   `key` as `KeyboardEvent.key`; `mod` "ctrl" (⌘ too), "alt", "shift", combined with "+", or
 *   "any"; without `mod` the key without Ctrl/⌘ and Alt. `run` returning false leaves the key to
 *   the chain, else its default is prevented. A key another owner's binding takes stays off and
 *   is reported (D12) until the GM resolves the conflict
 * @property {() => boolean} [escape]  true: Escape closed something of the tool
 * @property {() => boolean} [modal]  while true the table's keys stay off
 * @property {boolean} [readOnlyCancel]  deactivated when the table turns read-only
 */

/**
 * `ctx.tools` (§7.8): the plugin's tools in the table's tool chain.
 * @typedef {Object} PluginTools
 * @property {(def: PluginToolDef) => () => void} register
 * @property {(id: string) => boolean} activate  whether it is active now (its gate may refuse)
 * @property {(id: string) => void} deactivate
 * @property {(id: string) => boolean} isActive
 */

/**
 * The chrome as a plugin reaches it (§7.9): a toast, and the mount points. Every call returns
 * what takes its entry back; all of them go when the plugin stops. A label is one of the plugin's
 * own label keys (`ctx.plugin.t`) or text; ids are short names, namespaced with the plugin's id.
 * The plugin gets a slot, never the core's markup: `mount(el)` fills an element the core made.
 * @typedef {Object} PluginUi
 * @property {(message: string, level?: "info" | "error") => void} notify
 * @property {{contribute: (def: {id: string, label: string, icon?: string, group?: string,
 *   when?: (access: any) => boolean, run: (at: {x: number, y: number}) => void}) => () => void}} addMenu
 *   an entry of the "Add" menu; `group` is one of the core's (pieces, content, mark, sources);
 *   without `when` it shows while the table is not read-only
 * @property {{button: (def: {id: string, label: string, icon?: string, group?: string,
 *   gate?: (access: any) => boolean, toggle?: () => boolean, run: () => void}) => () => void}} hud
 *   a HUD button; `group` is one of create, settings, panels, tools (the default), find; without
 *   `gate` it shows while the table is not read-only
 * @property {{tab: (def: {id: string, label: string, gate?: (access: any) => boolean,
 *   mount: (el: HTMLElement) => (void | (() => void))}) => () => void}} settings
 *   a settings tab after the core's; `mount` fills its pane the first time it shows
 * @property {{section: (def: {id: string, label: string,
 *   mount: (el: HTMLElement, prefs: Record<string, any>) => (void | ((prefs: Record<string, any>) => void))}) => () => void}} looks
 *   a section of the Appearance tab
 * @property {(def: {id: string, isOpen: () => boolean}) => () => void} modal
 *   an overlay of the plugin: the table's keys stay off while it is open
 * @property {{contribute: (where: string, build: (target: any, selection: any[], at: {x: number, y: number}, access: any) =>
 *   {label: string, action: () => void, danger?: boolean, checked?: boolean, separator?: boolean}[],
 *   options?: {group?: string, order?: number}) => () => void}} contextMenu
 *   context menu items where "table", "object", "selection" or a kind id applies; `group` one of
 *   sheet, dice, marker, visibility, arrange, library, view, combat, light, plugin (the default),
 *   credits, showcase, delete; no menu opens on a read-only table
 * @property {{fieldset: (kindOrStar: string, def: {id: string, label: string, when?: (objects: any[], access: any) => boolean,
 *   mount: (el: HTMLElement, objects: any[], update: (patch: Record<string, any>, final?: boolean) => void) =>
 *   (void | ((objects: any[]) => void))}) => () => void}} inspector
 *   an inspector fieldset after the core's; without `when` it shows while the user may edit the
 *   objects; `mount` runs once, what it returns with every update
 * @property {{open: (def: {id: string, label: string, gate?: (access: any) => boolean,
 *   mount: (el: HTMLElement) => (void | (() => void))}) => () => void}} drawer
 *   the side drawer of the pickers, one at a time; closes when another opens, with its button,
 *   when `gate` turns false (default: not read-only), and with the returned function
 * @property {(def: import("./imageOverlays.js").ImageOverlayDef) => () => void} imageOverlay
 *   since 1.1: an element on images and maps, above the picture and below its grid, fog and frame,
 *   with points that can be clicked; `mount` runs once per object that `match` takes
 *
 * Every `mount` is synchronous: a promise it returns is not awaited, its teardown would be lost
 * (the client warns).
 */

/**
 * One registry as a plugin sees it (§7.6): it registers the short names its manifest declares.
 * @typedef {Object} PluginRegistry
 * @property {(name: string, def: any) => () => void} register
 * @property {(id: string) => any} get
 * @property {(id: string | null | undefined) => {id: string, def: any, owner: string} | null} resolve
 * @property {() => {id: string, def: any, owner: string}[]} list
 * @property {(event: "change", handler: (change: {type: "added" | "removed", id: string, owner: string}) => void) => () => void} on
 */

/**
 * What a plugin's entry module exports as default (§7.4 step 3).
 * @typedef {Object} Plugin
 * @property {(ctx: PluginContext) => void | Promise<void>} activate  has 5 s
 * @property {() => void | Promise<void>} [deactivate]
 */

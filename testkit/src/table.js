// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// `fakeTable()` is a real `Table` (its prototype, so every method and getter is the real one)
// without the DOM: every field the constructor sets exists, as a working fake (store, selection,
// actions, camera, access, ...) or as an inert component that accepts any call. Tests override
// only what they look at, so a method that starts reading another field doesn't break them.
// The client's `tests/js/test_fakes.mjs` keeps `TABLE_FIELDS` equal to the constructor's fields.
// Moved here from the client's tests/js/fakes.mjs, which re-exports it.
import "./env.js";

import { Access } from "../../server/taflor_server/static/table/js/access.js";
import { Emitter } from "../../server/taflor_server/static/table/js/Emitter.js";
import { fakeHost } from "./host.js";
import { GmActions } from "../../server/taflor_server/static/table/js/GmActions.js";
import { Mounts } from "../../server/taflor_server/static/table/js/plugins/mounts.js";
import { ObjectStore } from "../../server/taflor_server/static/table/js/ObjectStore.js";
import { kindDef } from "../../server/taflor_server/static/table/js/objects/registry.js";
import { readPingStyle } from "../../server/taflor_server/static/table/js/Ping.js";
import { PressGuard } from "../../server/taflor_server/static/table/js/pressGuard.js";
import { Selection } from "../../server/taflor_server/static/table/js/Selection.js";
import { Table } from "../../server/taflor_server/static/table/js/Table.js";
import { TableMenu } from "../../server/taflor_server/static/table/js/TableMenu.js";
import { Tools } from "../../server/taflor_server/static/table/js/tools.js";

export { Table };

/**
 * A stand-in that accepts everything: any property is another inert value, any call returns
 * undefined. `fields` are real values that win over that.
 * @param {Record<string, any>} [fields]
 */
export function inert(fields = {}) {
  const values = new Map(Object.entries(fields));
  return new Proxy(function inertComponent() {}, {
    get(_target, key) {
      if (typeof key === "symbol" || key === "then") return undefined;
      if (!values.has(key)) values.set(key, inert());
      return values.get(key);
    },
    set(_target, key, value) {
      values.set(key, value);
      return true;
    },
    has: (_target, key) => values.has(key),
    apply: () => undefined,
  });
}

/**
 * A camera without zoom or pan: screen and world coordinates are the same. Its events are real
 * (`on` returns the off, `emit` sends one), so a listener comes off again as on the page.
 */
export function fakeCamera(fields = {}) {
  const events = new Emitter();
  return inert({
    on: (/** @type {string} */ event, /** @type {(payload: any) => void} */ handler) => events.on(event, handler),
    emit: (/** @type {string} */ event, /** @type {any} */ payload) => events.emit(event, payload),
    scale: 1,
    screenToWorld: (x, y) => ({ x, y }),
    worldToScreen: (x, y) => ({ x, y }),
    center: () => ({ x: 0, y: 0 }),
    ...fields,
  });
}

/**
 * The real store, filled without the DOM: `objects` are plain `{id, kind, data}` rows, given their
 * kind's def like a real object (`kindDef`), from `registries` (a `mountPlugin`'s `registry`, so a
 * kind the mounted plugin registered is found) or else the page's. Its `me` is its access's
 * (`store.access`), so a test changes the role through either.
 * @param {{me?: object, table?: object | null, capabilities?: object | null, objects?: any[],
 *   registries?: import("../../server/taflor_server/static/table/js/plugins/registry.js").Registries}} [state]
 */
export function fakeStore({ me = {}, table = null, capabilities = null, objects = [], registries = undefined } = {}) {
  const store = new ObjectStore();
  store.me = { user_id: 1, is_gm: false, ...me };
  store.table = table;
  store.capabilities = capabilities;
  for (const object of objects) {
    object.kindDef ??= kindDef(object.kind, registries);
    store.objects.set(object.id, object);
  }
  return store;
}

/** Every field `Table`'s constructor sets, in its order. */
export const TABLE_FIELDS = Object.freeze([
  "root", "sync", "host", "plugins", "access", "accessDialog", "docAccessDialog", "_dialogLinks", "playerNames", "myCharacters", "skin", "viewport", "dots",
  "world", "layers", "overlay", "marquee", "pings", "_glideTarget", "camera",
  "cloth", "clothPattern", "effects", "ghostCursors", "cursorsOn", "_online", "_syncStatus", "cursorShare", "store",
  "tokenMotion", "imageEffects", "offscreen", "propLayer", "rulers", "selection",
  "transformer", "stepArrows", "menu", "tableMenu", "containers", "chrome", "accessFollowers", "uploader", "looks", "_noteFits", "_notesToFit", "actions", "inspector",
  "dice", "dicePanel", "diceLog", "looksPanel", "settings",
  "combat", "initiativePrompt", "sheets", "characterPanel", "showcase", "mounts", "tools", "imageOverlays", "hud", "masterLock", "addMenu", "savedViewsMenu",
  "_myTokenId", "tokenPicker", "propPicker", "drawers", "_charactersButton", "markerViews", "libraries", "libraryPicker", "mapPanel",
  "savedViews", "startView", "pingStyle", "cursorSection", "_busyToast",
  "_queuedNotice", "touch", "_spaceHeld", "_panKeysHeld", "_keyPanFast", "taps", "pressGuard",
  "uploadDialog", "keepAsPrompt", "replaceDialog", "keptObjects", "_lastPaste", "_throttledAt", "_refusalHandlers", "_flingThrottledAt", "_tossed",
]);

/** Fields that stay null until their feature exists (no URL, no preferences, a viewer, ...). */
const OPTIONAL = new Set(["accessDialog", "docAccessDialog", "pings", "_glideTarget", "dicePanel", "diceLog", "looksPanel",
  "characterPanel", "startView", "cursorSection", "_busyToast", "_lastPaste", "_tossed", "_myTokenId", "markerViews", "_charactersButton"]);

/**
 * A `Table` for one test. `overrides` replace fields (getters too: `isMaster: true` shadows the
 * real one); a getter-backed state is better set through its source (`store.me`, `store.table`,
 * `access.pageRole`). A plain `store` object gets an `access` that shares its `me`.
 * @param {Record<string, any>} [overrides]
 */
export function fakeTable(overrides = {}) {
  const table = Object.create(Table.prototype);
  for (const field of TABLE_FIELDS) table[field] = OPTIONAL.has(field) ? null : inert();
  const store = overrides.store || fakeStore();
  store.access ??= new Access({ me: store.me });
  const sync = overrides.sync || inert();
  Object.assign(table, {
    access: store.access,
    _dialogLinks: { loginUrl: null, backUrl: null },
    playerNames: new Map(),
    myCharacters: [],
    layers: {},
    camera: fakeCamera(),
    cursorsOn: true,
    _online: false,
    store,
    sync,
    // The GM's listings, as most tables have them; a test drops or adds providers on `host`.
    host: fakeHost({ host: { tokens: { sourcesUrl: "/sources/" }, props: { url: "/props/" } } }),
    plugins: [],
    // The host's sheets: the four keys, so every kind of the host's sources opens its panel.
    sheets: { has: () => true, page: (kind, id) => `/${kind}/${id}/`, origins: [], v1: false, kinds: [] },
    selection: new Selection(),
    actions: new GmActions(store, sync, () => {}, { canArrange: (object) => table.access.mayEdit(object) }),
    // Real, as they only act through the table.
    tableMenu: new TableMenu(table),
    mounts: new Mounts(),
    tools: new Tools(),
    containers: new Map(),
    chrome: new Set(),
    accessFollowers: new Set(),
    savedViews: [],
    libraries: [],
    keptObjects: new Map(),
    pingStyle: readPingStyle(undefined),
    _queuedNotice: false,
    _spaceHeld: false,
    _keyPanFast: false,
    _panKeysHeld: new Set(),
    _noteFits: new Map(),
    _notesToFit: new Map(),
    pressGuard: new PressGuard(),
    _refusalHandlers: new Set(),
  });
  Object.defineProperties(table, Object.getOwnPropertyDescriptors(overrides));
  // The modal layers ask the table's fields when a key comes, as on the page.
  if (table.mounts instanceof Mounts) {
    table._mountModals();
    if (table.tableMenu instanceof TableMenu) table._mountMenus();
  }
  // The tool chain, as on the page: presses, keys and Escape reach the table's fields through it.
  if (table.tools instanceof Tools) table._mountTools();
  return table;
}

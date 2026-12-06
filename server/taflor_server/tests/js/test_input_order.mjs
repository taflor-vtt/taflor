// The table's input orders (S4-B9, SPEC §7.8): what a press, a key, Escape, a right click and a
// pinch do in every state of the tools, against a snapshot taken before the fixed chains became
// the ordered tool list. Each case runs on a real `Table` (fakeTable) whose tools and panels are
// spies: the snapshot holds the calls they got, in order, and whether the event's default was
// prevented. Run with UPDATE_SNAPSHOT=1 to write it again (only for a wanted change of order).
// The ruler is the measure plugin's tool since S4-E9a: its own test has its place in the chain.
// The pen is the plugin paths' since S4-E9b: its tool def (`pathTool`) runs here over a spy of
// its `PathTool`, registered right before the pan keys as its kind's `attach` does.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import test from "node:test";

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { CORE_OWNER } = await import("../../static/table/js/plugins/registry.js");
// GM info and the dice keys come with the bundled plugins gminfo and dice (their kinds'
// `attach`): GM info's search key and card step, the dice keys right before the pan keys.
await (await import("./bundled.mjs")).startBundled("gminfo");
const { cardChrome, cardEscape, searchKey } = await import("../../plugins/gminfo/main.js");
const { diceTool } = await import("../../plugins/dice/main.js");
const { pathTool } = await import("../../plugins/paths/main.js");
const { PathTool } = await import("../../plugins/paths/PathTool.js");

const SNAPSHOT = new URL("./snapshots/input-order.json", import.meta.url);

/** What the current case calls, in order. */
let log = [];
/** The current case's state. @type {Record<string, any>} */
let S = {};

/** An argument as the log shows it: primitives, ids, lists of ids. */
function show(value) {
  if (value === null || value === undefined || typeof value !== "object") return String(value);
  if (Array.isArray(value)) return `[${value.map(show).join(",")}]`;
  if (value instanceof Set) return `[${[...value].map(show).join(",")}]`;
  if ("id" in value) return String(value.id);
  if ("pointerId" in value || "key" in value) return "ev";
  return "·";
}

/**
 * A component whose calls are logged. `state` is read without a trace (getters on `S`); `effects`
 * are logged and answer; every other member is a logged no-op.
 */
function spy(name, state = {}, effects = {}) {
  return new Proxy({}, {
    get(_target, key) {
      if (typeof key === "symbol" || key === "then") return undefined;
      if (key in state) return state[key];
      return (...args) => {
        log.push(`${name}.${key}(${args.map(show).join(",")})`);
        return effects[key]?.(...args);
      };
    },
    set(_target, key, value) {
      state[key] = value;
      return true;
    },
    has: (_target, key) => key in state || key in effects,
  });
}

/** A DOM element stand-in for event targets. */
class El {
  constructor(tag, flags = {}) {
    this.tagName = tag;
    this.flags = flags;
    this.isContentEditable = false;
    this.parentElement = null;
    this.dataset = { objectId: flags.objectId, kind: flags.gminfo ? "gminfo:gminfo" : undefined };
  }
  closest(selector) {
    const f = this.flags;
    if (selector === "[data-object-id]") return f.objectId ? this : null;
    if (selector === "[data-handle]") return f.handle ? this : null;
    if (selector === "[data-kind]") return f.gminfo ? this : null;
    if (selector.startsWith("[role=")) return f.arrows ? this : null;
    if (selector.startsWith("button, a[href]")) return f.interactive ? this : null;
    if (selector.startsWith("button, input")) return f.interactive ? this : null;
    return null;
  }
}
globalThis.Element ??= El;
globalThis.HTMLElement ??= El;
globalThis.Node ??= El;
Object.setPrototypeOf(El.prototype, globalThis.HTMLElement.prototype === El.prototype ? Object.prototype : globalThis.HTMLElement.prototype);

const TARGETS = {
  table: () => new El("DIV"),
  interactive: () => new El("BUTTON", { interactive: true }),
  note: () => new El("DIV", { objectId: "note" }),
  locked: () => new El("DIV", { objectId: "locked" }),
  token: () => new El("DIV", { objectId: "tok" }),
  handle: () => new El("DIV", { handle: true }),
  gminfo: () => new El("DIV", { objectId: "pin", gminfo: true }),
  input: () => new El("INPUT"),
  arrows: () => new El("DIV", { arrows: true }),
};

const row = (id, kind, extra = {}) => ({
  id, kind,
  data: { id, kind, x: 1000, y: 1000, width: 50, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [], data: {}, ...extra },
});

/** A GM's table whose tools and panels are spies reading `S`. */
function makeTable() {
  const store = fakeStore({
    me: { user_id: 1, is_gm: true },
    table: { id: 1 },
    capabilities: ["core", "players"],
    objects: [row("note", "note"), row("locked", "note", { locked: true }), row("tok", "token", { layer: "tokens" }), row("pin", "gminfo:gminfo")],
  });
  const logged = (name) => (...args) => log.push(`table.${name}(${args.map(show).join(",")})`);
  const table = fakeTable({
    store,
    // Space held shows on the viewport (`Table._setSpace`): the pen leaves the press to the pan.
    viewport: spy("viewport", { classList: { contains: (name) => name === "is-space-held" && S.space === true } }),
    transformer: spy("transformer", { get isActive() { return S.transformer; } }),
    camera: spy("camera", {
      get isPanning() { return S.panning; },
      rect: { left: 0, top: 0 },
      scale: 1,
      worldToScreen: (x, y) => ({ x, y }),
      screenToWorld: (x, y) => ({ x, y }),
    }),
    marquee: spy("marquee", { get active() { return S.marquee; } }),
    taps: spy("taps", { get press() { return S.press ?? null; }, lastTapAt: -1e9, pressFired: false, get longPressAt() { return S.longPressAt ?? -1e9; } }),
    mapPanel: spy("map", { get fitting() { return S.map === "fitting"; } }, { handlePointerDown: () => S.map !== "none" }),
    pressGuard: spy("pressGuard"),
    selection: spy("selection", {
      get size() { return S.selected.length; },
      get ids() { return new Set(S.selected); },
      has: (id) => S.selected.includes(id),
    }),
    diceKeys: spy("diceKeys", {}, { key: () => S.dice }),
    characterPanel: spy("characterPanel", { get isOpen() { return S.panel; } }),
    touch: spy("touch", { get touching() { return S.touching; } }),
    stepArrows: spy("stepArrows"),
    _setKeyPanFast: logged("_setKeyPanFast"),
    _setPanKey: logged("_setPanKey"),
    _setSpace: logged("_setSpace"),
    deleteSelection: logged("deleteSelection"),
    fitAll: logged("fitAll"),
    _zoomStep: logged("_zoomStep"),
    _openMenu: logged("_openMenu"),
    _keyOnTable: () => S.onTable,
  });
  table.mounts.modals.register("test", { isOpen: () => S.modal === true }, CORE_OWNER);
  const gmSearch = spy("gmSearch", { get enabled() { return S.gmSearch; } });
  const gmInfos = spy("gmInfos", { get openId() { return S.cardOpen ? "pin" : null; }, card: { keysPass: () => false } }, { closeByEscape: () => S.cardCloses });
  table.tools.register("gminfo:gm-search", searchKey(gmSearch), "gminfo");
  table.tools.register("gminfo:gminfo-card", cardEscape(table, gmInfos), "gminfo");
  table.chrome.add(cardChrome(gmInfos));
  // The tool's own key handling (`PathTool.key`), unlogged: what it calls is logged.
  const pen = spy("path", { get drawing() { return S.path === "drawing"; }, get editing() { return S.path === "editing" ? { id: "p" } : null; }, key(event) { return PathTool.prototype.key.call(this, event); } }, {
    handlePointerDown: () => S.pathTakes,
    deleteNode: () => S.nodeDeleted,
  });
  table.tools.register("paths:path", pathTool(pen, table), "paths");
  table.tools.register("dice:dice", diceTool(table.diceKeys), "dice");
  return table;
}

/** An event: its fields, and a logged `preventDefault`. */
function event(fields) {
  const ev = {
    pointerId: 1, isPrimary: true, pointerType: "mouse", button: 0, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false,
    clientX: 5, clientY: 5, timeStamp: 0, repeat: false, isComposing: false, defaultPrevented: false,
    ...fields,
    preventDefault() {
      if (!this.defaultPrevented) log.push("prevent");
      this.defaultPrevented = true;
    },
    stopPropagation() {
      log.push("stop");
    },
  };
  return ev;
}

/** Every combination of the dimensions, as state objects. */
function product(dimensions) {
  let states = [{}];
  for (const [key, values] of Object.entries(dimensions)) states = states.flatMap((state) => values.map((value) => ({ ...state, [key]: value })));
  return states;
}

const label = (state) => Object.entries(state).map(([key, value]) => `${key}=${Array.isArray(value) ? value.join("+") || "-" : value}`).join(" ");

/**
 * Run every event in every state: one line per state, the events' outcomes as indexes into
 * `outcomes` (what was logged, joined).
 */
function record(table, dimensions, events, run) {
  const states = product(dimensions);
  const outcomes = [];
  const index = new Map();
  const rows = [];
  for (const state of states) {
    const row = [];
    for (const [, make] of events) {
      S = { selected: [], ...state };
      log = [];
      run(table, make());
      const outcome = log.join(" ") || "-";
      if (!index.has(outcome)) {
        index.set(outcome, outcomes.length);
        outcomes.push(outcome);
      }
      row.push(index.get(outcome));
    }
    rows.push(row.join(" "));
  }
  return { dimensions, events: events.map(([name]) => name), outcomes, rows };
}

const POINTER_EVENTS = [
  ["L table", () => event({ target: TARGETS.table() })],
  ["L interactive", () => event({ target: TARGETS.interactive() })],
  ["L note", () => event({ target: TARGETS.note() })],
  ["L locked", () => event({ target: TARGETS.locked() })],
  ["L token", () => event({ target: TARGETS.token() })],
  ["L handle", () => event({ target: TARGETS.handle() })],
  ["L gminfo", () => event({ target: TARGETS.gminfo() })],
  ["L+shift note", () => event({ target: TARGETS.note(), shiftKey: true })],
  ["M table", () => event({ target: TARGETS.table(), button: 1 })],
  ["M interactive", () => event({ target: TARGETS.interactive(), button: 1 })],
  ["R table", () => event({ target: TARGETS.table(), button: 2 })],
  ["touch table", () => event({ target: TARGETS.table(), pointerType: "touch" })],
  ["touch note", () => event({ target: TARGETS.note(), pointerType: "touch" })],
  ["touch token", () => event({ target: TARGETS.token(), pointerType: "touch" })],
  ["touch handle", () => event({ target: TARGETS.handle(), pointerType: "touch" })],
  ["touch interactive", () => event({ target: TARGETS.interactive(), pointerType: "touch" })],
  ["touch 2nd", () => {
    S.press = { pointerId: 7 };
    return event({ target: TARGETS.table(), pointerType: "touch", isPrimary: false, pointerId: 8 });
  }],
];

const KEY_EVENTS = [
  ["Shift", { key: "Shift", code: "ShiftLeft" }],
  ["ctrl+k", { key: "k", code: "KeyK", ctrlKey: true }],
  ["meta+k", { key: "k", code: "KeyK", metaKey: true }],
  ["ctrl+shift+k", { key: "K", code: "KeyK", ctrlKey: true, shiftKey: true }],
  ["k", { key: "k", code: "KeyK" }],
  ["Enter", { key: "Enter", code: "Enter" }],
  ["Escape", { key: "Escape", code: "Escape" }],
  ["Delete", { key: "Delete", code: "Delete" }],
  ["Backspace", { key: "Backspace", code: "Backspace" }],
  ["m", { key: "m", code: "KeyM" }],
  ["M", { key: "M", code: "KeyM", shiftKey: true }],
  ["ctrl+m", { key: "m", code: "KeyM", ctrlKey: true }],
  ["r", { key: "r", code: "KeyR" }],
  ["1", { key: "1", code: "Digit1" }],
  ["ArrowUp", { key: "ArrowUp", code: "ArrowUp" }],
  ["shift+ArrowUp", { key: "ArrowUp", code: "ArrowUp", shiftKey: true }],
  ["ctrl+ArrowUp", { key: "ArrowUp", code: "ArrowUp", ctrlKey: true }],
  ["ArrowUp on a menu", { key: "ArrowUp", code: "ArrowUp", target: "arrows" }],
  ["w", { key: "w", code: "KeyW" }],
  ["Home", { key: "Home", code: "Home" }],
  ["+", { key: "+", code: "BracketRight" }],
  ["=", { key: "=", code: "Equal" }],
  ["-", { key: "-", code: "Minus" }],
  ["Space", { key: " ", code: "Space" }],
  ["Space repeat", { key: " ", code: "Space", repeat: true }],
  ["Space on a button", { key: " ", code: "Space", target: "interactive" }],
  ["x", { key: "x", code: "KeyX" }],
].map(([name, fields]) => [name, () => event({ ...fields, target: TARGETS[fields.target ?? (S.editable ? "input" : "table")]() })]);

function snapshot() {
  const table = makeTable();
  const pointer = record(table, {
    path: ["none", "drawing"],
    pathTakes: [false, true],
    busy: ["none", "transformer", "panning", "marquee"],
    readOnly: [false, true],
    space: [false, true],
    map: ["none", "handles", "fitting"],
    selected: [[], ["note"]],
  }, POINTER_EVENTS, (one, ev) => {
    one.access.setLocked(S.readOnly);
    one._spaceHeld = S.space;
    S.transformer = S.busy === "transformer";
    S.panning = S.busy === "panning";
    S.marquee = S.busy === "marquee";
    one._onPointerDown(ev);
  });
  const keys = record(table, {
    readOnly: [false, true],
    modal: [false, true],
    editable: [false, true],
    path: ["none", "drawing", "editing"],
    nodeDeleted: [false, true],
    dice: [false, true],
    gmSearch: [false, true],
    selected: [[], ["note"]],
    onTable: [false, true],
  }, KEY_EVENTS, (one, ev) => {
    one.access.setLocked(S.readOnly);
    one._onKeyDown(ev);
  });
  const escape = record(table, {
    path: ["none", "drawing", "editing"],
    transformer: [false, true],
    map: ["none", "fitting"],
    panel: [false, true],
    selected: [[], ["pin"], ["note"]],
    cardOpen: [false, true],
    cardCloses: [false, true],
    prevented: [false, true],
  }, [["Escape", () => event({ key: "Escape", code: "Escape", target: TARGETS.table(), defaultPrevented: S.prevented })]], (one, ev) => {
    one.access.setLocked(false);
    one._onKeyDown(ev);
  });
  const menu = record(table, {
    readOnly: [false, true],
    touching: [false, true],
    longPressJustFired: [false, true],
  }, [
    ["mouse", () => event({ target: TARGETS.note(), button: 2 })],
    ["touch", () => event({ target: TARGETS.note(), button: 2, pointerType: "touch" })],
  ], (one, ev) => {
    one.access.setLocked(S.readOnly);
    S.longPressAt = S.longPressJustFired ? performance.now() : -1e9;
    one._onContextMenu(ev);
  });
  const pinch = record(table, {}, [["pinch", () => null]], (one) => {
    one.access.setLocked(false);
    one._onPinchStart();
  });
  return { pointer, keys, escape, menu, pinch };
}

/** The outcomes of a chain, per state and event, spelled out (for the comparison). */
function spelled({ dimensions, events, outcomes, rows }) {
  const labels = product(dimensions).map(label);
  assert.equal(labels.length, rows.length, "a row per state");
  const result = {};
  rows.forEach((line, row) => {
    line.split(" ").forEach((outcome, index) => {
      result[`${labels[row]} | ${events[index]}`] = outcomes[Number(outcome)];
    });
  });
  return result;
}

test("a press, a key, Escape, a right click and a pinch do what they did before the tool chain", () => {
  const now = snapshot();
  if (process.env.UPDATE_SNAPSHOT) writeFileSync(SNAPSHOT, `${JSON.stringify(now, null, 1)}\n`);
  const before = JSON.parse(readFileSync(SNAPSHOT, "utf8"));
  for (const chain of Object.keys(before)) {
    const was = spelled(before[chain]);
    const is = spelled(now[chain]);
    const changed = Object.keys(was).filter((key) => was[key] !== is[key]).slice(0, 20);
    assert.deepEqual(changed.map((key) => [key, is[key]]), changed.map((key) => [key, was[key]]), chain);
    assert.equal(Object.keys(is).length, Object.keys(was).length, `${chain}: the same cases`);
  }
});

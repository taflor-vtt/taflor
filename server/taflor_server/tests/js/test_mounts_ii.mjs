// Mount points II (SPEC §7.9, S4-B8): the plugins' context menu contributions, inspector
// fieldsets and drawers, and the kinds' own menus and fieldsets (§7.7). Every callback of a
// plugin goes through its guard (build, when, the items' actions, mount, show, teardown).
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { Drawers } = await import("../../static/table/js/Drawers.js");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { Mounts, MENU_GROUPS } = await import("../../static/table/js/plugins/mounts.js");
const { registerKind } = await import("../../static/table/js/objects/registry.js");

/** A guard like the loader's: a throw is caught and recorded, the call returns undefined. */
function catchingGuard(caught) {
  return (where, fn) => (...args) => {
    try {
      return fn(...args);
    } catch (error) {
      caught.push([where, error.message]);
      return undefined;
    }
  };
}

const row = (id, kind, extra = {}) => ({
  id, kind,
  data: { id, kind, x: 0, y: 0, width: 50, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [2], data: {}, ...extra },
  applyPatch(patch) { Object.assign(this.data, patch); },
});

/** A GM's (or a player's) table with a note, a die and a token. */
function tableFor(me = { user_id: 1, is_gm: true }, sync = undefined) {
  return fakeTable({
    store: fakeStore({ me, table: { id: 1 }, capabilities: ["core", "players"], objects: [row("n", "note"), row("d", "die"), row("t", "token", { layer: "tokens" })] }),
    ...(sync ? { sync } : {}),
  });
}
const labels = (menu) => menu?.items.map((item) => `${item.separator ? "--- " : ""}${item.label}`) ?? null;

test("a plugin's menu items join the core's in their group, guarded, a line above them", () => {
  const table = tableFor();
  const caught = [];
  const ui = table.mounts.forPlugin({ id: "weather" }, { guard: catchingGuard(caught), t: (key) => (key === "rain" ? "Make it rain" : key) });
  const ran = [];
  ui.contextMenu.contribute("note", (target, selection, at, access) => [
    { label: "rain", action: () => ran.push([target.id, selection.length, at.x, access.mayManage]) },
    { label: "Storm", action: () => { throw new Error("storm broke"); }, danger: true },
  ]);
  ui.contextMenu.contribute("table", () => [{ label: "Clouds", action() {} }], { group: "marker", order: 5 });
  ui.contextMenu.contribute("object", () => { throw new Error("build broke"); });
  ui.contextMenu.contribute("selection", () => [{ label: "All of them", action() {} }]);

  const note = labels(table.tableMenu.menuAt(table.store.get("n"), 0, 0));
  const index = note.indexOf("--- Make it rain");
  assert.ok(index > note.indexOf("--- Bring players' view here") && index < note.indexOf("--- Delete"), "in the plugin group, before Delete");
  assert.equal(note[index + 1], "Storm");
  assert.deepEqual(caught, [["menu", "build broke"]], "a failing build gives nothing, and is reported");
  assert.equal(labels(table.tableMenu.menuAt(table.store.get("d"), 0, 0)).includes("--- Make it rain"), false, "only on its kind");

  const menu = table.tableMenu.menuAt(table.store.get("n"), 0, 0);
  menu.items.find((item) => item.label === "Make it rain").action();
  menu.items.find((item) => item.label === "Storm").action();
  assert.deepEqual(ran, [["n", 1, 0, true]]);
  assert.deepEqual(caught.at(-1), ["menu", "storm broke"]);

  assert.equal(labels(table.tableMenu.menuAt(null, 0, 0)).at(-1), "--- Clouds", "after the core's table entries (one contribution)");
  table.selection.set(["n", "d"]);
  assert.ok(labels(table.tableMenu.menuAt(table.store.get("n"), 0, 0)).includes("--- All of them"), "on a selection of two");
  table.selection.set(["n"]);
  assert.ok(!labels(table.tableMenu.menuAt(table.store.get("n"), 0, 0)).includes("--- All of them"));
  assert.ok(MENU_GROUPS.includes("plugin"));
});

test("a read-only table opens no menu, so no plugin item writes there", () => {
  const table = tableFor();
  table.mounts.forPlugin({ id: "weather" }).contextMenu.contribute("object", () => [{ label: "Rain", action() {} }]);
  table.access.setLocked(true);
  assert.equal(table.tableMenu.menuAt(table.store.get("n"), 0, 0), null);
});

test("a kind's own menu (KindDef.menu) is a group of its own; a failing one gives nothing", () => {
  const off = registerKind("weather.cloud", { Class: null, menu: (object, selection) => [{ label: `Puff ${object.id} of ${selection.length}`, action() {} }] });
  const offBroken = registerKind("weather.storm", { Class: null, menu: () => { throw new Error("no"); } });
  try {
    const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [row("c", "weather.cloud"), row("s", "weather.storm")] }) });
    const cloud = labels(table.tableMenu.menuAt(table.store.get("c"), 0, 0));
    assert.ok(cloud.includes("--- Puff c of 1"));
    const error = console.error;
    console.error = () => {};
    try {
      assert.ok(labels(table.tableMenu.menuAt(table.store.get("s"), 0, 0)).includes("--- Delete"));
    } finally {
      console.error = error;
    }
  } finally {
    off();
    offBroken();
  }
});

/** An inspector on the table's store and selection, with the table's mount points. */
function inspectorFor(table) {
  return new Inspector({ root: new Element("div"), store: table.store, selection: table.selection, actions: table.actions, players: [], mounts: table.mounts });
}

test("a plugin's fieldset shows for its kind after the core's, mounted once, guarded, and sends patches", () => {
  const sent = [];
  const table = tableFor(undefined, { update: (id, patch) => sent.push([id, patch]) });
  const inspector = inspectorFor(table);
  const caught = [];
  const seen = [];
  const ui = table.mounts.forPlugin({ id: "weather" }, { guard: catchingGuard(caught) });
  const off = ui.inspector.fieldset("note", {
    id: "wind",
    label: "Wind",
    mount: (element, objects, update) => {
      seen.push(["mount", element.className, objects.map((o) => o.id)]);
      update({ data: { wind: 3 } });
      return (fresh) => {
        seen.push(["show", fresh.map((o) => o.id)]);
        if (fresh.length > 1) throw new Error("show broke");
      };
    },
  });
  ui.inspector.fieldset("*", { id: "broken", label: "Broken", when: () => { throw new Error("when broke"); }, mount() {} });
  const part = () => inspector._parts.get("weather:wind").element;

  table.selection.set(["d"]);
  assert.equal(part().hidden, true, "not for a die");
  table.selection.set(["n"]);
  assert.equal(part().hidden, false);
  assert.equal(inspector.element.children.at(-2), part(), "after the core's parts");
  assert.deepEqual(seen, [["mount", "table-inspector__plugin-body", ["n"]]]);
  assert.deepEqual(sent, [["n", { data: { wind: 3 } }]]);
  table.selection.set(["n", "d"]);
  assert.deepEqual(seen.at(-1), ["show", ["n"]], "only the objects of its kind");
  assert.equal(inspector._parts.get("weather:broken").element.hidden, true, "a failing when hides it");
  assert.ok(caught.some(([where, message]) => where === "hook" && message === "when broke"));

  off();
  assert.equal(inspector._parts.has("weather:wind"), false);
});

test("a plugin's fieldset without when shows only to who may edit the objects", () => {
  const table = tableFor({ user_id: 2, is_gm: false });
  table.access.update({ permissions: { note: { style: true } } });
  const inspector = inspectorFor(table);
  const ui = table.mounts.forPlugin({ id: "weather" });
  ui.inspector.fieldset("note", { id: "wind", label: "Wind", mount() {} });
  table.selection.set(["n"]);
  assert.equal(inspector.element.hidden, false, "the player's note panel");
  assert.equal(inspector._parts.get("weather:wind").element.hidden, false, "a note they control");
  table.access.setLocked(true);
  table.mounts.applyAccess(table.access);
  assert.equal(inspector.element.hidden, true, "the panel follows the access it is passed");
});

test("a kind's fieldsets (KindDef.inspector) join the inspector for its objects", () => {
  const off = registerKind("weather.cloud", { Class: null, inspector: [{ id: "height", label: "Height", mount: (element) => { element.textContent = "high"; } }] });
  try {
    const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [row("c", "weather.cloud")] }) });
    const inspector = inspectorFor(table);
    table.selection.set(["c"]);
    const part = inspector._parts.get("weather.cloud:height");
    assert.equal(part.element.hidden, false);
    assert.equal(part.element.lastElementChild.textContent, "high");
  } finally {
    off();
  }
});

test("Escape closes the open drawer, from the table or inside the drawer, and the table gets the focus", () => {
  const mounts = new Mounts();
  const root = new Element("div");
  let focused = 0;
  const drawers = new Drawers({ root, mounts, focusTable: () => (focused += 1) });
  const picker = { open: false };
  mounts.drawers.register("tokens", { label: "Tokens", open: () => (picker.open = true), close: () => (picker.open = false), isOpen: () => picker.open });
  assert.equal(drawers.closeOpen(), false, "nothing open: Escape goes on");
  drawers.show("tokens");
  assert.equal(drawers.closeOpen(), true, "the table's Escape chain");
  assert.equal(picker.open, false);

  const key = (/** @type {string} */ name, extra = {}) => {
    let prevented = false;
    return { event: { key: name, defaultPrevented: false, isComposing: false, preventDefault: () => (prevented = true), ...extra }, prevented: () => prevented };
  };
  drawers.show("tokens");
  const other = key("a");
  drawers.escapeKey(/** @type {any} */ (other.event));
  assert.equal(picker.open, true, "another key does nothing");
  const taken = key("Escape", { defaultPrevented: true });
  drawers.escapeKey(/** @type {any} */ (taken.event));
  assert.equal(picker.open, true, "an Escape a field took (a menu in the drawer) stays its own");
  const escape = key("Escape");
  drawers.escapeKey(/** @type {any} */ (escape.event));
  assert.equal(picker.open, false, "in the picker's search field");
  assert.ok(escape.prevented());
  assert.equal(focused, 1, "the table has the focus again");

  // A plugin's drawer closes with Escape inside it too.
  const ui = mounts.forPlugin({ id: "weather" });
  ui.drawer.open({ id: "forecast", label: "Forecast", mount: () => {} });
  const panel = root.children.at(-1);
  assert.equal(panel.listeners?.keydown?.length, 1);
  panel.listeners.keydown[0](key("Escape").event);
  assert.equal(drawers.openId, null);
  assert.equal(mounts.drawers.has("weather:forecast"), false);
});

test("one drawer at a time: a plugin's opens in the pickers' place, closes with its gate, its button or the plugin", () => {
  const mounts = new Mounts();
  const root = new Element("div");
  const drawers = new Drawers({ root, mounts });
  const picker = { open: false };
  mounts.drawers.register("tokens", {
    label: "Tokens", gate: (access) => access.mayManage, open: () => (picker.open = true), close: () => (picker.open = false), isOpen: () => picker.open,
  });
  const access = tableFor().access;
  mounts.applyAccess(access);
  drawers.show("tokens");
  assert.equal(picker.open, true);

  const caught = [];
  const events = [];
  const ui = mounts.forPlugin({ id: "weather" }, { guard: catchingGuard(caught), onError: (error) => events.push(`error ${error.message}`) });
  const close = ui.drawer.open({
    id: "forecast",
    label: "Forecast",
    mount: (element) => {
      element.textContent = "Sunny";
      events.push("mounted");
      return () => events.push("disposed");
    },
  });
  assert.equal(picker.open, false, "the picker closed");
  assert.equal(drawers.openId, "weather:forecast");
  const panel = root.children.at(-1);
  assert.equal(panel.dataset.mount, "weather:forecast");
  assert.ok(root.classList.contains("has-drawer"));
  assert.equal(panel.children[1].textContent, "Sunny");

  drawers.show("tokens");
  assert.deepEqual(events, ["mounted", "disposed"], "opening a picker closes it, with its teardown");
  assert.equal(mounts.drawers.has("weather:forecast"), false);
  assert.equal(panel.parentElement, null);
  assert.equal(root.classList.contains("has-drawer"), false);

  // Its close button, and a teardown that throws still takes the panel down.
  ui.drawer.open({ id: "radar", label: "Radar", mount: () => () => { throw new Error("teardown broke"); } });
  root.children.at(-1).children[0].children[1].click();
  assert.equal(drawers.openId, null);
  assert.equal(mounts.drawers.has("weather:radar"), false);
  assert.ok(events.includes("error teardown broke"));

  // Its gate, with the access.
  ui.drawer.open({ id: "map", label: "Map", gate: (one) => one.mayManage, mount() {} });
  const player = tableFor({ user_id: 2, is_gm: false }).access;
  mounts.applyAccess(player);
  assert.equal(mounts.drawers.has("weather:map"), false);
  assert.equal(picker.open, false, "the pickers close too");
  close();
});

test("a mount that returns a promise is warned about: its teardown would be lost", () => {
  const warned = [];
  const mounts = new Mounts();
  const ui = mounts.forPlugin({ id: "weather" }, { warn: (message) => warned.push(message) });
  ui.settings.tab({ id: "late", label: "Late", mount: async () => () => {} });
  mounts.settingsTabs.get("weather:late").mount(new Element("div"));
  assert.match(warned[0], /must be synchronous/);
});

test("the \"Characters\" drawer closes with ×, Escape and its button, and opens again", async () => {
  const { Table } = await import("../../static/table/js/Table.js");
  const mounts = new Mounts();
  const root = new Element("div");
  const focused = [];
  const drawers = new Drawers({ root, mounts, focusTable: () => focused.push("table") });
  const toggle = /** @type {any} */ (new Element("button"));
  toggle.focus = () => focused.push("button");
  const { querySelector } = document;
  document.querySelector = /** @type {any} */ ((selector) => (selector === "[data-table-characters]" ? toggle : null));
  const listening = new Set();
  const sync = {
    request: async () => ({ type: "doc.subscribed", request: "r1", docs: [], cursor: null }),
    send: () => true,
    on: (_event, handler) => (listening.add(handler), () => listening.delete(handler)),
  };
  const table = { mounts, drawers, sync, host: { docs: { characters: true, system: "saga", creatable: [] } }, access: { isGm: true }, mayCreateDocuments: () => true, _docTitle: () => "", tokenPicker: null, _charactersButton: null };
  try {
    /** @type {any} */ (Table.prototype)._mountCharacters.call(table);
  } finally {
    document.querySelector = querySelector;
  }
  const escape = () => ({ key: "Escape", defaultPrevented: false, isComposing: false, preventDefault() {} });
  const picker = { open: false };
  mounts.drawers.register("tokens", { label: "Tokens", open: () => (picker.open = true), close: () => (picker.open = false), isOpen: () => picker.open });
  const ways = {
    "×": [() => root.children.at(-1).children[0].children[1].click(), ["button"]],
    "Escape in the drawer": [() => root.children.at(-1).listeners.keydown[0](escape()), ["button"]],
    "Escape on the table or the button": [() => assert.equal(drawers.closeOpen(), true), []],
    "its button": [() => toggle.click(), []],
    "another drawer": [() => drawers.show("tokens"), []],
    "a plugin's drawer": [() => mounts.forPlugin({ id: "weather" }).drawer.open({ id: "side", label: "Side", mount() {} }), []],
    "all": [() => drawers.closeAll(), []],
  };
  for (const [way, [close, focus]] of Object.entries(ways)) {
    toggle.click();
    assert.equal(drawers.openId, "characters", `open before: ${way}`);
    assert.deepEqual([toggle.getAttribute("aria-expanded"), listening.size, picker.open], ["true", 1, false]);
    const panel = root.children.at(-1);
    focused.length = 0;
    close();
    assert.notEqual(drawers.openId, "characters", way);
    assert.deepEqual([panel.parentElement, toggle.getAttribute("aria-expanded"), listening.size, focused], [null, "false", 0, focus], way);
    assert.equal(mounts.drawers.has("characters"), true, "it can open again");
  }
});

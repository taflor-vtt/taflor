// The "Add" menu (AddMenu.js) with the table's entries (`ui.addMenu`, Table._coreAddEntries): every entry has an
// icon and a headed group, hidden entries leave no empty group, and the arrows skip the headings.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for the menu: elements with children, attributes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.style = {};
    this.hidden = false;
    this.id = "";
    this.className = "";
    this.textContent = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  }
  get childElementCount() { return this.children.length; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  remove() {}
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  contains(node) { return node === this || this.children.some((child) => child.contains?.(node)); }
  focus() { globalThis.document.activeElement = this; }
  click() { for (const listener of this.listeners.click ?? []) listener({}); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 30, width: 100, height: 30 }; }
  /** Only the selector the menu uses: its entries. */
  querySelectorAll(selector) {
    assert.equal(selector, "button");
    return this.children.flatMap((child) => [...(child.tagName === "BUTTON" ? [child] : []), ...(child.querySelectorAll?.("button") ?? [])]);
  }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
globalThis.window = { addEventListener() {}, removeEventListener() {} };
// The path bar's menus (the plugin paths, attached below) fill selects with options.
globalThis.Option = class Option extends Element {
  constructor(text = "", value = "") {
    super("option");
    Object.assign(this, { text, value });
  }
};

const { fakeHost, fakeStore, fakeTable } = await import("./fakes.mjs");
const { DIE_KIND, PATH_KIND } = await import("../../static/table/js/objects/kindIds.js");
const { ADD_GROUPS } = await import("../../static/table/js/Table.js");
const { AddMenu } = await import("../../static/table/js/AddMenu.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
// "Dice", "Marker" and "Path" come with the bundled plugins dice, markers and paths (their kinds'
// `attach`), in their load order, as on the page.
await (await import("./bundled.mjs")).startBundled("dice", "markers", "paths");
const { attach: attachDice } = await import("../../plugins/dice/main.js");
const { attach: attachPaths } = await import("../../plugins/paths/main.js");
const { attach: attachMarkers } = await import("../../plugins/markers/main.js");
/** What takes each table's dice, markers and paths down before they come again. */
const detachKinds = new WeakMap();

/** The menu as text: "## heading" for a group's heading, "---" for a line, else entry ids. */
function outline(menu) {
  const walk = (element) => element.children.flatMap((child) => {
    if (child.className === "table-menu__separator") return ["---"];
    if (child.className === "table-menu__heading") return [`## ${child.textContent}`];
    if (child.tagName === "BUTTON") return [child.dataset.entry];
    return walk(child);
  });
  return walk(menu.element);
}

/** The menu as the table builds it: empty, then filled from the mount points (`_mountCore`). */
function menuFor(table) {
  const menu = new AddMenu(new Element("div"), new Element("button"), [], { onFiles() {} });
  table.addMenu = menu;
  table.mounts = new Mounts();
  table._mountCore();
  detachKinds.get(table)?.();
  const detach = [attachDice(table), attachMarkers(table), attachPaths(table)];
  detachKinds.set(table, () => detach.forEach((off) => off()));
  return menu;
}

const gmTable = () => fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true } }), uploader: { enabled: () => true } });
const playerTable = (permissions = null) => {
  const table = fakeTable({ store: fakeStore({ me: { user_id: 2, is_gm: false } }), uploader: { enabled: () => false } });
  table.access.update({ permissions });
  return table;
};

test("every entry has an icon and a group with a heading", () => {
  for (const entry of gmTable()._coreAddEntries()) {
    assert.ok(entry.icon, `${entry.id} has no icon`);
    assert.ok(Object.hasOwn(ADD_GROUPS, entry.group), `${entry.id} has no headed group`);
  }
});

test("the GM sees every group under its heading, a player only the groups with entries left", () => {
  // The core's entries; plugins add theirs to the groups ("gminfo" after "label", its plugin's test).
  assert.deepEqual(outline(menuFor(gmTable())), [
    "## Pieces", "tokens", "props", "dice:dice", "---",
    "## Notes & media", "media", "note", "label", "---",
    "## Draw & mark", "markers:marker", "paths:path",
  ]);
  // By default players may place dice but not add notes or paths: that group is gone with its
  // heading and line.
  assert.deepEqual(outline(menuFor(playerTable())), ["## Pieces", "dice:dice", "---", "## Draw & mark", "markers:marker"]);
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true }, [PATH_KIND]: { create: true }, [DIE_KIND]: { create: false } }))), [
    "## Notes & media", "note", "---", "## Draw & mark", "markers:marker", "paths:path",
  ]);
  // "Text" makes a label: a note of the style "label" that starts with its text being written,
  // so it needs the style and text switches too.
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true, style: true }, [DIE_KIND]: { create: false } }))), [
    "## Notes & media", "note", "---", "## Draw & mark", "markers:marker",
  ]);
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true, style: true, text: true }, [DIE_KIND]: { create: false } }))), [
    "## Notes & media", "note", "label", "---", "## Draw & mark", "markers:marker",
  ]);

  // A group is named by its heading, which is no entry.
  const [group] = menuFor(gmTable()).element.children;
  const [heading] = group.children;
  assert.deepEqual([group.getAttribute("role"), group.getAttribute("aria-labelledby")], ["group", heading.id]);
  assert.deepEqual([heading.getAttribute("aria-hidden"), heading.id], ["true", "table-add-menu-pieces"]);
});

test("a host listing the host lacks is no entry (SPEC §3.5)", async () => {
  const { readClientHost } = await import("../../static/table/js/clientHost.js");
  const host = readClientHost({ host: { tokens: { sourcesUrl: "/sources/" } } });
  assert.deepEqual([!!host.tokens, !!host.props], [true, false]);
  const table = gmTable();
  table.host = host;
  assert.deepEqual(outline(menuFor(table)), [
    "## Pieces", "tokens", "dice:dice", "---",
    "## Notes & media", "media", "note", "label", "---",
    "## Draw & mark", "markers:marker", "paths:path",
  ]);
  // A host with both listings (OfflineSync, the dev harness) offers both.
  table.host = fakeHost({ host: { tokens: { sourcesUrl: "/s/" }, props: { url: "/p/" } } });
  assert.ok(outline(menuFor(table)).includes("props"));
});

test("the libraries are one entry, the GM's, only when the host has one (SPEC §6.9)", () => {
  const table = gmTable();
  table.libraries = [{ id: "adventure", label: "Adventure", keep: [] }];
  const opened = [];
  table.libraryPicker = { open: (at) => opened.push(at) };
  const menu = menuFor(table);
  assert.deepEqual(outline(menu).slice(-3), ["---", "## Sources", "library"]);
  table._coreAddEntries().find((entry) => entry.id === "library").run();
  assert.equal(opened.length, 1);
  // Players never see it, even with a library in the page.
  const player = playerTable({ note: { create: true } });
  player.libraries = table.libraries;
  assert.ok(!outline(menuFor(player)).includes("library"));
});

test("the arrows move over the entries only, across the groups and around", () => {
  const menu = menuFor(gmTable());
  menu.open();
  const focused = () => document.activeElement.dataset.entry;
  const press = (key) => menu._key({ key, preventDefault() {}, stopPropagation() {} });
  assert.equal(focused(), "tokens");
  press("ArrowDown");
  press("ArrowDown");
  press("ArrowDown");
  assert.equal(focused(), "media");
  press("ArrowUp");
  press("ArrowUp");
  press("ArrowUp");
  press("ArrowUp");
  assert.equal(focused(), "paths:path");
  press("Home");
  assert.equal(focused(), "tokens");
});

test("Text sends only what the user may set: the label style's defaults do the rest", async () => {
  const remembered = { font: "pirate", size: "3xl", align: "right", ink: "red" };
  /** The data and box a new label is created with by a user of `table`. */
  const created = async (table) => {
    let sent = null;
    table.sync = { create: async (kind, props) => { sent = { kind, ...props }; return null; } };
    table.looks = { get: (kind) => (kind === "label" ? remembered : {}) };
    await table.addLabel({ x: 0, y: 0 });
    return sent;
  };
  // A player with just the switches that show "Text": style and text, nothing of the look.
  const minimal = await created(playerTable({ note: { create: true, style: true, text: true } }));
  assert.deepEqual(minimal.data, { style: "label", text: "" });
  // The box is sized for what the label shows then: the label style's own size (xl, 32 px).
  assert.deepEqual([minimal.kind, minimal.width, minimal.height], ["note", 339, 40]);
  // With the look switches, the remembered look comes along.
  const all = await created(playerTable({ note: { create: true, style: true, text: true, font: true, size: true, align: true, color: true } }));
  assert.deepEqual(all.data, { ...remembered, style: "label", text: "" });
  assert.equal(all.height, 90);
  assert.deepEqual((await created(gmTable())).data, { ...remembered, style: "label", text: "" });
});

test("Note: the new note is selected and its text edited once it arrives, as a label's", async () => {
  const { NoteObject } = await import("../../static/table/js/objects/NoteObject.js");
  const table = gmTable();
  const editing = [];
  const note = Object.assign(Object.create(NoteObject.prototype), {
    data: { id: "fresh", kind: "note", data: { text: "" } },
    element: { isConnected: true },
    startEditing: () => editing.push("fresh"),
  });
  /** @type {any[]} */
  const listeners = [];
  let arrived = false;
  table.store.get = (id) => (arrived && id === "fresh" ? note : null);
  table.store.on = (event, listener) => {
    if (event === "added") listeners.push(listener);
    return () => listeners.splice(listeners.indexOf(listener), 1);
  };
  table.sync = { create: async () => "fresh" };
  table.looks = { get: () => ({}) };
  table.access.mayEditContent = () => true;
  const frame = globalThis.requestAnimationFrame;
  globalThis.requestAnimationFrame = (fn) => (fn(0), 0);
  globalThis.window.setTimeout = () => 0;
  try {
    await table.addNote({ x: 0, y: 0 });
    assert.deepEqual(editing, [], "not yet on the table");
    arrived = true;
    for (const listener of [...listeners]) listener(note);
    assert.deepEqual([...table.selection.ids], ["fresh"]);
    assert.deepEqual(editing, ["fresh"]);
    assert.equal(listeners.length, 0, "the listener goes once it ran");
  } finally {
    globalThis.requestAnimationFrame = frame;
  }
});

test("a plugin's entry without when shows to whoever may write, never on a read-only table", () => {
  const table = gmTable();
  const menu = menuFor(table);
  table.mounts.forPlugin({ id: "weather" }).addMenu.contribute({ id: "cloud", label: "Cloud", group: "content", run() {} });
  assert.ok(outline(menu).includes("weather:cloud"));
  table.access.setLocked(true);
  table.mounts.applyAccess(table.access);
  assert.ok(!outline(menu).includes("weather:cloud"), "an ungated entry keeps no Add button alive on a locked table");
});

test("New … for each subtype the user may create, on tables with docs (SPEC §5.5)", async () => {
  const creatable = [
    { system: "pbta", type: "actor", subtype: "character", title: { en: "Character", de: "Charakter" } },
    { system: "pbta", type: "item", subtype: "move" },
  ];
  const table = playerTable();
  table.host = fakeHost({ role: "player", userId: 2, lang: "de", capabilities: ["core", "players", "docs"], host: { docs: { creatable } } });
  assert.deepEqual(outline(menuFor(table)).slice(-4), ["---", "## Documents", "doc:actor/character", "doc:item/move"]);
  const entries = table._coreAddEntries().filter((entry) => entry.group === "documents");
  // The subtype's title in the page's language, else its name.
  assert.deepEqual(entries.map((entry) => entry.text), ["New Charakter", "New move"]);

  // One doc.create with no data (the server gives the starting data), then the new sheet opens.
  const sent = [];
  const opened = [];
  table.sync = { request: async (message) => (sent.push(message), { type: "doc.upserted", doc: { id: "d-9", type: "actor" } }) };
  table.openSheetRef = (ref) => opened.push(ref);
  await table.createDocument(table.host.docs.creatable[0]);
  assert.deepEqual(sent, [{ type: "doc.create", doc: { system: "pbta", type: "actor", subtype: "character", name: "Charakter (new)", data: {} } }]);
  assert.deepEqual(opened, [{ provider: "docs", kind: "actor", id: "d-9" }]);

  // A refusal is shown, and nothing opens.
  const notices = [];
  table.hud = { notify: (message, kind) => notices.push([message, kind]) };
  table.sync = { request: async () => ({ type: "error", code: "doc.forbidden", message: "players may not create documents of the type item/move" }) };
  await table.createDocument(table.host.docs.creatable[1]);
  assert.deepEqual(notices, [["Couldn't create the document: players may not create documents of the type item/move", "error"]]);
  assert.equal(opened.length, 1);

  // Without docs, read-only or without a list: no entries.
  const plain = playerTable();
  plain.host = fakeHost({ role: "player", userId: 2, host: { docs: { creatable } } });
  assert.ok(!outline(menuFor(plain)).includes("doc:actor/character"));
  const none = playerTable();
  none.host = fakeHost({ role: "player", userId: 2, capabilities: ["core", "players", "docs"] });
  assert.ok(!outline(menuFor(none)).some((id) => id.startsWith("doc:")));
});

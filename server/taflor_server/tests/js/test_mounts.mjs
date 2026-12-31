// The mount points of the chrome (plugins/mounts.js, SPEC §7.9): their order, the plugin's view
// (ids, labels, guards, slots instead of markup), the HUD's slots and gates, the settings tabs
// after the core's, the Appearance sections, the modal layers and `ctx.ui`, whose registrations
// go with the plugin.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM: elements with children, a parent, attributes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.style = {};
    this.hidden = false;
    this.id = "";
    this.className = "";
    this.textContent = "";
    this.title = "";
    this.tabIndex = 0;
    this.open = false;
    const classes = new Set();
    this.classList = {
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
      toggle: (name, on) => ((on ?? !classes.has(name)) ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  _adopt(child) {
    child.parent?.children.splice(child.parent.children.indexOf(child), 1);
    child.parent = this;
    return child;
  }
  append(...children) { for (const child of children) this.children.push(this._adopt(child)); }
  insertBefore(child, before) {
    this._adopt(child);
    const index = this.children.indexOf(before);
    this.children.splice(index < 0 ? this.children.length : index, 0, child);
  }
  replaceChildren(...children) {
    for (const child of this.children) child.parent = null;
    this.children = [];
    this.append(...children);
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  click() { for (const listener of this.listeners.click ?? []) listener({}); }
}
globalThis.document = /** @type {any} */ ({
  documentElement: { lang: "en" },
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
});
globalThis.window ??= /** @type {any} */ (new EventTarget());

const { Access } = await import("../../static/table/js/access.js");
const { Hud } = await import("../../static/table/js/Hud.js");
const { LooksPanel } = await import("../../static/table/js/LooksPanel.js");
const { SettingsDialog } = await import("../../static/table/js/SettingsDialog.js");
const { createContext } = await import("../../static/table/js/plugins/context.js");
const { FrameScheduler } = await import("../../static/table/js/plugins/frame.js");
const { DEFAULT_HUD_GROUP, Mounts, whileWritable } = await import("../../static/table/js/plugins/mounts.js");
const { Registries, RegistryError } = await import("../../static/table/js/plugins/registry.js");

const gm = () => new Access({ role: "gm", me: { user_id: 1, is_gm: true } });
const player = () => new Access({ role: "player", me: { user_id: 2, is_gm: false } });
const viewer = () => new Access({ role: "viewer", me: { user_id: 3, is_gm: false } });
const ids = (entries) => entries.map((entry) => entry.id);

test("the Add menu's entries follow their groups' order, entries of no known group last", () => {
  const mounts = new Mounts();
  mounts.addGroups.register("content", { label: "add.group.content", order: 20 });
  mounts.addGroups.register("pieces", { label: "add.group.pieces", order: 10 });
  mounts.addMenu.register("note", { label: "add.note", group: "content", run() {} });
  mounts.addMenu.register("odd", { label: "x", group: "nowhere", run() {} });
  mounts.addMenu.register("tokens", { label: "tokens.open", group: "pieces", run() {} });
  mounts.addMenu.register("media", { label: "add.media", group: "content", run() {} });
  assert.deepEqual(ids(mounts.addEntries()), ["tokens", "note", "media", "odd"]);
});

test("the HUD's buttons go by group, then registration; the settings tabs keep the core's first", () => {
  const mounts = new Mounts();
  mounts.hud.register("search", { label: "s", group: "find" });
  mounts.hud.register("add", { label: "a", group: "create" });
  mounts.hud.register("ruler", { label: "r", group: "tools" });
  mounts.hud.register("x:clock", { label: "c", group: "tools" }, "x");
  mounts.hud.register("settings", { label: "o", group: "settings" });
  assert.deepEqual(ids(mounts.hudButtons()), ["add", "settings", "ruler", "x:clock", "search"]);

  mounts.settingsTabs.register("dice", { label: "Dice" });
  mounts.settingsTabs.register("x:notes", { label: "Notes", mount() {} }, "x");
  mounts.settingsTabs.register("performance", { label: "Performance" });
  assert.deepEqual(ids(mounts.settingsTabList()), ["dice", "performance", "x:notes"]);
});

test("a plugin's view namespaces its ids, guards its callbacks and takes no markup", () => {
  const mounts = new Mounts();
  const guarded = [];
  const guard = (where, fn) => {
    guarded.push(where);
    return (...args) => fn(...args);
  };
  const ui = mounts.forPlugin({ id: "weather" }, { guard, t: (key) => (key === "rain" ? "Rain" : key) });
  const element = new Element("button");
  const off = ui.hud.button({ id: "rain", label: "rain", group: "nowhere", element, update() {}, run() {} });
  const [entry] = mounts.hud.list();
  assert.equal(entry.id, "weather:rain");
  assert.equal(entry.owner, "weather");
  assert.equal(entry.def.label, "Rain", "the label in the plugin's words");
  assert.equal(entry.def.group, DEFAULT_HUD_GROUP);
  assert.equal(entry.def.element, undefined, "no ready-made markup");
  assert.equal(entry.def.update, undefined);
  const locked = gm();
  locked.setLocked(true);
  assert.deepEqual([gm(), player(), viewer(), locked].map((access) => entry.def.gate(access)), [true, true, false, false],
    "a button without a gate shows while the table is not read-only");
  assert.deepEqual(guarded, ["menu"]);
  off();
  assert.equal(mounts.hud.list().length, 0);

  ui.addMenu.contribute({ id: "cloud", label: "Cloud", group: "content", when: () => true, run() {} });
  ui.addMenu.contribute({ id: "fog", label: "Fog", run() {} });
  assert.deepEqual([gm(), viewer()].map((access) => mounts.addMenu.get("weather:fog").when(access)), [true, false],
    "an entry without when: not on a read-only table");
  mounts.addMenu.dropOwner("weather");
  ui.addMenu.contribute({ id: "cloud", label: "Cloud", group: "content", when: () => true, run() {} });
  ui.settings.tab({ id: "sky", label: "Sky", mount() {} });
  ui.looks.section({ id: "hat", label: "Hat", mount() {} });
  ui.modal({ id: "map", isOpen: () => false });
  assert.deepEqual([mounts.addMenu.ids(), mounts.settingsTabs.ids(), mounts.looks.ids(), mounts.modals.ids()],
    [["weather:cloud"], ["weather:sky"], ["weather:hat"], ["weather:map"]]);
  assert.equal(mounts.dropOwner("weather"), 4);

  assert.throws(() => ui.hud.button({ id: "Bad Id", label: "x", run() {} }), RegistryError);
  assert.throws(() => ui.addMenu.contribute({ id: "x", label: "x" }), /needs run/);
  assert.throws(() => ui.settings.tab({ id: "x", label: "x" }), /needs mount/);
  assert.throws(() => ui.looks.section({ id: "x", mount() {} }), /needs a label/);
  assert.throws(() => mounts.forPlugin({ id: "core" }), RegistryError);
  // A bundled plugin's ids are `<plugin>:<name>` too (N1).
  mounts.forPlugin({ id: "base" }).hud.button({ id: "dice", label: "Dice", run() {} });
  assert.deepEqual(mounts.hud.ids(), ["base:dice"]);
});

test("every mount point refuses a plugin's id that is not <plugin>:<name>, the trusted table handle's too", () => {
  const mounts = new Mounts();
  const def = { label: "Dice", run() {}, mount() {}, isOpen: () => false };
  for (const registry of mounts.registries) {
    // What a bundled plugin registers on `table.mounts` directly, with its id as the owner.
    for (const id of ["dice", "base:", "other:dice", "base:Dice", "base:dice:bag", ":dice"]) {
      assert.throws(() => registry.register(id, def, "base"), { name: "RegistryError", message: `${registry.name}: base can't register ${id}: a plugin's id is base:<name>` });
    }
    const off = registry.register("base:dice", def, "base");
    assert.deepEqual(registry.ids(), ["base:dice"], registry.name);
    off();
    // A bare id is the core's.
    registry.register("dice", def).call(null);
  }
});

test("a modal layer keeps the table's keys off while it is open, a pending promise too", () => {
  const mounts = new Mounts();
  let open = false;
  /** @type {Promise<unknown> | null} */
  let pending = null;
  mounts.modals.register("plain", { isOpen: () => open });
  mounts.modals.register("picker", { isOpen: () => pending });
  assert.equal(mounts.modalOpen(), false);
  open = true;
  assert.equal(mounts.modalOpen(), true);
  open = false;
  pending = Promise.resolve(null);
  assert.equal(mounts.modalOpen(), true);
  const off = mounts.forPlugin({ id: "x" }).modal({ id: "overlay", isOpen: () => "yes" });
  pending = null;
  assert.equal(mounts.modalOpen(), false, "only true counts for a plugin");
  off();
});

/** A HUD without its constructor: the bar and the zoom button its slots go before. */
function hudFor(mounts) {
  const hud = Object.create(Hud.prototype);
  const bar = new Element("div");
  const zoomOut = new Element("button");
  bar.append(new Element("span"), zoomOut);
  Object.assign(hud, { bar, zoomOut, viewOnly: new Element("span"), _slots: new Map(), mounts: null });
  hud.bind(mounts);
  return hud;
}

test("the HUD shows each slot in order before the zoom, as its gate says, and follows changes", () => {
  const mounts = new Mounts();
  const add = new Element("button");
  const search = new Element("button");
  mounts.hud.register("search", { label: "s", group: "find", element: search, gate: (access) => access.seesHidden });
  mounts.hud.register("add", { label: "a", group: "create", element: add, gate: (access) => !access.readOnly });
  const hud = hudFor(mounts);
  const ran = [];
  let on = false;
  const off = mounts.forPlugin({ id: "clock" }).hud.button({
    id: "timer", label: "Timer", gate: (access) => access.isGm, toggle: () => on, run: () => { on = !on; ran.push("timer"); },
  });
  const slots = () => hud.bar.children.slice(1, -1);
  const timer = hud._slots.get("clock:timer");
  assert.deepEqual(slots(), [add, timer, search], "create, tools, find");
  assert.equal(timer.textContent, "Timer", "no icon of the core's: the label");
  assert.equal(timer.dataset.mount, "clock:timer");

  for (const [access, shown] of [[gm(), [true, true, true, false]], [player(), [true, false, false, false]], [viewer(), [false, false, false, true]]]) {
    mounts.applyAccess(access);
    assert.deepEqual([!add.hidden, !timer.hidden, !search.hidden, !hud.viewOnly.hidden], shown, access.role);
  }
  mounts.applyAccess(gm());
  assert.equal(timer.getAttribute("aria-pressed"), "false");
  timer.click();
  assert.deepEqual(ran, ["timer"]);
  assert.equal(timer.getAttribute("aria-pressed"), "true", "a toggle shows its state after a press");

  off();
  assert.deepEqual(slots(), [add, search], "a button that goes leaves its slot");
});

/** A settings dialog's tab logic without its constructor (the core's panes registered as on the page). */
function settingsFor(mounts, { panels = true } = {}) {
  const dialog = Object.create(SettingsDialog.prototype);
  Object.assign(dialog, {
    mounts,
    access: null,
    _mounted: new Map(),
    element: new Element("div"),
    tabs: new Element("div"),
    section: "performance",
    dialog: { open: false },
    isMaster: () => false,
    dicePanel: panels ? {} : null,
    looksPanel: panels ? {} : null,
  });
  Object.defineProperty(dialog, "isOpen", { get: () => false });
  const core = [
    ["dice", () => !!dialog.dicePanel],
    ["looks", () => !!dialog.looksPanel],
    ["table", (access) => !!access?.mayManage],
    ["players", (access) => !!access?.mayManage && !dialog.isMaster()],
    ["credits", () => false],
    ["performance", undefined],
  ];
  for (const [id, gate] of core) mounts.settingsTabs.register(id, { label: id, pane: new Element("div"), gate, show() {} });
  dialog._bindMounts();
  return dialog;
}

test("the settings tabs are the core's, then the plugins', each shown as its gate says", () => {
  const mounts = new Mounts();
  const dialog = settingsFor(mounts);
  const visible = () => dialog._visibleTabs().map((tab) => tab.dataset.section);
  assert.deepEqual(visible(), ["dice", "looks", "performance"], "before the first access: no plugin's gate is asked");

  const mounted = [];
  const off = mounts.forPlugin({ id: "notes" }).settings.tab({
    id: "journal",
    label: "Journal",
    gate: (access) => access.isGm,
    mount: (el) => {
      mounted.push(el);
      return () => mounted.push("disposed");
    },
  });
  mounts.applyAccess(gm());
  assert.deepEqual(visible(), ["dice", "looks", "table", "players", "performance", "notes:journal"]);
  mounts.applyAccess(player());
  assert.deepEqual(visible(), ["dice", "looks", "performance"]);
  mounts.applyAccess(gm());

  dialog.select("notes:journal");
  const pane = dialog._mounted.get("notes:journal").pane;
  assert.deepEqual(mounted, [pane], "the pane is filled the first time it shows");
  assert.equal(pane.hidden, false);
  assert.equal(dialog._mounted.get("dice").pane.hidden, true);
  dialog.select("dice");
  dialog.select("notes:journal");
  assert.equal(mounted.length, 1, "and only then");
  off();
  assert.deepEqual(mounted, [pane, "disposed"]);
  assert.equal(pane.parent, null);
  assert.deepEqual(visible(), ["dice", "looks", "table", "players", "performance"]);
});

test("the settings of the table go to the sync for who manages it, not for a player or a viewer", () => {
  // Regression (B7 dropped `setManage`, and with it every table change the dialog sent).
  const mounts = new Mounts();
  const dialog = settingsFor(mounts);
  const sent = [];
  dialog.sync = { updateTable: (patch) => sent.push(patch) };
  const change = () => {
    dialog._updateSettings({ effect: { kind: "rain" } });
    dialog._update({ settings: { grid: { size: 2 } } });
  };

  change();
  assert.deepEqual(sent, [], "before the first access nothing is sent");
  mounts.applyAccess(gm());
  change();
  assert.deepEqual(sent, [{ settings: { effect: { kind: "rain" } } }, { settings: { grid: { size: 2 } } }]);
  sent.length = 0;
  for (const access of [player(), viewer()]) {
    mounts.applyAccess(access);
    change();
  }
  assert.deepEqual(sent, [], "a player's and a viewer's changes stay on their page");
});

test("the Appearance tab shows the core's and the plugins' sections before the ping style", () => {
  const mounts = new Mounts();
  const panel = Object.create(LooksPanel.prototype);
  const ping = new Element("details");
  Object.assign(panel, {
    element: new Element("div"),
    pingSection: { element: ping },
    saved: { color: "#123456", token_frame: "classic" },
    _mountedSections: new Map(),
    mounts: null,
  });
  panel.element.append(new Element("details"), ping);
  const cursor = new Element("details");
  const shownCore = [];
  mounts.looks.register("cursor", { label: "cursor.title", element: cursor, show: (prefs) => shownCore.push(prefs.color) });
  panel.bind(mounts);

  const seen = [];
  const off = mounts.forPlugin({ id: "hats" }).looks.section({
    id: "hat",
    label: "Hat",
    mount: (body, prefs) => {
      seen.push(["mount", body.className, prefs.color]);
      return (fresh) => seen.push(["show", fresh.color]);
    },
  });
  const section = panel._mountedSections.get("hats:hat").element;
  assert.deepEqual(panel.element.children.slice(1, 4), [cursor, section, ping]);
  assert.equal(section.dataset.section, "hats:hat");
  assert.deepEqual(seen, [["mount", "table-looks__body", "#123456"]]);

  for (const { show } of panel._mountedSections.values()) show?.({ color: "#abcdef" });
  assert.deepEqual(seen.at(-1), ["show", "#abcdef"]);
  assert.deepEqual(shownCore, ["#abcdef"]);
  off();
  assert.equal(section.parent, null);
  assert.deepEqual(panel.element.children.slice(1), [cursor, ping]);
});

test("ctx.ui reaches the mount points, and whatever the plugin mounted goes with it", async () => {
  const mounts = new Mounts();
  const frame = new FrameScheduler({ request: () => {}, cancel: () => {}, now: () => 0, enabled: () => true, hidden: () => false });
  const { ctx, revoke } = createContext(
    { id: "weather", version: "1.0.0", url: "/x.js", asset_version: "0123456789ab", integrity: "", settings: {},
      manifest: { kind: "client", contributes: {} } },
    {
      registries: new Registries(),
      host: /** @type {any} */ ({ identity: { me: {}, members: [], gmIds: [], myActors: [] }, prefs: null, capabilities: new Set() }),
      access: gm(),
      frame,
      notify() {},
      window: null,
      mounts,
      labels: { "rain.label": "Rain" },
    },
  );
  assert.deepEqual(Object.keys(ctx.ui).sort(), ["addMenu", "contextMenu", "drawer", "hud", "imageOverlay", "inspector", "looks", "modal", "notify", "settings"]);
  assert.ok(Object.isFrozen(ctx.ui) && Object.isFrozen(ctx.ui.hud));
  ctx.ui.hud.button({ id: "rain", label: "rain.label", run() {} });
  ctx.ui.addMenu.contribute({ id: "cloud", label: "Cloud", run() {} });
  assert.equal(mounts.hud.get("weather:rain").label, "Rain", "its own label");
  await revoke();
  assert.deepEqual([mounts.hud.ids(), mounts.addMenu.ids()], [[], []]);
  assert.throws(() => ctx.ui.hud.button({ id: "late", label: "x", run() {} }), /stopped/);
});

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

test("a plugin tab whose teardown throws still goes with the plugin, and the error is reported", () => {
  const mounts = new Mounts();
  const dialog = settingsFor(mounts);
  const errors = [];
  const ui = mounts.forPlugin({ id: "notes" }, { onError: (error) => errors.push(error.message) });
  const off = ui.settings.tab({
    id: "journal",
    label: "Journal",
    mount: () => () => {
      throw new Error("teardown broke");
    },
  });
  ui.settings.tab({ id: "later", label: "Later", mount() {} });
  mounts.applyAccess(gm());
  dialog.select("notes:journal");
  const { tab, pane } = dialog._mounted.get("notes:journal");
  assert.equal(pane.id, "table-settings-notes--journal", "DOM ids without the colon");
  off();
  assert.deepEqual(errors, ["teardown broke"]);
  assert.equal(dialog._mounted.has("notes:journal"), false);
  assert.deepEqual([tab.parent, pane.parent], [null, null]);
  assert.ok(dialog._visibleTabs().some((other) => other.dataset.section === "notes:later"), "the other tabs still render");
});

test("a plugin's looks section whose show throws leaves the other sections their preferences", () => {
  const mounts = new Mounts();
  const panel = Object.create(LooksPanel.prototype);
  const ping = new Element("details");
  Object.assign(panel, {
    element: new Element("div"),
    pingSection: { element: ping, current: {} },
    saved: { color: "#123456" },
    _mountedSections: new Map(),
    mounts: null,
    frameInputs: new Map(), pingInputs: new Map(),
    frameSection: { current: {} }, frameOwnerHint: {}, foreignGmFrame: () => false,
    _showColor() {}, _recolorPings() {}, _showTrail() {},
  });
  panel.element.append(ping);
  panel.bind(mounts);
  const caught = [];
  const seen = [];
  const ui = mounts.forPlugin({ id: "hats" }, { guard: catchingGuard(caught) });
  ui.looks.section({ id: "broken", label: "Broken", mount: () => () => { throw new Error("show broke"); } });
  ui.looks.section({ id: "fine", label: "Fine", mount: () => (prefs) => seen.push(prefs.color) });
  panel._show({ token_frame: "classic", ping_style: "ripple", color: "#abcdef", trail_style: "steps" });
  assert.deepEqual(seen, ["#abcdef"]);
  assert.deepEqual(caught, [["render", "show broke"]], "reported through the plugin's guard");
});

test("an ungated plugin entry never brings the Add button back on a read-only table", () => {
  const mounts = new Mounts();
  const add = new Element("button");
  const entries = () => mounts.addEntries().filter(({ def }) => !def.when || def.when(mounts.access) === true);
  mounts.hud.register("add", { label: "a", group: "create", element: add, gate: () => entries().length > 0 });
  hudFor(mounts);
  mounts.forPlugin({ id: "weather" }).addMenu.contribute({ id: "cloud", label: "Cloud", run() {} });
  mounts.applyAccess(player());
  assert.equal(add.hidden, false);
  mounts.applyAccess(viewer());
  assert.equal(add.hidden, true);
  assert.equal(whileWritable(viewer()), false);
});

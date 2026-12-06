// The tool chain (SPEC §7.8, S4-B9): tools by slot and registration, presses until one takes
// them, keys and Escape, one active tool at a time, read-only cancel, key conflicts (D12), and
// `ctx.tools` with the guard. The core's orders are test_input_order.mjs's.
import assert from "node:assert/strict";
import test from "node:test";

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { Access } = await import("../../static/table/js/access.js");
const { Tools, TOOL_SLOTS, keyMatches, keysOverlap } = await import("../../static/table/js/tools.js");
const { createContext } = await import("../../static/table/js/plugins/context.js");
const { FrameScheduler } = await import("../../static/table/js/plugins/frame.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
const { Registries } = await import("../../static/table/js/plugins/registry.js");

// Key targets: no element of a text field.
globalThis.HTMLElement ??= class HTMLElement {};

const gm = () => new Access({ role: "gm", me: { user_id: 1, is_gm: true } });
const locked = () => {
  const access = gm();
  access.setLocked(true);
  return access;
};
const press = (fields = {}) => ({ button: 0, isPrimary: true, pointerType: "mouse", pointerId: 1, clientX: 0, clientY: 0, ...fields });
const key = (name, fields = {}) => ({
  key: name, code: name, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, defaultPrevented: false, ...fields,
  preventDefault() {
    this.defaultPrevented = true;
  },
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

test("a press goes to the tools by slot, then registration, until one takes it", () => {
  const tools = new Tools();
  const seen = [];
  const tool = (name, slot, takes = false) => tools.register(name, { slot, pointerDown: () => (seen.push(name), takes) });
  tool("late", "background", true);
  tool("pick", "object");
  tool("first", "modal");
  tool("pen", "draw", true);
  tool("never", "draw");
  assert.deepEqual(tools.list().map((one) => one.id), ["first", "pen", "never", "pick", "late"]);
  assert.equal(tools.pointerDown(press(), { x: 0, y: 0 }), true);
  assert.deepEqual(seen, ["first", "pen"]);
  assert.deepEqual(TOOL_SLOTS, ["modal", "draw", "object", "background"]);
  assert.throws(() => tools.register("odd", { slot: "elsewhere" }), /needs a slot/);
});

test("key bindings: Ctrl stands for ⌘, no modifier takes Shift too, any takes everything", () => {
  assert.ok(keyMatches({ key: "k", mod: "ctrl" }, key("k", { metaKey: true })));
  assert.ok(!keyMatches({ key: "k", mod: "ctrl" }, key("K", { ctrlKey: true, shiftKey: true })));
  assert.ok(keyMatches({ key: "m" }, key("M", { shiftKey: true })));
  assert.ok(!keyMatches({ key: "m" }, key("m", { altKey: true })));
  assert.ok(keyMatches({ key: "c", mod: "alt" }, key("c", { altKey: true })));
  assert.ok(keyMatches({ key: "Delete", mod: "any" }, key("Delete", { ctrlKey: true })));
  assert.ok(keysOverlap({ key: "m" }, { key: "M", mod: "shift" }));
  assert.ok(!keysOverlap({ key: "m" }, { key: "m", mod: "ctrl" }));
  assert.ok(keysOverlap({ key: "Escape", mod: "any" }, { key: "Escape", mod: "alt" }));
});

test("keys go down the chain until a binding takes them; Escape closes one thing", () => {
  const tools = new Tools();
  const ran = [];
  tools.register("first", { slot: "modal", keyDown: (event) => event.key === "q" && (ran.push("q"), true) });
  tools.register("pass", { slot: "draw", keys: [{ key: "x", run: () => (ran.push("pass"), false) }], escape: () => false });
  tools.register("take", { slot: "object", keys: [{ key: "x", run: () => ran.push("take") }], escape: () => (ran.push("escape"), true) });
  tools.register("last", { slot: "background", escape: () => (ran.push("never"), true) });
  assert.equal(tools.keyDown(key("q")), true);
  assert.equal(tools.keyDown(key("x")), true);
  assert.equal(tools.keyDown(key("y")), false);
  const escape = key("Escape");
  assert.equal(tools.keyDown(escape), true);
  assert.equal(escape.defaultPrevented, true);
  assert.equal(tools.keyDown(key("Escape", { defaultPrevented: true })), false, "a menu took it before");
  assert.deepEqual(ran, ["q", "pass", "take", "escape"]);
});

test("one tool is active at a time: one plugin's tool goes when another's comes, and back", () => {
  // (The ruler is the measure plugin's tool since S4-E9a: its own test has it with the table.)
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } }) });
  table.tools.applyAccess(table.access);
  const events = [];
  const tool = (/** @type {string} */ plugin) => {
    const ui = table.tools.forPlugin({ id: plugin });
    ui.register({ id: plugin === "measure" ? "ruler" : "cone", slot: "draw", activate: () => events.push(`${plugin} on`), deactivate: () => events.push(`${plugin} off`), pointerDown: () => true });
    return ui;
  };
  const ruler = tool("measure");
  const cone = tool("cone");
  assert.equal(ruler.activate("ruler"), true);
  assert.equal(table.tools.active, "measure:ruler", "a bundled plugin's tool is <plugin>:<name> too (N1)");
  assert.equal(cone.activate("cone"), true);
  assert.equal(table.tools.active, "cone:cone");
  assert.equal(ruler.activate("ruler"), true);
  assert.deepEqual(events, ["measure on", "measure off", "cone on", "cone off", "measure on"]);
});

test("the chain refuses a plugin's tool that is not <plugin>:<name>, through the trusted table handle too", () => {
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } }) });
  const def = { slot: "draw", pointerDown: () => true };
  // A bundled plugin registers on `table.tools` directly, with its id as the owner.
  for (const id of ["path", "dice:path", "paths:", "paths:Path", ":path"]) {
    assert.throws(() => table.tools.register(id, def, "paths"), { name: "RegistryError", message: `tools: paths can't register ${id}: a plugin's id is paths:<name>` });
  }
  const off = table.tools.register("paths:path", def, "paths");
  assert.deepEqual(table.tools.list().map((tool) => tool.id).filter((id) => id.startsWith("paths")), ["paths:path"]);
  off();
  // A bare id is the core's.
  table.tools.register("pen", def)();
  assert.throws(() => table.tools.forPlugin({ id: "paths" }).register({ id: "paths:path", ...def }), /is not a short name for tools/);
});

test("a plugin's tool: guarded, the pointer only while active, moves and releases to it alone", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const caught = [];
  const seen = [];
  const ui = tools.forPlugin({ id: "cone" }, { guard: catchingGuard(caught) });
  ui.register({
    id: "cone",
    slot: "draw",
    activate() {},
    pointerDown: (event, at) => {
      seen.push(["down", at.x]);
      if (event.button === 2) throw new Error("down broke");
      return true;
    },
    pointerMove: (_event, at) => seen.push(["move", at.x]),
    pointerUp: () => seen.push(["up"]),
  });
  ui.register({ id: "stamp", slot: "background", pointerDown: () => (seen.push(["stamp"]), true) });
  assert.equal(tools.pointerDown(press(), { x: 1, y: 0 }), true, "not active: the next tool takes it");
  assert.deepEqual(seen, [["stamp"]]);
  tools.pointer("pointerMove", press(), () => ({ x: 9, y: 0 }));
  assert.equal(seen.length, 1, "no move without an active tool");
  ui.activate("cone");
  assert.equal(tools.pointerDown(press(), { x: 2, y: 0 }), true);
  tools.pointer("pointerMove", press(), () => ({ x: 3, y: 0 }));
  tools.pointer("pointerUp", press(), () => ({ x: 3, y: 0 }));
  assert.equal(tools.pointerDown(press({ button: 2 }), { x: 4, y: 0 }), true, "a throwing tool passes the press on");
  assert.deepEqual(seen.slice(1), [["down", 2], ["move", 3], ["up"], ["down", 4], ["stamp"]]);
  assert.deepEqual(caught, [["tool", "down broke"]]);
  assert.throws(() => ui.register({ id: "Bad id", slot: "draw" }), /short name/);
  assert.throws(() => ui.register({ id: "odd", slot: "nowhere" }), /needs a slot/);
});

test("a read-only table cancels the tools that ask for it and deactivates what its gate refuses", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const events = [];
  tools.register("core-pen", { slot: "modal", readOnlyCancel: true, cancel: () => events.push("pen cancelled") });
  const ui = tools.forPlugin({ id: "cone" });
  ui.register({ id: "cone", slot: "draw", readOnlyCancel: true, activate() {}, deactivate: () => events.push("cone off") });
  ui.register({ id: "stamp", slot: "background", pointerDown: () => (events.push("stamp"), true), keys: [{ key: "t", run: () => events.push("t") }] });
  ui.activate("cone");
  tools.applyAccess(locked());
  assert.deepEqual(events, ["pen cancelled", "cone off"]);
  assert.equal(tools.active, null);
  assert.equal(ui.activate("cone"), false, "its gate (whileWritable) refuses");
  assert.equal(tools.pointerDown(press(), { x: 0, y: 0 }), false);
  assert.equal(tools.keyDown(key("t")), false);
  tools.applyAccess(gm());
  assert.equal(tools.keyDown(key("t")), true);
  assert.deepEqual(events.slice(2), ["t"]);
});

test("a modal tool keeps the table's keys off", () => {
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } }) });
  const ran = [];
  table.fitAll = () => ran.push("fit");
  table._onKeyDown(key("Home"));
  let open = true;
  const off = table.tools.forPlugin({ id: "cone" }).register({ id: "dialog", slot: "modal", modal: () => open });
  table.tools.applyAccess(table.access);
  table._onKeyDown(key("Home"));
  open = false;
  table._onKeyDown(key("Home"));
  off();
  table._onKeyDown(key("Home"));
  assert.deepEqual(ran, ["fit", "fit", "fit"]);
  // The marker picker is a modal layer of the markers plugin (`ui.modals`), not a tool.
  assert.equal(table.tools.registry.has("marker"), false);
});

test("a plugin's key that another owner takes stays off and is reported, whatever the load order (D12)", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const ran = [];
  tools.register("ruler", { slot: "draw", keys: [{ key: "m", run: () => ran.push("ruler") }] });
  const conflicts = [];
  tools.on("conflict", (conflict) => conflicts.push(conflict));
  const a = tools.forPlugin({ id: "aa" });
  const b = tools.forPlugin({ id: "bb" });
  a.register({ id: "map", slot: "draw", keys: [{ key: "m", run: () => ran.push("aa") }] });
  a.register({ id: "x", slot: "draw", keys: [{ key: "x", mod: "alt", run: () => ran.push("aa x") }] });
  const offB = b.register({ id: "x", slot: "draw", keys: [{ key: "x", mod: "alt", run: () => ran.push("bb x") }] });
  tools.keyDown(key("m"));
  tools.keyDown(key("x", { altKey: true }));
  assert.deepEqual(ran, ["ruler"], "the core keeps its key, neither plugin gets Alt+X");
  assert.deepEqual(conflicts.map((one) => [one.tool, one.key, one.with]), [["aa:map", "M", "ruler"], ["aa:x", "Alt+X", "bb:x"], ["bb:x", "Alt+X", "aa:x"]]);
  offB();
  tools.keyDown(key("x", { altKey: true }));
  assert.deepEqual(ran, ["ruler", "aa x"], "the conflict ended with the other plugin");
});

/** A plugin context on the given tools and mount points, with what it reports. */
function context(id, { tools, mounts, registries = new Registries(), reports = [], caught = [], contributes = {} }) {
  const frame = new FrameScheduler({ request: () => {}, cancel: () => {}, now: () => 0, enabled: () => true, hidden: () => false });
  const warnings = [];
  const handle = createContext(
    { id, version: "1.0.0", url: "/x.js", asset_version: "0123456789ab", integrity: "", settings: {}, manifest: { kind: "client", contributes } },
    {
      registries,
      host: /** @type {any} */ ({ identity: { me: {}, members: [], gmIds: [], myActors: [] }, prefs: null, capabilities: new Set() }),
      access: gm(),
      frame,
      notify() {},
      window: null,
      mounts,
      tools,
      guard: catchingGuard(caught),
      report: (where, error) => reports.push([where, error.message]),
      console: { warn: (...args) => warnings.push(args.join(" ")), error() {} },
    },
  );
  return { ...handle, warnings };
}

test("ctx.tools: a tool with a label and activate gets a HUD button; conflicts are reported; stop takes it back", async () => {
  const tools = new Tools();
  const mounts = new Mounts();
  tools.register("ruler", { slot: "draw", keys: [{ key: "m", run() {} }] });
  const reports = [];
  const { ctx, revoke, warnings } = context("cone", { tools, mounts, reports });
  ctx.tools.register({ id: "cone", label: "Cone", icon: "cone", slot: "draw", activate() {}, keys: [{ key: "m", run() {} }] });
  assert.ok(tools.registry.has("cone:cone"));
  const button = mounts.hud.get("cone:cone");
  assert.equal(button.group, "tools");
  assert.equal(button.toggle(), false);
  button.run();
  assert.equal(tools.active, "cone:cone");
  assert.equal(button.toggle(), true);
  assert.deepEqual(reports, [["tool", "the key M of the tool cone:cone is taken by ruler (core); it stays off until the GM resolves the conflict"]]);
  assert.equal(warnings.length, 1);
  const offTool = ctx.tools.register({ id: "probe", slot: "draw", activate() {}, deactivate: () => reports.push("probe off") });
  ctx.tools.activate("probe");
  offTool();
  assert.equal(reports.at(-1), "probe off", "an active tool that goes is deactivated");
  button.run();
  await revoke();
  assert.equal(tools.registry.has("cone:cone"), false);
  assert.equal(mounts.hud.has("cone:cone"), false);
  assert.equal(tools.active, null);
});

test("a key conflict between two plugins is reported to both", () => {
  const tools = new Tools();
  const mounts = new Mounts();
  const reportsA = [];
  const reportsB = [];
  const a = context("aa", { tools, mounts, reports: reportsA });
  const b = context("bb", { tools, mounts, reports: reportsB });
  a.ctx.tools.register({ id: "x", slot: "draw", keys: [{ key: "x", mod: "alt", run() {} }] });
  assert.deepEqual(reportsA, []);
  b.ctx.tools.register({ id: "x", slot: "draw", keys: [{ key: "x", mod: "alt", run() {} }] });
  assert.deepEqual(reportsA, [["tool", "the key Alt+X of the tool aa:x is taken by bb:x (bb); it stays off until the GM resolves the conflict"]]);
  assert.deepEqual(reportsB, [["tool", "the key Alt+X of the tool bb:x is taken by aa:x (aa); it stays off until the GM resolves the conflict"]]);
});

test("a plugin's tool in the modal slot needs activate; its presses and Escape count only while active", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const ui = tools.forPlugin({ id: "cone" });
  assert.throws(() => ui.register({ id: "grab", slot: "modal", pointerDown: () => true }), /modal slot needs activate/);
  const seen = [];
  ui.register({ id: "lens", slot: "modal", activate() {}, pointerDown: () => (seen.push("down"), true), escape: () => (seen.push("escape"), true) });
  assert.equal(tools.pointerDown(press(), { x: 0, y: 0 }), false);
  assert.equal(tools.keyDown(key("Escape")), false);
  ui.activate("lens");
  assert.equal(tools.pointerDown(press(), { x: 0, y: 0 }), true);
  assert.equal(tools.keyDown(key("Escape")), true);
  assert.deepEqual(seen, ["down", "escape"]);
});

test("a double click goes to the tools in order until one takes it; a plugin's only while active, guarded", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const caught = [];
  const seen = [];
  tools.register("pen", { slot: "modal", doubleClick: (event) => (seen.push(["pen", event.clientX]), event.clientX === 1) });
  const ui = tools.forPlugin({ id: "cone" }, { guard: catchingGuard(caught) });
  ui.register({
    id: "cone",
    slot: "draw",
    activate() {},
    doubleClick: (event) => {
      seen.push(["cone", event.clientX]);
      if (event.clientX === 3) throw new Error("double click broke");
      return true;
    },
  });
  ui.register({ id: "stamp", slot: "background", doubleClick: () => (seen.push(["stamp"]), "yes") });
  const at = (clientX) => ({ clientX, clientY: 0, target: null });
  assert.equal(tools.doubleClick(at(1)), true, "the first that takes it stops the chain");
  assert.equal(tools.doubleClick(at(2)), false, "the cone is not active; only true takes it");
  ui.activate("cone");
  assert.equal(tools.doubleClick(at(2)), true);
  assert.equal(tools.doubleClick(at(3)), false, "a throwing tool passes it on");
  assert.deepEqual(seen, [["pen", 1], ["pen", 2], ["stamp"], ["pen", 2], ["cone", 2], ["pen", 3], ["cone", 3], ["stamp"]]);
  assert.deepEqual(caught, [["tool", "double click broke"]]);
  // A gate that refuses keeps the tool out (a read-only table, for a plugin's tool by default).
  tools.applyAccess(locked());
  assert.equal(tools.doubleClick(at(2)), false);
});

test("a busy tool keeps a paste of copied objects off; a plugin's busy is guarded", () => {
  const tools = new Tools();
  tools.applyAccess(gm());
  const caught = [];
  let drawing = false;
  let broken = false;
  tools.register("pen", { slot: "modal", busy: () => drawing });
  tools.forPlugin({ id: "cone" }, { guard: catchingGuard(caught) }).register({
    id: "lens",
    slot: "draw",
    busy: () => {
      if (broken) throw new Error("busy broke");
      return "yes";
    },
  });
  assert.equal(tools.busy(), false, "only true counts");
  drawing = true;
  assert.equal(tools.busy(), true);
  drawing = false;
  broken = true;
  assert.equal(tools.busy(), false, "a throwing tool is not busy");
  assert.deepEqual(caught, [["tool", "busy broke"]]);

  // The table asks before it pastes: nothing pasted while the pen draws.
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 } }) });
  let busy = true;
  table.tools.register("pen", { slot: "modal", busy: () => busy });
  const copied = JSON.stringify({ taflor_table: 1, ids: ["a"] });
  const pasted = [];
  table._copyableIds = (ids) => (pasted.push(ids), []);
  assert.equal(table._pasteObjects(copied, { x: 0, y: 0 }), true);
  busy = false;
  table._pasteObjects(copied, { x: 0, y: 0 });
  assert.deepEqual(pasted, [["a"]]);
});

test("a plugin's kind: its menu and the menu's actions go through the guard, with the access", () => {
  const registries = new Registries();
  const caught = [];
  const { ctx } = context("weather", { tools: new Tools(), mounts: new Mounts(), registries, caught, contributes: { objectKinds: { cloud: {} } } });
  const got = [];
  ctx.registry.objectKinds.register("cloud", {
    Class: class Cloud {},
    menu: (object, selection, at, access) => {
      got.push([object.id, selection.length, at.x, access.isGm]);
      if (object.id === "broken") throw new Error("menu broke");
      return [{ label: "Rain", action: () => { throw new Error("rain broke"); } }];
    },
  });
  const def = registries.registry("objectKinds").get("weather:cloud");
  assert.equal(typeof def.Class, "function", "the rest of the def stays");
  const [item] = def.menu({ id: "c" }, [{ id: "c" }], { x: 3, y: 4 }, gm());
  assert.equal(item.action(), undefined);
  assert.deepEqual(def.menu({ id: "broken" }, [], { x: 0, y: 0 }, gm()), []);
  assert.deepEqual(got, [["c", 1, 3, true], ["broken", 0, 0, true]]);
  assert.deepEqual(caught, [["menu", "rain broke"], ["menu", "menu broke"]]);
});

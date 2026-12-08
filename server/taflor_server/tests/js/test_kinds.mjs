// Object kinds (SPEC §7.7, P-7): the core kinds are `KindDef`s in the `objectKinds` registry,
// every kind decision of the table reads the def, and an object resolves its def once.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

/** Just enough DOM for an object to render (`TableObject.render`). */
class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {}, removeProperty() {} };
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      contains: (name) => classes.has(name),
      toggle: (name, on = !classes.has(name)) => (on ? classes.add(name) : classes.delete(name), on),
    };
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  prepend(...children) { this.children.unshift(...children); }
  replaceChildren(...children) { this.children = [...children]; }
  setAttribute(key, value) { this.attributes[key] = value; }
  removeAttribute(key) { delete this.attributes[key]; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  addEventListener() {}
  remove() {}
}
globalThis.document ??= {};
Object.assign(globalThis.document, {
  documentElement: { lang: "en" },
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
});

const { registries } = await import("../../static/table/js/plugins/registry.js");
const { createObject, Kind, kindDef, registerKind } = await import("../../static/table/js/objects/registry.js");
const { FallbackObject } = await import("../../static/table/js/objects/FallbackObject.js");
const { TableObject } = await import("../../static/table/js/objects/TableObject.js");
const { carriedPatch, keptOnGridChange, tokensOn } = await import("../../static/table/js/objects/grid.js");
const { Table } = await import("../../static/table/js/Table.js");
const { DIE_KIND, MARKER_KIND, MEASURE_KIND, PATH_KIND } = await import("../../static/table/js/objects/kindIds.js");
// The bundled kinds measure (S4-E8a), path (S4-E8b) and marker (S4-E8c), as on the page: the
// carrying, snap and box rules below use them.
await (await import("./bundled.mjs")).startBundled("measure", "paths", "markers");
const { attached: pathsAttached } = await import("../../plugins/paths/main.js");

const CORE_KINDS = ["image", "map", "note", "token", "prop"];

const row = (kind, data = {}, extra = {}) => ({
  id: `${kind}-1`, kind, layer: "objects", x: 0, y: 0, width: 100, height: 100, rotation: 0, z: 1,
  locked: false, hidden: false, name: "", data, ...extra,
});
/** A fake object with its kind's def, as the Transformer and the table see it. */
const fake = (kind, data = {}) => ({ kind, data: row(kind, data), kindDef: kindDef(kind) });

test("the core kinds are registered by the core, under bare names", () => {
  const kinds = registries.registry("objectKinds");
  for (const kind of CORE_KINDS) {
    assert.equal(kinds.owner(kind), "core", kind);
    assert.equal(kindDef(kind).id, kind);
    assert.ok(kindDef(kind).Class.prototype instanceof TableObject, kind);
  }
  assert.equal(kindDef("image").Class, kindDef("map").Class);
  assert.equal(kinds.owner(MARKER_KIND), "markers", "a bundled plugin's kind is <plugin>:<name> (N1)");
  assert.equal(kinds.has("marker"), false);
});

test("an unknown kind is the fallback object, which never snaps", () => {
  const unknown = kindDef("sea-pack:buoy");
  assert.equal(unknown.Class, null);
  assert.equal(unknown.snaps({}), false);
  assert.equal(unknown.carried, null);
  const object = createObject(row("sea-pack:buoy"));
  assert.ok(object instanceof FallbackObject);
  assert.equal(object.kindDef, unknown);
});

test("an object resolves its def once, when it is made; a def resolves to one Kind", () => {
  assert.equal(kindDef("token"), kindDef("token"));
  const note = createObject(row("note", { text: "hi" }));
  assert.equal(note.kindDef, kindDef("note"));
  // The def is not looked up again: a changed kind makes a new object (ObjectStore).
  const before = note.kindDef;
  note.applyPatch({ x: 5 });
  assert.equal(note.kindDef, before);
});

test("defaults: snaps into cells, a frame, guides, minimum 16 px, no maximum", () => {
  const image = kindDef("image");
  const object = /** @type {any} */ (fake("image"));
  assert.deepEqual(
    [image.snaps({}), image.frame(object), image.guides, image.minSize(object), image.maxSize(object), image.fixedSize(object)],
    [true, true, true, 16, Infinity, false],
  );
  assert.deepEqual(
    [image.square, image.toggleHandles, image.sizedByGrid, image.portrait, image.rollsWhenTossed, image.widthOnly({}), image.container],
    [false, false, false, false, false, false, null],
  );
  assert.deepEqual([image.layer, image.label, image.carried, "unit" in image], ["objects", null, null, false]);
});

test("the size, frame and snap rules of the core kinds", () => {
  const sizes = (kind, data) => {
    const object = fake(kind, data);
    return [object.kindDef.minSize(object), object.kindDef.maxSize(object), object.kindDef.fixedSize(object)];
  };
  assert.deepEqual(sizes("token"), [24, Infinity, false]);
  assert.deepEqual(sizes("note", { style: "sticky" }), [48, Infinity, false]);
  assert.deepEqual(sizes("note", { style: "label" }), [12, Infinity, false]);
  assert.deepEqual(sizes(MARKER_KIND, { group: "position" }), [64, 64, true]);
  assert.deepEqual(sizes(MARKER_KIND, { group: "effect" }), [32, 4000, false]);
  assert.deepEqual(sizes(PATH_KIND), [1, Infinity, false]);
  assert.equal(kindDef("note").widthOnly({ style: "label" }), true);
  assert.equal(kindDef("note").widthOnly({ style: "sticky" }), false);

  assert.equal(kindDef(MEASURE_KIND).frame(fake(MEASURE_KIND)), false);
  const path = { ...fake(PATH_KIND), editing: null };
  assert.equal(kindDef(PATH_KIND).frame(path), true);
  path.editing = { node: null };
  assert.equal(kindDef(PATH_KIND).frame(path), false, "a path in edit mode draws its own handles");
  assert.deepEqual([kindDef(PATH_KIND).guides, kindDef(MEASURE_KIND).guides, kindDef("token").guides], [false, false, true]);

  assert.equal(kindDef(MARKER_KIND).snaps({ group: "effect" }), false);
  assert.equal(kindDef(MARKER_KIND).snaps({ group: "position" }), true);
  const token = kindDef("token");
  assert.deepEqual([token.layer, token.toggleHandles, token.sizedByGrid, token.portrait, token.carried], ["tokens", true, true, true, {}]);
});

test("the table's layer, snap, permission and double-click decisions read the def", () => {
  const calls = [];
  const table = {
    access: { mayManage: false, seesHidden: false, mayEdit: () => true, mayEditContent: () => true },
    store: { all: () => [] },
    canOpenCharacter: () => false,
  };
  // A marker's accessible name is its kind's (`accessChanged`, the plugin markers).
  const element = { setAttribute: (name) => name === "aria-label" && calls.push(["label", "marker"]) };
  const marker = { ...fake(MARKER_KIND, { group: "effect" }), element, setViewer() {} };
  Table.prototype._applyPermissions.call(table, marker);
  Table.prototype._applyPermissions.call(table, { ...fake("note"), setViewer() {} });
  assert.deepEqual(calls, [["label", "marker"]]);
  assert.equal(Table.prototype._snap.call(table, marker, { x: 0, y: 0, width: 1, height: 1, rotation: 0 }), null);
  // A path's double click is its kind's (the plugin paths' pen tool): edit mode.
  pathsAttached.set(table, { tool: { editing: null, edit: (id) => calls.push(["edit", id]) } });
  Table.prototype._doubleClickOn.call(table, { ...fake(PATH_KIND), id: "path-1" }, { target: null, clientX: 0, clientY: 0 });
  Table.prototype._doubleClickOn.call(table, fake("token"), { target: null, clientX: 0, clientY: 0 });
  pathsAttached.delete(table);
  assert.deepEqual(calls.at(-1), ["edit", "path-1"]);
  assert.equal(calls.length, 2);

  // A kind with a container of its own goes there once its `attach` made it (`gminfo`), on its
  // layer before.
  const pinLayer = new Element();
  const objectsLayer = new Element();
  const containers = new Map();
  const place = (object) => Table.prototype._place.call({ containers, layers: { objects: objectsLayer } }, object);
  const pinDef = { ...kindDef("note"), container: "pins" };
  const early = { ...fake("note"), kindDef: pinDef, element: { parentElement: null } };
  place(early);
  containers.set("pins", pinLayer);
  const pin = { ...fake("note"), kindDef: pinDef, element: { parentElement: null } };
  const card = { ...fake("note"), element: { parentElement: null } };
  place(pin);
  place(card);
  assert.deepEqual([pinLayer.children, objectsLayer.children], [[pin.element], [early.element, card.element]]);
});

test("the inline kind decisions are gone from the grid, the Transformer and the table's hooks", () => {
  const source = (path) => readFileSync(new URL(`../../static/table/js/${path}`, import.meta.url), "utf8");
  for (const path of ["objects/grid.js", "Transformer.js"]) {
    assert.doesNotMatch(source(path), /kind\s*[!=]==/, path);
  }
  for (const name of ["_place", "_applyPermissions", "_snap", "_snapDrop", "_doubleClickOn"]) {
    assert.doesNotMatch(String(Table.prototype[name]), /kind\s*[!=]==|_KIND\b/, name);
  }
});

test("battlemap carrying follows the kind's `carried`", () => {
  const map = row("map", { grid: { enabled: true, size: 100, offsetX: 0, offsetY: 0 } }, {
    id: "bm", layer: "map", width: 1000, height: 1000, z: 0,
  });
  const at = (kind, data, extra) => row(kind, data, { id: kind, x: 450, y: 450, width: 100, height: 100, ...extra });
  const table = [map, at("token"), at("note"), at(MEASURE_KIND), at("prop"), at(MARKER_KIND, { group: "position" }), at(DIE_KIND)];
  assert.deepEqual(tokensOn(table, map).map((object) => object.kind), ["token", MEASURE_KIND, "prop", MARKER_KIND]);
  // A path rides along only when it lies completely on the map.
  const path = at(PATH_KIND, { nodes: [{ x: 0, y: 0 }, { x: 100, y: 100 }] }, { x: 950, width: 100 });
  assert.deepEqual(tokensOn([map, path], map), []);
  assert.deepEqual(tokensOn([map, { ...path, x: 850 }], map).map((object) => object.id), [PATH_KIND]);

  assert.deepEqual(
    ["token", MEASURE_KIND, "prop", PATH_KIND, MARKER_KIND].map((kind) => keptOnGridChange(row(kind))),
    [false, true, true, true, true],
  );
  assert.equal(keptOnGridChange(row("token", {}, { locked: true })), true);

  // A map twice as big: a measure keeps its metres, a position marker its size and rotation,
  // a path's nodes scale with its box, an effect stays within its bounds.
  const after = { ...map, width: 2000, height: 2000, rotation: 90, data: { grid: { enabled: true, size: 200, offsetX: 0, offsetY: 0 } } };
  const measure = carriedPatch(at(MEASURE_KIND), map, after);
  assert.deepEqual([measure.width, measure.rotation], [200, 90]);
  const pin = carriedPatch(at(MARKER_KIND, { group: "position" }, { width: 64, height: 64 }), map, after);
  assert.deepEqual([pin.width, pin.rotation], [64, 0]);
  const curve = carriedPatch({ ...path, x: 850 }, map, after);
  assert.deepEqual(curve.data, { nodes: [{ x: 0, y: 0, in: null, out: null, type: "corner" }, { x: 200, y: 200, in: null, out: null, type: "corner" }] });
  const huge = { ...map, width: 1e5, height: 1e5, data: { grid: { enabled: true, size: 1e4, offsetX: 0, offsetY: 0 } } };
  const effect = carriedPatch(at(MARKER_KIND, { group: "effect" }, { width: 1000, height: 1000 }), map, huge);
  assert.equal(effect.width, 4000);
  // The caller's cached Kind is used as it is (no lookup per remote preview).
  const wide = at(MEASURE_KIND, {}, { width: 130 });
  assert.equal(carriedPatch(wide, map, after).width, 260, "scaled like a measure");
  assert.equal(carriedPatch(wide, map, after, new Kind("token", { Class: TableObject, carriedByMaps: true })).width, 200, "one cell, like a token");
});

test("a path's box-local nodes scale, round and re-fit through the def", () => {
  const path = kindDef(PATH_KIND);
  const prepared = path.boxData.prepare({ nodes: [{ x: 1, y: 2 }, "junk", { x: 10, y: 20 }] });
  assert.equal(prepared.length, 2);
  assert.equal(path.boxData.scale(prepared, 1 / 3, 1).nodes[1].x, 10 * (1 / 3), "unrounded: a preview");
  assert.deepEqual(path.scaledData({ nodes: prepared }, 1 / 3, 1).nodes[1].x, 3.33);
  assert.equal(path.scaledData({ nodes: prepared }, 1, 1), null);
  assert.deepEqual(path.boxDataOf({ nodes: prepared, closed: true, style: "x" }), { nodes: prepared });
  assert.equal(kindDef("token").boxDataOf({}), null);
  const fitted = path.boxData.fit({ x: 0, y: 0, width: 100, height: 100, rotation: 0 }, { nodes: [{ x: 10, y: 10 }, { x: 60, y: 30 }] });
  assert.deepEqual(fitted.box, { x: 10, y: 10, width: 50, height: 20 });
  assert.deepEqual(fitted.data.nodes.map(({ x, y }) => [x, y]), [[0, 0], [50, 20]]);
});

test("a def is kept as registered: a class instance keeps its methods", () => {
  class Buoy extends TableObject {}
  class BuoyDef {
    constructor() {
      this.Class = Buoy;
      this.snap = "none";
      this.bobs = 3;
    }
    minSize(object) {
      return this.bobs * object.data.data.scale;
    }
    get fixedSize() {
      return false;
    }
  }
  const def = new BuoyDef();
  const off = registerKind("test-buoy", def);
  try {
    assert.equal(registries.registry("objectKinds").get("test-buoy"), def);
    const kind = kindDef("test-buoy");
    assert.equal(kind.def, def);
    assert.equal(kind.minSize(fake("test-buoy", { scale: 5 })), 15, "a method sees its own def");
    assert.equal(kind.snaps({}), false);
    assert.ok(createObject(row("test-buoy")) instanceof Buoy);
  } finally {
    off();
  }
});

test("the core-only hooks get the Table only for the core's and bundled plugins' kinds (§7.5, D21)", () => {
  const warnings = [];
  const warn = console.warn;
  console.warn = (...args) => warnings.push(args.join(" "));
  const calls = [];
  const hooks = (name) => ({
    Class: TableObject,
    container: "gminfo",
    doubleClick: () => (calls.push(["doubleClick", name]), true),
    accessChanged: () => calls.push(["accessChanged", name]),
    attach: () => calls.push(["attach", name]),
  });
  const offs = [];
  try {
    // A plugin's kind with a core-only hook is refused when it registers: its plugin fails.
    const plugin = registries.forPlugin({ id: "sea-pack", contributes: { objectKinds: { buoy: {} } } }).objectKinds;
    assert.throws(() => plugin.register("buoy", hooks("plugin")), {
      name: "RegistryError",
      message: "object kind sea-pack:buoy: container, doubleClick, accessChanged, attach are for the core and bundled plugins only",
    });
    assert.throws(() => plugin.register("buoy", { Class: TableObject, attach() {} }), /sea-pack:buoy: attach is for the core/);
    assert.equal(kindDef("sea-pack:buoy").Class, null, "not registered");
    // A Kind made from such a def anyway ignores them, with a word in the console.
    const at = { target: null, clientX: 0, clientY: 0 };
    const ignored = new Kind("sea-pack:buoy", hooks("plugin"), "sea-pack");
    assert.equal(ignored.container, null);
    assert.equal(ignored.attach, null);
    assert.equal(ignored.doubleClick({}, fake("image"), at), false);
    ignored.accessChanged({}, fake("image"));
    assert.deepEqual(calls, []);
    assert.deepEqual(warnings, ["[table] object kind sea-pack:buoy: core-only container, doubleClick, accessChanged, attach ignored"]);

    offs.push(registries.forPlugin({ id: "gm-tools", bundled: true, contributes: { objectKinds: { pin: {} } } }).objectKinds.register("pin", hooks("bundled")));
    const bundled = kindDef("gm-tools:pin");
    assert.equal(bundled.container, "gminfo");
    assert.equal(bundled.doubleClick({}, fake("gm-tools:pin"), at), true);
    bundled.accessChanged({}, fake("gm-tools:pin"));
    assert.equal(typeof bundled.attach, "function");
    assert.deepEqual(calls, [["doubleClick", "bundled"], ["accessChanged", "bundled"]]);
    assert.equal(warnings.length, 1);
  } finally {
    console.warn = warn;
    for (const off of offs) off();
  }
});

test("a table attaches a bundled kind with its own table parts, registered before or after it, and detaches it when it goes (D21)", async () => {
  const { fakeTable } = await import("./fakes.mjs");
  const calls = [];
  const def = (name) => ({
    Class: TableObject,
    attach(table) {
      calls.push(["attach", name, table === tables[0] ? 0 : 1, this === defs[name]]);
      return () => calls.push(["detach", name]);
    },
  });
  const defs = { early: def("early"), late: def("late") };
  const kinds = registries.forPlugin({ id: "gm-tools", bundled: true, contributes: { objectKinds: { early: {}, late: {} } } }).objectKinds;
  const tables = [];
  const offEarly = kinds.register("early", defs.early);
  try {
    tables.push(fakeTable());
    tables[0]._attachKinds();
    assert.deepEqual(calls, [["attach", "early", 0, true]]);
    const offLate = kinds.register("late", defs.late);
    assert.deepEqual(calls.slice(1), [["attach", "late", 0, true]]);
    tables.push(fakeTable());
    tables[1]._attachKinds();
    assert.deepEqual(calls.slice(2), [["attach", "early", 1, true], ["attach", "late", 1, true]]);
    calls.length = 0;
    offLate();
    assert.deepEqual(calls, [["detach", "late"], ["detach", "late"]]);
  } finally {
    offEarly();
  }
  assert.deepEqual(calls.slice(2), [["detach", "early"], ["detach", "early"]]);
});

test("a third-party plugin whose kind has attach does not start, and the GM hears why (D21)", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const manifest = {
    manifestVersion: 2, id: "sea-pack", version: "1.0.0", kind: "client", title: { en: "Sea pack" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { buoy: { dataSchema: "data/buoy.schema.json" } } },
  };
  const mounted = await mountPlugin(manifest, {
    plugin: { activate(ctx) { ctx.registry.objectKinds.register("buoy", { Class: TableObject, attach() {} }); } },
    allowFailure: true,
  });
  assert.equal(mounted.state, "failed");
  assert.equal(mounted.registry.registry("objectKinds").has("sea-pack:buoy"), false);
  assert.deepEqual(mounted.reports, [{
    type: "plugin.error", plugin: "sea-pack", version: "1.0.0", where: "activate",
    message: "RegistryError: object kind sea-pack:buoy: attach is for the core and bundled plugins only",
  }]);
});

test("kinds asked before the core kinds are registered fail loudly", async () => {
  const { spawnSync } = await import("node:child_process");
  const kindModule = new URL("../../static/table/js/objects/kind.js", import.meta.url).href;
  const gridModule = new URL("../../static/table/js/objects/grid.js", import.meta.url).href;
  const script = `
    const { kindDef } = await import(${JSON.stringify(kindModule)});
    const { keptOnGridChange } = await import(${JSON.stringify(gridModule)});
    for (const run of [() => kindDef("token"), () => keptOnGridChange({ kind: "measure:measure", locked: false })]) {
      try { run(); console.log("no error"); } catch (error) { console.log(error.message); }
    }`;
  const result = spawnSync(process.execPath, ["--input-type=module", "-e", script], { encoding: "utf8" });
  assert.deepEqual(result.stdout.trim().split("\n"), [
    "object kinds asked before objects/registry.js registered the core kinds",
    "object kinds asked before objects/registry.js registered the core kinds",
  ], result.stderr);
});

test("a plugin kind gets its manifest half (§7.7); a def that says otherwise is refused", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const manifest = {
    manifestVersion: 2, id: "sea-pack", version: "1.0.0", kind: "client", title: { en: "Sea pack" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { buoy: { dataSchema: "data/buoy.schema.json", layer: "tokens", snap: "none", minSize: 40, maxSize: 40, fixedSize: true, playerFields: { create: true, update: ["data.color"] } } } },
  };
  class Buoy extends TableObject {}
  const proto = { get frame() { return false; } };
  const def = Object.assign(Object.create(proto), { Class: Buoy, minSize: 40 });
  const mounted = await mountPlugin(manifest, { plugin: { activate(ctx) { ctx.registry.objectKinds.register("buoy", def); } } });
  const kind = mounted.registry.registry("objectKinds").get("sea-pack:buoy");
  assert.equal(kind.layer, "tokens");
  assert.equal(kind.snap, "none");
  assert.deepEqual([kind.minSize, kind.maxSize, kind.fixedSize], [40, 40, true]);
  assert.deepEqual(kind.playerFields, { create: true, update: ["data.color"] });
  assert.equal(kind.frame, false, "the def's prototype and getters stay");
  assert.equal(def.layer, undefined, "the def itself is left as it is");

  // The same value in another key order is the same; a carry rule the manifest can't say stays.
  const { withKindSpec } = await import("../../static/table/js/objects/kind.js");
  const fields = { update: ["data.color"], create: true };
  assert.deepEqual(withKindSpec({ Class: Buoy, playerFields: fields }, manifest.contributes.objectKinds.buoy, "sea-pack:buoy").playerFields, fields);
  const clamp = (box) => box;
  const carry = withKindSpec({ Class: Buoy, carriedByMaps: { keepsSize: true, wholeBox: true, clamp } }, { carriedByMaps: { keepsSize: true } }, "sea-pack:buoy");
  assert.deepEqual(carry.carriedByMaps, { keepsSize: true, wholeBox: true, clamp });
  assert.deepEqual(withKindSpec({ Class: Buoy, carriedByMaps: { upright: () => true } }, { carriedByMaps: true }, "x").carriedByMaps.keepsSize, undefined);
  assert.deepEqual(withKindSpec({ Class: Buoy }, { carriedByMaps: { keepsSize: true } }, "x").carriedByMaps, { keepsSize: true });
  for (const [own, spec] of [[{ keepsSize: true }, true], [true, { keepsSize: true }], [true, false], [{ wholeBox: true }, false]]) {
    assert.throws(() => withKindSpec({ Class: Buoy, carriedByMaps: own }, { carriedByMaps: spec }, "x"), /x: its carriedByMaps is not its manifest's/);
  }

  const refused = await mountPlugin(manifest, {
    plugin: { activate(ctx) { ctx.registry.objectKinds.register("buoy", { Class: Buoy, minSize: 32 }); } },
    allowFailure: true,
  });
  assert.equal(refused.state, "failed");
  assert.deepEqual(refused.reports.map((report) => report.message), ["RegistryError: object kind sea-pack:buoy: its minSize is not its manifest's"]);
});

test("a bundled kind's attach that throws is its plugin's error; a table lets go of the kinds (D21)", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const { fakeTable } = await import("./fakes.mjs");
  const manifest = {
    manifestVersion: 2, id: "gm-tools", version: "1.0.0", kind: "client", title: { en: "GM tools" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { lamp: { dataSchema: "data/lamp.schema.json" } } },
  };
  // Only this test's tables count (earlier tests' tables still hear of the registry).
  const broken = fakeTable();
  const table = fakeTable();
  const calls = [];
  const mounted = await mountPlugin(manifest, {
    bundled: true,
    registries,
    plugin: {
      activate(ctx) {
        ctx.registry.objectKinds.register("lamp", {
          Class: TableObject,
          attach(on) {
            if (on === broken) throw new Error("no lamp oil");
            if (on !== table) return undefined;
            calls.push("attach");
            return () => calls.push("detach");
          },
        });
      },
    },
  });
  try {
    broken._attachKinds();
    assert.deepEqual(mounted.reports.map((report) => [report.where, report.message]), [["attach", "Error: no lamp oil"]]);
    broken._detachKinds();
    table._attachKinds();
    assert.deepEqual(calls, ["attach"]);
    table._detachKinds();
    assert.deepEqual(calls, ["attach", "detach"]);
    // The table no longer hears of the registry: the kind's going detaches nothing again.
    registries.registry("objectKinds").dropOwner("gm-tools");
    assert.deepEqual(calls, ["attach", "detach"]);
  } finally {
    registries.registry("objectKinds").dropOwner("gm-tools");
  }
});

test("a kind's detach runs when its plugin stops or fails, once (D21)", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const { fakeTable } = await import("./fakes.mjs");
  const manifest = {
    manifestVersion: 2, id: "gm-lamps", version: "1.0.0", kind: "client", title: { en: "GM lamps" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { lantern: { dataSchema: "data/lantern.schema.json" } } },
  };
  for (const ending of ["stop", "fail"]) {
    // Only this table counts (earlier tests' tables still hear of the registry).
    const table = fakeTable();
    table._attachKinds();
    const calls = [];
    const mounted = await mountPlugin(manifest, {
      bundled: true,
      registries,
      allowFailure: ending === "fail",
      plugin: {
        activate(ctx) {
          ctx.registry.objectKinds.register("lantern", {
            Class: TableObject,
            attach(on) {
              if (on !== table) return undefined;
              calls.push("attach");
              return () => calls.push("detach");
            },
          });
          if (ending === "fail") throw new Error("no wick");
        },
      },
    });
    try {
      if (ending === "stop") {
        assert.deepEqual(calls, ["attach"]);
        await mounted.unmount();
      } else {
        assert.equal(mounted.state, "failed");
      }
      assert.deepEqual(calls, ["attach", "detach"], ending);
      assert.equal(registries.registry("objectKinds").has("lantern"), false);
      table._detachKinds();
      assert.deepEqual(calls, ["attach", "detach"], `${ending}: once`);
    } finally {
      registries.registry("objectKinds").dropOwner("gm-lamps");
      table._detachKinds();
    }
  }
});

test("a kind's handle drag: a box that isn't five finite numbers changes nothing", async () => {
  const { Transformer } = await import("../../static/table/js/Transformer.js");
  /** @type {any} */
  let compute = null;
  const host = {
    canEdit: () => true,
    camera: { screenToWorld: (/** @type {number} */ x, /** @type {number} */ y) => ({ x, y }) },
    _begin: (/** @type {any} */ _event, /** @type {any} */ _objects, /** @type {any} */ fn) => { compute = fn; },
  };
  const object = { serializeTransform: () => ({ x: 1, y: 2, width: 30, height: 8, rotation: 0 }) };
  const boxes = [{ x: NaN, y: 0, width: 1, height: 1, rotation: 0 }, { x: 5.555, y: 6, width: 40, height: 8, rotation: 90 }, null, { x: 0, y: 0, width: Infinity, height: 8, rotation: 0 }];
  Transformer.prototype._startKindHandle.call(host, /** @type {any} */ ({}), /** @type {any} */ (object), () => boxes.shift());
  const patches = [0, 1, 2, 3].map(() => compute({ clientX: 0, clientY: 0 })());
  assert.deepEqual(patches, [
    { x: 1, y: 2, width: 30, height: 8, rotation: 0 },
    { x: 5.56, y: 6, width: 40, height: 8, rotation: 90 },
    { x: 5.56, y: 6, width: 40, height: 8, rotation: 90 },
    { x: 5.56, y: 6, width: 40, height: 8, rotation: 90 },
  ]);
});

test("an async detach that rejects is its plugin's error", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const { fakeTable } = await import("./fakes.mjs");
  const manifest = {
    manifestVersion: 2, id: "gm-candles", version: "1.0.0", kind: "client", title: { en: "GM candles" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { candle: { dataSchema: "data/candle.schema.json" } } },
  };
  const table = fakeTable();
  table._attachKinds();
  const mounted = await mountPlugin(manifest, {
    bundled: true,
    registries,
    plugin: {
      activate(ctx) {
        ctx.registry.objectKinds.register("candle", {
          Class: TableObject,
          attach: (on) => (on === table ? async () => { throw new Error("wax everywhere"); } : undefined),
        });
      },
    },
  });
  try {
    await mounted.unmount();
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.deepEqual(mounted.reports.map((report) => [report.where, report.message]), [["attach", "Error: wax everywhere"]]);
  } finally {
    registries.registry("objectKinds").dropOwner("gm-candles");
    table._detachKinds();
  }
});

test("an object the server marks unfit is the fallback, without its plugin's parts (§7.7)", async () => {
  const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
  const { shownKind } = await import("../../static/table/js/objects/kind.js");
  class Buoy extends TableObject {}
  const off = registerKind("test-unfit", { Class: Buoy, snap: "cells" });
  try {
    const store = new ObjectStore();
    store.upsert(row("test-unfit", { bob: 1 }));
    const fits = store.get("test-unfit-1");
    assert.ok(fits instanceof Buoy);
    assert.equal(shownKind(fits), "test-unfit");

    // A version change marks it: the store makes it again, as the fallback.
    store.upsert(row("test-unfit", { bob: "lots" }, { unfit: true }));
    const unfit = store.get("test-unfit-1");
    assert.ok(unfit instanceof FallbackObject);
    assert.equal(unfit.kind, "test-unfit", "it keeps its kind");
    assert.equal(shownKind(unfit), "", "no menu entries or inspector fieldsets of its plugin");
    assert.equal(unfit.kindDef.Class, null);
    assert.equal(unfit.kindDef.snaps({}), false);

    // It fits again: its kind's class takes it back.
    store.upsert(row("test-unfit", { bob: 2 }));
    assert.ok(store.get("test-unfit-1") instanceof Buoy);
  } finally {
    off();
  }
});

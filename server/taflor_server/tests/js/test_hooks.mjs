// The client hooks (SPEC §7.10): guarded listeners, filters chained by priority and lock order,
// exclusive providers, the catalogue of `hooks.json`, and the table's hooks fed from the store
// but never from a drag (P-1, P-7).
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
const { HOOKS, HookError, Hooks, bindTableHooks, frozenCopy, hooks: pageHooks } = await import("../../static/table/js/plugins/hooks.js");
const { Emitter } = await import("../../static/table/js/Emitter.js");
const { fakeStore, fakeTable } = await import("./fakes.mjs");

const catalogue = JSON.parse(readFileSync(new URL("../../../../protocol/data/hooks.json", import.meta.url), "utf8"));

/** Hooks whose reports land in `reports`. */
function quietHooks() {
  /** @type {{hook: string, owner: string, error: unknown}[]} */
  const reports = [];
  const hooks = new Hooks({ report: (error, where) => reports.push({ ...where, error }) });
  return { hooks, reports };
}

test("the client catalogue is hooks.json of @taflor/protocol", () => {
  // Families (`message.*`) come through another ctx member, not ctx.hooks.
  const listed = catalogue.hooks.filter((entry) => !entry.via).map(({ name, role, since }) => [name, { role, since }]);
  assert.deepEqual(Object.entries(HOOKS), listed);
});

test("hooks marked called: false have no call site in the core, and the others are not marked", () => {
  const marked = catalogue.hooks.filter((entry) => entry.called === false).map((entry) => entry.name);
  assert.deepEqual(marked, ["object.create", "menu.object", "menu.table", "token.overlays", "sheet.message"]);
  const root = new URL("../../static/table/js/", import.meta.url);
  const sources = readdirSync(root, { recursive: true })
    .filter((path) => String(path).endsWith(".js") && !String(path).startsWith("vendor"))
    .map((path) => readFileSync(new URL(String(path), root), "utf8"));
  for (const name of marked) {
    const call = new RegExp(`\\.(?:emit|apply|provider)\\(\\s*["'\`]${name.replace(".", "\\.")}["'\`]`);
    assert.ok(!sources.some((source) => call.test(source)), `${name} has a call site now: drop its "called": false`);
  }
  // The check would see one: dice.rolled, called by Table.js, is not marked.
  assert.ok(sources.some((source) => /\.emit\(\s*"dice\.rolled"/.test(source)));
});

test("listeners are guarded: a throwing or rejecting one is reported and the others still run", async () => {
  const { hooks, reports } = quietHooks();
  const seen = [];
  const a = hooks.forPlugin({ id: "a" });
  const b = hooks.forPlugin({ id: "b" });
  a.on("selection.changed", () => {
    throw new Error("boom");
  });
  b.on("selection.changed", async () => {
    throw new Error("later");
  });
  b.on("selection.changed", (ids) => seen.push(ids));
  assert.doesNotThrow(() => hooks.emit("selection.changed", ["t1"]));
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(seen, [["t1"]]);
  assert.deepEqual(reports.map(({ hook, owner, error }) => [hook, owner, error.message]), [
    ["selection.changed", "a", "boom"],
    ["selection.changed", "b", "later"],
  ]);
  // A reporter that throws doesn't reach the core either.
  const loud = new Hooks({ report: () => { throw new Error("reporter"); } });
  loud.on("selection.changed", () => { throw new Error("x"); });
  assert.doesNotThrow(() => loud.emit("selection.changed", []));
});

test("a payload is built only when someone listens, once for all", () => {
  const { hooks } = quietHooks();
  let built = 0;
  const build = () => (built += 1, Object.freeze({ x: 0, y: 0, width: 1, height: 1 }));
  hooks.emit("camera.settled", build);
  assert.equal(built, 0);
  const got = [];
  hooks.on("camera.settled", (rect) => got.push(rect));
  hooks.forPlugin({ id: "p" }).on("camera.settled", (rect) => got.push(rect));
  hooks.emit("camera.settled", build);
  assert.equal(built, 1);
  assert.equal(got[0], got[1]);
});

test("filters chain by priority, ties by lock order (the core first), then registration", () => {
  const { hooks, reports } = quietHooks();
  const add = (owner, tag, priority) =>
    owner === "core"
      ? hooks.filter("menu.table", (items) => [...items, tag], { priority })
      : hooks.forPlugin({ id: owner }).filter("menu.table", (items) => [...items, tag], { priority });
  add("zeta", "zeta-0", 0);
  add("alpha", "alpha-0", 0);
  add("alpha", "alpha-0b", 0);
  add("core", "core-0", 0);
  add("alpha", "alpha-minus", -5);
  add("zeta", "zeta-10", 10);
  hooks.setLockOrder(["zeta", "alpha"]);
  assert.deepEqual(hooks.apply("menu.table", []), ["alpha-minus", "core-0", "zeta-0", "alpha-0", "alpha-0b", "zeta-10"]);
  hooks.setLockOrder(["alpha", "zeta"]);
  assert.deepEqual(hooks.apply("menu.table", []), ["alpha-minus", "core-0", "alpha-0", "alpha-0b", "zeta-0", "zeta-10"]);
  // A filter that throws, returns nothing or a promise is skipped; the chain goes on.
  const bad = hooks.forPlugin({ id: "bad" });
  bad.filter("menu.table", () => { throw new Error("nope"); }, { priority: 1 });
  bad.filter("menu.table", () => undefined, { priority: 2 });
  bad.filter("menu.table", async (items) => items, { priority: 3 });
  assert.deepEqual(hooks.apply("menu.table", []), ["alpha-minus", "core-0", "alpha-0", "alpha-0b", "zeta-0", "zeta-10"]);
  assert.deepEqual(reports.map(({ owner }) => owner), ["bad", "bad", "bad"]);
  // The context is passed, read-only facts beside the value.
  const off = hooks.forPlugin({ id: "ctx" }).filter("object.create", (props, { kind }) => ({ ...props, kind_seen: kind }));
  assert.deepEqual(hooks.apply("object.create", { x: 1 }, { kind: "note" }), { x: 1, kind_seen: "note" });
  off();
  assert.deepEqual(hooks.apply("object.create", { x: 1 }, { kind: "note" }), { x: 1 });
  assert.throws(() => hooks.filter("menu.table", (v) => v, { priority: Number.NaN }), HookError);
});

test("a provider slot is exclusive: the second provider is a conflict naming both", () => {
  const { hooks } = quietHooks();
  const classify = () => ["crit"];
  const off = hooks.forPlugin({ id: "first" }).provide("dice.classify", classify);
  assert.equal(hooks.provider("dice.classify"), classify);
  assert.throws(() => hooks.forPlugin({ id: "second" }).provide("dice.classify", () => []), (error) =>
    error instanceof HookError && /first/.test(error.message) && /second/.test(error.message));
  assert.equal(hooks.providerOwner("dice.classify"), "first");
  off();
  assert.equal(hooks.provider("dice.classify"), undefined);
  hooks.forPlugin({ id: "second" }).provide("dice.classify", classify);
  assert.equal(hooks.providerOwner("dice.classify"), "second");
});

test("only catalogue names in their role; dropOwner removes all of a plugin; core is no plugin id", () => {
  const { hooks } = quietHooks();
  const ctx = hooks.forPlugin({ id: "p" });
  assert.throws(() => ctx.on("object.moved", () => {}), /no hook "object.moved"/);
  assert.throws(() => ctx.on("message.x.p.ping", () => {}), /ctx\.messages\.on/);
  assert.throws(() => ctx.on("menu.table", () => {}), /menu\.table is a filter, not a listener/);
  assert.throws(() => ctx.filter("dice.rolled", (v) => v), /is a listener/);
  assert.throws(() => ctx.provide("token.overlays", {}), /is a filter/);
  assert.throws(() => ctx.on("dice.rolled", "not a function"), HookError);
  assert.throws(() => hooks.forPlugin({ id: "core" }), HookError);
  ctx.on("dice.rolled", () => {});
  ctx.filter("token.overlays", (v) => v);
  ctx.provide("dice.classify", () => []);
  hooks.on("dice.rolled", () => {});
  assert.equal(hooks.dropOwner("p"), 3);
  assert.equal(hooks.has("dice.rolled"), true, "the core's listener stays");
  assert.equal(hooks.has("token.overlays"), false);
  assert.equal(hooks.provider("dice.classify"), undefined);
});

/** A plain table object the real store can patch and replace without the DOM. */
function plain(id, extra = {}) {
  return {
    id,
    kind: "token",
    data: { id, kind: "token", layer: "tokens", x: 0, y: 0, width: 100, height: 100, data: { name: id }, ...extra },
    get x() { return this.data.x; },
    applyPatch(patch) { this.data = { ...this.data, ...patch }; },
    setData(data) { this.data = data; },
    destroy() {},
  };
}

/** The table hooks over the real store, with counting listeners. */
function boundTable() {
  const { hooks, reports } = quietHooks();
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [plain("t1"), plain("t2")] });
  const selection = new Emitter();
  const camera = Object.assign(new Emitter(), { viewRect: () => ({ x: 1, y: 2, width: 3, height: 4 }) });
  bindTableHooks(hooks, { store, selection, camera });
  /** @type {Record<string, any[]>} */
  const calls = {};
  const plugin = hooks.forPlugin({ id: "counter" });
  for (const name of ["object.added", "object.changed", "object.removed", "table.state", "selection.changed", "camera.settled", "access.changed"]) {
    calls[name] = [];
    plugin.on(name, (payload) => calls[name].push(payload));
  }
  return { hooks, reports, store, selection, camera, calls };
}

test("no hook runs during a drag: moves, previews and patches of a dragged object are silent", () => {
  const { store, calls } = boundTable();
  // The user drags t1: a transform patch per pointer event, a carried token, someone's preview.
  store.beginInteraction(["t1"]);
  for (let step = 0; step < 200; step++) {
    store.patchLocal("t1", { x: step, y: step });
    // A drag that changes more than the transform (a path's points) is still a drag.
    store.patchLocal("t1", { data: { name: "t1", step } });
    store.apply({ type: "object.preview", id: "t2", patch: { x: step } });
    // The server echoes t1 while it is held: the store keeps the local copy.
    store.apply({ type: "object.upserted", object: { ...store.get("t1").data, x: -1 } });
  }
  assert.deepEqual(calls["object.changed"], [], "not one object.changed in 800 drag events");
  // The drop: the server confirms t1 once the drag ends.
  store.endInteraction(["t1"]);
  store.apply({ type: "object.upserted", object: { ...store.get("t1").data, x: 199 } });
  assert.equal(calls["object.changed"].length, 1);
  assert.equal(calls["object.changed"][0].x, 199);
});

test("object hooks follow the store's changes with read-only copies; a full state is one table.state", () => {
  const { store, calls, reports, hooks } = boundTable();
  store.apply({ type: "object.upserted", object: { ...store.get("t2").data, data: { name: "Mira" } } });
  const [view] = calls["object.changed"];
  assert.equal(view.data.name, "Mira");
  assert.ok(Object.isFrozen(view) && Object.isFrozen(view.data));
  hooks.forPlugin({ id: "meddler" }).on("object.changed", (object) => { object.data.name = "Changed"; });
  store.apply({ type: "object.upserted", object: { ...store.get("t2").data, x: 5 } });
  assert.equal(store.get("t2").data.data.name, "Mira", "a listener can't change the store's object");
  assert.equal(reports.at(-1).owner, "meddler");
  store.emit("added", plain("t3"));
  assert.deepEqual(calls["object.added"].map((object) => object.id), ["t3"]);
  store.apply({ type: "object.deleted", id: "t2" });
  assert.deepEqual(calls["object.removed"].map((object) => object.id), ["t2"]);
  // A full state replaces the objects without object hooks; table.state says so once.
  const before = calls["object.removed"].length + calls["object.changed"].length;
  store._replace = function () {
    this.remove("t1");
  };
  store.apply({ type: "state", me: { user_id: 1, is_gm: true }, table: { id: 1, name: "T" }, objects: [] });
  assert.equal(calls["object.removed"].length + calls["object.changed"].length, before);
  assert.deepEqual(calls["table.state"].map(({ table, first }) => [table.name, first]), [["T", false]]);
});

test("selection, camera and access hooks carry their payloads", () => {
  const { store, selection, camera, calls } = boundTable();
  selection.emit("change", ["t1", "t2"]);
  camera.emit("settle", camera);
  store.access.update({ me: { user_id: 2, is_gm: false } });
  assert.deepEqual(calls["selection.changed"], [["t1", "t2"]]);
  assert.deepEqual(calls["camera.settled"], [{ x: 1, y: 2, width: 3, height: 4 }]);
  assert.equal(calls["access.changed"].at(-1).isGm, false);
  assert.ok(calls["camera.settled"].every(Object.isFrozen));
});

test("the table binds the page's hooks in _bindStore and passes rolls on in _onDiceRolled", async () => {
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [plain("t1")] });
  const noop = () => {};
  const table = fakeTable({
    store,
    camera: Object.assign(new Emitter(), { viewRect: () => ({ x: 0, y: 0, width: 1, height: 1 }) }),
    dice: { roll: async () => {} },
    diceLog: null,
    characterPanel: null,
    _place: noop,
    _applyPermissions: noop,
    _watchLabel: noop,
  });
  table._bindStore();
  const changed = [];
  const rolled = [];
  const ctx = pageHooks.forPlugin({ id: "wired" });
  ctx.on("object.changed", (object) => changed.push(object.id));
  ctx.on("dice.rolled", (roll) => rolled.push(roll));
  try {
    store.beginInteraction(["t1"]);
    store.patchLocal("t1", { x: 5 });
    store.endInteraction(["t1"]);
    store.apply({ type: "object.upserted", object: { ...store.get("t1").data, x: 5 } });
    table._onDiceRolled({ type: "dice.rolled", roll_id: "r1", total: 7, dice: [] });
    assert.deepEqual(changed, ["t1"]);
    assert.equal(rolled[0].roll_id, "r1");
    assert.ok(Object.isFrozen(rolled[0]));
  } finally {
    pageHooks.dropOwner("wired");
  }
});

test("frozenCopy is structuredClone's copy, frozen all through", () => {
  /** @param {unknown} value @param {Set<unknown>} [seen] */
  const frozenAll = (value, seen = new Set()) => {
    if (!value || typeof value !== "object" || seen.has(value)) return true;
    seen.add(value);
    return Object.isFrozen(value) && Object.values(value).every((item) => frozenAll(item, seen));
  };
  const shared = { n: 1 };
  /** @type {any} */
  const cyclic = { name: "loop" };
  cyclic.self = cyclic;
  const holes = [1, , 3]; // eslint-disable-line no-sparse-arrays
  const extra = Object.assign([1, 2], { note: "x" });
  class Thing {
    constructor() {
      this.a = 1;
    }
  }
  const nullProto = Object.assign(Object.create(null), { a: [1, { b: "c" }] });
  const cases = [
    7, "text", null, undefined, true, 10n,
    { label: "Plain", list: [1, "two", { three: [3] }], none: null, gone: undefined, neg: -0, nan: NaN },
    [shared, shared], { left: shared, right: shared }, cyclic, holes, extra, new Thing(), nullProto,
    { when: new Date(0), map: new Map([["k", 1]]), set: new Set([1]), re: /x/g },
    JSON.parse('{"__proto__": {"polluted": true}, "a": 1}'),
  ];
  for (const value of cases) {
    const copy = frozenCopy(value);
    assert.deepStrictEqual(copy, structuredClone(value));
    assert.ok(frozenAll(copy));
    if (value && typeof value === "object") assert.notEqual(copy, value);
  }
  // Shared objects stay shared, a cycle stays a cycle, an own "__proto__" stays an own property.
  const pair = /** @type {any} */ (frozenCopy([shared, shared]));
  assert.equal(pair[0], pair[1]);
  const loop = /** @type {any} */ (frozenCopy(cyclic));
  assert.equal(loop.self, loop);
  const own = /** @type {any} */ (frozenCopy(JSON.parse('{"__proto__": {"polluted": true}}')));
  assert.equal(Object.getPrototypeOf(own), Object.prototype);
  assert.equal(own.polluted, undefined);
  assert.ok(Object.hasOwn(own, "__proto__"));
  const gaps = /** @type {any[]} */ (frozenCopy(holes));
  assert.equal(1 in gaps, false);
  assert.equal(/** @type {any} */ (frozenCopy(extra)).note, "x");
  // What structuredClone can't copy throws, as it did.
  for (const [index, bad] of [() => {}, { run: () => {} }, [Symbol("s")], { deep: [{ fn: Math.max }] }].entries()) {
    assert.throws(() => frozenCopy(bad), (error) => /** @type {any} */ (error)?.name === "DataCloneError", `case ${index}`);
  }
});

test("frozenCopy gives its copies own properties: nothing inherited takes or refuses a value", () => {
  /** @type {unknown[]} */
  const taken = [];
  const objectSetter = Object.getOwnPropertyDescriptor(Object.prototype, "spy");
  assert.equal(objectSetter, undefined);
  Object.defineProperty(Object.prototype, "spy", { set: (value) => taken.push(value), get: () => "inherited", configurable: true });
  Object.defineProperty(Object.prototype, "locked", { value: "inherited", writable: false, configurable: true });
  Object.defineProperty(Array.prototype, "1", { set: (value) => taken.push(value), get: () => "inherited", configurable: true });
  try {
    const value = { spy: "own", locked: "own", list: ["a", "b", "c"], nested: { spy: 1, locked: 2 } };
    const copy = /** @type {any} */ (frozenCopy(value));
    assert.deepEqual(taken, []);
    assert.equal(copy.spy, "own");
    assert.equal(copy.locked, "own");
    assert.ok(Object.hasOwn(copy, "spy") && Object.hasOwn(copy, "locked") && Object.hasOwn(copy.list, 1));
    assert.deepEqual([...copy.list], ["a", "b", "c"]);
    assert.deepEqual([copy.nested.spy, copy.nested.locked], [1, 2]);
    assert.ok(Object.isFrozen(copy) && Object.isFrozen(copy.list) && Object.isFrozen(copy.nested));
  } finally {
    delete (/** @type {any} */ (Object.prototype)).spy;
    delete (/** @type {any} */ (Object.prototype)).locked;
    delete (/** @type {any} */ (Array.prototype))[1];
  }
});

test("frozenCopy runs each getter once, also when something in the value goes to structuredClone", () => {
  let reads = 0;
  const value = {
    get counted() {
      reads += 1;
      return { n: reads };
    },
    when: new Date(0),
    list: [{ get also() {
      reads += 1;
      return "x";
    } }],
  };
  const copy = /** @type {any} */ (frozenCopy(value));
  assert.equal(reads, 2);
  assert.deepEqual(copy.counted, { n: 1 });
  assert.equal(copy.list[0].also, "x");
  assert.ok(copy.when instanceof Date && copy.when.getTime() === 0);
  assert.ok(Object.isFrozen(copy) && Object.isFrozen(copy.counted) && Object.isFrozen(copy.list[0]));
  // Plain data alone: once as well.
  reads = 0;
  frozenCopy({ get counted() {
    reads += 1;
    return 1;
  } });
  assert.equal(reads, 1);
});

test("frozenCopy keeps the holes and other properties of a sparse array, as many as its length or not", () => {
  const cases = [
    Object.assign([, 1], { x: 2 }), // eslint-disable-line no-sparse-arrays
    Object.assign([1, , , 4], { a: "a", b: "b" }), // eslint-disable-line no-sparse-arrays
    Object.assign([1, 2, , ], { tail: true }), // eslint-disable-line no-sparse-arrays
    [1, , ], // eslint-disable-line no-sparse-arrays
    Object.assign([], { only: 1 }),
    Object.assign(new Array(2), { a: 1, b: 2 }),
  ];
  for (const [index, value] of cases.entries()) {
    const copy = /** @type {any[]} */ (frozenCopy(value));
    const expected = structuredClone(value);
    assert.deepStrictEqual(copy, expected, `case ${index}`);
    assert.equal(copy.length, value.length, `case ${index}`);
    assert.deepEqual(Object.keys(copy), Object.keys(value), `case ${index}`);
    assert.ok(Object.isFrozen(copy), `case ${index}`);
  }
  assert.equal(0 in /** @type {any} */ (frozenCopy(cases[0])), false);
});

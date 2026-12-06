// The procedural props when their plugin (props-basic) registers after the table arrived (the
// page's order: state first, then the plugins): placed props and the picker's tiles show a
// neutral placeholder first and the candle once its builder is there; a failing or missing
// builder never breaks the layer.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.ResizeObserver ??= /** @type {any} */ (class { observe() {} });
const THREE = await import("../../static/table/js/vendor/three-0.169.0.module.min.js");
const { PropLayer } = await import("../../static/table/js/PropLayer.js");
const { PropPicker } = await import("../../static/table/js/PropPicker.js");
const { propRegistry } = await import("../../static/table/js/props/procedural.js");

const PLUGIN = "props-basic";
const on = () => {};

/** A candle builder like the plugin's: two meshes, a flame that scales. */
function buildCandle(/** @type {any} */ three) {
  const object = new three.Group();
  object.add(new three.Mesh(new three.BoxGeometry(1, 1, 1)), new three.Mesh(new three.BoxGeometry(1, 1, 1)));
  return { object, anchor: new three.Vector3(0, 0.125, 0), flicker() {} };
}

/** @type {import("../../static/table/js/types.js").PropDef} */
const CANDLE = { identifier: "candle", name: "Candle", model_url: null, procedural: "candle", preview_url: null, size: 0.12, light: null, credit: null };

function layer() {
  const world = new Element("div");
  world.insertBefore = () => {};
  const objects = [{ id: "c1", kind: "prop", data: { data: { prop: "candle" } } }];
  const props = new PropLayer({
    world: /** @type {any} */ (world),
    viewport: /** @type {any} */ (new Element("div")),
    camera: /** @type {any} */ ({ on }),
    store: /** @type {any} */ ({ on, all: () => objects }),
    before: /** @type {any} */ (new Element("div")),
    poolsBefore: /** @type {any} */ (new Element("div")),
  });
  props.three = THREE;
  return props;
}

/** @param {any} object */
const meshes = (object) => {
  let count = 0;
  object.traverse((/** @type {any} */ child) => (count += child.isMesh ? 1 : 0));
  return count;
};

test("a placed candle is a placeholder until its builder registers, then it is built again", async (t) => {
  t.after(() => propRegistry().dropOwner(PLUGIN));
  const props = layer();
  const placeholder = await props._build(CANDLE);
  assert.equal(meshes(placeholder.object), 1);
  assert.equal(placeholder.owned, true);
  /** @type {string[]} */
  const tracked = [];
  props.track = (/** @type {any} */ object) => tracked.push(object.id);
  propRegistry().register("candle", { name: { en: "Candle" }, procedural: buildCandle }, PLUGIN);
  assert.deepEqual(tracked, ["c1"], "the registry's change tracks the props again");
  const built = await props._build(CANDLE);
  assert.equal(meshes(built.object), 2);
  assert.deepEqual(built.anchor.toArray(), [0, 0.125, 0]);
});

test("a builder that throws, or an id nobody builds, draws the placeholder", async (t) => {
  t.after(() => propRegistry().dropOwner(PLUGIN));
  const props = layer();
  const warn = console.warn;
  console.warn = () => {};
  t.after(() => (console.warn = warn));
  propRegistry().register("candle", { procedural: () => { throw new Error("broken"); } }, PLUGIN);
  assert.equal(meshes((await props._build(CANDLE)).object), 1);
  assert.equal(meshes((await props._build({ ...CANDLE, identifier: "x", procedural: "torch" })).object), 1);
});

test("a builder that returns no built prop draws the placeholder; a throwing flicker stops alone", async (t) => {
  t.after(() => propRegistry().dropOwner(PLUGIN));
  const props = layer();
  /** @type {unknown[]} */
  const warned = [];
  const warn = console.warn;
  console.warn = (...args) => warned.push(args[0]);
  t.after(() => (console.warn = warn));
  const results = [null, {}, 7, { object: {}, anchor: {}, flicker() {} }, { ...buildCandle(THREE), flicker: undefined }, { ...buildCandle(THREE), anchor: [0, 1, 0] }];
  for (const result of results) {
    propRegistry().register("candle", { procedural: () => result }, PLUGIN);
    const built = await props._build(CANDLE);
    assert.equal(meshes(built.object), 1, JSON.stringify(result));
    built.flicker(1);
    propRegistry().dropOwner(PLUGIN);
  }
  assert.equal(warned.length, results.length);
  // A def whose builder is no function is refused at registration.
  assert.throws(() => propRegistry().register("candle", { procedural: "candle" }, PLUGIN), /builder function/);
  let calls = 0;
  propRegistry().register("candle", { procedural: (/** @type {any} */ three) => ({ ...buildCandle(three), flicker() { calls += 1; throw new Error("flame"); } }) }, PLUGIN);
  const built = await props._build(CANDLE);
  assert.equal(meshes(built.object), 2);
  built.flicker(0.5);
  built.flicker(0.5);
  assert.equal(calls, 1, "reported once, then it rests");
  assert.equal(warned.length, results.length + 1);
});

test("the picker's tile pictures the candle again once its builder registers", async (t) => {
  t.after(() => propRegistry().dropOwner(PLUGIN));
  const props = layer();
  /** @type {string[]} */
  const drawn = [];
  props._load = async () => {};
  props._renderThumbnail = async (/** @type {any} */ def) => {
    const picture = `${def.identifier}:${meshes((await props._build(def)).object)}`;
    drawn.push(picture);
    return picture;
  };
  const picker = new PropPicker({
    root: /** @type {any} */ (new Element("div")),
    viewport: /** @type {any} */ (new Element("div")),
    camera: /** @type {any} */ ({}),
    sync: /** @type {any} */ ({}),
    layer: props,
    onError() {},
  });
  picker.props = [CANDLE];
  picker.render();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(drawn, ["candle:1"]);
  propRegistry().register("candle", { procedural: buildCandle }, PLUGIN);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(drawn, ["candle:1", "candle:2"], "drawn again, with the candle");
  const img = picker.grid.querySelector("img");
  assert.equal(img?.src, "candle:2");
  // Another registry id leaves the tiles alone.
  propRegistry().register("lamp", { procedural: buildCandle }, PLUGIN);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(drawn.length, 2);
});

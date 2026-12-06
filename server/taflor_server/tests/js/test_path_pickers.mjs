// The path bar and its style picker when the paths plugin registers after the table arrived (the
// page's order: state first, then the plugins): a stored style, motion and marker show once they
// are registered, and the menus offer them from then on. Without the plugins the core's own
// entries remain (none and own) and an unknown style draws as a plain solid line. sea-pack brings
// the sea's (D18).
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
// The path motions watch the page's visibility.
Object.assign(document.documentElement, { classList: { toggle() {} } });
const { t } = await import("../../static/table/js/i18n.js");
const { completePathData } = await import("../../static/table/js/objects/pathData.js");
const { pathStyle, pathStyleIds, pathStyleRegistry } = await import("../../static/table/js/objects/pathStyles.js");
const { pathMotionIds, pathMotionRegistry } = await import("../../static/table/js/objects/pathMotions.js");
const { pathMarker, pathMarkerIds } = await import("../../static/table/js/objects/pathExtras.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
// The bar and the picker are the plugin paths' (E8b); they import `@taflor/api`.
const { startBundled } = await import("./bundled.mjs");
const { PathStylePicker } = await import("../../plugins/paths/PathStylePicker.js");
const { PathBar } = await import("../../plugins/paths/PathBar.js");
// The plugin's labels are `ctx.plugin.t`, the core's for a bundled plugin (its `activate`).
(await import("../../plugins/paths/labels.js")).useLabels(t);

/** The registries as the plugin sees them (`ctx.registry`). */
const registry = /** @type {any} */ ({
  pathStyles: registries.registry("pathStyles"),
  pathMotions: registries.registry("pathMotions"),
  pathMarkers: registries.registry("pathMarkers"),
  groups: registries.groups,
});

const PLUGIN = "paths";

/** Defs shaped like the paths plugin's (their drawing is not part of these tests). */
const RIVER = {
  label: "path.style.river",
  group: "path-nature",
  order: 140,
  defaults: { color: "#4a90c8", width: 10, spacing: 1 },
  animatable: true,
  render() {},
};
const SOLID = { ...RIVER, label: "path.style.solid", group: "path-lines", order: 10, animatable: false };
const GLINT = { label: "path.motion.glint", scope: "any", group: "path-motion-light", order: 50, path() {} };
const ARROW = { label: "path.marker.arrow", order: 20, render() {} };
const FLAG = { label: "path.marker.flag", order: 50, render() {} };

function registerPlugin() {
  pathStyleRegistry().register("paths:solid", SOLID, PLUGIN);
  pathStyleRegistry().register("paths:river", RIVER, PLUGIN);
  pathMotionRegistry().register("paths:glint", GLINT, PLUGIN);
  registries.registry("pathMarkers").register("paths:arrow", ARROW, PLUGIN);
  registries.registry("pathMarkers").register("paths:flag", FLAG, PLUGIN);
}

function dropPlugin() {
  for (const name of ["pathStyles", "pathMotions", "pathMarkers"]) registries.registry(name).dropOwner(PLUGIN);
}

test("without the plugins the core's entries remain, in their order, and unknown ids fall back", () => {
  assert.deepEqual(pathStyleIds(), []);
  assert.deepEqual(pathMotionIds(), ["none", "own"]);
  assert.deepEqual(pathMarkerIds(), ["none"]);
  const plain = pathStyle("paths:river");
  assert.equal(plain.label, "path.style.solid", "a plain line, not a sea style");
  assert.equal(plain.animatable, false);
  assert.equal(pathStyle("gone"), plain);
  assert.ok(!pathStyleIds().includes("paths:solid"), "and no menu offers it");
  assert.equal(pathMarker("paths:flag").render, null, "an unknown marker draws nothing");
  registerPlugin();
  try {
    assert.equal(pathStyle("gone"), SOLID, "solid, once it is registered");
    assert.deepEqual(pathMarkerIds(), ["none", "paths:arrow", "paths:flag"], "by order, not by registration");
    assert.deepEqual(pathMotionIds(), ["none", "own", "paths:glint"]);
  } finally {
    dropPlugin();
  }
});

test("the style picker shows a stored style once it registers, and offers it in its group", async (t_) => {
  t_.after(dropPlugin);
  const [seaPack] = await startBundled("sea-pack");
  t_.after(() => seaPack.unmount());
  const picker = new PathStylePicker({ registry, onPick() {} });
  picker.set("paths:river", "#336699");
  assert.equal(picker.name.textContent, t("path.style.solid"), "drawn as a plain line until it registers");
  registerPlugin();
  assert.equal(picker.name.textContent, t("path.style.river"));
  assert.equal(picker.value, "paths:river");
  picker.open();
  const items = picker.items.map((item) => item.dataset.style);
  assert.ok(items.includes("paths:river") && items.includes("sea-pack:wake"), items.join());
  assert.ok(items.indexOf("paths:solid") < items.indexOf("paths:river") && items.indexOf("paths:river") < items.indexOf("sea-pack:wake"), "groups in order");
  assert.equal(picker.items.find((item) => item.dataset.style === "paths:river")?.attributes["aria-pressed"], "true");
  picker.close();
});

test("the path bar shows a stored motion and markers once they register", async (t_) => {
  t_.after(dropPlugin);
  const [seaPack] = await startBundled("sea-pack");
  t_.after(() => seaPack.unmount());
  const data = { nodes: [{ x: 0, y: 0, in: null, out: null, type: "corner" }, { x: 90, y: 0, in: null, out: null, type: "corner" }],
    style: "paths:river", motion: "paths:glint", start: "paths:arrow", end: "paths:flag" };
  const path = {
    id: "p1",
    kind: "paths:path",
    data: { data },
    element: new Element("div"),
    get pathData() {
      return completePathData(data, pathStyle(data.style).defaults);
    },
  };
  const bar = new PathBar({
    overlay: new Element("div"),
    camera: /** @type {any} */ ({ rect: { left: 0, top: 0, width: 800, height: 600 }, on() {} }),
    store: /** @type {any} */ ({ get: (id) => (id === "p1" ? path : undefined), on() {} }),
    selection: /** @type {any} */ ({ ids: new Set(["p1"]), on() {} }),
    tool: /** @type {any} */ ({ editing: null, selectedNodeType: null }),
    registry,
    canEdit: () => true,
    canDelete: () => true,
    onPatch() {},
    onDelete() {},
  });
  bar.update();
  assert.equal(bar.element.hidden, false);
  assert.equal(bar.start.value, "", "the stored marker is not there yet");
  assert.equal(bar.motion.value, "none");
  registerPlugin();
  assert.equal(bar.start.value, "paths:arrow");
  assert.equal(bar.end.value, "paths:flag");
  assert.equal(bar.motion.value, "paths:glint");
  assert.equal(bar.style.name.textContent, t("path.style.river"));
  // The motion menu: none and own first, then the groups in their order.
  const options = bar.motion.options.map((option) => option.value);
  assert.deepEqual(options, ["none", "own", "sea-pack:bob", "paths:glint", "sea-pack:tide"], "own fits the animatable river; gust needs stamps");
  // And the plugin going removes its entries from the menus again.
  dropPlugin();
  assert.deepEqual(bar.start.options.map((option) => option.value), ["none", "sea-pack:anchor"]);
});

test("a path keeps its ids as stored; a bare one is nobody's and draws as the fallback (N1)", async (t_) => {
  const [seaPack] = await startBundled("sea-pack");
  t_.after(() => seaPack.unmount());
  const data = completePathData({ nodes: [], style: "kelp", motion: "gust", start: "anchor", end: "none" }, pathStyle("kelp").defaults);
  assert.deepEqual([data.style, data.motion, data.start, data.end], ["kelp", "gust", "anchor", "none"]);
  assert.notEqual(pathStyle("kelp"), pathStyle("sea-pack:kelp"));
  assert.equal(pathStyle("kelp"), pathStyle("gone"));
  assert.equal(pathMarker("anchor").render, null);
  assert.equal(typeof pathMarker("sea-pack:anchor").render, "function");
  // A path saved with the old animate flag: migrated by 0003 (D5), the reader no longer knows it.
  assert.equal(completePathData({ nodes: [], animate: true }, {}).motion, "none");
});

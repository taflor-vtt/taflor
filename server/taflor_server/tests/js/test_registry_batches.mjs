// Registry "change" listeners during a load (S5-L): the page builds its panels before the plugins
// start, and each plugin registers all its entries in one `activate`. A hidden panel builds
// nothing then; it fills its grids when it opens, once; while it is open, a plugin's batch of
// registrations fills a grid once, not once per entry.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { LazyFill, perBatch } = await import("../../static/table/js/batch.js");
const { LooksPanel } = await import("../../static/table/js/LooksPanel.js");
const { CursorSection } = await import("../../static/table/js/CursorSection.js");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { MapPanel } = await import("../../static/table/js/MapPanel.js");
const { tokenFrameIds } = await import("../../static/table/js/objects/tokenFrames.js");
const { cursorStyleIds } = await import("../../static/table/js/cursorStyles.js");
const { pingStyleIds } = await import("../../static/table/js/Ping.js");
const { startBundled } = await import("./bundled.mjs");

/** After the batch of registrations: its microtasks have run. */
const batchDone = () => new Promise((resolve) => queueMicrotask(resolve));

/**
 * Start a bundled plugin as the page does. It stops when the test ends, also after a failed
 * assertion, so no other test sees its entries; the function it returns stops it earlier.
 * @param {import("node:test").TestContext} t
 * @param {string} id
 * @returns {Promise<() => Promise<void>>}
 */
async function start(t, id) {
  const [mounted] = await startBundled(id);
  let stopped = false;
  const stop = async () => {
    if (stopped) return;
    stopped = true;
    await mounted.unmount();
  };
  t.after(stop);
  return stop;
}

/**
 * Count the calls of prototype methods while a test runs.
 * @param {import("node:test").TestContext} t
 * @param {any} proto
 * @param {string[]} names
 */
function countCalls(t, proto, names) {
  /** @type {Record<string, number>} */
  const counts = Object.fromEntries(names.map((name) => [name, 0]));
  for (const name of names) {
    const original = proto[name];
    proto[name] = function (...args) {
      counts[name] += 1;
      return original.apply(this, args);
    };
    t.after(() => (proto[name] = original));
  }
  return counts;
}

test("perBatch runs once after the calls of one task, and again for the next", async () => {
  let runs = 0;
  const changed = perBatch(() => (runs += 1));
  for (let i = 0; i < 25; i += 1) changed();
  assert.equal(runs, 0, "not before the batch ends");
  await batchDone();
  assert.equal(runs, 1);
  changed();
  changed();
  await batchDone();
  assert.equal(runs, 2);
});

test("a lazy fill builds nothing while hidden, once when it shows, once per batch while it shows", async () => {
  let fills = 0;
  let shown = false;
  const part = new LazyFill(() => (fills += 1), { shown: () => shown });
  for (let i = 0; i < 25; i += 1) part.changed();
  await batchDone();
  assert.equal(fills, 0, "hidden: nothing built");
  shown = true;
  part.flush();
  part.flush();
  assert.equal(fills, 1, "shown: built once");
  for (let i = 0; i < 25; i += 1) part.changed();
  assert.equal(fills, 1);
  await batchDone();
  assert.equal(fills, 2, "one batch while shown: built once more");
  part.flush();
  assert.equal(fills, 2, "nothing changed since");
});

test("the Appearance tab builds its grids when it opens, and once per plugin while open", async (t) => {
  const counts = countCalls(t, LooksPanel.prototype, ["_fillFrames", "_fillPings", "_fillTrails", "tile"]);
  const cursorFills = countCalls(t, CursorSection.prototype, ["_fill"]);
  const panel = new LooksPanel({ prefs: { initial: { token_frame: "token-frames:ember", ping_style: "ripple", trail_style: "trails:steps" } }, onFrame() {}, notify() {} });
  const cursors = new CursorSection({ looks: panel, userId: () => 1 });
  panel.element.append(cursors.element);
  // The settings dialog's pane: hidden while the dialog is closed or another tab shows.
  const pane = new Element("div");
  pane.hidden = true;
  pane.append(panel.element);

  // The page's order: panels first, then the plugins, 25 frames in one `activate`.
  for (const id of ["token-frames", "pings", "cursors", "trails"]) await start(t, id);
  await batchDone();
  assert.deepEqual({ ...counts, ...cursorFills }, { _fillFrames: 0, _fillPings: 0, _fillTrails: 0, tile: 0, _fill: 0 }, "closed: nothing built");
  assert.equal(panel.frameInputs.size, 0);

  // The tab opens: every grid is built once, with every registered entry.
  pane.hidden = false;
  panel.show();
  cursors.show({ ...panel.saved });
  assert.deepEqual({ ...counts, tile: 0, ...cursorFills }, { _fillFrames: 1, _fillPings: 1, _fillTrails: 1, tile: 0, _fill: 1 });
  assert.deepEqual([...panel.frameInputs.keys()], tokenFrameIds());
  assert.equal(panel.frameInputs.get("token-frames:ember")?.checked, true, "the stored frame is ticked");
  assert.deepEqual([...panel.pingInputs.keys()], pingStyleIds());
  assert.deepEqual([...cursors.inputs.keys()], cursorStyleIds());
  const tiles = counts.tile;
  assert.equal(tiles, panel.frameInputs.size + panel.pingInputs.size + panel.trailInputs.size + cursors.inputs.size, "one tile per entry");
  panel.show();
  assert.equal(counts._fillFrames, 1, "shown again without a change: not built again");

  // A plugin starts while the tab is open: its frames, pings, cursors and trails come, each grid
  // built once for the whole batch.
  const frames = panel.frameInputs.size;
  const stopSeaPack = await start(t, "sea-pack");
  await batchDone();
  assert.deepEqual({ ...counts, tile: 0, ...cursorFills }, { _fillFrames: 2, _fillPings: 2, _fillTrails: 2, tile: 0, _fill: 2 });
  assert.ok(panel.frameInputs.size > frames, "sea-pack's frames are there");
  assert.deepEqual([...panel.frameInputs.keys()], tokenFrameIds());
  assert.equal(panel.frameInputs.get("token-frames:ember")?.checked, true);
  assert.equal(counts.tile - tiles, panel.frameInputs.size + panel.pingInputs.size + panel.trailInputs.size + cursors.inputs.size);

  // The plugin stops while the tab is open: its entries go, each grid built once more.
  await stopSeaPack();
  await batchDone();
  assert.deepEqual({ ...counts, tile: 0, ...cursorFills }, { _fillFrames: 3, _fillPings: 3, _fillTrails: 3, tile: 0, _fill: 3 });
  assert.equal(panel.frameInputs.size, frames, "sea-pack's frames are gone");
  assert.deepEqual([...panel.frameInputs.keys()], tokenFrameIds());
  assert.deepEqual([...cursors.inputs.keys()], cursorStyleIds());
  assert.equal(panel.frameInputs.get("token-frames:ember")?.checked, true);

  // Closed again: a plugin that starts, and one that stops, build nothing until the tab opens.
  pane.hidden = true;
  const before = { ...counts };
  const stopSeaPackAgain = await start(t, "sea-pack");
  await batchDone();
  await stopSeaPackAgain();
  await batchDone();
  assert.deepEqual(counts, before);
  // It opens: each grid is built once, with what is registered now.
  pane.hidden = false;
  panel.show();
  assert.deepEqual({ ...counts, tile: 0, ...cursorFills }, { _fillFrames: 4, _fillPings: 4, _fillTrails: 4, tile: 0, _fill: 4 });
  assert.deepEqual([...panel.frameInputs.keys()], tokenFrameIds());
});

test("the inspector fills its note pickers when it shows, and once per plugin while it shows", async (t) => {
  const counts = countCalls(t, Inspector.prototype, ["_fillNoteLooks", "_fillImageFrames"]);
  const note = {
    id: "n",
    kind: "note",
    data: { id: "n", kind: "note", x: 0, y: 0, width: 50, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [], data: { text: "", style: "papers:sticky" } },
  };
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, capabilities: ["core", "players"], objects: [note] }) });
  const inspector = new Inspector({ root: new Element("div"), store: table.store, selection: table.selection, actions: table.actions, players: [], mounts: table.mounts });

  await start(t, "papers");
  await start(t, "image-frames");
  await batchDone();
  assert.deepEqual(counts, { _fillNoteLooks: 0, _fillImageFrames: 0 }, "nothing selected: nothing built");

  table.selection.set(["n"]);
  assert.equal(inspector.element.hidden, false);
  assert.deepEqual(counts, { _fillNoteLooks: 1, _fillImageFrames: 1 });
  assert.ok(inspector.noteStyleSelect.options.length > 1, "the papers are offered");
  table.selection.set([]);
  table.selection.set(["n"]);
  assert.deepEqual(counts, { _fillNoteLooks: 1, _fillImageFrames: 1 }, "shown again without a change: not built again");

  // sea-pack registers papers, a font and image frames in one batch: each picker is filled once.
  const papers = inspector.noteStyleSelect.options.length;
  await start(t, "sea-pack");
  await batchDone();
  assert.deepEqual(counts, { _fillNoteLooks: 2, _fillImageFrames: 2 });
  assert.ok(inspector.noteStyleSelect.options.length > papers, "sea-pack's papers are there");
});

test("the map panel fills its fog styles when a battlemap is selected, and once per plugin while it shows", async (t) => {
  const counts = countCalls(t, MapPanel.prototype, ["_fillFogStyles"]);
  const map = {
    id: "m",
    kind: "map",
    data: { id: "m", kind: "map", x: 0, y: 0, width: 640, height: 640, rotation: 0, layer: "map", name: "", hidden: false, locked: false, controlled_by: [], data: { grid: { enabled: true, size: 64 }, fog: { enabled: true, style: "fog-styles:plain" } } },
  };
  const table = fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, capabilities: ["core", "players"], objects: [map] }) });
  const camera = { on() {}, scale: 1, x: 0, y: 0 };
  const panel = new MapPanel({ root: new Element("div"), viewport: new Element("div"), overlay: new Element("div"), camera, store: table.store, selection: table.selection, onPatch() {} });
  /** The fog style ids the picker offers. */
  const offered = () => [...panel.fogStyleSelect.options].map((option) => option.value);

  await start(t, "fog-styles");
  await batchDone();
  assert.deepEqual(counts, { _fillFogStyles: 0 }, "nothing selected: nothing built");

  table.selection.set(["m"]);
  assert.equal(panel.element.hidden, false);
  assert.deepEqual(counts, { _fillFogStyles: 1 });
  const styles = offered();
  assert.ok(styles.length > 1, "the plugin's styles are offered");
  table.selection.set([]);
  table.selection.set(["m"]);
  assert.deepEqual(counts, { _fillFogStyles: 1 }, "shown again without a change: not built again");

  // sea-pack starts while the panel shows, then stops: each batch fills the picker once.
  const stopSeaPack = await start(t, "sea-pack");
  await batchDone();
  assert.deepEqual(counts, { _fillFogStyles: 2 });
  assert.ok(offered().length > styles.length, "sea-pack's styles are there");
  await stopSeaPack();
  await batchDone();
  assert.deepEqual(counts, { _fillFogStyles: 3 });
  assert.deepEqual(offered(), styles, "sea-pack's styles are gone");
  assert.equal(panel.fogStyleSelect.value, "fog-styles:plain", "the map's style still shows");

  // Hidden: a plugin that starts builds nothing until a battlemap is selected again.
  table.selection.set([]);
  await start(t, "sea-pack");
  await batchDone();
  assert.deepEqual(counts, { _fillFogStyles: 3 });
  table.selection.set(["m"]);
  assert.deepEqual(counts, { _fillFogStyles: 4 });
});

// The frame pickers when the frames' plugins register after the table arrived (the page's order:
// state first, then the plugins): the inspector's image frame select and token frame picker and
// the Appearance tab's frame tiles show the stored frame once its plugin registers it, and the
// other choices can be picked from there.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { LooksPanel } = await import("../../static/table/js/LooksPanel.js");
const { tokenLooks } = await import("../../static/table/js/objects/tokenFrames.js");
const { startBundled } = await import("./bundled.mjs");

/** Start a bundled frame plugin as the page does; returns what stops it again. @param {string} id */
async function startFramePlugin(id) {
  const [mounted] = await startBundled(id);
  return () => mounted.unmount();
}

/** @param {any} element @param {string} type */
function fire(element, type) {
  for (const listener of element.listeners?.[type] ?? []) listener({ target: element });
}

/** A GM's inspector on one object of `kind` with `data`; `sent` collects the updates. */
function inspectorOn(kind, data) {
  const sent = [];
  const object = {
    id: "o",
    kind,
    data: { id: "o", kind, x: 0, y: 0, width: 50, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [], data },
    applyPatch(patch) { Object.assign(this.data, patch); },
  };
  const table = fakeTable({
    store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, capabilities: ["core", "players"], objects: [object] }),
    sync: { update: (id, patch) => sent.push([id, patch]) },
  });
  const inspector = new Inspector({ root: new Element("div"), store: table.store, selection: table.selection, actions: table.actions, players: [], mounts: table.mounts });
  table.selection.set(["o"]);
  return { inspector, sent };
}

test("the inspector shows the image's frame once its plugin registers it, and can take it off", async (t) => {
  const { inspector, sent } = inspectorOn("image", { imageFrame: "image-frames:gilded" });
  assert.equal(inspector.imageFrameGroup.hidden, false);
  const values = () => inspector.imageFrameSelect.options.map((option) => option.value);
  // Before its plugin: only "none"; the stored id stays as it is.
  assert.deepEqual(values(), ["", "none"]);
  assert.notEqual(inspector.imageFrameSelect.value, "image-frames:gilded");

  t.after(await startFramePlugin("image-frames"));
  t.after(await startFramePlugin("sea-pack"));
  assert.equal(values().length, 32, "the blank, none and 30 frames");
  assert.deepEqual(values().slice(2, 4), ["image-frames:wood", "image-frames:gilded"]);
  assert.deepEqual(values().slice(-5), ["sea-pack:porthole", "sea-pack:wanted", "sea-pack:netrope", "sea-pack:hull", "sea-pack:treasuremap"]);
  assert.equal(inspector.imageFrameSelect.value, "image-frames:gilded");

  inspector.imageFrameSelect.value = "none";
  fire(inspector.imageFrameSelect, "change");
  inspector.imageFrameSelect.value = "image-frames:wood";
  fire(inspector.imageFrameSelect, "change");
  assert.deepEqual(sent, [["o", { data: { imageFrame: null } }], ["o", { data: { imageFrame: "image-frames:wood" } }]]);
});

test("the inspector's token frame picker shows the token's frame once its plugin registers it", async (t) => {
  tokenLooks.set({ gm: "token-frames:arcane", gm_id: 1, frames: {} });
  const { inspector } = inspectorOn("token", { frame: "token-frames:vine", shape: "round", border: { color: "#c9a227", width: 3 } });
  // Before its plugin: an unknown id shows as classic (and the GM's arcane as classic too).
  assert.equal(inspector.framePicker.value, "classic");
  assert.equal(inspector.framePicker.fallback, "classic");

  t.after(await startFramePlugin("token-frames"));
  t.after(await startFramePlugin("sea-pack"));
  assert.equal(inspector.framePicker.value, "token-frames:vine");
  assert.equal(inspector.framePicker.fallback, "token-frames:arcane");
  // The menu, built now, offers every frame after Standard.
  inspector.framePicker._build();
  assert.equal(inspector.framePicker.items.length, 32);
});

test("the Appearance tab ticks the stored frame once its plugin registers it", async (t) => {
  const frames = [];
  const panel = new LooksPanel({ prefs: { initial: { token_frame: "token-frames:ember" } }, onFrame: (frame) => frames.push(frame), notify() {} });
  panel.show();
  const checked = () => [...panel.frameInputs].filter(([, input]) => input.checked).map(([frame]) => frame);
  // Before its plugin: the core's frame; the stored ember shows as classic (R-2).
  assert.deepEqual([...panel.frameInputs.keys()], ["classic"]);
  assert.deepEqual(checked(), ["classic"]);
  assert.equal(panel.saved.token_frame, "token-frames:ember", "the stored id stays");

  t.after(await startFramePlugin("token-frames"));
  t.after(await startFramePlugin("sea-pack"));
  assert.equal(panel.frameInputs.size, 31);
  assert.deepEqual(checked(), ["token-frames:ember"]);
});

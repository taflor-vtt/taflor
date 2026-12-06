// The effect pickers of the settings dialog and the inspector when the effects' plugins register
// after the table arrived (the page's order: state first, then the plugins): the stored effect
// shows once its plugin registers it, and "none" can be picked from there.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { Access } = await import("../../static/table/js/access.js");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { Mounts } = await import("../../static/table/js/plugins/mounts.js");
const { SettingsDialog } = await import("../../static/table/js/SettingsDialog.js");
const { TABLE_EFFECTS } = await import("../../static/table/js/TableEffects.js");

/** A plugin's effect as `effects-wonders` registers it (drawing is not part of these tests). */
/** After the batch of registrations: the pickers fill once per batch (S5-L). */
const batchDone = () => new Promise((resolve) => queueMicrotask(resolve));

const AURORA = {
  label: "effect.aurora",
  group: "effect-sky",
  perfKey: "table-effect",
  create: () => ({ resize() {}, frame() {}, still() {} }),
};

/** @param {any} element @param {string} type */
function fire(element, type) {
  for (const listener of element.listeners?.[type] ?? []) listener({ target: element });
}

test("the settings dialog shows the table's effect once its plugin registers it, and can switch it off", async (t) => {
  t.after(() => TABLE_EFFECTS.dropOwner("effects-wonders"));
  const sent = [];
  const mounts = new Mounts();
  const dialog = new SettingsDialog({
    root: new Element("div"),
    button: new Element("button"),
    sync: { updateTable: (patch) => sent.push(patch) },
    dicePanel: null,
    notify() {},
    mounts,
  });
  mounts.applyAccess(new Access({ role: "gm", me: { user_id: 1, is_gm: true } }));
  dialog.setTable(/** @type {any} */ ({ id: 1, name: "Crypt", settings: { effect: { kind: "aurora", layer: "above", intensity: 0.8 } } }));
  dialog._showEffect(dialog.table.settings); // what showing the Table tab does for the effect
  assert.notEqual(dialog.effectSelect.value, "aurora", "before its plugin, the id is unknown");

  TABLE_EFFECTS.register("aurora", AURORA, "effects-wonders");
  await batchDone();
  assert.equal(dialog.effectSelect.value, "aurora");
  assert.equal(dialog.effectLayerSelect.value, "above");
  assert.equal(dialog.effectLayerField.hidden, false);

  dialog.effectSelect.value = "none";
  fire(dialog.effectSelect, "change");
  assert.deepEqual(sent, [{ settings: { effect: { kind: "none" } } }]);
});

test("the inspector shows the selected image's effect once its plugin registers it, and can switch it off", async (t) => {
  t.after(() => TABLE_EFFECTS.dropOwner("effects-wonders"));
  const sent = [];
  const image = {
    id: "i",
    kind: "image",
    data: { id: "i", kind: "image", x: 0, y: 0, width: 50, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [], data: { effect: { kind: "aurora", intensity: 0.5 } } },
    applyPatch(patch) { Object.assign(this.data, patch); },
  };
  const table = fakeTable({
    store: fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, capabilities: ["core", "players"], objects: [image] }),
    sync: { update: (id, patch) => sent.push([id, patch]) },
  });
  const inspector = new Inspector({ root: new Element("div"), store: table.store, selection: table.selection, actions: table.actions, players: [], mounts: table.mounts });
  table.selection.set(["i"]);
  assert.equal(inspector.effectGroup.hidden, false);
  assert.notEqual(inspector.effectSelect.value, "aurora", "before its plugin, the id is unknown");

  TABLE_EFFECTS.register("aurora", AURORA, "effects-wonders");
  await batchDone();
  assert.equal(inspector.effectSelect.value, "aurora");
  assert.equal(inspector.effectIntensityField.hidden, false);

  inspector.effectSelect.value = "none";
  fire(inspector.effectSelect, "change");
  assert.deepEqual(sent, [["i", { data: { effect: { kind: "none", intensity: 0.5 } } }]]);
});

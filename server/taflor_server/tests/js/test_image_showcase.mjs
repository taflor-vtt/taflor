// The GM's showcase of an image object (M3-11): "Show image to everyone" in the context menu and
// the inspector of a single image players see, `showcase.show` with the image's `id`, and the
// offline table's refusal of an image players don't see. The server checks it again
// (test_showcase.py).
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.window.requestAnimationFrame ??= () => 0;
globalThis.window.cancelAnimationFrame ??= () => {};

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");
const { ERROR } = await import("../../static/table/js/errorCodes.js");

const SHOW = "Show image to everyone";

/** An image row; `extra` sets its wire fields (hidden, fogged, url). */
function image(id, extra = {}) {
  return {
    id, kind: "image",
    data: { id, kind: "image", x: 10, y: 10, width: 100, height: 80, rotation: 0, layer: "objects", name: "Letter", hidden: false, locked: false, controlled_by: [], z: 1, url: "/media/letter.png", data: {}, ...extra },
  };
}

function tableFor(me, sent) {
  const store = fakeStore({
    me, table: { id: 1 }, capabilities: ["core", "players"],
    objects: [image("seen"), image("hidden", { hidden: true }), image("fogged", { fogged: true }), image("blank", { url: null })],
  });
  const table = fakeTable({ store, sync: { showcase: (target) => sent.push(target) } });
  table.inspector = new Inspector({
    root: new Element("div"),
    store: table.store,
    selection: table.selection,
    actions: table.actions,
    players: [],
    onShowcase: (object) => table.showcaseImage(object),
    mounts: table.mounts,
  });
  table._attachKinds();
  return table;
}

const labels = (table, id) => (table.tableMenu.menuAt(table.store.get(id), 40, 30)?.items ?? []).map((item) => item.label);

/** The inspector's showcase group for the selection: null while it doesn't show. */
function inspectorShowcase(table, ids) {
  table.selection.set(ids);
  table.inspector.update();
  const group = table.inspector.showcaseGroup;
  if (table.inspector.element.hidden || group.hidden) return null;
  return { disabled: table.inspector.showcaseButton.disabled, hint: !table.inspector.showcaseHint.hidden };
}

test("the GM shows an image players see, from the menu and the inspector", () => {
  const sent = [];
  const table = tableFor({ user_id: 1, is_gm: true }, sent);
  assert.ok(labels(table, "seen").includes(SHOW));
  table.tableMenu.menuAt(table.store.get("seen"), 40, 30).items.find((item) => item.label === SHOW).action();
  assert.deepEqual(sent, [{ object: "seen" }]);

  assert.deepEqual(inspectorShowcase(table, ["seen"]), { disabled: false, hint: false });
  table.inspector.showcaseButton.click();
  assert.deepEqual(sent, [{ object: "seen" }, { object: "seen" }]);
});

test("no showcase of a hidden, fogged or blank image, or of several", () => {
  const sent = [];
  const table = tableFor({ user_id: 1, is_gm: true }, sent);
  for (const id of ["hidden", "fogged", "blank"]) assert.ok(!labels(table, id).includes(SHOW), id);
  // The inspector says why; its button does nothing.
  for (const id of ["hidden", "fogged"]) {
    assert.deepEqual(inspectorShowcase(table, [id]), { disabled: true, hint: true }, id);
    table.inspector.showcaseButton.click();
  }
  assert.equal(inspectorShowcase(table, ["blank"]), null);
  assert.equal(inspectorShowcase(table, ["seen", "hidden"]), null);
  // A press after the image was hidden sends nothing either.
  inspectorShowcase(table, ["seen"]);
  table.store.get("seen").data.hidden = true;
  table.inspector.showcaseButton.click();
  table.showcaseImage(table.store.get("hidden"));
  assert.deepEqual(sent, [{ object: "hidden" }]);
});

test("players get no showcase", () => {
  const sent = [];
  const table = tableFor({ user_id: 2, is_gm: false }, sent);
  assert.ok(!labels(table, "seen").includes(SHOW));
  table.showcaseImage(table.store.get("seen"));
  assert.deepEqual(sent, []);
});

test("the socket sends the image's id, a source as before", () => {
  const sent = [];
  const sync = Object.create(SyncClient.prototype);
  sync._send = (message) => sent.push(message);
  const source = { provider: "test", kind: "character", id: "7" };
  sync.showcase({ object: "seen" });
  sync.showcase(source);
  sync.showcase(null);
  assert.deepEqual(sent, [
    { type: "showcase.show", id: "seen" },
    { type: "showcase.show", source },
    { type: "showcase.hide" },
  ]);
});

test("offline, an image shows its own picture while players see it", async () => {
  const objects = [
    { id: "i1", kind: "image", layer: "objects", name: "Letter", url: "/letter.png", x: 0, y: 0, width: 10, height: 10, data: {} },
    { id: "i2", kind: "image", layer: "objects", name: "Secret", url: "/secret.png", hidden: true, x: 0, y: 0, width: 10, height: 10, data: {} },
    { id: "n1", kind: "note", layer: "objects", x: 0, y: 0, width: 10, height: 10, data: { text: "hi" } },
  ];
  // The offline table answers on a timer (`_reply`).
  globalThis.window.setTimeout = (fn, ms) => setTimeout(fn, ms);
  const sync = new OfflineSync({ table: { id: 1 }, objects });
  const messages = [];
  sync.on("message", (message) => messages.push(message));
  await sync.connect();
  await new Promise((resolve) => setTimeout(resolve, 5));
  messages.length = 0;
  sync.showcase({ object: "i1" });
  sync.showcase({ object: "i2" });
  sync.showcase({ object: "n1" });
  await new Promise((resolve) => setTimeout(resolve, 5));
  const [shown, hidden, note] = messages;
  assert.equal(shown.type, "showcase");
  assert.deepEqual({ ...shown.showcase, key: "" }, { key: "", kind: "image", name: "Letter", image_url: "/letter.png" });
  assert.deepEqual([hidden.type, hidden.code], ["error", ERROR.roleDenied]);
  assert.deepEqual([note.type, note.code], ["error", ERROR.objectUnknown]);
});

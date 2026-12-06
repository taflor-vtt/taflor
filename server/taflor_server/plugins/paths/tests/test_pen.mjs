// The pen tool of the bundled plugin paths (E9b): its kind's `attach` builds `PathTool`, puts it
// into the table's tool chain where the core had it, adds "Path" to the Add menu and gives the
// transformer's node grips to its edit mode; detach takes it all back. Drawing and editing end
// when the user may no longer create or change paths.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";

const { Element } = await import("../../../tests/js/dom.mjs");
Object.assign(document.documentElement, { classList: { toggle() {} } });

const { fakeStore, fakeTable, mountPlugin, readManifest } = await import("../../../../../testkit/index.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true, registries });
const { attached, pathKind } = await import("../main.js");
const { PATH_KIND } = await import("../PathObject.js");

test.after(async () => {
  await mounted.unmount();
});

const GM = { user_id: 1, is_gm: true };
const PLAYER = { user_id: 2, is_gm: false };
const NODES = [
  { x: 0, y: 0, in: null, out: null, type: "corner" },
  { x: 100, y: 50, in: null, out: null, type: "corner" },
];

/** A path the user `owner` controls, as the store holds it. */
const pathRow = (owner = 1) => ({
  id: "p", kind: PATH_KIND,
  data: {
    id: "p", kind: PATH_KIND, x: 0, y: 0, width: 100, height: 50, rotation: 0, layer: "objects", name: "", hidden: false, locked: false,
    controlled_by: [owner], data: { nodes: NODES },
  },
});

/** A table with the paths' parts attached; what it sent and showed is recorded. */
function penTable({ me = GM, permissions = undefined, objects = [] } = {}) {
  const store = fakeStore({ me, table: { id: 1 }, objects });
  /** The viewport's classes (`is-path-drawing`, `is-space-held`). */
  const classes = new Set();
  const viewport = {
    classList: { add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name), toggle() {} },
    addEventListener() {},
    removeEventListener() {},
    setPointerCapture() {},
  };
  const sent = /** @type {any[]} */ ([]);
  const notes = /** @type {string[]} */ ([]);
  const table = fakeTable({
    store,
    overlay: new Element("div"),
    world: new Element("div"),
    sync: { create: (kind, props) => sent.push(["create", kind, props]), update: (id, patch) => sent.push(["update", id, patch]), delete() {} },
    hud: { notify: (text) => notes.push(text) },
    viewport,
  });
  if (permissions) table.access.update({ me, permissions });
  const detach = pathKind.attach(table);
  const tool = /** @type {import("../PathTool.js").PathTool} */ (attached.get(table)?.tool);
  /** The table follows a change of the user's rights, as `Table._applyAccess` passes it on. */
  const follow = () => {
    table.tools.applyAccess(table.access);
    table.mounts.applyAccess(table.access);
  };
  follow();
  return { table, tool, detach, sent, notes, follow, classes };
}

const press = (clientX, clientY) => ({ button: 0, isPrimary: true, pointerType: "mouse", pointerId: 1, clientX, clientY, altKey: false, preventDefault() {} });

test("attach puts the pen into the chain before the pan keys, Path into the Add menu, the node grips into edit mode", () => {
  const { table, tool, detach, notes } = penTable();
  const chain = table.tools.list().map((entry) => entry.id);
  assert.equal(chain.indexOf("paths:path") + 1, chain.indexOf("pan"), "right before the pan keys, as the core had it");
  assert.equal(table.tools.registry.owner("paths:path"), "paths");
  const entry = table.mounts.addEntries().find((one) => one.id === "paths:path");
  assert.ok(entry, "Path in the Add menu");
  assert.deepEqual([table.mounts.addMenu.owner("paths:path"), entry?.def.group, entry?.def.icon], ["paths", "mark", "path"]);
  entry?.def.run();
  assert.equal(tool.drawing, true);
  assert.equal(notes.length, 1, "with the hint how to draw");
  assert.equal(tool.draftElement.parentElement, table.world, "the draft lies in the world");
  tool.cancelDraw();

  const selected = /** @type {any[]} */ ([]);
  tool.selectNode = (id, index) => selected.push([id, index]);
  table.transformer.onPathNode("p", 2);
  assert.deepEqual(selected, [["p", 2]]);

  detach();
  assert.equal(attached.has(table), false);
  assert.equal(table.tools.registry.has("paths:path"), false);
  assert.equal(table.mounts.addMenu.has("paths:path"), false);
  table.transformer.onPathNode("p", 3);
  assert.deepEqual(selected, [["p", 2]], "the grips no longer reach the tool");
  assert.equal(tool.draftElement.parentElement, null);
});

test("while drawing the pen takes presses (not with Space), a double click finishes, a paste waits", () => {
  const { table, tool, detach, sent, classes: space } = penTable();
  try {
    assert.equal(table.tools.doubleClick({ clientX: 0, clientY: 0, target: null }), false, "nothing to finish");
    assert.equal(table.tools.busy(), false);
    tool.startDraw();
    assert.equal(table.tools.busy(), true);
    // Its press, as the chain passes it on (the input-order test holds the chain's order).
    const pen = /** @type {any} */ (table.tools.registry.get("paths:path"));
    const down = (/** @type {number} */ x, /** @type {number} */ y) => pen.pointerDown(press(x, y), { x, y });
    assert.equal(down(10, 20), true);
    space.add("is-space-held");
    const before = tool.draft?.nodes.length;
    assert.equal(down(200, 20), false);
    assert.equal(tool.draft?.nodes.length, before, "Space pans");
    space.delete("is-space-held");
    tool._onDraftUp(/** @type {any} */ ({ pointerId: 1 }));
    assert.equal(down(110, 70), true);
    assert.equal(table.tools.doubleClick({ clientX: 110, clientY: 70, target: null }), true);
    assert.equal(tool.drawing, false);
    assert.deepEqual(sent.map(([what, kind]) => [what, kind]), [["create", PATH_KIND]]);
    assert.equal(sent[0][2].data.nodes.length, 2);
    assert.equal(table.tools.busy(), false);
  } finally {
    detach();
  }
});

test("a read-only table ends the drawing and edit mode; so does losing the right to create or change paths", () => {
  {
    const { table, tool, detach, follow } = penTable({ objects: [pathRow()] });
    tool.startDraw();
    table.access.setLocked(true);
    follow();
    assert.equal(tool.drawing, false, "readOnlyCancel");
    table.access.setLocked(false);
    follow();
    tool.edit("p");
    assert.equal(tool.editing?.id, "p");
    table.access.setLocked(true);
    follow();
    assert.equal(tool.editing, null);
    detach();
  }
  {
    // A player whom the GM lets draw paths, then no longer; then lets change everything, then no
    // longer. The permissions name the kind by its id.
    const { table, tool, detach, follow } = penTable({ me: PLAYER, permissions: { [PATH_KIND]: { create: true } }, objects: [pathRow(1)] });
    tool.startDraw();
    assert.equal(tool.drawing, true);
    table.access.update({ me: PLAYER, permissions: { [PATH_KIND]: { create: false } } });
    follow();
    assert.equal(tool.drawing, false, "no create: the drawing ends");
    table.access.update({ me: PLAYER, permissions: { edit_all: true } });
    follow();
    tool.edit("p");
    assert.equal(tool.editing?.id, "p", "the GM's path, through edit_all");
    table.access.update({ me: PLAYER, permissions: { edit_all: false } });
    follow();
    assert.equal(tool.editing, null, "no edit_all: edit mode on another's path ends");
    detach();
  }
});

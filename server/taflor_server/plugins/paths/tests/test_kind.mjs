// The kind path of the bundled plugin paths (E8b, D21): it brings the kind `paths:path` with the
// manifest's rules, its table parts come with `attach` and go with its detach, and
// offline a path's data is checked and completed like the server's `protocol.path_data`.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";

const { Element } = await import("../../../tests/js/dom.mjs");
// The motions watch the page's visibility; the offline sync answers on a timer.
Object.assign(document.documentElement, { classList: { toggle() {} } });
Object.assign(window, { setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id) });

const { fakeStore, fakeTable, mountPlugin, readManifest } = await import("../../../../../testkit/index.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { ERROR } = await import("../../../static/table/js/errorCodes.js");
const { OfflineSync } = await import("../../../static/table/js/OfflineSync.js");
const { Emitter } = await import("../../../static/table/js/Emitter.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
const { attached, pathDoubleClick, pathItems, pathKind } = await import("../main.js");
const { PATH_KIND, PATH_NAME, PathObject } = await import("../PathObject.js");

test.after(async () => {
  await mounted.unmount();
});

const NODES = [
  { x: 0, y: 0, in: null, out: [10.123, 0], type: "smooth" },
  { x: 100.456, y: 50, in: null, out: null, type: "corner" },
];

test("the kind paths:path is the plugin's, with the manifest's rules", () => {
  assert.deepEqual([PATH_NAME, PATH_KIND], ["path", "paths:path"]);
  assert.equal(registries.registry("objectKinds").owner(PATH_KIND), "paths");
  assert.equal(registries.registry("objectKinds").has(PATH_NAME), false, "a bare kind is the core's");
  // The manifest declares the kind by its short name.
  const spec = manifest.contributes.objectKinds[PATH_NAME];
  for (const field of ["layer", "snap", "minSize"]) assert.deepEqual(pathKind[field], spec[field], field);
  // The manifest says what it can of the carry; the def keeps its client-only rule (whole box).
  assert.deepEqual(spec.carriedByMaps, { keepsSize: true });
  const kind = kindDef(PATH_KIND);
  assert.equal(kind.Class, PathObject);
  assert.equal(typeof kind.attach, "function");
  assert.deepEqual(kind.carried, { keepsSize: true, wholeBox: true });
  const object = { kind: PATH_KIND, data: { data: {} } };
  assert.deepEqual([kind.minSize(object), kind.maxSize(object), kind.fixedSize(object)], [1, Infinity, false]);
  assert.equal(kind.guides, false);
  assert.equal(kind.frame(/** @type {any} */ ({ editing: null })), true);
  assert.equal(kind.frame(/** @type {any} */ ({ editing: { node: null } })), false, "edit mode draws its own grips");
  // The nodes follow the box, rounded to 2 decimals.
  assert.deepEqual(kind.scaledData({ nodes: NODES }, 0.5, 1)?.nodes.map((node) => node.x), [0, 50.23]);
});

/** What the sync sends while `send` runs, once its replies (a timer each) have arrived. */
async function answers(sync, send) {
  const messages = [];
  const off = sync.on("message", (message) => messages.push(message));
  await send();
  await new Promise((resolve) => setTimeout(resolve, 5));
  off?.();
  return messages;
}

test("offline, a new path's data is checked and completed like protocol.path_data", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, objects: [] });
  const long = "x".repeat(130);
  const [made] = await answers(sync, () => sync.create(PATH_KIND, { x: 0, y: 0, width: 101, height: 51, data: { nodes: NODES, label: long } }));
  assert.equal(made.type, "object.upserted");
  const { data } = made.object;
  assert.deepEqual(data.nodes, [
    { x: 0, y: 0, in: null, out: [10.12, 0], type: "smooth" },
    { x: 100.46, y: 50, in: null, out: null, type: "corner" },
  ]);
  // The label is cut to 120. The default style is the plugin's, the markers and motion the core's.
  assert.equal(data.label.length, 120);
  assert.deepEqual(
    [data.style, data.closed, data.opacity, data.start, data.end, data.label_side, data.motion, data.motion_speed],
    ["paths:solid", false, 1, "none", "none", "above", "none", 1],
  );

  for (const [bad, message] of /** @type {const} */ ([
    [{ nodes: [NODES[0]] }, "a path has 2 to 200 nodes"],
    [{ nodes: NODES, colour: "red" }, "unknown path data colour"],
    [{ nodes: NODES, color: "red" }, "color must be a colour like #1a2b3c"],
    [{ nodes: NODES, style: "no-such-style" }, "unknown style"],
    [{ nodes: NODES, style: "solid" }, "unknown style"],
    // The old motion flag is gone: an unknown key like any other.
    [{ nodes: NODES, animate: true }, "unknown path data animate"],
    [{ nodes: NODES, width: 81 }, "width is out of range"],
    [{ nodes: [NODES[0], { ...NODES[1], z: 1 }] }, "invalid path node"],
    // A node's type may be left out (a corner), but not null.
    [{ nodes: [NODES[0], { ...NODES[1], type: null }] }, "unknown type"],
    [{ style: "paths:solid" }, "a path needs nodes"],
  ])) {
    const told = await answers(sync, () => sync.create(PATH_KIND, { x: 0, y: 0, data: bad }));
    assert.deepEqual(told.map((reply) => [reply.type, reply.code, reply.message]), [["error", ERROR.payloadInvalid, message]], message);
  }
});

test("offline, a change of a path's data is refused or completed like the server's", async () => {
  const path = { id: "p", kind: PATH_KIND, layer: "objects", x: 0, y: 0, width: 100, height: 50, data: { nodes: NODES, style: "paths:solid" } };
  const sync = new OfflineSync({ table: { id: 1 }, objects: [path] });
  const [refused] = await answers(sync, () => sync.update("p", { data: { opacity: 2 } }));
  assert.deepEqual([refused.type, refused.code, refused.message], ["error", ERROR.payloadInvalid, "opacity is out of range"]);
  const [old] = await answers(sync, () => sync.update("p", { data: { animate: true } }));
  assert.deepEqual([old.type, old.code, old.message], ["error", ERROR.payloadInvalid, "unknown path data animate"]);
  await answers(sync, () => sync.update("p", { data: { label: "y".repeat(200), motion: "own" } }));
  const data = sync.objects.get("p").data;
  assert.deepEqual([data.label.length, data.motion, "animate" in data], [120, "own", false]);
  // A move leaves the data as it is.
  await answers(sync, () => sync.update("p", { x: 10 }));
  assert.equal(sync.objects.get("p").x, 10);
});

/**
 * A table with the paths' parts attached; its pen tool (`PathTool`, made by `attach`) records
 * what the kind asks of it.
 */
function attachedTable() {
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [] });
  const table = fakeTable({ store, overlay: new Element("div") });
  const detach = pathKind.attach(table);
  const tool = /** @type {any} */ (attached.get(table)?.tool);
  tool.calls = /** @type {any[]} */ ([]);
  for (const name of ["edit", "selectNode", "toggleNodeType", "insertAt"]) tool[name] = (...args) => tool.calls.push([name, ...args]);
  return { table, tool, detach };
}

test("attach puts the bar, the menu entry and the camera scale on the table; detach takes them back", () => {
  const { table, tool, detach } = attachedTable();
  const { bar } = attached.get(table);
  assert.equal(bar.element.parentElement, table.overlay);
  const owners = table.mounts.contextMenu.list().filter((entry) => entry.owner === "paths").map((entry) => entry.id);
  assert.deepEqual(owners, ["paths:path"]);
  const path = { id: "p", kind: PATH_KIND, data: { data: { nodes: NODES } } };
  const items = pathItems(table, /** @type {any} */ (path));
  assert.deepEqual(items.map((item) => item.label), ["Edit nodes"]);
  items[0].action();
  assert.deepEqual(tool.calls.at(-1), ["edit", "p"]);
  assert.deepEqual(pathItems(table, /** @type {any} */ ({ ...path, kind: "note" })), []);
  // The bar follows the tool and the user's rights.
  let updates = 0;
  bar.update = () => updates++;
  tool.emit("change", undefined);
  table.mounts.applyAccess(table.access);
  assert.equal(updates, 2);

  detach();
  assert.equal(attached.has(table), false);
  assert.equal(bar.element.parentElement, null);
  assert.deepEqual(table.mounts.contextMenu.list().filter((entry) => entry.owner === "paths"), []);
  tool.emit("change", undefined);
  assert.equal(updates, 2, "the bar no longer listens");
});

test("a double click on a path: edit mode, then a node's type, then a new node", () => {
  const { table, tool, detach } = attachedTable();
  try {
    const path = /** @type {any} */ ({ id: "p", kind: PATH_KIND, data: { locked: false, hidden: false, controlled_by: [], data: {} } });
    const at = (target) => ({ target, clientX: 5, clientY: 6 });
    assert.equal(pathDoubleClick(table, path, at(null)), true);
    assert.deepEqual(tool.calls.at(-1), ["edit", "p"]);
    tool.editing = { id: "p", node: null };
    const grip = new Element("span");
    grip.dataset.handle = "path-node";
    grip.dataset.node = "1";
    grip.closest = () => grip;
    pathDoubleClick(table, path, at(grip));
    assert.deepEqual(tool.calls.slice(-2), [["selectNode", "p", 1], ["toggleNodeType"]]);
    pathDoubleClick(table, path, at({ closest: () => null }));
    assert.deepEqual(tool.calls.at(-1), ["insertAt", 5, 6]);
  } finally {
    detach();
  }
});

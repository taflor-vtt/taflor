import assert from "node:assert/strict";

// Placing, restyling and labelling markers: the markers plugin's marker tool (S4-E9c), built
// with its style picker on the table (its `attach`).
import "./js/dom.mjs";
import { fakeCamera, fakeStore, fakeTable } from "./js/fakes.mjs";
import { kindDef } from "../static/table/js/objects/registry.js";

const { registerMarkersPlugin } = await import("./js/markers_plugin.mjs");
await registerMarkersPlugin();
const { MARKER_STYLES } = await import("../static/table/js/objects/markerStyles.js");
const { labelMarker, MarkerTool } = await import("../plugins/markers/MarkerTool.js");
const { MarkerStylePicker } = await import("../plugins/markers/MarkerStylePicker.js");

const calls = [];
const selected = [];
const notices = [];
const table = fakeTable({
  store: fakeStore({ me: { user_id: 7, is_gm: false } }),
  camera: fakeCamera({ screenToWorld: (x, y) => ({ x: x + 100, y: y - 50 }) }),
  sync: {
    create: async (kind, props) => { calls.push([kind, props]); return "created-marker"; },
    update: (id, patch) => calls.push(["update", id, patch]),
    delete: (id) => calls.push(["delete", id]),
  },
  hud: { notify: (message) => notices.push(message) },
  _selectWhenAdded: (ids) => selected.push(ids),
});
// The style picker answers at once: the tool's own (`attach`, behind the menu entries) and the
// one this test hands its own tool.
const picker = { color: "", pending: null, open: async () => ({ group: "effect", style: "markers:magic-circle" }) };
let opened = null;
MarkerStylePicker.prototype.open = function () {
  opened = this;
  return picker.open();
};
// The markers plugin's table parts (its menu entries), as on the page.
table._attachKinds();
const tool = new MarkerTool(table, /** @type {any} */ (picker));

const marker = (createdBy, locked = false) => ({
  id: `marker-${createdBy}`, kind: "markers:marker",
  data: { created_by_id: createdBy, locked, hidden: false, fogged: false, controlled_by: [], data: { group: "position", style: "markers:pin", color: "#abc123" } },
});
// Who may change which marker is `Access`'s rule (js/test_access.mjs).

const empty = table.tableMenu.menuAt(null, 20, 30);
assert.equal(empty.items.length, 1);
assert.equal(empty.items[0].label, "Place a marker here…");
empty.items[0].action();
await new Promise((resolve) => setTimeout(resolve, 0));
// Named after its style, as a measurement or a path after its kind (M3-14). An effect covers an
// area, 200 px off a battlemap, centred on the click.
assert.deepEqual(calls.shift(), ["markers:marker", {
  name: "Magic circle", x: 20, y: -120, width: 200, height: 200, data: { group: "effect", style: "markers:magic-circle" },
}]);
assert.deepEqual(selected, [["created-marker"]]);
assert.deepEqual(notices, ["Placed marker: Magic circle"]);
assert.match(opened.color, /^hsl\(/, "the picker previews the player's automatic hue");

const atopNote = table.tableMenu.menuAt({ kind: "note", id: "note-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopNote.items[0].label, "Place a marker here…");
const atopToken = table.tableMenu.menuAt({ kind: "token", id: "token-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopToken, null, "the objects-layer marker would be obscured by a token");

const own = table.tableMenu.menuAt(marker(7), 10, 10);
assert.deepEqual(own.select, ["marker-7"], "right-click selection enables ordinary copy/paste");
assert.ok(own.items.some((item) => item.label === "Change marker style: Pin…"));
table.selection.set(["marker-7"]);
own.items.find((item) => item.label === "Delete").action();
assert.deepEqual(calls.splice(0), [["delete", "marker-7"]]);
assert.equal(table.selection.has("marker-7"), false);
const other = table.tableMenu.menuAt(marker(8), 10, 10);
assert.equal(other.items.some((item) => item.label === "Delete" || item.label.startsWith("Change marker style")), false);
table.store.me.is_gm = true;
const gmMenu = table.tableMenu.menuAt(marker(8), 10, 10);
assert.ok(gmMenu.items.some((item) => item.label === "Place a marker here…"));
assert.ok(gmMenu.items.some((item) => item.label === "Change marker style: Pin…"));
assert.ok(gmMenu.items.some((item) => item.label === "Delete"));
table.store.me.is_gm = false;
table.store.objects.set("marker-7", marker(7)).set("marker-8", marker(8));
assert.deepEqual(table._copyableIds(["marker-7", "marker-8"]), ["marker-7"]);

await tool.restyle(marker(7));
assert.deepEqual(calls.shift(), ["update", "marker-7", { data: { group: "effect", style: "markers:magic-circle" } }]);
// A name the marker got from its style follows the new style.
const automatic = marker(7);
automatic.data.name = "Pin";
table.store.objects.set("marker-7", automatic);
await tool.restyle(automatic);
assert.deepEqual(calls.shift(), ["update", "marker-7", { name: "Magic circle", data: { group: "effect", style: "markers:magic-circle" } }]);
const named = marker(7);
named.data.name = "Mystery gate";
table.store.objects.set("marker-7", named);
await tool.restyle(named);
assert.deepEqual(calls.shift(), ["update", "marker-7", { data: { group: "effect", style: "markers:magic-circle" } }], "custom names survive restyling");
await tool.restyle(marker(8));
assert.equal(calls.length, 0);
// Deleted while the picker was open: nothing is sent for the stale object.
table.store.objects.clear();
await tool.restyle(marker(7));
assert.equal(calls.length, 0);

picker.open = async () => null;
await tool.add({ x: 20, y: 30 });
assert.equal(calls.length, 0, "cancel does not create an object");
table.access.pageRole = "viewer";
await tool.add({ x: 20, y: 30 });
table.access.pageRole = null;
assert.equal(calls.length, 0);

const rendered = { kind: "markers:marker", data: { data: { group: "effect", style: "markers:magic-circle" } }, element: { attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } } };
labelMarker(rendered);
assert.equal(rendered.element.attributes["aria-label"], "Marker: Magic circle");
assert.equal(rendered.element.title, "Marker: Magic circle");
assert.equal(Object.values(MARKER_STYLES).flat().length, 25);

let shortcutRan = false;
// The tool's picker is a modal layer (`ui.modals`).
opened.pending = Promise.resolve(null);
table.selection.set(["marker-7"]);
table.deleteSelection = () => { shortcutRan = true; };
for (const key of ["Backspace", "Escape", "Home"]) table._onKeyDown({ key });
assert.equal(shortcutRan, false, "table shortcuts stay behind the modal picker");

// An effect covers three cells of the battlemap it is placed on, else 200 px; a position marker
// has its fixed size.
const battlemap = { id: "bm", kind: "image", data: { id: "bm", kind: "image", layer: "map", x: 0, y: 0, width: 1000,
  height: 1000, rotation: 0, z: 0, locked: false, hidden: false, fogged: false, controlled_by: [], data: { grid: { enabled: true, size: 50 } } } };
table.store.objects.clear();
table.store.objects.set("bm", battlemap);
assert.equal(tool.size("effect", { x: 500, y: 500 }), 150);
assert.equal(tool.size("effect", { x: 5000, y: 500 }), 200);
assert.equal(tool.size("position", { x: 500, y: 500 }), 64);
// Effects never snap; position markers keep their snap.
const box = { x: 510, y: 510, width: 64, height: 64, rotation: 0 };
assert.equal(table._snap({ kind: "markers:marker", kindDef: kindDef("markers:marker"), data: { id: "fx", layer: "objects", data: { group: "effect" } } }, box), null);
assert.notEqual(table._snap({ kind: "markers:marker", kindDef: kindDef("markers:marker"), data: { id: "pin", layer: "objects", data: { group: "position" } } }, box), null);
// The GM gathers the characters on a map or image too, where they clicked.
table.store.me.is_gm = true;
const gathered = [];
table.actions.gatherTokens = (at) => { gathered.push(at); return true; };
table.tableMenu.menuAt(battlemap, 10, 10).items.find((item) => item.label === "Gather party tokens here").action();
assert.deepEqual(gathered, [{ x: 110, y: -40 }]);
table.store.me.is_gm = false;

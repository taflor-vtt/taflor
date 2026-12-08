// The marker kind of the bundled plugin markers (S4-E8c, D6, D21): it brings the kind
// `markers:marker`, its table parts (the style picker, the marker tool (S4-E9c), the saved views'
// markers, the menu entries, "Show in navigation") come with `attach` and go with its detach, and
// the offline table makes and changes markers as the server does (`operations.marker_patch`,
// `protocol.marker_data`, `protocol.marker_box`).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

await import("../../../tests/js/dom.mjs");
// The offline table answers on a timer: real ones (dom.mjs stubs them out).
Object.assign(window, { setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id) });
const { fakeStore, fakeTable } = await import("../../../tests/js/fakes.mjs");
const { mountPlugin, readManifest } = await import("../../../../../testkit/index.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { kindDef } = await import("../../../static/table/js/objects/registry.js");
const { OfflineSync } = await import("../../../static/table/js/OfflineSync.js");

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
/** A player's table the marker tool runs on. */
const created = [];
const notices = [];
const selected = [];
const page = fakeTable({
  store: fakeStore({ me: { user_id: 7, is_gm: false }, table: { id: 1 }, capabilities: ["core", "players"] }),
  sync: {
    create: async (kind, props) => { created.push([kind, props]); return "new-marker"; },
    update() {},
    delete() {},
  },
  hud: { notify: (message) => notices.push(message), refresh() {} },
  _selectWhenAdded: (ids) => selected.push(ids),
});
const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
const { markerItems, markerKind, navigationEntries } = await import("../main.js");
const { MARKER_KIND, MARKER_NAME, MarkerObject } = await import("../MarkerObject.js");
const { MarkerStylePicker } = await import("../MarkerStylePicker.js");
const { MARKER_EFFECT_MAX, MARKER_EFFECT_MIN, MARKER_SIZE, MAX_COORDINATE } = await import("../markerSize.js");

/** A store row of a marker, as the server sends it (`created_by_id`: its creator). */
const marker = (id, data, extra = {}) => ({
  id,
  kind: MARKER_KIND,
  data: {
    id, kind: MARKER_KIND, name: "", x: 0, y: 0, width: 64, height: 64, rotation: 0, z: 1, layer: "objects",
    hidden: false, locked: false, controlled_by: [], created_by_id: 2, data, ...extra,
  },
});

test("the kind markers:marker is the plugin's, with the manifest's layer and carry", () => {
  assert.deepEqual([MARKER_NAME, MARKER_KIND], ["marker", "markers:marker"]);
  assert.equal(registries.registry("objectKinds").owner(MARKER_KIND), "markers");
  assert.equal(registries.registry("objectKinds").has(MARKER_NAME), false, "a bare kind is the core's");
  // The manifest declares the kind by its short name.
  const spec = manifest.contributes.objectKinds[MARKER_NAME];
  assert.equal(markerKind.layer, spec.layer);
  assert.deepEqual(spec.carriedByMaps, { keepsSize: true });
  // Snap and sizes depend on the group, which a manifest can't say: the def's alone.
  for (const field of ["snap", "minSize", "maxSize", "fixedSize"]) assert.ok(!(field in spec), field);
  const kind = kindDef(MARKER_KIND);
  assert.equal(kind.Class, MarkerObject);
  const sizes = (group) => {
    const object = { kind: MARKER_KIND, data: { data: { group } } };
    return [kind.minSize(object), kind.maxSize(object), kind.fixedSize(object), kind.snaps({ group })];
  };
  assert.deepEqual(sizes("position"), [MARKER_SIZE, MARKER_SIZE, true, true]);
  assert.deepEqual(sizes("effect"), [MARKER_EFFECT_MIN, MARKER_EFFECT_MAX, false, false]);
  assert.equal(typeof kind.attach, "function");
  // Without a name of its own, the inspector calls it by its style.
  assert.equal(MarkerObject.fallbackName({ data: { group: "position", style: "markers:pin" } }), "Pin");
  assert.equal(MarkerObject.fallbackName({ data: {} }), "");
});

test("attach brings the picker, the saved views' markers, the menu entries and the inspector part; detach takes them", () => {
  const sent = [];
  const store = fakeStore({
    me: { user_id: 2, is_gm: false },
    table: { id: 1 },
    capabilities: ["core", "players"],
    objects: [marker("pin", { group: "position", style: "markers:pin", navigation: true }), marker("fire", { group: "effect", style: "markers:fire" }, { created_by_id: 1 })],
  });
  const table = fakeTable({ store });
  // What the inspector's part asks of the table's actions, per object.
  table.actions = { apply: (ids, patch) => ids.forEach((id) => sent.push([id, patch(store.get(id))])) };
  const glided = [];
  table.glideTo = (box) => glided.push(box.id);
  const detach = markerKind.attach(table);
  try {
    const pin = store.get("pin");
    const fire = store.get("fire");

    // The saved views menu lists the markers in navigation and flies to one (and selects it,
    // being the player's own).
    assert.deepEqual(table.markerViews.entries().map(({ id, label, group, style, ownerId }) => [id, label, group, style, ownerId]), [["pin", "Pin", "position", "markers:pin", 2]]);
    assert.equal(typeof navigationEntries(table)[0].color, "string");
    table.markerViews.go("pin");
    assert.deepEqual([glided, [...table.selection.ids]], [["pin"], ["pin"]]);
    table.markerViews.go("gone");
    assert.equal(glided.length, 1);

    // The player's own marker: place, restyle and "Show in navigation" (checked); another's
    // only "Place a marker here…"; on a token nothing.
    const menu = table.mounts.contextMenu;
    assert.equal(menu.owner("markers:marker"), "markers");
    const labels = (object) => menu.get("markers:marker").build({ target: object, client: { clientX: 5, clientY: 5 }, access: table.access })
      .map((item) => `${item.label}${item.checked === undefined ? "" : item.checked ? " [x]" : " [ ]"}`);
    assert.deepEqual(labels(pin), ["Place a marker here…", "Change marker style: Pin…", "Show in navigation [x]"]);
    assert.deepEqual(labels(fire), ["Place a marker here…"]);
    assert.deepEqual(markerItems(table, /** @type {any} */ ({}), /** @type {any} */ ({ kind: "token", data: {} }), 0, 0), []);
    const remove = (object) => menu.get("markers:marker-delete").build({ target: object, access: table.access }).map((item) => item.label);
    assert.deepEqual([remove(pin), remove(fire)], [["Delete"], []]);

    // "Show in navigation" for a selection of markers alone.
    const part = table.mounts.inspector.get("markers:navigation");
    assert.equal(table.mounts.inspector.owner("markers:navigation"), "markers");
    table.inspector = { objects: [pin, fire] };
    assert.equal(part.when([pin, fire]), true);
    assert.equal(part.when([pin]), false, "not with another kind in the selection");
    part.show([pin, fire]);
    const box = part.element.children.find((child) => child.tagName === "INPUT");
    assert.deepEqual([box.checked, box.indeterminate], [false, true]);
    box.checked = true;
    for (const listener of box.listeners.change) listener({});
    assert.deepEqual(sent, [["pin", null], ["fire", { data: { navigation: true } }]], "only what changes");
  } finally {
    detach();
  }
  assert.equal(table.markerViews, null);
  assert.deepEqual([table.mounts.contextMenu.get("markers:marker"), table.mounts.contextMenu.get("markers:marker-delete"), table.mounts.inspector.get("markers:navigation")], [undefined, undefined, undefined]);
  assert.deepEqual([table.mounts.contextMenu.get("markers:marker-here"), table.mounts.modals.get("markers:marker-picker")], [undefined, undefined]);
});

test("the marker tool (S4-E9c): Add and the empty table's menu open the picker, a modal layer; it places the choice", async () => {
  /** The picker the tool opens (built by `attach`). */
  let picker = null;
  const { open, _choice: choice } = MarkerStylePicker.prototype;
  MarkerStylePicker.prototype.open = function () {
    picker = this;
    return open.call(this);
  };
  // A plain button per choice: the styles' art needs a real DOM (marker_picker_client.mjs).
  MarkerStylePicker.prototype._choice = (label) => Object.assign(document.createElement("button"), { textContent: label });
  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(page.mounts.addMenu.get("markers:marker"), undefined, "no table attached: no marker tool");
  const fits = [];
  page.fitAll = () => fits.push("fit");
  const detach = markerKind.attach(page);
  const entry = page.mounts.addMenu.get("markers:marker");
  try {
    assert.deepEqual([page.mounts.addMenu.owner("markers:marker"), entry.label, entry.group, entry.icon], ["markers", "Marker…", "mark", "marker"]);
    assert.equal(entry.when(page.access), true);
    assert.equal(page.tools.registry.has("markers:marker"), false, "no tool of the chain: it has no pointer of its own");
    // "Add" → marker: the picker opens at the view's centre and the table's keys stay off.
    const placed = entry.run({ x: 100, y: 100 });
    assert.ok(picker instanceof MarkerStylePicker);
    assert.match(picker.color, /^hsl\(/, "the picker previews the player's automatic hue");
    assert.equal(page.mounts.modals.owner("markers:marker-picker"), "markers");
    assert.equal(page._modalOpen(), true);
    page._onKeyDown(/** @type {any} */ ({ key: "Home", preventDefault() {} }));
    assert.deepEqual(fits, [], "the table's keys stay behind the picker");
    assert.equal(picker.chooseGroup("position"), true);
    assert.equal(picker.chooseStyle("position", "markers:pin"), true);
    await placed;
    await tick();
    assert.deepEqual(mounted.reports, []);
    assert.deepEqual(created.splice(0), [[MARKER_KIND, { name: "Pin", x: 68, y: 68, width: 64, height: 64, data: { group: "position", style: "markers:pin" } }]]);
    assert.deepEqual([selected.splice(0), notices.splice(0)], [[["new-marker"]], ["Placed marker: Pin"]]);
    assert.equal(page._modalOpen(), false);

    // The empty table's menu starts with "Place a marker here…", before the core's entries.
    const menu = page.tableMenu.menuAt(null, 20, 30);
    assert.equal(menu.items[0].label, "Place a marker here…");
    menu.items[0].action();
    assert.equal(page._modalOpen(), true);
    picker.cancel();
    await tick();
    assert.deepEqual(created, [], "cancelled: nothing is placed");

    // Read-only: no Add entry, no menu entry, and a direct call places nothing.
    page.access.pageRole = "viewer";
    assert.equal(entry.when(page.access), false);
    const items = page.mounts.contextMenu.get("markers:marker-here").build({ at: { x: 0, y: 0 }, access: page.access });
    assert.deepEqual(items, []);
    picker = null;
    const ran = entry.run({ x: 0, y: 0 });
    assert.equal(picker, null, "the picker doesn't open");
    await ran;
    page.access.pageRole = null;
  } finally {
    detach();
    Object.assign(MarkerStylePicker.prototype, { open, _choice: choice });
  }
  assert.deepEqual([page.mounts.addMenu.get("markers:marker"), page.mounts.modals.get("markers:marker-picker")], [undefined, undefined]);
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

test("offline, a new marker is made like the server's marker_patch: checked data, a box for its group, the creator's", async () => {
  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false } });
  // A position marker stays 64 px and upright, centred where it was asked for; its style is the
  // group's first when none is named.
  const [pin] = await answers(player, () => player.create(MARKER_KIND, { x: 100, y: 100, width: 200, height: 100, rotation: 30, data: { group: "position" } }));
  assert.equal(pin.type, "object.upserted");
  const made = pin.object;
  assert.deepEqual([made.x, made.y, made.width, made.height, made.rotation], [168, 118, 64, 64, 0]);
  assert.deepEqual(made.data, { group: "position", style: "markers:pin", color: null });
  assert.deepEqual([made.created_by_id, made.controlled_by, made.hidden], [2, [], false]);
  // Past the world's edge it stays at the edge (`fixed_box` clamps x and y); inside, centred.
  const [edge] = await answers(player, () => player.create(MARKER_KIND, { x: 999990, y: -1000000, width: 100, height: 100, data: {} }));
  assert.deepEqual([edge.object.x, edge.object.y, edge.object.width], [MAX_COORDINATE, -MAX_COORDINATE + 18, 64]);
  // An effect keeps its box within its bounds.
  const [fire] = await answers(player, () => player.create(MARKER_KIND, { x: 0, y: 0, width: 9000, height: 10, data: { group: "effect", style: "markers:fire" } }));
  assert.deepEqual([fire.object.width, fire.object.height], [MARKER_EFFECT_MAX, MARKER_EFFECT_MIN]);
  // What the server refuses.
  for (const [props, message] of /** @type {const} */ ([
    [{ data: { group: "sea" } }, "unknown marker group"],
    [{ data: { group: null } }, "unknown marker group"],
    [{ data: { group: "effect", style: "markers:pin" } }, "unknown marker style"],
    [{ data: { group: "position", style: "pin" } }, "unknown marker style"],
    [{ data: { color: "#ff0000" } }, "unknown marker field color"],
    [{ data: { navigation: "yes" } }, "navigation must be a boolean"],
    [{ source: { kind: "foe", id: 1 } }, "markers cannot link to token sources"],
  ])) {
    const told = await answers(player, () => player.create(MARKER_KIND, { x: 0, y: 0, ...props }));
    assert.deepEqual(told.map((answer) => [answer.type, answer.message]), [["error", message]]);
  }
});

test("offline, a marker's change is checked and its box kept valid for its group (marker_data, marker_box)", async () => {
  const gm = new OfflineSync({ table: { id: 1 }, objects: [
    { ...marker("m", { group: "effect", style: "markers:fire" }).data, x: 0, y: 0, width: 300, height: 200 },
  ] });
  // An effect clamps a new size, unmoved.
  await answers(gm, () => gm.update("m", { width: 10 }));
  assert.deepEqual(["x", "y", "width", "height"].map((key) => gm.objects.get("m")[key]), [0, 0, MARKER_EFFECT_MIN, 200]);
  // Another group without a style takes its first, and a position marker's box.
  await answers(gm, () => gm.update("m", { data: { group: "position" } }));
  const object = gm.objects.get("m");
  assert.deepEqual([object.data.group, object.data.style], ["position", "markers:pin"]);
  assert.deepEqual([object.x, object.y, object.width, object.height, object.rotation], [-16, 68, 64, 64, 0]);
  const told = await answers(gm, () => gm.update("m", { data: { style: "markers:fire" } }));
  assert.deepEqual(told.map((answer) => [answer.type, answer.message]), [["error", "unknown marker style"]]);
  // A null group is refused, as the server refuses it; the marker keeps its own.
  const nulled = await answers(gm, () => gm.update("m", { data: { group: null } }));
  assert.deepEqual(nulled.map((answer) => [answer.type, answer.message]), [["error", "unknown marker group"]]);
  assert.equal(gm.objects.get("m").data.group, "position");
  assert.equal(gm.objects.get("m").data.style, "markers:pin");
});

test.after(async () => {
  await mounted.unmount();
});

// The context menu and the inspector for every kind and role, against a snapshot taken before
// they became mount points (S4-B8, SPEC §7.9): the same items in the same order, with the same
// separators, checks and selections, and the same inspector parts showing. Run with
// UPDATE_SNAPSHOT=1 to write the snapshot again (only for a change of what the menus offer).
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import test from "node:test";

const { Element } = await import("./dom.mjs");
// GM info lays out its pins in a frame; the snapshot never needs one.
globalThis.window.requestAnimationFrame ??= () => 0;
globalThis.window.cancelAnimationFrame ??= () => {};

const { fakeStore, fakeTable } = await import("./fakes.mjs");
// The papers and fonts of the bundled `papers` plugin, the dice of `dice`, the GM info of
// `gminfo` (their kinds, their menus through their `attach`), the `measure` and `path` kinds,
// the audio and video of `media` and the markers of `markers`, as on the page.
await (await import("./bundled.mjs")).startBundled("papers", "dice", "gminfo", "measure", "paths", "media", "markers");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { propLibrary } = await import("../../static/table/js/props/library.js");

const SNAPSHOT = new URL("./snapshots/menus.json", import.meta.url);

propLibrary.merge([
  { identifier: "torch", name: "Torch", light: { radius: 3 }, credit: { author: "A", license: "CC-BY-4.0" } },
  { identifier: "crate", name: "Crate" },
]);

/** One row of each kind (and of the variants that change their menu or inspector). */
function rows() {
  const base = (id, kind, data = {}, extra = {}) => ({
    id, kind,
    data: { id, kind, x: 10, y: 10, width: 100, height: 80, rotation: 0, layer: "objects", name: "", hidden: false, locked: false, controlled_by: [2], z: 1, data, ...extra },
  });
  return [
    base("image", "image", {}, { layer: "map" }),
    base("map", "map", {}, { layer: "map" }),
    base("note", "note", { text: "Hi" }),
    base("label", "note", { text: "Hi", style: "label" }),
    base("audio", "media:audio", { playback: { volume: 0.5 } }),
    base("video", "media:video"),
    base("pc", "token", {}, { layer: "tokens", source: { kind: "character", id: 5 } }),
    base("foe", "token", {}, { layer: "tokens", source: { kind: "foe", id: 9 } }),
    base("pet", "token", {}, { layer: "tokens", source: { kind: "pet", id: 3 } }),
    base("plain", "token", {}, { layer: "tokens" }),
    base("measure", "measure:measure", { from: { x: 0, y: 0 }, to: { x: 10, y: 0 } }),
    base("torch", "prop", { prop: "torch" }),
    base("crate", "prop", { prop: "crate" }),
    base("path", "paths:path", { nodes: [[0, 0], [10, 10]] }),
    base("pin", "markers:marker", { group: "position", style: "markers:pin" }),
    base("circle", "markers:marker", { group: "effect", style: "markers:magic-circle", navigation: true }),
    base("info", "gminfo:gminfo", { text: "Secret" }, { hidden: true }),
    base("die", "dice:die", { sides: 6, value: 3 }),
    base("mine", "note", { text: "Mine" }, { controlled_by: [2], locked: false }),
    base("locked", "note", { text: "Locked" }, { locked: true }),
  ];
}

const ROLES = {
  gm: { me: { user_id: 1, is_gm: true } },
  player: { me: { user_id: 2, is_gm: false } },
  "player-edits-all": { me: { user_id: 2, is_gm: false }, permissions: { edit_all: true } },
  "player-may-roll": { me: { user_id: 2, is_gm: false }, permissions: { "dice:die": { roll: true, skin: true }, note: { style: true, font: true } } },
  stranger: { me: { user_id: 3, is_gm: false } },
  viewer: { me: { user_id: 4, is_gm: false }, role: "viewer" },
  "gm-locked": { me: { user_id: 1, is_gm: true }, locked: true },
  "gm-master": { me: { user_id: 1, is_gm: true }, capabilities: ["core"] },
};

/** A table of `role` with every row, a combat with one token, a character panel and libraries. */
function tableFor(role) {
  const spec = ROLES[role];
  const store = fakeStore({ me: spec.me, table: { id: 1 }, capabilities: spec.capabilities ?? ["core", "players"], objects: rows() });
  const table = fakeTable({
    store,
    characterPanel: { hasVehicles: true, hasPets: true, hasFoes: true },
    combat: { combatant: (id) => (id === "foe" ? { rolled: false } : null) },
    host: { library: {} },
    libraries: [{ id: "adventure", label: "Adventure", keep: [{ kind: "note", label: "Handout" }] }],
  });
  if (spec.permissions) table.access.update({ permissions: spec.permissions });
  if (spec.role) table.access.pageRole = spec.role;
  if (spec.locked) table.access.setLocked(true);
  // The inspector, then the kinds' table parts (the dice's menu entries and inspector part),
  // in the page's order.
  table.inspector = new Inspector({
    root: new Element("div"),
    store: table.store,
    selection: table.selection,
    actions: table.actions,
    players: [{ user_id: 2, name: "Pia" }],
    keepActions: (object) => table.keepActions(object),
    keptOf: (object) => table.keptObjects.get(object.id) ?? null,
    mounts: table.mounts,
  });
  table._attachKinds();
  return table;
}

/** What the menu offers: each item's label and marks, and whom it selects first. */
function menuOf(table, object) {
  const menu = table.tableMenu.menuAt(object, 40, 30);
  if (!menu) return null;
  const items = menu.items.map((item) =>
    [item.separator ? "--- " : "", item.label, item.checked === undefined ? "" : item.checked ? " [x]" : " [ ]", item.danger ? " !" : ""].join(""));
  return { items, select: menu.select };
}

/** What the inspector shows: its title, classes and every part that is not hidden. */
function inspectorOf(table, ids) {
  const inspector = table.inspector;
  table.selection.set(ids);
  inspector.update();
  if (inspector.element.hidden) return null;
  const shown = [];
  const walk = (node, depth) => {
    for (const child of node.children) {
      if (child.hidden) continue;
      const listed = child.tagName === "FIELDSET" || child.tagName === "LABEL" || (child.tagName === "DIV" && child.classes.size > 0);
      if (listed) {
        const name = child.tagName === "FIELDSET"
          ? child.children.find((one) => one.tagName === "LEGEND")?.textContent
          : child.children.find((one) => one.tagName === "SPAN")?.textContent || child.className;
        const gm = child.classes.has("table-inspector__gm") ? " (gm)" : "";
        const disabled = child.children.some((one) => one.disabled) ? " (disabled)" : "";
        shown.push(`${"  ".repeat(depth)}${name}${gm}${disabled}`);
      }
      // A box the snapshot doesn't list (no class, such as the "Players see" switches' box with
      // `display: contents`) is no level of its own.
      if (child.tagName !== "SELECT" && child.tagName !== "BUTTON") walk(child, listed ? depth + 1 : depth);
    }
  };
  walk(inspector.element, 0);
  return { title: inspector.title.textContent, classes: inspector.element.className, shown };
}

/** Every menu and inspector, by role and by what is clicked or selected. */
function snapshot() {
  const result = {};
  const pairs = [["note", "label"], ["pc", "foe"], ["image", "torch"], ["pin", "circle"], ["die", "pc"], ["info", "note"], ["note", "die", "plain", "measure"]];
  for (const role of Object.keys(ROLES)) {
    const table = tableFor(role);
    const entry = { table: menuOf(table, null), objects: {}, selections: {}, inspector: {} };
    for (const { id } of rows()) {
      table.selection.clear();
      entry.objects[id] = menuOf(table, table.store.get(id));
      entry.inspector[id] = inspectorOf(tableFor(role), [id]);
    }
    for (const ids of pairs) {
      table.selection.set(ids);
      entry.selections[ids.join("+")] = menuOf(table, table.store.get(ids[0]));
      entry.inspector[ids.join("+")] = inspectorOf(tableFor(role), ids);
    }
    result[role] = entry;
  }
  return result;
}

test("the context menus and the inspector match the snapshot, for every kind and role", () => {
  const now = JSON.parse(JSON.stringify(snapshot()));
  if (process.env.UPDATE_SNAPSHOT) writeFileSync(SNAPSHOT, `${JSON.stringify(now, null, 1)}\n`);
  const before = JSON.parse(readFileSync(SNAPSHOT, "utf8"));
  for (const role of Object.keys(before)) assert.deepEqual(now[role], before[role], role);
});

test("a kept object shows what the library kept, with its link, instead of Keep as …", () => {
  const table = tableFor("gm");
  const keep = () => table.inspector.keepGroup;
  inspectorOf(table, ["note"]);
  assert.equal(keep().hidden, false);
  assert.deepEqual(keep().children[1].children.map((child) => child.textContent), ["Keep as Handout…"]);
  table.keptObjects.set("note", { name: "Letter", url: "https://host.example/plots/4/" });
  inspectorOf(table, ["note"]);
  const [line] = keep().children[1].children;
  assert.equal(line.className, "table-panel__muted table-inspector__kept");
  assert.equal(line.textContent, 'Kept as "Letter". Open', "the text and the link's");
  const [link] = line.children;
  assert.deepEqual([link.tagName, link.textContent, link.href, link.target, link.rel], ["A", "Open", "https://host.example/plots/4/", "_blank", "noopener noreferrer"]);
  // The context menu offers no keeping either.
  assert.deepEqual(table.tableMenu.keepItems([table.store.get("note")]), []);
  // Without a name or a link: only that it is kept.
  table.keptObjects.set("note", { name: "", url: null });
  inspectorOf(table, ["note"]);
  assert.deepEqual(keep().children[1].children.map((child) => [child.textContent, child.children.length]), [["Kept in the library.", 0]]);
  // A player sees none of it.
  table.store.access.update({ me: { user_id: 2, is_gm: false } });
  inspectorOf(table, ["note"]);
  assert.ok(table.inspector.element.hidden || keep().hidden || !table.inspector.element.contains(keep()));
});

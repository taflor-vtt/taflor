// @ts-check
/**
 * The bundled plugin gminfo (SPEC §7.16, row 8 of the base plugins): GM info, text for the game
 * master alone, pinned on the table. It brings the kind `gminfo:gminfo`: its objects
 * (`GmInfoObject`), and through `attach` (D21) its table parts: the pins' layer and the card
 * (`GmInfos`), the search (`GmInfoSearch`, Ctrl/⌘+K and its HUD button), its context menus, its
 * "Add" entry, its key and Escape steps, and the conversion from and to notes (the core message
 * `object.convert`). The server keeps its own rules for the kind (`protocol.gminfo_data`, GM only,
 * never sent to players); the manifest declares the same (D17).
 */
import { kinds } from "@taflor/api";

import { GM_INFO_KIND, GM_INFO_NAME, GmInfoObject } from "./GmInfoObject.js";
import { GmInfos } from "./GmInfos.js";
import { GmInfoSearch } from "./GmInfoSearch.js";
import { t, useLabels } from "./labels.js";
import { offline } from "./offline.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("../../static/table/js/objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("../../static/table/js/ContextMenu.js").MenuItem} MenuItem */

/** Who owns what `attach` registers on the table. */
const OWNER = "gminfo";

/**
 * Each table's GM info parts, while the kind is attached (tests and the dev harness reach them
 * here).
 * @type {WeakMap<Table, {gmInfos: GmInfos, search: GmInfoSearch}>}
 */
export const attached = new WeakMap();

/**
 * The kind's browser half (§7.7); the manifest brings the rest (layer, snap, the fixed 32 px
 * square, player fields).
 * @type {import("../../static/table/js/objects/kind.js").KindDef}
 */
export const gmInfoKind = {
  Class: GmInfoObject,
  label: "gminfo.title",
  // Its own container above the tokens; who manages the table gets its own menu alone.
  container: "gminfo",
  ownMenu: true,
  // Never a player's; its pin keeps its click on a read-only table (the card opens to read).
  gmOnly: true,
  readOnlyClick: true,
  // Edited in its card, which knows its rules (always hidden, no layer); its pin shows its own
  // selection.
  inspector: false,
  frame: false,
  offline,
  attach: (table) => attach(table),
};

export default {
  /** @param {any} ctx */
  activate(ctx) {
    useLabels(ctx.plugin.t);
    ctx.registry.objectKinds.register(GM_INFO_NAME, gmInfoKind);
  },
};

/**
 * Build GM info's parts on `table`; what it returns takes them down.
 * @param {Table} table
 * @returns {() => void}
 */
export function attach(table) {
  /** @type {(() => void)[]} */
  const offs = [];
  const gmInfos = new GmInfos(table);
  // The GM's search over the GM info (Ctrl/⌘+K or the HUD button, in the "find" group first).
  const button = /** @type {HTMLButtonElement} */ (kinds.ui.iconButton("note", t("gmSearch.title"), () => search.toggle(), "table-hud__icon"));
  button.classList.add("table-hud__gm-search");
  button.hidden = true;
  const search = new GmInfoSearch(table.root, button, {
    objects: () => table.store.all().map((object) => object.data).sort((a, b) => a.z - b.z),
    viewRect: () => table.camera.viewRect(),
    focus: (id) => gmInfos.focus(id),
    shown: () => gmInfos.shown,
    setShown: (shown) => gmInfos.setShown(shown),
  });
  attached.set(table, { gmInfos, search });

  table.containers.set("gminfo", gmInfos.layer);
  const card = cardChrome(gmInfos);
  table.chrome.add(card);
  /** @param {import("../../static/table/js/access.js").Access} access */
  const follow = (access) => {
    search.setEnabled(access.seesHidden);
    gmInfos.applyAccess();
  };
  table.accessFollowers.add(follow);
  // An open search follows the table (and the camera, for "In view").
  for (const event of /** @type {const} */ (["added", "changed", "removed", "moved", "state"])) {
    offs.push(table.store.on(event, () => search.refresh()));
  }
  offs.push(table.camera.on("settle", () => search.refresh()));

  const mounts = table.mounts;
  offs.push(mounts.hud.register(`${OWNER}:gm-search`, { label: "gmSearch.title", group: "find", order: -1, element: button, gate: (access) => access.seesHidden }, OWNER));
  offs.push(mounts.addMenu.register(`${OWNER}:gminfo`, {
    label: t("gminfo.add"), icon: "gmInfo", group: "content", when: () => table.access.mayManage, run: () => gmInfos.add(table.camera.center()),
  }, OWNER));
  const menu = (/** @type {string} */ id, /** @type {any} */ def) => offs.push(mounts.contextMenu.register(`${OWNER}:${id}`, def, OWNER));
  // GM info's own menu: who manages the table gets it alone (`ownMenu`).
  menu("gminfo", { where: GM_INFO_KIND, group: "sheet", order: 0, build: (/** @type {any} */ c) => (c.access.mayManage ? infoItems(table, gmInfos, c.target, c.selection) : []) });
  // Notes become GM info: after "Keep as …" in the library group.
  menu("gminfo-convert", { where: "object", group: "library", order: 1, build: (/** @type {any} */ c) => (c.access.mayManage ? convertItems(table, gmInfos, c.selection) : []) });
  // The empty table's "Add GM info here", after the note and the label, before gathering.
  menu("gminfo-add", {
    where: "table", group: "marker", order: -15,
    build: (/** @type {any} */ c) => (c.access.mayManage ? [{ label: t("gminfo.addHere"), action: () => gmInfos.add(c.at) }] : []),
  });

  const tools = table.tools;
  offs.push(tools.register(`${OWNER}:gm-search`, searchKey(search), OWNER));
  offs.push(tools.register(`${OWNER}:gminfo-card`, cardEscape(table, gmInfos), OWNER));

  return () => {
    for (const off of offs.splice(0)) off();
    table.accessFollowers.delete(follow);
    table.chrome.delete(card);
    if (table.containers.get("gminfo") === gmInfos.layer) table.containers.delete("gminfo");
    search.setEnabled(false);
    search.element.remove();
    button.remove();
    gmInfos.destroy();
    attached.delete(table);
  };
}

/**
 * Ctrl/⌘+K opens or closes the search (bare letters pan the table), where the core's key chain
 * had it: among the modal tools, before the taps.
 * @param {Pick<GmInfoSearch, "enabled" | "toggle">} search
 * @returns {import("../../static/table/js/tools.js").ToolDef}
 */
export function searchKey(search) {
  return {
    slot: "modal",
    before: "taps",
    keys: [{
      key: "k",
      mod: "ctrl",
      run: (event) => {
        if (!search.enabled) return false;
        event.preventDefault();
        search.toggle();
      },
    }],
  };
}

/**
 * The card on the table (`Table.chrome`): presses in it are chrome's while it is open, keys stay
 * in its form and buttons, and Delete never deletes from it.
 * @param {Pick<GmInfos, "card">} gmInfos
 */
export function cardChrome(gmInfos) {
  return {
    element: gmInfos.card.element,
    open: () => gmInfos.card.isOpen,
    keysPass: (/** @type {EventTarget | null} */ target) => gmInfos.card.keysPass(target),
  };
}

/**
 * The card's step in the table's Escape order: a selection goes before the card (`select`),
 * unless it is just the open card's pin (it came with opening the card): then the card closes
 * first. An open form keeps the card (`closeByEscape`).
 * @param {Table} table
 * @param {Pick<GmInfos, "openId" | "closeByEscape">} gmInfos
 * @returns {import("../../static/table/js/tools.js").ToolDef}
 */
export function cardEscape(table, gmInfos) {
  return {
    slot: "object",
    before: "select",
    escape: () => {
      const selection = table.selection;
      const openId = gmInfos.openId;
      const onlyOpenPin = selection.size === 1 && openId !== null && selection.has(openId);
      if (selection.size && !onlyOpenPin) return false;
      return gmInfos.closeByEscape();
    },
  };
}

/**
 * Notes become GM info, or GM info notes (the core's `object.convert`); one new GM info opens
 * its card, otherwise a toast says how many.
 * @param {Table} table
 * @param {GmInfos} gmInfos
 * @param {string[]} ids
 * @param {"gminfo:gminfo" | "note"} to
 */
async function convert(table, gmInfos, ids, to) {
  const done = await table.convertObjects(ids, to);
  if (!done.length) return;
  if (to === GM_INFO_KIND && done.length === 1) gmInfos.open(done[0]);
  else table.hud.notify(t(to === GM_INFO_KIND ? "convert.toGmInfoDone" : "convert.toNoteDone", { count: done.length }));
}

/**
 * The notes among the objects become GM info (each keeps its place, the pin at its corner).
 * @param {Table} table
 * @param {GmInfos} gmInfos
 * @param {TableObject[]} objects
 * @returns {MenuItem[]}
 */
function convertItems(table, gmInfos, objects) {
  const notes = objects.filter((o) => o.kind === "note").map((o) => o.id);
  if (!notes.length) return [];
  return [{
    label: notes.length > 1 ? t("convert.toGmInfoCount", { count: notes.length }) : t("convert.toGmInfo"),
    action: () => convert(table, gmInfos, notes, GM_INFO_KIND),
    separator: true,
  }];
}

/**
 * The GM's menu of a GM info: open or edit its card, make it a section, copy it as a note,
 * lock it and delete it. It has no visibility or layer entries: it is always hidden.
 * @param {Table} table
 * @param {GmInfos} gmInfos
 * @param {TableObject} object
 * @param {TableObject[]} [infos]  the selected GM info it belongs to, for the conversion
 * @returns {MenuItem[]}
 */
function infoItems(table, gmInfos, object, infos = [object]) {
  const actions = table.actions;
  const section = object.data.data?.section === true;
  const info = /** @type {GmInfoObject} */ (object);
  return [
    { label: t("gminfo.open"), action: () => gmInfos.open(object.id) },
    { label: t("gminfo.edit"), action: () => gmInfos.edit(object.id) },
    {
      label: t("gminfo.section"),
      checked: section,
      action: () => {
        const patch = { data: { section: !section } };
        table.store.patchLocal(object.id, patch);
        table.sync.update(object.id, patch);
      },
    },
    { label: t("gminfo.copyAsNote"), action: () => gmInfos.copyAsNote(info) },
    {
      label: infos.length > 1 ? t("convert.toNoteCount", { count: infos.length }) : t("convert.toNote"),
      action: () => convert(table, gmInfos, infos.map((o) => o.id), "note"),
    },
    { label: t(object.data.locked ? "menu.unlock" : "menu.lock"), action: () => actions.setLocked([object.id], !object.data.locked), separator: true },
    {
      label: t("menu.delete"),
      danger: true,
      separator: true,
      action: () => {
        actions.delete([object.id]);
        table.selection.remove(object.id);
      },
    },
  ];
}

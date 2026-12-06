// @ts-check
/**
 * The bundled plugin markers (SPEC §7.16, rows 4 and 8 of the base plugins, D6): the marker
 * styles (data, `styles.json`, and their CSS) and the kind `markers:marker`. A position
 * marker is a symbol of fixed size in a cell, an effect covers an area freely
 * (`MarkerObject`). Through `attach` (D21) come its table parts: the style picker (a modal layer,
 * `ui.modals`) and the marker tool that places and restyles markers with it (`MarkerTool`,
 * S4-E9c), the "Add" menu's and the empty table's "Place a marker", the markers the saved views
 * menu lists and flies to, the marker entries of the context menu and the inspector's "Show in
 * navigation". The server keeps its own rules for the kind (`protocol.marker_data`,
 * `marker_box`, `may_edit_marker`), which the manifest declares too (D17).
 */
import { kinds } from "@taflor/api";

import { t, useLabels } from "./labels.js";
import { MARKER_KIND, MARKER_NAME, MarkerObject } from "./MarkerObject.js";
import { clampEffectBox, MARKER_EFFECT_MAX, MARKER_EFFECT_MIN, MARKER_SIZE } from "./markerSize.js";
import { MarkerStylePicker } from "./MarkerStylePicker.js";
import { labelMarker, MarkerTool } from "./MarkerTool.js";
import { offline } from "./offline.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("@taflor/api").TableObject} TableObject */
/** @typedef {import("../../static/table/js/ContextMenu.js").MenuItem} MenuItem */

/** Who owns what `attach` registers on the table. */
const OWNER = "markers";

/** @param {Record<string, any> | undefined} data */
const effectMarker = (data) => data?.group === "effect";

/**
 * The kind's browser half (§7.7); the manifest brings the same layer and carry. Its snap and
 * sizes depend on the group, which a manifest can't say: they are the def's alone.
 * @type {import("../../static/table/js/objects/kind.js").KindDef}
 */
export const markerKind = {
  Class: MarkerObject,
  label: "marker.title",
  layer: "objects",
  // An effect covers an area freely; only position markers sit in a cell.
  snap: (data) => (effectMarker(data) ? "none" : "cell"),
  carriedByMaps: {
    keepsSize: true,
    upright: (data) => !effectMarker(data),
    clamp: (box, data) => (effectMarker(data) ? clampEffectBox(box) : box),
  },
  // A position marker is a symbol of fixed size; an effect has bounds.
  fixedSize: (object) => !effectMarker(object.data.data),
  minSize: (object) => (effectMarker(object.data.data) ? MARKER_EFFECT_MIN : MARKER_SIZE),
  maxSize: (object) => (effectMarker(object.data.data) ? MARKER_EFFECT_MAX : MARKER_SIZE),
  // Its accessible name says what it is, in the page's language.
  accessChanged: (_table, object) => labelMarker(object),
  // How the pages without a server make and change a marker (`OfflineSync`).
  offline,
  attach: (table) => attach(table),
};

export default {
  /** @param {any} ctx */
  activate(ctx) {
    useLabels(ctx.plugin.t);
    ctx.registry.objectKinds.register(MARKER_NAME, markerKind);
  },
};

/**
 * Build the markers' parts on `table`; what it returns takes them down.
 * @param {Table} table
 * @returns {() => void}
 */
export function attach(table) {
  /** @type {(() => void)[]} */
  const offs = [];
  try {
    return build(table, offs);
  } catch (error) {
    // Nothing half made stays behind.
    for (const off of offs.splice(0).reverse()) off();
    throw error;
  }
}

/**
 * @param {Table} table
 * @param {(() => void)[]} offs  what takes each part down, in the order they came
 * @returns {() => void}
 */
function build(table, offs) {
  const picker = new MarkerStylePicker({
    root: table.root,
    labels: {
      title: t("marker.title"), chooseGroup: t("marker.chooseGroup"), chooseStyle: t("marker.chooseStyle"),
      back: t("marker.back"), cancel: t("marker.cancel"),
      groups: { position: t("marker.group.position"), effect: t("marker.group.effect") },
      // Asked when the picker shows a style: the styles are the registry's at that moment.
      style: (_group, style) => kinds.markers.styleLabel(style),
    },
  });
  offs.push(() => picker.destroy());
  // The marker tool places and restyles markers with it.
  const tool = new MarkerTool(table, picker);
  // The saved views menu lists the markers shown in navigation and flies to them.
  table.markerViews = { entries: () => navigationEntries(table), go: (id) => goToMarker(table, id) };
  offs.push(() => {
    table.markerViews = null;
  });

  const mounts = table.mounts;
  // Everyone with an account at a table that isn't read-only places markers, at the view's centre.
  // A plugin's entry shows its label as it is: the text, not the key.
  offs.push(mounts.addMenu.register(`${OWNER}:marker`, {
    label: t("marker.add"), icon: "marker", group: "mark", when: (/** @type {any} */ access) => access.mayPlaceMarkers, run: (/** @type {{x: number, y: number}} */ at) => tool.add(at),
  }, OWNER));
  // While the picker waits for a choice, the table's keys stay off (it takes its own, Escape too).
  offs.push(mounts.modals.register(`${OWNER}:marker-picker`, { isOpen: () => tool.picking }, OWNER));
  // The empty table's menu starts with it (before the core's entries, order -20).
  offs.push(mounts.contextMenu.register(`${OWNER}:marker-here`, {
    where: "table",
    group: "marker",
    order: -30,
    build: (/** @type {any} */ c) => (c.access.mayPlaceMarkers ? [{ label: t("marker.addHere"), action: () => tool.add(c.at) }] : []),
  }, OWNER));
  offs.push(mounts.contextMenu.register(`${OWNER}:marker`, {
    where: "object",
    group: "marker",
    order: 0,
    build: (/** @type {any} */ c) => {
      const items = markerItems(table, tool, c.target, c.client.clientX, c.client.clientY);
      // The GM's marker entries are a group of their own; a player's follow on.
      if (c.access.mayManage && items.length) items[0].separator = true;
      return items;
    },
  }, OWNER));
  // A player deletes their own marker (who manages the table has "Delete" anyway).
  offs.push(mounts.contextMenu.register(`${OWNER}:marker-delete`, {
    where: "object", group: "light", order: 10, build: (/** @type {any} */ c) => (c.access.mayManage ? [] : markerDeleteItems(table, c.target)),
  }, OWNER));
  const navigation = navigationPart(table);
  offs.push(mounts.inspector.register(`${OWNER}:navigation`, navigation, OWNER));

  // The registrations go first, then the parts.
  return () => {
    for (const off of offs.splice(0).reverse()) off();
  };
}

/**
 * The marker entries of an object's menu: a marker placed here (not on tokens) and, on a marker
 * the user may edit, its restyle and whether the saved views menu lists it.
 * @param {Table} table
 * @param {MarkerTool} tool
 * @param {TableObject} object
 * @param {number} clientX
 * @param {number} clientY
 * @returns {MenuItem[]}
 */
export function markerItems(table, tool, object, clientX, clientY) {
  /** @type {MenuItem[]} */
  const items = [];
  if (object.kind !== "token" && table.access.mayPlaceMarkers) {
    const at = table.camera.screenToWorld(clientX, clientY);
    items.push({ label: t("marker.addHere"), action: () => tool.add(at) });
  }
  if (object.kind === MARKER_KIND && table.access.mayEdit(object)) {
    const name = kinds.markers.styleLabel(object.data.data.style);
    items.push({ label: t("marker.changeStyle", { name }), action: () => tool.restyle(object) });
    // Listed in the saved views menu or not; the table shows it either way.
    const navigation = object.data.data?.navigation === true;
    items.push({
      label: t("marker.navigation"),
      checked: navigation,
      action: () => tool.setNavigation(object, !navigation),
    });
  }
  return items;
}

/**
 * A player's "Delete" of a marker they may delete (their own), unless they edit everything.
 * @param {Table} table
 * @param {TableObject} object
 * @returns {MenuItem[]}
 */
export function markerDeleteItems(table, object) {
  const access = table.access;
  if (object.kind !== MARKER_KIND || !access.mayCopyOrDelete(object) || access.editsAll) return [];
  return [{
    label: t("menu.delete"), danger: true, separator: true,
    action: () => {
      table.actions.delete([object.id]);
      table.selection.remove(object.id);
    },
  }];
}

/**
 * The inspector's "Show in navigation" (`data.navigation`), for a selection of markers alone.
 * @param {Table} table
 */
function navigationPart(table) {
  const box = /** @type {HTMLInputElement} */ (kinds.ui.input("checkbox"));
  const element = kinds.ui.field(t("marker.navigation"), box, "is-check");
  box.addEventListener("change", () => {
    const navigation = box.checked;
    const ids = table.inspector.objects.filter((object) => object.kind === MARKER_KIND).map((object) => object.id);
    table.actions.apply(ids, (/** @type {TableObject} */ object) => (object.data.data?.navigation === navigation ? null : { data: { navigation } }));
  });
  return {
    kind: MARKER_KIND,
    element,
    when: (/** @type {TableObject[]} */ markers) => markers.length === table.inspector.objects.length,
    show: (/** @type {TableObject[]} */ markers) => {
      const values = markers.map((object) => object.data.data?.navigation === true);
      box.checked = values.every(Boolean);
      box.indeterminate = !box.checked && values.some(Boolean);
    },
  };
}

/**
 * The markers the user sees (the store holds only those) that are shown in navigation
 * (`data.navigation`), for the saved views menu.
 * @param {Table} table
 * @returns {import("../../static/table/js/SavedViewsMenu.js").MarkerEntry[]}
 */
export function navigationEntries(table) {
  return table.store.all().filter((object) => object.kind === MARKER_KIND && object.data.data?.navigation === true).map((object) => {
    const { group = "position", style = "" } = object.data.data || {};
    return {
      id: object.id,
      label: object.data.name || kinds.markers.styleLabel(style),
      group,
      style,
      color: kinds.markers.objectColor(object.data),
      ownerId: object.data.created_by_id ?? null,
    };
  });
}

/**
 * Fly the camera to a marker (the saved views popup), zooming out only if it doesn't fit, and
 * select it when the user may change it.
 * @param {Table} table
 * @param {string} id
 */
export function goToMarker(table, id) {
  const marker = table.store.get(id);
  if (!marker || marker.kind !== MARKER_KIND) return;
  table.glideTo(marker.data);
  if (table.access.mayEdit(marker)) table.selection.set([id]);
}

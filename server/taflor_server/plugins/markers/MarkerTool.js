// @ts-check
import { kinds } from "@taflor/api";

import { t } from "./labels.js";
import { MARKER_KIND } from "./MarkerObject.js";
import { MARKER_SIZE } from "./markerSize.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("@taflor/api").TableObject} TableObject */
/** @typedef {import("./MarkerStylePicker.js").MarkerStylePicker} MarkerStylePicker */

/** A new effect marker covers this many cells of the battlemap under it, else `EFFECT_SIZE` px. */
const EFFECT_CELLS = 3;
const EFFECT_SIZE = 200;

/**
 * The marker flow (S4-E9c, row 9 of the base plugins): placing a marker with the style picker,
 * restyling one, switching whether the saved views menu lists it. It needs the table (its sync,
 * access, store and HUD), so it comes with the kind's `attach` (D21) and lives as long as that.
 * Placing creates an object: the access is asked before the picker opens and again after it
 * closed (the table may have been locked meanwhile).
 */
export class MarkerTool {
  /**
   * @param {Table} table
   * @param {MarkerStylePicker} picker  the style picker `attach` builds
   */
  constructor(table, picker) {
    this.table = table;
    this.picker = picker;
  }

  /** Whether the style picker waits for a choice (a modal layer, `ui.modals`). */
  get picking() {
    return this.picker.pending instanceof Promise;
  }

  /**
   * Open the style picker at a world point and persist its choice.
   * @param {{x: number, y: number}} at
   */
  async add(at) {
    const { table, picker } = this;
    if (!table.access.mayPlaceMarkers || picker.pending) return;
    if (table.menu?.element?.contains(document.activeElement)) table.viewport.focus({ preventScroll: true });
    // The player's automatic hue, which the server gives a marker without a colour.
    picker.color = kinds.markers.color(null, table.store.me.user_id);
    const choice = await picker.open();
    // The table may have been locked while the picker was open.
    if (!choice || !table.access.mayPlaceMarkers) return;
    const name = kinds.markers.styleLabel(choice.style);
    const size = this.size(choice.group, at);
    // Named by its style, as a measurement or a path is named by its kind (the inspector, the
    // layers and the search show it); a rename keeps the given name.
    const id = await table.sync.create(MARKER_KIND, {
      name,
      x: Math.round(at.x - size / 2),
      y: Math.round(at.y - size / 2),
      width: size,
      height: size,
      data: choice,
    });
    if (id) {
      table._selectWhenAdded([id]);
      table.hud.notify(t("marker.placed", { name }));
    }
  }

  /**
   * Restyle one marker the local user may edit; its saved colour stays server-owned.
   * @param {TableObject} object
   */
  async restyle(object) {
    const { table, picker } = this;
    if (object.kind !== MARKER_KIND || !table.access.mayEdit(object) || picker.pending) return;
    if (table.menu?.element?.contains(document.activeElement)) table.viewport.focus({ preventScroll: true });
    picker.color = kinds.markers.objectColor(object.data);
    const choice = await picker.open();
    // The marker may have changed or gone while the picker was open.
    const current = table.store.get(object.id);
    if (!choice || !current || !table.access.mayEdit(current)) return;
    /** @type {Record<string, any>} */
    const patch = { data: choice };
    // A name the marker got from its style follows the new style; a name someone gave it stays.
    if (current.data.name && current.data.name === kinds.markers.styleLabel(current.data.data.style)) patch.name = kinds.markers.styleLabel(choice.style);
    table.sync.update(current.id, patch);
  }

  /**
   * A new marker's size: a position marker's fixed one; an effect covers three cells of the
   * battlemap under it, else `EFFECT_SIZE`.
   * @param {string} group
   * @param {{x: number, y: number}} at
   */
  size(group, at) {
    if (group !== "effect") return MARKER_SIZE;
    const found = kinds.grid.battlemapAt(this.table.store.all().map((/** @type {any} */ object) => object.data), at.x, at.y);
    return found ? Math.round(EFFECT_CELLS * found.grid.size) : EFFECT_SIZE;
  }

  /**
   * Whether the saved views menu lists the marker (`data.navigation`); the table shows it either way.
   * @param {TableObject} object
   * @param {boolean} navigation
   */
  setNavigation(object, navigation) {
    if (!this.table.access.mayEdit(object)) return;
    this.table.sync.update(object.id, { data: { navigation } });
  }
}

/**
 * Give a stored marker a localized, nonvisual name, even after a reload or copy (the kind's
 * `accessChanged`).
 * @param {TableObject} object
 */
export function labelMarker(object) {
  const { group, style } = object.data.data || {};
  const known = kinds.markers.resolve(group, style);
  const name = known.group === group && known.style === style ? kinds.markers.styleLabel(style) : t("marker.title");
  const label = t("marker.accessible", { name });
  object.element.setAttribute("role", "img");
  object.element.setAttribute("aria-label", label);
  object.element.title = label;
}

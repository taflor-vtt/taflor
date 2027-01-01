// @ts-check
import { kinds } from "@taflor/api";

import { MARKER_EFFECT_MAX, MARKER_EFFECT_MIN, MARKER_SIZE, MAX_COORDINATE, round2 } from "./markerSize.js";

/** @typedef {import("../../static/table/js/types.js").ObjectData} ObjectData */

/** The data keys a marker keeps besides its colour (`protocol.marker_data`), the plugins' `ext` too. */
const DATA_KEYS = ["group", "style", "navigation", "ext"];

/**
 * A marker's data patch checked and completed as the server does (`protocol.marker_data`): its
 * group, its style (the group's first when the group changes without one) and `navigation` when
 * the patch sets it. Throws the server's message for what it refuses.
 * @param {Record<string, any>} current  the marker's data before
 * @param {unknown} patch
 * @returns {{group: string, style: string, navigation?: boolean, ext?: unknown}}
 */
export function markerData(current, patch) {
  if (!patch || typeof patch !== "object" || Array.isArray(patch)) throw new Error("data must be an object");
  const asked = /** @type {Record<string, unknown>} */ (patch);
  const unknown = Object.keys(asked).filter((key) => !DATA_KEYS.includes(key)).sort();
  if (unknown.length) throw new Error(`unknown marker field ${unknown[0]}`);
  // A group the patch names, even null, is checked (`patch.get("group", ...)`).
  const group = "group" in asked ? asked.group : (current.group ?? "position");
  const styles = typeof group === "string" && Object.hasOwn(kinds.markers.styles, group) ? kinds.markers.styleIds(group) : [];
  if (!styles.length) throw new Error("unknown marker group");
  const kept = group === current.group ? current.style : null;
  const style = "style" in asked ? asked.style : kept || styles[0];
  if (typeof style !== "string" || !styles.includes(style)) throw new Error("unknown marker style");
  /** @type {{group: string, style: string, navigation?: boolean, ext?: unknown}} */
  const data = { group: /** @type {string} */ (group), style };
  if ("navigation" in asked) {
    if (typeof asked.navigation !== "boolean") throw new Error("navigation must be a boolean");
    data.navigation = asked.navigation;
  }
  if ("ext" in asked) data.ext = asked.ext;
  return data;
}

/**
 * A marker's box made valid for its group, in place (`protocol.marker_box`): a position marker
 * keeps `MARKER_SIZE` square and upright, centred where it would have been, within the world
 * (`fixed_box` clamps x and y to `MAX_COORDINATE`); an effect's width
 * and height, where `changed` names them, stay within `MARKER_EFFECT_MIN`..`MARKER_EFFECT_MAX`
 * (the server clamps them, it does not centre them).
 * @param {{x: number, y: number, width: number, height: number, rotation: number}} box
 * @param {string} group
 * @param {Iterable<string>} changed  the box fields the request set
 */
function fitBox(box, group, changed) {
  if (group === "position") {
    if (box.width === MARKER_SIZE && box.height === MARKER_SIZE && box.rotation === 0) return;
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    const clamp = (/** @type {number} */ value) => Math.max(-MAX_COORDINATE, Math.min(MAX_COORDINATE, round2(value)));
    Object.assign(box, { x: clamp(cx - MARKER_SIZE / 2), y: clamp(cy - MARKER_SIZE / 2), width: MARKER_SIZE, height: MARKER_SIZE, rotation: 0 });
    return;
  }
  for (const key of /** @type {const} */ (["width", "height"])) {
    if ([...changed].includes(key)) box[key] = Math.min(MARKER_EFFECT_MAX, Math.max(MARKER_EFFECT_MIN, Number(box[key])));
  }
}

/**
 * How `OfflineSync` (dev harness, sandbox, demo) makes and changes a marker like the server
 * (`operations.marker_patch`, `protocol.marker_data`, `protocol.marker_box`, §7.7
 * `KindOffline`). Who may place, move and change markers (their creator, whatever the table's
 * permissions) stays with the core's permission rules, as on the server (`permissions.py`).
 * @type {import("../../static/table/js/objects/kind.js").KindOffline}
 */
export const offline = {
  /** Like `marker_patch`: no token source, the data checked, the box valid for the group, the creator's. */
  create(props, me) {
    if (props.source != null) return { refused: { message: "markers cannot link to token sources", code: "payload.invalid" } };
    let data;
    try {
      data = markerData({}, props.data ?? {});
    } catch (error) {
      return { refused: { message: /** @type {Error} */ (error).message, code: "payload.invalid" } };
    }
    const box = { x: 0, y: 0, width: MARKER_SIZE, height: MARKER_SIZE, rotation: 0 };
    for (const key of /** @type {const} */ (["x", "y", "width", "height", "rotation"])) {
      if (typeof props[key] === "number") box[key] = props[key];
    }
    fitBox(box, data.group, Object.keys(props));
    // Its colour is its creator's, who has no colour of their own offline (`marker_color`).
    return { ...props, ...box, data: { ...data, color: null }, created_by_id: me.user_id ?? null };
  },
  /** Why a data patch is refused (`marker_data`), or null. */
  refuse(object, patch) {
    if (!("data" in patch)) return null;
    try {
      markerData(object.data ?? {}, patch.data);
      return null;
    } catch (error) {
      return /** @type {Error} */ (error).message;
    }
  },
  /** After the patch: the style the group shows and the box valid for the group (`marker_box`). */
  update(object, patch) {
    const data = /** @type {Record<string, any>} */ (object.data ?? {});
    if (patch.data && "group" in patch.data && !("style" in patch.data)) {
      const styles = kinds.markers.styleIds(data.group);
      if (!styles.includes(data.style)) object.data = { ...data, style: styles[0] };
    }
    fitBox(object, object.data?.group === "effect" ? "effect" : "position", Object.keys(patch));
  },
};

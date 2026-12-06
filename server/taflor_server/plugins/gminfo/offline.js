// @ts-check
import { converted, convertRefusal, MAX_CONVERT } from "./convert.js";
import { GM_INFO_SIZE } from "./GmInfoObject.js";

/** @typedef {import("../../static/table/js/types.js").ObjectData} ObjectData */
/** @typedef {import("../../static/table/js/types.js").ObjectPatch} ObjectPatch */

/**
 * GM info on a page without a server (`OfflineSync`: dev harness, sandbox, demo), by the server's
 * rules (`consumers`, `operations.gminfo_patch`, `protocol.fixed_box`, `convert.py`).
 * @type {import("../../static/table/js/objects/kind.js").KindOffline}
 */
export const offline = {
  // The GM's alone, always hidden, a fixed square centred on x/y.
  create(props, me) {
    if (!me.is_gm) return { refused: { message: "only the game master may do this", code: "role.denied" } };
    return {
      name: typeof props.name === "string" ? props.name : "",
      x: (props.x ?? 0) - GM_INFO_SIZE / 2,
      y: (props.y ?? 0) - GM_INFO_SIZE / 2,
      width: GM_INFO_SIZE,
      height: GM_INFO_SIZE,
      hidden: true,
      locked: !!props.locked,
      data: { text: "", icon: "info", section: false, ...(props.data || {}) },
    };
  },
  refuse(_object, patch) {
    return patch.hidden === false ? "GM info is never shown to players" : null;
  },
  // A square around the anchor, upright; the rendered text goes with an edit of the text.
  update(object, patch) {
    const cx = object.x + object.width / 2;
    const cy = object.y + object.height / 2;
    Object.assign(object, { x: cx - GM_INFO_SIZE / 2, y: cy - GM_INFO_SIZE / 2, width: GM_INFO_SIZE, height: GM_INFO_SIZE, rotation: 0 });
    if (patch.data && "text" in patch.data) delete object.html;
  },
  convert: { max: MAX_CONVERT, refusal: convertRefusal, converted },
  html: true,
};

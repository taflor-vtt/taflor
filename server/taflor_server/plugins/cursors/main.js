// @ts-check
/**
 * Bundled base plugin `cursors` (SPEC §7.16 row 4): how a user's ghost cursor looks, hand to eye,
 * with their motions in `cursors.css`. The ids are `cursors:<name>`, and the core's class carries
 * them through cssId (`table-cursor--cursors--hand`). The arrow (the default), the ghost cursors
 * themselves and their trails stay the core's (`cursorStyles.js`, `GhostCursors.js`). The
 * seafaring styles are sea-pack's.
 */
import { SHAPES } from "./shapes.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [id, shape] of Object.entries(SHAPES)) ctx.registry.cursorStyles.register(id, { label: `cursor.style.${id}`, ...shape });
  },
};

// @ts-check
/**
 * Bundled base plugin `effects-weather` (SPEC §7.16 row 1): its table effects, which the core draws
 * on the table and on images. They pause with the core's Performance switch `table-effect`
 * (their `perfKey`; on images the core's `image-effects`).
 */
import { EFFECTS } from "./weather.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [name, def] of Object.entries(EFFECTS)) ctx.registry.tableEffects.register(name, def);
  },
};

// @ts-check
/**
 * Bundled base plugin `pings` (SPEC §7.16 row 4): how a user's pings look, beacon to feather,
 * with their motions in `pings.css`. The ids are `pings:<name>`, and the core's class carries them
 * through cssId (`table-ping--pings--beacon`). The ripple (the default), the still ping of reduced
 * motion and the edge arrows stay the core's (`Ping.js`). The seafaring styles are sea-pack's.
 */
import { STYLES } from "./styles.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [id, markup] of Object.entries(STYLES)) ctx.registry.pingStyles.register(id, { label: `ping.style.${id}`, markup });
  },
};

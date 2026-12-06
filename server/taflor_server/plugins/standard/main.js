// @ts-check
/**
 * Bundled base plugin `standard` (SPEC §7.16 row 7): the client's `standard` dice system, which
 * the pages without a server roll with (`diceSystems.js` of the table client). It has no rules
 * beyond sums: exploding dice, success thresholds and criticals are a system's (the PhaseSix
 * system brings its own, decision D13).
 */
import { evaluate, initiative, parse } from "./standard.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    ctx.registry.diceSystems.register("standard", { parse, evaluate, initiative });
  },
};

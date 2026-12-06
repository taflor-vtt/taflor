// @ts-check
/**
 * Bundled base plugin `props-basic` (SPEC §7.16 row 6): the procedural 3D props. A table prop
 * (`TableProp.procedural`, the server's library) names one of them by id; the core's prop layer
 * builds it with three.js and drives its `flicker`. Without this plugin such a prop draws as a
 * neutral placeholder.
 */
import { buildCandle } from "./candle.js";
import { buildLamp } from "./lamp.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    ctx.registry.props.register("candle", { name: { en: "Candle", de: "Kerze" }, procedural: buildCandle });
    ctx.registry.props.register("lamp", { name: { en: "Electric lamp", de: "Elektrische Lampe" }, procedural: buildLamp });
  },
};

// @ts-check
/**
 * `paths` of `@taflor/api` (decision D5): what a plugin's path styles, motions and end markers
 * (the `pathStyles`, `pathMotions` and `pathMarkers` registries, SPEC §7.6) draw with. A path
 * object (the plugin paths' `PathObject`, drawing through `kinds.path`) calls a style's
 * `render(ctx)`, then the motion, then the markers; these helpers place stamps along the curve,
 * offset and jitter lines and lock motions to the server clock, as the core's own entries do.
 *
 * **Experimental:** it may change within API 1.x until a third-party path plugin needs it
 * (§13.4); `paths.decor` holds only what the bundled `paths` plugin uses.
 */
import { appendSvg } from "../svg.js";
import { alongCurve, beside, between, jaggedLine, jitterColor, layer, offsetLine, pick, placeStamps, shade, stroke } from "../objects/pathDecor.js";
import { glintColor, motionSpeed, ownMotion, PhaseGroups, play, synced } from "../objects/pathMotions.js";
import { STAMP_ROTATION } from "../objects/pathStamps.js";

/** @typedef {import("../objects/pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("../objects/pathStyles.js").PathStyle} PathStyle */
/** @typedef {import("../objects/pathMotions.js").PathMotion} PathMotion */
/** @typedef {import("../objects/pathMotions.js").StampAnimation} StampAnimation */
/** @typedef {import("../objects/pathExtras.js").PathMarker} PathMarker */
/** @typedef {import("../objects/pathDecor.js").Stamp} Stamp  `shape` carries a plugin's artwork */

/** The helpers (experimental, see above). */
export const decor = Object.freeze({
  // Stamps along the curve, and the angle that turns a stamp's top along a tangent.
  placeStamps,
  alongCurve,
  STAMP_ROTATION,
  // Lines and points beside the curve, strokes and layers.
  beside,
  offsetLine,
  jaggedLine,
  stroke,
  layer,
  appendSvg,
  // Seeded variation and colour.
  between,
  pick,
  jitterColor,
  shade,
  glintColor,
  // Motions: the speed and the style's own animation; cycles locked to the server clock.
  motionSpeed,
  ownMotion,
  synced,
  play,
  PhaseGroups,
});

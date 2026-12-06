// @ts-check
/**
 * `kinds` of `@taflor/api` (D21): the core helpers the bundled kind plugins (GM info, measure,
 * ...) import for their objects, cards and bars; only names a bundled plugin imports are here.
 * **Experimental:** it may change within API 1.x until a third-party kind plugin needs it
 * (§13.4).
 */

import { DIE_SIDES, readDie } from "../diceModels.js";
import { DEFAULT_SKIN, diceSkinGroups, diceSkinLabel, diceSkinNames } from "../diceSkins.js";
import { seededRandom } from "../math.js";
import { effectArt } from "../objects/effectArt.js";
import * as gridHelpers from "../objects/grid.js";
import { icon } from "../objects/icons.js";
import { MARKER_STYLES, markerArt, markerColor, markerStyleIds, markerStyleLabel, objectMarkerColor, resolveMarkerStyle } from "../objects/markerStyles.js";
import { cleanNodes, completePathData, PATH_LIMITS } from "../objects/pathData.js";
import { pathMarker, pathMarkerIds, renderPathExtras } from "../objects/pathExtras.js";
import { cloneNode, createSampler, cubicPoint, fitBox, pathD, roundNodes, scaleNodes, segments } from "../objects/pathGeometry.js";
import { activeMotion, applyPathMotion, MOTION_SPEEDS, motionFits, pathMotion, pathMotionIds } from "../objects/pathMotions.js";
import { pathStyle, pathStyleIds, pathStyleRegistry } from "../objects/pathStyles.js";
import { pathStyleSwatch } from "../objects/pathSwatch.js";
import { registries } from "../plugins/registry.js";
import { serverClock as clock } from "../ServerClock.js";
import { soundGate as gate } from "../SoundGate.js";
import { button, div, field, iconButton, input, setValue } from "../ui.js";

/** Battlemaps, their boxes and their grid's distances (`objects/grid.js`). */
export const grid = Object.freeze({
  battlemapAt: gridHelpers.battlemapAt,
  contains: gridHelpers.contains,
  toLocal: gridHelpers.toLocal,
  toWorld: gridHelpers.toWorld,
  distanceScale: gridHelpers.distanceScale,
  formatDistance: gridHelpers.formatDistance,
  formatNumber: gridHelpers.formatNumber,
});

/** The chrome's DOM helpers (`ui.js`). */
export const ui = Object.freeze({ button, div, field, iconButton, input, setValue });

/**
 * The placed dice's data and the dice skins, which stay core (D7, D7b): `PropDice` draws the
 * dice in 3D, the dice settings pick the user's skin (`diceModels.js`, `diceSkins.js`).
 */
export const dice = Object.freeze({
  sides: DIE_SIDES,
  read: readDie,
  defaultSkin: DEFAULT_SKIN,
  skinNames: diceSkinNames,
  skinGroups: diceSkinGroups,
  skinLabel: diceSkinLabel,
});

/**
 * The path styles in the picker's groups (R-3): each group's id, its label key and its styles,
 * groups in their order, styles in registration order; styles of no known group come last.
 * @returns {readonly {group: string | null, label: string | null, ids: readonly string[]}[]}
 */
function pathStyleGroups() {
  return Object.freeze(
    pathStyleRegistry()
      .grouped(registries.groups)
      .map((/** @type {{group: string | null, entries: {id: string}[]}} */ { group, entries }) => {
        const label = group ? registries.groups.get(group)?.label : undefined;
        return Object.freeze({ group, label: typeof label === "string" ? label : null, ids: Object.freeze(entries.map((entry) => entry.id)) });
      }),
  );
}

/**
 * What the plugin paths' path objects and its pen tool draw and edit with (E8b, E9b). The path
 * data contract, its geometry and the drawing engine stay core: the transformer's node grips,
 * the style swatches and the remembered looks read them too. Read-only helpers; the registries'
 * changes come through the plugin's `ctx.registry`.
 */
export const path = Object.freeze({
  // The data contract (`pathData.js`): limits, completion with a style's defaults, valid nodes.
  limits: Object.freeze({ ...PATH_LIMITS }),
  complete: completePathData,
  cleanNodes,
  // Geometry in box-local px (`pathGeometry.js`).
  d: pathD,
  segments,
  cubicPoint,
  cloneNode,
  sampler: createSampler,
  fitBox,
  scaleNodes,
  roundNodes,
  // Styles, motions and end markers by id, with the core's fallbacks.
  style: pathStyle,
  styleIds: pathStyleIds,
  styleGroups: pathStyleGroups,
  swatch: pathStyleSwatch,
  motion: pathMotion,
  motionIds: pathMotionIds,
  motionFits,
  motionSpeeds: Object.freeze([...MOTION_SPEEDS]),
  activeMotion,
  applyMotion: applyPathMotion,
  marker: pathMarker,
  markerIds: pathMarkerIds,
  renderExtras: renderPathExtras,
  // A path's seeded variation (its id), as every style's `ctx.random`.
  seededRandom,
});

/**
 * The marker styles and their art, which stay core (S4-E4d): the `markerStyles` registry's
 * reader and the drawing of position glyphs and effect areas, which the saved views menu and the
 * core's sea styles use too (`objects/markerStyles.js`, `objects/effectArt.js`).
 */
export const markers = Object.freeze({
  /** The registered style ids by group, read live: `{position: string[], effect: string[]}`. */
  styles: MARKER_STYLES,
  styleIds: markerStyleIds,
  styleLabel: markerStyleLabel,
  /** What a stored marker shows: its group and style, an unknown style the group's first. */
  resolve: resolveMarkerStyle,
  /**
   * A style's art: an effect's area (it fills its box) or a position marker's glyph.
   * @param {string} group @param {string} style
   * @returns {Element}
   */
  art: (group, style) => (group === "effect" ? effectArt(style) : markerArt(group, style)),
  /** A colour value as a marker shows it (`markerColor`), and a stored marker's colour. */
  color: markerColor,
  objectColor: objectMarkerColor,
});

export { icon };

/**
 * The server's clock, which stays core (`ServerClock.js`: the socket sets its offset from every
 * message): media playback runs on it, so a client clock that is off does not shift it.
 */
export const serverClock = Object.freeze({ now: () => clock.now() });

/**
 * The sound gate, which stays core (`SoundGate.js`: the HUD shows its hint and its button
 * unlocks it): a medium the browser refused to play reports here, `retry` runs on the next user
 * gesture.
 */
export const soundGate = Object.freeze({ report: (/** @type {() => void} */ retry) => gate.report(retry) });

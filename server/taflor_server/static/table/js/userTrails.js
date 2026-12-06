// @ts-check
import { registries, RegistryError } from "./plugins/registry.js";

/**
 * The users' movement trails: what the tokens a user moves leave behind, for everyone at the
 * table. A user chooses one under "Appearance" (table preferences, `trails` of the server's
 * `looks`); everyone else, and a move nobody is known to have made (the server gathering the
 * tokens), has the default. Whether trails show at all is each device's own matter: the
 * "token-motion" switch and "reduce effects" (`effectSettings.js`).
 *
 * The styles are the `trails` registry's (SPEC §7.6): plain data, the marks' look is CSS
 * (`.table-token-trail--<id>`, the colon of a prefixed id escaped). The core keeps "none" (no
 * marks) outside the registry; the bundled `trails` plugin brings the others, the default
 * footsteps among them, and sea-pack the wake. A style nothing registered (yet) counts as the default, and a default
 * nothing registered draws no marks.
 */

/**
 * A trail style: per mark, the distance to the next one in screen px, how long it lives (ms) and
 * how far it may scatter sideways in screen px. `hue`: the marks run through the colours with the
 * distance travelled instead of taking the mover's colour (rainbow); `sparse`: a larger picture,
 * so the settings' preview shows fewer marks.
 * @typedef {{label: string, spacing: number, lifetime: number, scatter: number, hue?: boolean, sparse?: boolean}} TrailStyleDef
 */

/** The trail styles by id. */
/** The fields a trail def may have. */
const TRAIL_FIELDS = new Set(["label", "spacing", "lifetime", "scatter", "hue", "sparse"]);

export const TRAILS = /** @type {import("./plugins/registry.js").Registry<TrailStyleDef>} */ (registries.registry("trails"));
TRAILS.freezeDefs();
TRAILS.addCheck(checkTrailDef);

/**
 * A skin's data file fills this registry (`DATA_DEF_REGISTRIES`): plain data, numbers and flags
 * for the marks, whose look is the stylesheet's.
 * @param {any} def
 * @param {string} id
 */
function checkTrailDef(def, id) {
  const positive = (/** @type {unknown} */ value) => typeof value === "number" && Number.isFinite(value) && value > 0;
  const fine = typeof def?.label === "string" && positive(def.spacing) && positive(def.lifetime)
    && typeof def.scatter === "number" && Number.isFinite(def.scatter) && def.scatter >= 0
    && [undefined, true, false].includes(def.hue) && [undefined, true, false].includes(def.sparse)
    && Object.keys(def).every((key) => TRAIL_FIELDS.has(key));
  if (!fine) throw new RegistryError(`trails: ${id} needs a label, a spacing and a lifetime above 0 and a scatter of 0 or more, and nothing else but hue and sparse`);
}

/** No marks: the core's, never in the registry. */
export const NO_TRAIL = "none";
/** Footsteps in the mover's colour: quiet enough for everyone who never chose. */
export const DEFAULT_TOKEN_TRAIL_STYLE = "trails:steps";

/**
 * The choices, in the order the settings offer them: "none", then the registered styles (the
 * core's first, then the plugins').
 * @returns {string[]}
 */
export function trailStyleIds() {
  return [NO_TRAIL, ...TRAILS.list().map((entry) => entry.id)];
}

/** @type {Map<number, string>} user id -> chosen trail style, as the looks named it */
let chosen = new Map();

/**
 * A trail style: "none" or a registered one, else the default (a missing, retired or not yet
 * registered name).
 * @param {unknown} value
 */
export function readTrailStyle(value) {
  return typeof value === "string" && (value === NO_TRAIL || TRAILS.has(value)) ? value : DEFAULT_TOKEN_TRAIL_STYLE;
}

/**
 * The trails the members chose, from the server's `looks.trails` {user id: style}. The names are
 * kept as they came: a style whose plugin registers later shows once it does.
 * @param {unknown} trails
 */
export function setUserTrails(trails) {
  chosen = new Map(
    Object.entries(trails && typeof trails === "object" ? trails : {})
      .filter(([, style]) => typeof style === "string" && style)
      .map(([id, style]) => [Number(id), style]),
  );
}

/**
 * Change one user's trail here (the user's own choice, before the server confirms it).
 * @param {number | null} userId
 * @param {string} style
 */
export function setUserTrail(userId, style) {
  if (userId == null || typeof style !== "string" || !style) return;
  chosen.set(userId, style);
}

/**
 * The trail behind the tokens a user moves; the default for an unknown mover.
 * @param {number | null} userId
 */
export function userTrail(userId) {
  return readTrailStyle(userId != null ? chosen.get(userId) : undefined);
}

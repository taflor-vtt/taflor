// @ts-check
import { registries } from "./plugins/registry.js";

/**
 * Dice systems in the browser (SPEC §7.6 `diceSystems`, §8.5): the client's interpreters of a
 * system's rolls. Real rolls come from the server; the pages without one (the dev harness, the
 * sandbox, the website's demo) roll here, through the `standard` system of the bundled plugin
 * `standard` (`NdS±M`, no explosion, no classes). The core has no dice rules of its own
 * (decision D13): without a registered system it rolls standard expressions the way the server
 * does without one (`dice.roll_expression`), and has no initiative.
 *
 * @typedef {Object} DieFace  a face drawn (`host.DieFace`)
 * @property {number} sides
 * @property {number} value
 * @property {boolean} exploded  the die rolls again: the next face belongs to it
 *
 * @typedef {Object} RollResult  `host.RollResult`
 * @property {string} expression
 * @property {DieFace[]} dice
 * @property {number | null} total
 * @property {string[]} classes  system-defined ("fail", "success", "crit", "megacrit", …)
 * @property {{modifier?: number} & Record<string, unknown>} detail
 * @property {Record<string, unknown>} [ext]  the system's own data by its id, JSON
 *   (`host.RollResult.ext`, at most `EXT_MAX_BYTES` encoded)
 *
 * @typedef {Object} InitiativeSpec  `host.InitiativeSpec`
 * @property {string} expression
 * @property {number[]} [tiebreak]
 *
 * @typedef {Object} DiceSystemDef  an entry of the `diceSystems` registry
 * @property {string} [label]
 * @property {(expression: string) => unknown} parse  a plan, or throws on bad input
 * @property {(plan: any, context: Record<string, unknown>, random: () => number) => RollResult} evaluate
 * @property {(record: import("./types.js").TokenSource | null) => InitiativeSpec | null} [initiative]
 */

/**
 * The system the browser rolls with: the `standard` plugin's entry (`<plugin>:<name>`, N1). The
 * game's dice system on the server is the plugin's id, `standard`.
 */
export const DEFAULT_DICE_SYSTEM = "standard:standard";

/** A standard expression the core rolls without a dice system (`dice.STANDARD_ROLL`): `2d6+1`. */
const STANDARD_ROLL = /^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$/;
/** At most this many dice per standard roll (`dice.MAX_STANDARD_DICE`). */
const MAX_STANDARD_DICE = 100;

/**
 * A registered dice system, or null.
 * @param {string} [id]
 * @returns {DiceSystemDef | null}
 */
export function diceSystem(id = DEFAULT_DICE_SYSTEM) {
  const def = registries.registry("diceSystems").get(id);
  return def && typeof def.parse === "function" && typeof def.evaluate === "function" ? def : null;
}

/**
 * Roll `expression` with the browser's dice system, else as the server's core does without one;
 * null when it can't be rolled.
 * @param {string} expression
 * @param {() => number} [random]
 * @returns {RollResult | null}
 */
export function rollExpression(expression, random = Math.random) {
  const system = diceSystem();
  if (!system) return standardRoll(expression, random);
  try {
    return checkedResult(system.evaluate(system.parse(expression), {}, random), expression);
  } catch {
    return null;
  }
}

/**
 * A system's result in the shape the core reads (`RollResult`), or null when it has no dice:
 * faces without a whole value are dropped, missing classes are none, a total that isn't a finite
 * number is null.
 * @param {any} result
 * @param {string} expression
 * @returns {RollResult | null}
 */
function checkedResult(result, expression) {
  if (!result || !Array.isArray(result.dice)) return null;
  const dice = result.dice
    .filter((/** @type {any} */ face) => Number.isInteger(face?.value))
    .map((/** @type {any} */ face) => ({ sides: Number.isInteger(face.sides) ? face.sides : 0, value: face.value, exploded: face.exploded === true }));
  return {
    expression: typeof result.expression === "string" ? result.expression : expression.trim(),
    dice,
    total: typeof result.total === "number" && Number.isFinite(result.total) ? result.total : null,
    classes: Array.isArray(result.classes) ? result.classes.filter((/** @type {unknown} */ name) => typeof name === "string") : [],
    detail: result.detail && typeof result.detail === "object" ? result.detail : {},
    ext: checkedExt(result.ext),
  };
}

/** A roll's `ext` encoded as JSON is at most this many bytes (`dice.EXT_MAX_BYTES`). */
export const EXT_MAX_BYTES = 4096;
/** A roll's `ext` nests at most this deep (`dice.EXT_MAX_DEPTH`). */
const EXT_MAX_DEPTH = 16;
/** The keys of a roll's `ext`: dice system ids (`dice.EXT_KEY`). */
const EXT_KEY = /^[a-z0-9][a-z0-9-]{0,31}(?:\.[a-z0-9][a-z0-9-]{0,31})?$/;

/**
 * A system's `ext` as a JSON copy, or `{}` for what the server's `dice.clean_ext` refuses: not
 * keyed by system ids, not strictly JSON (plain objects, arrays, strings, finite numbers,
 * booleans, null; no undefined, functions, NaN or class instances), nested deeper than
 * `EXT_MAX_DEPTH` or bigger than `EXT_MAX_BYTES` encoded.
 * @param {unknown} ext
 * @returns {Record<string, unknown>}
 */
function checkedExt(ext) {
  if (!isPlainObject(ext)) return {};
  if (!Object.keys(/** @type {object} */ (ext)).every((key) => EXT_KEY.test(key))) return {};
  if (!strictJson(ext, 1)) return {};
  let text;
  try {
    text = JSON.stringify(ext);
  } catch {
    return {};
  }
  if (typeof text !== "string" || new TextEncoder().encode(text).length > EXT_MAX_BYTES) return {};
  return JSON.parse(text);
}

/** @param {unknown} value */
function isPlainObject(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

/**
 * Whether `value` is JSON as the server's `json.dumps(allow_nan=False)` takes it, `depth` levels
 * down.
 * @param {unknown} value
 * @param {number} depth
 * @returns {boolean}
 */
function strictJson(value, depth) {
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (depth > EXT_MAX_DEPTH) return false;
  if (Array.isArray(value)) {
    for (let index = 0; index < value.length; index += 1) {
      if (!(index in value) || !strictJson(value[index], depth + 1)) return false;
    }
    return true;
  }
  if (!isPlainObject(value)) return false;
  return Object.values(/** @type {object} */ (value)).every((child) => strictJson(child, depth + 1));
}

/**
 * How a token's source rolls initiative in the browser: as the dice system says, else as the
 * source's record says (`combat.initiative_spec`), else null (entered by hand).
 * @param {import("./types.js").TokenSource | null} record
 * @returns {InitiativeSpec | null}
 */
export function initiativeSpec(record) {
  const system = diceSystem();
  if (typeof system?.initiative === "function") {
    try {
      const spec = system.initiative(record);
      return spec && typeof spec.expression === "string" ? spec : null;
    } catch {
      // A failing system has no way to roll: initiative is entered by hand.
      return null;
    }
  }
  const own = /** @type {any} */ (record)?.initiative;
  return own && typeof own.expression === "string" ? own : null;
}

/**
 * The roll fields of a `dice.rolled` message for `result`, as `dice.roll_message` writes them.
 * @param {RollResult} result
 */
export function rollFields(result) {
  return {
    roll_string: result.expression,
    modifier: Number(result.detail?.modifier) || 0,
    total: result.total,
    classes: [...result.classes],
    dice: result.dice.map((face) => ({ value: face.value, sides: face.sides, exploded: face.exploded === true })),
    ext: structuredClone(result.ext ?? {}),
  };
}

/**
 * `NdS` and `NdS±M` without exploding, as `dice.roll_expression` rolls them without a system.
 * @param {string} expression
 * @param {() => number} random
 * @returns {RollResult | null}
 */
function standardRoll(expression, random) {
  const match = typeof expression === "string" ? STANDARD_ROLL.exec(expression) : null;
  const count = Number(match?.[1] || 1);
  const sides = Number(match?.[2]);
  if (!match || count < 1 || count > MAX_STANDARD_DICE || sides < 2) return null;
  const modifier = Number(match[4] || 0) * (match[3] === "-" ? -1 : 1);
  const dice = Array.from({ length: count }, () => ({ sides, value: 1 + Math.floor(random() * sides), exploded: false }));
  return {
    expression: expression.trim(),
    dice,
    total: dice.reduce((sum, die) => sum + die.value, 0) + modifier,
    classes: [],
    detail: { modifier },
    ext: {},
  };
}

// @ts-check
import { roll as specRoll } from "./diceSpec.js";
import { registries } from "./plugins/registry.js";

/**
 * Dice systems in the browser (SPEC §7.6 `diceSystems`, §8.5): the client's interpreters of a
 * system's rolls. Real rolls come from the server; the pages without one (the dev harness, the
 * sandbox, the website's demo) roll here: through a system a code plugin registers, else by the
 * declarative spec (`diceSpec.js`, SPEC §8.5), by default the plain one of the bundled system
 * `standard` (`NdS±M` with the spec's suffixes, no classes), as the server's `dice_spec` reads it.
 * Without a spec the core has no initiative.
 *
 * A page names the system it rolls with (an offline config's `dice_system`, `OfflineSync`'s
 * `diceSystem`): a registered entry `<plugin>:<name>`. Until one registers under that id, the
 * page rolls as without it, with `standard:standard` or the spec.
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
 * @property {Record<string, string> | null} [summary]  the line under the total by language, `en`
 *   required (`host.RollResult.summary`): a spec's first labelled class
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
 * The system a page rolls with: `id` once it is registered, else the default one, else null.
 * @param {unknown} id
 * @returns {DiceSystemDef | null}
 */
function rollingSystem(id) {
  const chosen = typeof id === "string" && id && id !== DEFAULT_DICE_SYSTEM ? diceSystem(id) : null;
  return chosen ?? diceSystem();
}

/**
 * Roll `expression` with the page's dice system, else by the declarative `spec` (the plain
 * one by default, as `standard`); null when it can't be rolled.
 * @param {string} expression
 * @param {() => number} [random]
 * @param {Record<string, any>} [spec]
 * @param {string} [systemId]  the page's system (`<plugin>:<name>`); one nobody registered
 *   counts as none
 * @returns {RollResult | null}
 */
export function rollExpression(expression, random = Math.random, spec = {}, systemId = DEFAULT_DICE_SYSTEM) {
  const system = rollingSystem(systemId);
  if (!system) {
    const result = specRoll(spec, expression, random);
    return result && { ...result, ext: {} };
  }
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
    summary: checkedSummary(result.summary),
  };
}

/**
 * A result's `summary` as the server checks it (`dice.clean_summary`): `{lang: text}` with `en`,
 * the texts' whitespace collapsed; anything else is none.
 * @param {unknown} value
 * @returns {Record<string, string> | null}
 */
function checkedSummary(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  /** @type {Record<string, string>} */
  const summary = {};
  for (const [lang, text] of Object.entries(value)) {
    if (!/^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(lang) || typeof text !== "string" || !text.trim()) return null;
    summary[lang] = text.replace(/\s+/g, " ").trim();
  }
  return "en" in summary ? summary : null;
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
 * @param {string} [systemId]  the page's system, as for `rollExpression`
 * @returns {InitiativeSpec | null}
 */
export function initiativeSpec(record, systemId = DEFAULT_DICE_SYSTEM) {
  const system = rollingSystem(systemId);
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
    summary: result.summary ? { ...result.summary } : null,
  };
}

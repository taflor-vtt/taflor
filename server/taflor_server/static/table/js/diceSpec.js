// @ts-check
/**
 * The declarative dice spec in the browser (SPEC §8.5, OD-23): the client's reading of a system
 * plugin's manifest field `dice` (`protocol/schemas/dice/v1.json`), as the server's
 * `dice_spec.SpecSystem` reads it. Both run the vectors of `protocol/conformance/dice/v1.json`.
 *
 * An expression is one dice term and whole-number modifiers: `[N]dS` (`w` as well as `d`), then
 * `!` (a die showing its highest face rolls again and adds, at most `MAX_EXPLOSIONS` times),
 * `khK` or `klK` (keep the K highest or lowest dice, a die counting with its explosions), `>=T`
 * (count the faces at or above T, each exploded face on its own), then `+M` and `-M`. `@<name>`
 * with modifiers rolls the spec's named roll. The spec's `explode` and `success` apply to every
 * roll, its `classes` sort a result by range.
 *
 * @typedef {{expression: string, count: number, sides: number, explode: boolean, keep: "h" | "l" | null, keepCount: number, target: number | null, modifier: number}} SpecPlan
 */

/** At most this many dice per roll (`dice_spec.MAX_DICE`). */
export const MAX_DICE = 100;
/** A die has 2 to this many sides. */
export const MAX_SIDES = 9999;
/** A die that explodes rolls again at most this many times. */
export const MAX_EXPLOSIONS = 10;
/** An expression is at most this long. */
const MAX_EXPRESSION = 200;
/** A target is at most this large. */
const MAX_NUMBER = 9999;

const TERM = /^(\d{1,3})?[dDwW](\d{1,4})(!)?(?:k([hl])(\d{1,3}))?(?:>=(\d{1,4}))?((?:[+-]\d{1,4})*)$/;
const NAMED = /^@([a-z0-9][a-z0-9-]{0,31})((?:[+-]\d{1,4})*)$/;
const MODIFIER = /([+-])(\d{1,4})/g;
const DIGITS_APART = /\d\s+\d/;

/**
 * The plan of `expression` by `spec`. Throws a RangeError for anything the grammar doesn't take.
 * @param {Record<string, any>} spec
 * @param {unknown} expression
 * @returns {SpecPlan}
 */
export function parse(spec, expression) {
  const fail = () => new RangeError(`not a roll: ${JSON.stringify(expression)}`);
  if (typeof expression !== "string" || expression.length > MAX_EXPRESSION) throw fail();
  // Spaces between the parts are fine, inside a number they are not.
  if (DIGITS_APART.test(expression)) throw fail();
  const compact = expression.replace(/\s+/g, "");
  const named = NAMED.exec(compact);
  if (named) {
    const roll = spec?.rolls?.[named[1]];
    const base = roll && typeof roll === "object" ? roll.expression : null;
    if (typeof base !== "string" || base.trimStart().startsWith("@")) throw new RangeError(`no such roll: ${JSON.stringify(named[1])}`);
    const plan = parse(spec, base);
    return { ...plan, expression: expression.trim(), modifier: plan.modifier + modifiers(named[2]) };
  }
  const match = TERM.exec(compact);
  if (!match) throw fail();
  const count = Number(match[1] || 1);
  const sides = Number(match[2]);
  const keep = /** @type {"h" | "l" | undefined} */ (match[4]);
  const keepCount = Number(match[5] || 0);
  let target = match[6] === undefined ? null : Number(match[6]);
  if (count < 1 || count > MAX_DICE || sides < 2 || sides > MAX_SIDES) throw fail();
  if (keep && (keepCount < 1 || keepCount > count)) throw fail();
  if (target === null && Number.isInteger(spec?.success)) target = spec.success;
  if (target !== null && (target < 1 || target > MAX_NUMBER)) throw fail();
  return {
    expression: expression.trim(),
    count,
    sides,
    explode: Boolean(match[3]) || spec?.explode === true,
    keep: keep ?? null,
    keepCount,
    target,
    modifier: modifiers(match[7]),
  };
}

/** @param {string | undefined} text */
function modifiers(text) {
  let total = 0;
  for (const [, sign, number] of (text || "").matchAll(MODIFIER)) total += Number(number) * (sign === "-" ? -1 : 1);
  return total;
}

/**
 * Roll a plan. `random` gives values in [0, 1): a die shows `1 + floor(random() * sides)`.
 * @param {Record<string, any>} spec
 * @param {SpecPlan} plan
 * @param {() => number} random
 * @returns {import("./diceSystems.js").RollResult}
 */
export function evaluate(spec, plan, random) {
  /** @type {{sides: number, value: number, exploded: boolean}[]} */
  const faces = [];
  /** @type {number[][]} */
  const dice = [];
  for (let die = 0; die < plan.count; die += 1) {
    /** @type {number[]} */
    const own = [];
    let value = 1 + Math.floor(random() * plan.sides);
    for (let explosion = 0; explosion <= MAX_EXPLOSIONS; explosion += 1) {
      const again = plan.explode && value === plan.sides && explosion < MAX_EXPLOSIONS;
      own.push(faces.length);
      faces.push({ sides: plan.sides, value, exploded: again });
      if (!again) break;
      value = 1 + Math.floor(random() * plan.sides);
    }
    dice.push(own);
  }
  let kept = dice.map((_own, index) => index);
  /** @type {{modifier: number, dropped?: number[]}} */
  const detail = { modifier: plan.modifier };
  if (plan.keep) {
    const totals = dice.map((own) => own.reduce((sum, index) => sum + faces[index].value, 0));
    // Ties keep the earlier die, in both directions.
    const order = [...kept].sort((a, b) => (plan.keep === "h" ? totals[b] - totals[a] : totals[a] - totals[b]) || a - b);
    const chosen = new Set(order.slice(0, plan.keepCount));
    detail.dropped = kept.filter((die) => !chosen.has(die)).flatMap((die) => dice[die]);
    kept = kept.filter((die) => chosen.has(die));
  }
  const keptFaces = kept.flatMap((die) => dice[die].map((index) => faces[index]));
  const target = plan.target;
  let total = target === null ? keptFaces.reduce((sum, face) => sum + face.value, 0) : keptFaces.filter((face) => face.value >= target).length;
  total += plan.modifier;
  return { expression: plan.expression, dice: faces, total, classes: classes(spec, total), detail, summary: summary(spec, total) };
}

/**
 * The label of the first of the spec's classes whose range holds `total` and that has one, as a
 * copy, or null: the line under the total (the declarative `dice.summary`, `dice_spec.summary`).
 * @param {Record<string, any>} spec
 * @param {number} total
 * @returns {Record<string, string> | null}
 */
export function summary(spec, total) {
  for (const entry of holding(spec, total)) {
    const label = entry.label;
    if (label && typeof label === "object" && !Array.isArray(label) && Object.keys(label).length) return texts(label);
  }
  return null;
}

/**
 * A class label as a roll's summary: its texts that are not blank, under language tags, or null
 * without an English one (as `dice_spec._texts`; the manifest's schema refuses blank texts).
 * @param {Record<string, unknown>} label
 * @returns {Record<string, string> | null}
 */
function texts(label) {
  /** @type {Record<string, string>} */
  const kept = {};
  for (const [lang, text] of Object.entries(label)) {
    if (/^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(lang) && typeof text === "string" && text.trim()) kept[lang] = text;
  }
  return typeof kept.en === "string" ? kept : null;
}

/**
 * The names of the spec's classes whose range holds `total`, in the spec's order.
 * @param {Record<string, any>} spec
 * @param {number} total
 * @returns {string[]}
 */
export function classes(spec, total) {
  return holding(spec, total).map((entry) => entry.name);
}

/**
 * The spec's classes (with a name) whose range holds `total`, in the spec's order.
 * @param {Record<string, any>} spec
 * @param {number} total
 * @returns {Record<string, any>[]}
 */
function holding(spec, total) {
  const found = [];
  for (const entry of Array.isArray(spec?.classes) ? spec.classes : []) {
    const bounds = entry?.total;
    if (!bounds || typeof bounds !== "object" || typeof entry.name !== "string") continue;
    if (Number.isInteger(bounds.min) && total < bounds.min) continue;
    if (Number.isInteger(bounds.max) && total > bounds.max) continue;
    found.push(entry);
  }
  return found;
}

/**
 * Roll `expression` by `spec`, or null when it can't be rolled.
 * @param {Record<string, any>} spec
 * @param {string} expression
 * @param {() => number} [random]
 */
export function roll(spec, expression, random = Math.random) {
  try {
    return evaluate(spec, parse(spec, expression), random);
  } catch {
    return null;
  }
}

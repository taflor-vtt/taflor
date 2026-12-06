// @ts-check
/**
 * The `standard` dice system in the browser (SPEC §7.16 row 7, §8.5): what the server's core
 * rolls without a dice system (`dice.roll_expression`), for the pages that roll in the browser
 * (the dev harness, the sandbox, the website's demo). `NdS` and `NdS±M`: at most 100 dice of at
 * least 2 sides, summed, nothing explodes, no classes. Initiative is entered by hand unless a
 * source's record names its own (`InitiativeSpec`).
 */

/** `2d6+1`, `d20`, `3W6-2` (`dice.STANDARD_ROLL`). */
const EXPRESSION = /^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$/;
/** At most this many dice per roll (`dice.MAX_STANDARD_DICE`). */
export const MAX_DICE = 100;

/**
 * @typedef {{expression: string, count: number, sides: number, modifier: number}} StandardPlan
 */

/**
 * @param {string} expression
 * @returns {StandardPlan}  throws a RangeError when it is no standard roll
 */
export function parse(expression) {
  const match = typeof expression === "string" ? EXPRESSION.exec(expression) : null;
  const count = Number(match?.[1] || 1);
  const sides = Number(match?.[2]);
  if (!match || count < 1 || count > MAX_DICE || sides < 2) throw new RangeError(`not a standard roll: ${JSON.stringify(expression)}`);
  const modifier = Number(match[4] || 0) * (match[3] === "-" ? -1 : 1);
  return { expression: expression.trim(), count, sides, modifier };
}

/**
 * Roll a plan: one face per die, the sum plus the modifier.
 * @param {StandardPlan} plan
 * @param {Record<string, unknown>} _context
 * @param {() => number} random  values in [0, 1)
 */
export function evaluate(plan, _context, random) {
  const dice = Array.from({ length: plan.count }, () => ({ sides: plan.sides, value: 1 + Math.floor(random() * plan.sides), exploded: false }));
  return {
    expression: plan.expression,
    dice,
    total: dice.reduce((sum, die) => sum + die.value, 0) + plan.modifier,
    classes: [],
    detail: { modifier: plan.modifier },
  };
}

/**
 * How a source rolls initiative: as its record says, else by hand (null).
 * @param {any} record
 * @returns {{expression: string, tiebreak?: number[]} | null}
 */
export function initiative(record) {
  const own = record?.initiative;
  return own && typeof own.expression === "string" ? own : null;
}

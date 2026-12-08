// @ts-check
import { frozenCopy, hooks } from "./plugins/hooks.js";

/**
 * A dice roll as the tray, its result card and the dice log show it: the `RollResult` of the
 * dice system as sent (SPEC §8.5), with no rules of its own (decision D13). A die is the faces
 * it threw: a face the system marks `exploded` continues into the next one. The roll's class
 * comes with its `classes`; a die's own class (its chip) only from a `dice.classify` provider,
 * the system's plugin, and is "plain" without one; a `dice.summary` provider adds a line of text
 * under the total. Both get the roll's `ext`, the system's own data. Rolls made in the browser (the sandbox,
 * offline initiative, the dev harness) come from a dice system too (`diceSystems.js`).
 */

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").RolledDie} RolledDie */
/** @typedef {"fail" | "success" | "crit" | "megacrit"} DieClass */
/** @typedef {DieClass | "plain"} DieKind  "plain": no class the tray and the log mark */

/** The classes the tray and the log mark, the best first. */
/** @type {DieClass[]} */
const RANKS = ["megacrit", "crit", "success", "fail"];

/**
 * The dice of a payload, each with the chain of faces it threw (adding up to its value).
 * Faces are grouped as sent: a face marked `exploded` and the faces after it, up to the first
 * one that did not explode, are one die. A stored log entry from before the faces were sent
 * that names a die's `chain` keeps it when the chain adds up to its value.
 * @param {Pick<DiceRoll, "dice">} roll
 * @returns {RolledDie[]}
 */
export function rolledDice(roll) {
  const faces = Array.isArray(roll.dice) ? roll.dice : [];
  /** @type {RolledDie[]} */
  const dice = [];
  /** @type {number[]} */
  let chain = [];
  /** @type {number | undefined} */
  let sides;
  const close = () => {
    if (chain.length) dice.push({ value: chain.reduce((sum, face) => sum + face, 0), chain, ...(sides ? { sides } : {}) });
    chain = [];
    sides = undefined;
  };
  for (const face of /** @type {any[]} */ (faces)) {
    const value = Number(face?.value);
    if (!Number.isInteger(value)) continue;
    const stored = storedChain(face, value);
    if (stored) {
      close();
      dice.push({ value, chain: stored });
      continue;
    }
    if (!chain.length && Number.isInteger(face.sides) && face.sides >= 1) sides = face.sides;
    chain.push(value);
    if (face.exploded !== true) close();
  }
  close();
  return dice;
}

/**
 * The dice of a roll in the order the tray's card and the dice log show them: highest first, as
 * PhaseSix's table showed them (its rolls came sorted from `apps.characters.dice`). Each run of
 * dice with the same sides, a term of the roll ("3d6" in "3d6+1d20"), is sorted on its own, so the
 * terms keep their order. An exploded die moves as a whole, by its sum. Equal values keep the
 * order they were thrown in. A new list: the 3D dice keep the order of the throw.
 * @param {RolledDie[]} dice  `rolledDice(roll)`
 * @returns {RolledDie[]}
 */
export function sortedDice(dice) {
  /** @type {RolledDie[]} */
  const sorted = [];
  /** @type {RolledDie[]} */
  let run = [];
  const close = () => {
    sorted.push(...run.sort((a, b) => b.value - a.value));
    run = [];
  };
  for (const die of dice) {
    if (run.length && run[0].sides !== die.sides) close();
    run.push(die);
  }
  close();
  return sorted;
}

/**
 * The chain a stored die names (`{value, chain}`), when it adds up to its value and has more
 * than one face; else null.
 * @param {any} face
 * @param {number} value
 * @returns {number[] | null}
 */
function storedChain(face, value) {
  if (!Array.isArray(face.chain) || face.chain.length < 2) return null;
  /** @type {number[]} */
  const chain = face.chain.map(Number);
  const valid = chain.every((one) => Number.isInteger(one)) && chain.reduce((sum, one) => sum + one, 0) === value;
  return valid ? chain : null;
}

/**
 * The classes of one die from the system's `dice.classify` provider (SPEC §7.10.2), for its
 * chip; none without a provider. The roll's own class is its `classes`. The provider gets frozen
 * copies of the die and the roll: it adds classes, it never changes a total or a roll.
 * @param {RolledDie} die
 * @param {DiceRoll | Record<string, any>} roll
 * @returns {string[]}
 */
export function dieClasses(die, roll) {
  const classify = classifier();
  return classify ? classify(die, frozenCopy(roll)) : [];
}

/**
 * How each die is marked: the best of its classes (`dieClasses`), "plain" with none of them.
 * @param {DiceRoll | Record<string, any>} roll
 * @param {RolledDie[]} dice  `rolledDice(roll)`
 * @returns {DieKind[]}
 */
export function diceKinds(roll, dice) {
  const classify = classifier();
  if (!classify) return dice.map(() => "plain");
  // One frozen copy of the roll for all its dice.
  const frozen = frozenCopy(roll);
  return dice.map((die) => rankOf(classify(die, frozen)));
}

/**
 * The `dice.classify` provider as `(die, frozen roll) → class names`, or null without one. Only
 * the strings of a list it returns count; one that throws gives none (and is reported).
 * @returns {((die: RolledDie, roll: unknown) => string[]) | null}
 */
function classifier() {
  if (typeof hooks.provider("dice.classify") !== "function") return null;
  return (die, roll) => {
    const classes = hooks.callProvider("dice.classify", [], frozenCopy(die), roll);
    return Array.isArray(classes) ? classes.filter((name) => typeof name === "string") : [];
  };
}

/** The longest summary line the tray and the log show, in characters. */
export const SUMMARY_MAX = 200;

/**
 * The line about a roll under its total: the system's `dice.summary` provider's (SPEC §7.10.2),
 * asked when the roll is shown, so each reader gets their own language. Without a provider, or
 * when it has nothing to say or throws, the roll's own `summary` (a declarative spec's first
 * labelled class, SPEC §8.5) in the page's language, else its base language, else English. Null
 * when neither has a line. Plain text: the caller sets it as `textContent`. Longer lines are cut
 * to `SUMMARY_MAX` characters.
 * @param {DiceRoll | Record<string, any>} roll
 * @returns {string | null}
 */
export function rollSummary(roll) {
  const own = typeof hooks.provider("dice.summary") === "function" ? hooks.callProvider("dice.summary", null, frozenCopy(roll)) : null;
  const text = typeof own === "string" && own.trim() ? own : localized(roll?.summary);
  if (typeof text !== "string") return null;
  const line = text.replace(/\s+/g, " ").trim();
  if (!line) return null;
  const chars = [...line];
  return chars.length > SUMMARY_MAX ? `${chars.slice(0, SUMMARY_MAX - 1).join("").trimEnd()}…` : line;
}

/**
 * A `{lang: text}` in the page's language, else its base language, else English; null for
 * anything else.
 * @param {unknown} texts
 * @returns {string | null}
 */
function localized(texts) {
  if (!texts || typeof texts !== "object" || Array.isArray(texts)) return null;
  const byLang = /** @type {Record<string, unknown>} */ (texts);
  const lang = globalThis.document?.documentElement?.lang || "en";
  for (const key of [lang, lang.split("-")[0], "en"]) {
    if (typeof byLang[key] === "string") return /** @type {string} */ (byLang[key]);
  }
  return null;
}

/**
 * The roll's class for its card and its log row: the best of its `classes`, "plain" when they
 * name none of the marked ones (or there are none).
 * @param {{classes?: unknown}} roll
 * @returns {DieKind}
 */
export function rollRank(roll) {
  return rankOf(Array.isArray(roll?.classes) ? roll.classes : []);
}

/** @param {unknown[]} classes */
function rankOf(classes) {
  return RANKS.find((name) => classes.includes(name)) || "plain";
}

/**
 * A roll's dice as the dice log writes them: one number per die, an exploded die as its sum
 * ("8", not "6 + 2"), marked like the result card's chips, in the card's order (`sortedDice`).
 * `chain` keeps the single throws of an exploded die ("6 + 2") for its tooltip, empty for a die
 * that did not explode.
 * @param {Pick<DiceRoll, "dice"> & Record<string, any>} roll  a `dice.rolled` or a dice log entry
 * @returns {{text: string, kind: DieKind, chain: string}[]}
 */
export function logDice(roll) {
  const dice = sortedDice(rolledDice(roll));
  const kinds = diceKinds(roll, dice);
  return dice.map((die, index) => ({
    text: String(die.value),
    kind: kinds[index],
    chain: die.chain.length > 1 ? die.chain.join(" + ") : "",
  }));
}

/**
 * The running sum of a chain for the badge: "6 + …" while it explodes, "6 + 5 = 11" at the end
 * ("9" for a single die above 6).
 * @param {number[]} faces  the faces landed so far
 * @param {boolean} done  the chain is complete
 */
export function chainText(faces, done) {
  const sum = faces.reduce((total, face) => total + face, 0);
  if (done && faces.length === 1) return String(sum);
  return done ? `${faces.join(" + ")} = ${sum}` : `${faces.join(" + ")} + …`;
}

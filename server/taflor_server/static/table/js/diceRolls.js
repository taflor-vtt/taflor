// @ts-check
import { parse as specParse } from "./diceSpec.js";

/**
 * The logic of the dice log's roll field (DiceRoller.js, SPEC §8.5): reading what the user typed,
 * checking it the way the server reads rolls, the game's named rolls and the user's last rolls.
 * No DOM here, so tests can call it.
 *
 * @typedef {{roller: boolean, manualRolls: "none" | "initiative" | "all", game: string,
 *   notation: "spec" | "standard" | "host", spec?: Record<string, any>}} DiceConfig  the page
 *   config's `host.dice` (since 0.12.0)
 * @typedef {{expression: string, label: string}} TypedRoll
 */

/** An expression is at most this long (`roll.json`). */
export const MAX_EXPRESSION = 200;
/** A label is at most this long (`roll.json`): a longer one is cut. */
export const MAX_LABEL = 200;
/** The last rolls kept per game. */
export const RECENT_MAX = 10;
const RECENT_KEY = "table:dice-rolls:";

/** The core's own rolls without a dice system (`dice.STANDARD_ROLL`). */
const STANDARD_ROLL = /^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$/;
/** At most this many dice in one of the core's rolls (`dice.MAX_STANDARD_DICE`). */
const MAX_STANDARD_DICE = 100;

/**
 * The page config's `host.dice`, cleaned; null without one (no dice at this table, a viewer).
 * @param {unknown} value
 * @returns {DiceConfig | null}
 */
export function readDiceConfig(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const dice = /** @type {Record<string, any>} */ (value);
  const manual = ["none", "initiative", "all"].includes(dice.manualRolls) ? dice.manualRolls : "none";
  const notation = ["spec", "standard", "host"].includes(dice.notation) ? dice.notation : "host";
  const spec = dice.spec && typeof dice.spec === "object" && !Array.isArray(dice.spec) ? dice.spec : {};
  return {
    roller: dice.roller === true,
    manualRolls: manual,
    game: typeof dice.game === "string" ? dice.game : "",
    notation,
    ...(notation === "spec" ? { spec } : {}),
  };
}

/**
 * Split what was typed into the roll and its label: "2d6+1 Go aggro" is `2d6+1` labelled
 * "Go aggro". The roll is the first word and every word after it that goes on with it: one that
 * starts with `+`, `-`, `k`h/l, `>=` or `!`, or a number after a `+`, `-` or `>=` ("2d6 + 1",
 * "4d6 kh3"). The rest is the label, cut to MAX_LABEL.
 * @param {string} text
 * @returns {TypedRoll}
 */
export function splitRoll(text) {
  const words = String(text ?? "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return { expression: "", label: "" };
  const roll = [words[0]];
  let index = 1;
  for (; index < words.length; index++) {
    const word = words[index];
    const after = roll[roll.length - 1];
    const goesOn = /^([+-]|k[hl]\d|>=|!)/i.test(word) || (/([+-]|>=)$/.test(after) && /^\d+$/.test(word));
    if (!goesOn) break;
    roll.push(word);
  }
  return { expression: roll.join(" "), label: words.slice(index).join(" ").slice(0, MAX_LABEL) };
}

/**
 * Whether the server will read `expression`, as far as the browser can tell: by the game's
 * declarative spec, by the core's `NdS±M`, or (a host's own dice system) true, since only the
 * server knows.
 * @param {string} expression
 * @param {DiceConfig} dice
 */
export function canRoll(expression, dice) {
  if (!expression || expression.length > MAX_EXPRESSION) return false;
  if (dice.notation === "host") return true;
  if (dice.notation === "standard") {
    const match = STANDARD_ROLL.exec(expression);
    if (!match) return false;
    const count = Number(match[1] || 1);
    return count >= 1 && count <= MAX_STANDARD_DICE && Number(match[2]) >= 2;
  }
  try {
    specParse(dice.spec ?? {}, expression);
    return true;
  } catch {
    return false;
  }
}

/**
 * The game's named rolls as buttons: `@name` with the label in `lang` (else English, else the
 * name), in the spec's order. Only with a declarative spec.
 * @param {DiceConfig} dice
 * @param {string} lang
 * @returns {{name: string, label: string, expression: string}[]}
 */
export function namedRolls(dice, lang) {
  if (dice.notation !== "spec") return [];
  const rolls = dice.spec?.rolls;
  if (!rolls || typeof rolls !== "object") return [];
  return Object.entries(rolls)
    .filter(([name, roll]) => /^[a-z0-9][a-z0-9-]{0,31}$/.test(name) && roll && typeof roll.expression === "string")
    .map(([name, roll]) => ({ name, label: localized(roll.label, lang) || name, expression: `@${name}` }));
}

/**
 * A localized text's words in `lang`, else in English, else "".
 * @param {unknown} label
 * @param {string} lang
 */
function localized(label, lang) {
  if (!label || typeof label !== "object") return "";
  const texts = /** @type {Record<string, unknown>} */ (label);
  const base = lang.split("-")[0];
  for (const key of [lang, base, "en"]) if (typeof texts[key] === "string" && String(texts[key]).trim()) return String(texts[key]).trim();
  return "";
}

/**
 * The user's last rolls in this game, newest first, from the browser (`localStorage`).
 * @param {string} game
 * @param {Storage | null} [storage]
 * @returns {TypedRoll[]}
 */
export function recentRolls(game, storage = defaultStorage()) {
  if (!game || !storage) return [];
  try {
    const stored = JSON.parse(storage.getItem(RECENT_KEY + game) || "[]");
    if (!Array.isArray(stored)) return [];
    return stored
      .filter((entry) => entry && typeof entry.expression === "string" && entry.expression && entry.expression.length <= MAX_EXPRESSION)
      .map((entry) => ({ expression: entry.expression, label: typeof entry.label === "string" ? entry.label.slice(0, MAX_LABEL) : "" }))
      .slice(0, RECENT_MAX);
  } catch {
    return [];
  }
}

/**
 * Keep a roll as the newest of the game's last rolls: the same roll with the same label moves to
 * the top, the oldest beyond RECENT_MAX go. Returns the new list.
 * @param {string} game
 * @param {TypedRoll} roll
 * @param {Storage | null} [storage]
 * @returns {TypedRoll[]}
 */
export function rememberRoll(game, roll, storage = defaultStorage()) {
  const same = (/** @type {TypedRoll} */ other) => other.expression === roll.expression && other.label === roll.label;
  const list = [roll, ...recentRolls(game, storage).filter((other) => !same(other))].slice(0, RECENT_MAX);
  if (game && storage) {
    try {
      storage.setItem(RECENT_KEY + game, JSON.stringify(list));
    } catch {
      // A full or blocked storage keeps the list for this page only.
    }
  }
  return list;
}

/** The browser's `localStorage`, or null where there is none or it is blocked. */
function defaultStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

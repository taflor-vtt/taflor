// @ts-check
import { shortName } from "./plugins/ids.js";
import { perBatch } from "./batch.js";
import { effectEnabled } from "./effectSettings.js";
import { registries } from "./plugins/registry.js";

/**
 * Effects for dice events: the `effects` map of a `dice.rolled` payload names one effect per
 * event (`one`, `six`, `explode`, `crit`, `megacrit`), chosen by the roller. Effects are DOM
 * animations in the dice layer plus a glow on the 3D die.
 *
 * The effects are the `diceEffects` registry's (SPEC §7.6): the bundled plugin `dice-effects`
 * registers them with their groups (`dice-<group>`, labels `dice.effectGroup.*`). This module is
 * the core's part: the events and their colours (decision D13), and `playDiceEffect`, which plays
 * a registered effect; "none" and an unknown name play nothing. The server accepts the same
 * names (`dice.EFFECTS`, from the plugin's manifest).
 *
 * With `prefers-reduced-motion`, the local "reduce effects" setting or the dice switch of the
 * Performance tab (effectSettings.js), moving effects (all but glow) fall back to a still glow;
 * the seafaring ones show a still picture of themselves instead (foam, smoke, coins).
 * Every effect is over within about 1.5 s and adds at most a few dozen small elements that
 * only animate transform and opacity.
 *
 * The events follow what the dice system sends, with no rule of the core (D13; DiceTray
 * `_landed`): `one` a die's first face is a 1, `six` a face exploded (the key a d6's 6 had, kept
 * for the stored preferences), `explode` its extra die, `crit` and `megacrit` the roll's `classes`.
 * @typedef {"one" | "six" | "explode" | "crit" | "megacrit"} DiceEvent
 *
 * @typedef {Object} EffectContext
 * @property {DiceEvent} event
 * @property {HTMLElement} layer  the dice layer (positioned like the table root)
 * @property {HTMLElement} shakeTarget  element a shake moves
 * @property {number} x  die centre in layer coordinates
 * @property {number} y
 * @property {number} size  die size in px
 * @property {string} color  colour of the event: its own, or the roller's colour shaded for it
 * @property {boolean} tinted  the colour is the roller's (effects with colours of their own follow it)
 * @property {boolean} reduced  effects are reduced
 * @property {(intensity: number, ms: number) => void} glowDie  light up the 3D die
 *
 * @typedef {(context: EffectContext) => void} DiceEffect
 *
 * @typedef {Object} DiceEffectDef  an entry of the `diceEffects` registry
 * @property {string} [label]  its label key, `dice.effect.<name>` by default
 * @property {string} [group]  the effect pickers' group (R-3), `dice-<group>`
 * @property {DiceEffect} play  plays the effect once, within about 1.5 s
 */

/** Fallback colours; table.css can override them with `--dice-<event>` on the dice layer. */
const EVENT_COLORS = {
  one: "#e5484d",
  six: "#f2c14e",
  explode: "#ff9f43",
  crit: "#46c97a",
  megacrit: "#b07cff",
};

/** The `diceEffects` registry (SPEC §7.6); it has no default, so an unknown id plays nothing. */
const EFFECTS = /** @type {import("./plugins/registry.js").Registry<DiceEffectDef>} */ (registries.registry("diceEffects"));

/** Names of the effects: "none", then the registered ones in the order they came. */
export function diceEffectNames() {
  return ["none", ...EFFECTS.ids()];
}

/**
 * The effect pickers' groups in their order, each with its label key and its effects in their
 * order; effects without a known group come last, under the group `null`. "none" is in none.
 * @returns {{group: string | null, label: string | null, names: string[]}[]}
 */
export function diceEffectGroups() {
  return EFFECTS.grouped(registries.groups).map(({ group, entries }) => ({
    group,
    label: group === null ? null : registries.groups.get(group)?.label ?? null,
    names: entries.map((entry) => entry.id),
  }));
}

/**
 * An effect's label key (`dice.effect.<name>` for the bundled ones and "none").
 * @param {string} name
 */
export function diceEffectLabel(name) {
  return EFFECTS.get(name)?.label || `dice.effect.${shortName(name)}`;
}

/**
 * An effect's name as the pickers show it: its label in its owner's labels (`Registry.label`),
 * else the core's `dice.effect.<name>`, else the name.
 * @param {string} name
 */
export function diceEffectText(name) {
  return EFFECTS.label(name, `dice.effect.${shortName(name)}`);
}

/**
 * Call `handler` once after effects or groups were registered or dropped (a plugin activates or
 * stops after the pickers are built); several changes at a time give one call.
 * @param {() => void} handler
 * @returns {() => void}  stops listening
 */
export function onDiceEffectsChange(handler) {
  const changed = perBatch(handler);
  const offEffects = EFFECTS.on("change", changed);
  const offGroups = registries.groups.on("change", changed);
  return () => {
    offEffects();
    offGroups();
  };
}

/**
 * The colour of an event, from the layer's CSS or the fallback.
 * @param {HTMLElement} layer
 * @param {DiceEvent} event
 */
function eventColor(layer, event) {
  return getComputedStyle(layer).getPropertyValue(`--dice-${event}`).trim() || EVENT_COLORS[event];
}

/** How each event shades the roller's colour: towards black (negative) or white. */
const EVENT_SHADES = { one: -0.35, six: 0, explode: 0.12, crit: 0.28, megacrit: 0.42 };

/** @type {CanvasRenderingContext2D | null | undefined} */
let colorParser;

/**
 * A CSS colour (hex, `hsl()`, …) as `[r, g, b]`, or null when it is no colour.
 * @param {string} color
 * @returns {[number, number, number] | null}
 */
function rgb(color) {
  if (colorParser === undefined) colorParser = document.createElement("canvas").getContext("2d");
  if (!colorParser) return null;
  // The canvas reads any CSS colour and gives an opaque one back as #rrggbb.
  colorParser.fillStyle = "#010203";
  colorParser.fillStyle = color;
  const value = String(colorParser.fillStyle);
  if (!/^#[0-9a-f]{6}$/i.test(value) || (value === "#010203" && color.toLowerCase() !== "#010203")) return null;
  const number = parseInt(value.slice(1), 16);
  return [(number >> 16) & 255, (number >> 8) & 255, number & 255];
}

/**
 * `base` mixed towards white (`amount` > 0) or black (< 0), as #rrggbb.
 * @param {string} base
 * @param {number} amount  -1…1
 */
function mixColor(base, amount) {
  const channels = rgb(base);
  if (!channels) return base;
  const target = amount > 0 ? 255 : 0;
  const share = Math.abs(amount);
  return `#${channels.map((channel) => Math.round(channel + (target - channel) * share).toString(16).padStart(2, "0")).join("")}`;
}

/**
 * The colour of an event in the roller's colour: darker for a 1, brighter for criticals, so
 * the events stay apart.
 * @param {string} base
 * @param {DiceEvent} event
 */
export function tintColor(base, event) {
  return mixColor(base, EVENT_SHADES[event] ?? 0);
}

/**
 * Play an effect; unknown names do nothing. `tint`: the roller's colour, which the effect uses
 * (shaded for the event) instead of the event's own colour.
 * @param {string | undefined} name
 * @param {Omit<EffectContext, "color" | "reduced" | "tinted"> & {tint?: string | null}} context
 */
export function playDiceEffect(name, { tint, ...context }) {
  const effect = name && name !== "none" ? EFFECTS.get(name)?.play : null;
  if (typeof effect !== "function") return;
  // Effects write the colour into SVG markup, and the event's colour comes from CSS, which a skin
  // may set (`--dice-<event>`): only a parsed #rrggbb reaches them, never the raw text.
  const raw = tint ? tintColor(tint, context.event) : eventColor(context.layer, context.event);
  const color = hexColor(raw) ?? EVENT_COLORS[context.event] ?? EVENT_COLORS.six;
  effect({ ...context, color, tinted: !!tint, reduced: !effectEnabled("dice") });
}

/**
 * A CSS colour as #rrggbb, or null when it is no colour.
 * @param {string} color
 */
export function hexColor(color) {
  const channels = typeof color === "string" ? rgb(color) : null;
  return channels && `#${channels.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

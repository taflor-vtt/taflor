// @ts-check
import { rollExpression, rollFields } from "../diceSystems.js";
import { diceEffectNames, onDiceEffectsChange } from "../DiceEffects.js";
import { setReduceEffects } from "../effectSettings.js";
import { DEFAULT_SKIN, diceSkinNames, onDiceSkinsChange } from "../diceSkins.js";
import { demoLink } from "./demoObjects.js";

/** @typedef {import("../types.js").DiceRoll} DiceRoll */

/**
 * Fake `dice.rolled` messages for the dev harness: big pools, long chains, megacrits, both skins
 * and every effect. `window.fakeRoll(options)` is there for scripted checks too.
 */

let rollId = 0;
/** Sir Aldric, the harness's player character: rolls land on his token. */
const ALDRIC = /** @type {import("../types.js").SourceRef} */ (demoLink("character", 11).source);

/**
 * A fake roll as a dice system sends it: `dice` lists each die's faces, an exploded die's chain
 * (`[6, 5]`), all of `sides` sides, and `classes` classes the roll; without `dice` the browser's
 * dice system rolls `count`d6 (`standard`: no explosion, no classes).
 * @param {{count?: number, dice?: number[][], sides?: number, classes?: string[], skin?: string,
 *   effects?: Record<string, string>, effect_tint?: "event" | "player", player_color?: string | null,
 *   actor?: import("../types.js").SourceRef | null, foe_token_id?: string | null, header?: string,
 *   modifier?: number}} [options]
 * @returns {DiceRoll | null}
 */
function fakeRoll(options = {}) {
  const modifier = options.modifier || 0;
  const sides = options.sides || 6;
  const signed = modifier ? (modifier > 0 ? `+${modifier}` : String(modifier)) : "";
  const result = options.dice
    ? {
        expression: `${options.dice.length}d${sides}${signed}`,
        dice: options.dice.flatMap((chain) => chain.map((value, index) => ({ value, sides, exploded: index < chain.length - 1 }))),
        total: options.dice.flat().reduce((sum, value) => sum + value, 0) + modifier,
        classes: options.classes || [],
        detail: { modifier },
      }
    : rollExpression(`${options.count || 6}d6${signed}`);
  if (!result) return null;
  /** @type {DiceRoll} */
  const roll = {
    type: "dice.rolled",
    roll_id: ++rollId,
    at: Date.now(),
    by_user_id: 2,
    roller: null,
    pet: null,
    actor: options.actor === undefined ? ALDRIC : options.actor,
    foe_token_id: options.foe_token_id ?? null,
    header: options.header || "Perception",
    description: "",
    ...rollFields(result),
    skin: options.skin || skinSelect.value,
    effects: options.effects || effectsFromPanel(),
    effect_tint: options.effect_tint || /** @type {"event" | "player"} */ (tintSelect.value),
    player_color: options.player_color !== undefined ? options.player_color : colorSelect.value === "auto" ? null : colorSelect.value,
  };
  // dev.js sets `window.sync` once its plugins have started, after this module ran.
  /** @type {any} */ (window).sync.emit("message", roll);
  return roll;
}

const params = new URLSearchParams(window.location.search);
const panel = document.createElement("div");
panel.className = "dice-dev";
panel.hidden = params.get("panel") === "0";

const skinSelect = select(diceSkinNames(), DEFAULT_SKIN);
// The skins come with the dice-skins plugin, which dev.js starts after the table: light stays
// the default until a skin is picked.
let skinPicked = false;
skinSelect.addEventListener("change", () => (skinPicked = true));
onDiceSkinsChange(() => {
  const value = skinPicked ? skinSelect.value : DEFAULT_SKIN;
  skinSelect.replaceChildren(...diceSkinNames().map((name) => new Option(name, name, false, name === value)));
});
/** The effect each event starts with. */
const EFFECT_DEFAULTS = { one: "dice-effects:shake", six: "dice-effects:glow", explode: "dice-effects:burst", crit: "dice-effects:glow", megacrit: "dice-effects:flash" };
const effectSelects = Object.fromEntries(Object.entries(EFFECT_DEFAULTS).map(([event, effect]) => [event, select(diceEffectNames(), effect)]));
// The effects come with the dice-effects plugin, which dev.js starts after the table: an event
// keeps its default until an effect is picked for it.
for (const [event, effectSelect] of Object.entries(effectSelects)) {
  effectSelect.addEventListener("change", () => (effectSelect.dataset.picked = "1"));
  onDiceEffectsChange(() => {
    const value = effectSelect.dataset.picked ? effectSelect.value : EFFECT_DEFAULTS[/** @type {keyof EFFECT_DEFAULTS} */ (event)];
    effectSelect.replaceChildren(...diceEffectNames().map((name) => new Option(name, name, false, name === value)));
  });
}
const anchorSelect = select(["Sir Aldric (token)", "no token"]);
// The roller's effect colour: the events' own or theirs (chosen, or automatic from the user id).
const tintSelect = select(["event", "player"]);
const colorSelect = select(["auto", "#4fb3ff", "#ff6fcf", "#4cd964", "#feca57"]);

function effectsFromPanel() {
  return Object.fromEntries(Object.entries(effectSelects).map(([event, element]) => [event, element.value]));
}

const anchor = () => ({ actor: anchorSelect.value === "no token" ? null : ALDRIC });

panel.append(
  label("Skin", skinSelect),
  ...Object.entries(effectSelects).map(([event, element]) => label(`Effect: ${event}`, element)),
  label("Anchor", anchorSelect),
  label("Effect colour", tintSelect),
  label("Player colour", colorSelect),
  button("6 dice", () => fakeRoll({ count: 6, ...anchor() })),
  button("36 dice", () => fakeRoll({ count: 36, ...anchor() })),
  // What a system with exploding dice and classes sends (PhaseSix: a 6 explodes, 11 is a crit).
  button("Chain 6 + 5 (crit)", () => fakeRoll({ dice: [[6, 5], [4], [2]], classes: ["crit"], ...anchor() })),
  button("Chain 6 + 6 + 5 (megacrit)", () => fakeRoll({ dice: [[6, 6, 5], [5], [3]], classes: ["megacrit"], ...anchor() })),
  button("Long chain 6×4 + 3", () => fakeRoll({ dice: [[6, 6, 6, 6, 3], [1]], ...anchor() })),
  // Dice of other sides: faces above 6 land blank on the tray's d6, the badge names them.
  button("d10 pool (10 + 4, 9)", () => fakeRoll({ dice: [[10, 4], [9]], sides: 10, header: "2d10", ...anchor() })),
  button("d20 (crit)", () => fakeRoll({ dice: [[20]], sides: 20, classes: ["crit"], header: "Attack", ...anchor() })),
  button("Ones (fail)", () => fakeRoll({ dice: [[1], [1], [2]], classes: ["fail"], ...anchor() })),
  button("Two rolls at once", () => {
    fakeRoll({ count: 4, ...anchor() });
    fakeRoll({ count: 5, header: "Stealth", actor: null, skin: skinSelect.value === DEFAULT_SKIN ? "dice-skins:dark" : DEFAULT_SKIN });
  }),
  label("Reduce effects", checkbox((checked) => setReduceEffects(checked))),
);
document.body.append(panel);
const toggle = button("Dice", () => (panel.hidden = !panel.hidden));
toggle.className = "dice-dev__toggle";
toggle.hidden = params.get("panel") === "0";
document.body.append(toggle);
Object.assign(window, { fakeRoll });

/**
 * @param {string[]} options
 * @param {string} [selected]
 */
function select(options, selected) {
  const element = document.createElement("select");
  for (const option of options) element.append(new Option(option, option, false, option === selected));
  return element;
}

/**
 * @param {string} text
 * @param {HTMLElement} control
 */
function label(text, control) {
  const element = document.createElement("label");
  element.append(`${text} `, control);
  return element;
}

/**
 * @param {string} text
 * @param {() => void} onClick
 */
function button(text, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  element.addEventListener("click", onClick);
  return element;
}

/** @param {(checked: boolean) => void} onChange */
function checkbox(onChange) {
  const element = document.createElement("input");
  element.type = "checkbox";
  element.addEventListener("change", () => onChange(element.checked));
  return element;
}

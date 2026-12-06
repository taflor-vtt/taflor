// The dice effects: the core plays any effect of the `diceEffects` registry for a roll's events
// and nothing for "none" or an unknown name; the bundled plugin dice-effects brings 16 effects in
// four groups, sea-pack the three seafaring ones under its prefix (D18). The pickers list the same
// effects in the same groups as before the effects became plugins.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
/** What the layer's CSS gives `--dice-<event>` (a skin may set it). */
let cssColor = "";
globalThis.getComputedStyle = /** @type {any} */ (() => ({ getPropertyValue: () => cssColor }));
// A canvas as the colour parser: like a browser's, it takes only colours (here: hex) and gives
// them back as lowercase #rrggbb.
const canvas = () => {
  let fill = "#000000";
  const context = {
    get fillStyle() { return fill; },
    set fillStyle(value) { if (/^#[0-9a-f]{6}$/i.test(value)) fill = value.toLowerCase(); },
  };
  return { getContext: () => context };
};
globalThis.document = /** @type {any} */ ({ createElement: canvas });

const { mountPlugin, readManifest } = await import("../../../../testkit/index.js");
const { diceEffectGroups, diceEffectLabel, diceEffectNames, onDiceEffectsChange, playDiceEffect } = await import("../../static/table/js/DiceEffects.js");
const { CORE_OWNER, registries } = await import("../../static/table/js/plugins/registry.js");

const plugins = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "plugins");
const dir = join(plugins, "dice-effects");
const seaPack = join(plugins, "sea-pack");

/** The effect pickers' groups and effects before the effects became a plugin (S4-E3b). */
const effects = (/** @type {string[]} */ names) => names.map((name) => `dice-effects:${name}`);
const GROUPS = [
  ["dice-effects:dice-light", "dice.effectGroup.light", effects(["glow", "flash", "halo", "starfall"])],
  ["dice-effects:dice-impact", "dice.effectGroup.impact", effects(["burst", "shake", "shockwave", "crack", "lightning"])],
  ["dice-effects:dice-magic", "dice.effectGroup.magic", effects(["runes", "vortex", "tendrils", "frostbloom", "embers"])],
  ["dice-effects:dice-festive", "dice.effectGroup.festive", effects(["confetti", "petals"])],
  ["sea-pack:dice-seafaring", "dice.family.seafaring", ["sea-pack:tidalwave", "sea-pack:cannonfire", "sea-pack:doubloons"]],
];

/** A context for `playDiceEffect` that records the 3D die's glows. */
function context(glows) {
  return { event: "six", layer: {}, shakeTarget: {}, x: 0, y: 0, size: 40, glowDie: (...args) => glows.push(args) };
}

test("without the plugins the core has no effects; none and unknown names play nothing", () => {
  assert.deepEqual(diceEffectNames(), ["none"]);
  assert.deepEqual(diceEffectGroups(), []);
  const glows = [];
  for (const name of ["none", "glow", "nonsense", "", undefined, "toString", "__proto__"]) playDiceEffect(name, context(glows));
  assert.deepEqual(glows, []);
});

test("a registered effect plays, in the event's colour from the layer or the fallback", (t) => {
  /** @type {any[]} */
  const played = [];
  t.after(registries.registry("diceEffects").register("probe", { play: (context) => played.push(context) }, CORE_OWNER));
  playDiceEffect("probe", context([]));
  assert.equal(played.length, 1);
  assert.deepEqual([played[0].event, played[0].color, played[0].tinted, played[0].reduced], ["six", "#f2c14e", false, false]);
});

test("the colour an effect gets is a parsed #rrggbb: a skin's CSS can't put markup into it", (t) => {
  /** @type {any[]} */
  const played = [];
  t.after(registries.registry("diceEffects").register("probe", { play: (context) => played.push(context) }, CORE_OWNER));
  t.after(() => (cssColor = ""));
  cssColor = '"a"/><image href="x" onerror="alert(1)">';
  playDiceEffect("probe", context([]));
  cssColor = "#AbCdEf";
  playDiceEffect("probe", context([]));
  playDiceEffect("probe", { ...context([]), tint: 'red" onload="alert(1)' });
  assert.deepEqual(played.map((item) => item.color), ["#f2c14e", "#abcdef", "#f2c14e"]);
});

test("with the plugins the pickers list the same effects in the same groups as before", async () => {
  let changes = 0;
  const off = onDiceEffectsChange(() => changes++);
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true, registries });
  await Promise.resolve();
  assert.equal(changes, 1, "the registrations of one activation are one change for the pickers");
  const sea = await mountPlugin(readManifest(seaPack), { dir: seaPack, bundled: true, registries });
  assert.deepEqual(
    diceEffectGroups().map(({ group, label, names }) => [group, label, names]),
    GROUPS,
  );
  assert.deepEqual(diceEffectNames().slice().sort(), ["none", ...GROUPS.flatMap(([, , names]) => names)].sort());
  assert.equal(diceEffectNames().length, 20);
  assert.equal(diceEffectLabel("dice-effects:vortex"), "dice.effect.vortex");
  assert.equal(diceEffectLabel("none"), "dice.effect.none");
  assert.equal(diceEffectLabel("sea-pack:tidalwave"), "dice.effect.tidalwave", "sea-pack keeps the core's labels");
  // The plugin's effects play; an unknown one still plays nothing.
  const glows = [];
  const element = () => ({ style: {}, dataset: {}, animate: () => ({ finished: Promise.resolve() }), remove() {} });
  globalThis.document = /** @type {any} */ ({ createElement: element });
  playDiceEffect("dice-effects:glow", { ...context(glows), layer: { append() {} } });
  playDiceEffect("glow", context(glows));
  playDiceEffect("nonsense", context(glows));
  assert.deepEqual(glows, [[1.2, 900]]);
  await sea.unmount();
  await mounted.unmount();
  off();
  playDiceEffect("dice-effects:glow", context(glows));
  assert.deepEqual(glows, [[1.2, 900]], "an effect of a stopped plugin plays nothing");
});

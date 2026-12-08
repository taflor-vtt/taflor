// Registry labels in the pickers (SPEC §7.13): every reader shows a def's label read in its owner's
// labels, else the core's, else as it is (`Registry.label`), so an installed (not bundled)
// plugin's keys show its own texts, not "pattern.waves".
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import "./dom.mjs";

const { fakeHost, mountPlugin, readManifest } = await import("../../../../testkit/index.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { setPluginLabels } = await import("../../static/table/js/i18n.js");
const { appendEffectOptions } = await import("../../static/table/js/TableEffects.js");
const { PatternControls } = await import("../../static/table/js/PatternControls.js");
const { diceEffectText } = await import("../../static/table/js/DiceEffects.js");
const { diceSkinGroupText, diceSkinText } = await import("../../static/table/js/diceSkins.js");

const examples = new URL("../../../../docs/examples/plugins/", import.meta.url);
const example = (/** @type {string} */ name) => {
  const dir = fileURLToPath(new URL(`${name}/`, examples));
  return { dir, manifest: readManifest(dir) };
};

/** The texts of a select's options and option groups, in order. */
const shown = (/** @type {any} */ select) =>
  select.children.flatMap((/** @type {any} */ child) =>
    child.tagName === "OPTGROUP" || child.label !== undefined && child.children?.length
      ? [`[${child.label}]`, ...child.children.map((/** @type {any} */ option) => option.textContent ?? option.text)]
      : [child.textContent ?? child.text],
  );

test("Registry.label: the owner's text, the core's key, the text itself, else the fallback or the id", (t) => {
  const groups = registries.groups;
  t.after(setPluginLabels("demo", { "group.sea": "Sea", "tokens.title": "own" }));
  t.after(groups.register("demo:sea", { label: "group.sea", order: 1 }, "demo"));
  t.after(groups.register("demo:core-key", { label: "tokens.title", order: 2 }, "other"));
  t.after(groups.register("demo:plain", { label: "Plain words", order: 3 }, "demo"));
  t.after(groups.register("demo:none", { order: 4 }, "demo"));
  assert.equal(groups.label("demo:sea"), "Sea");
  assert.notEqual(groups.label("demo:core-key"), "own", "another owner's labels don't count");
  assert.notEqual(groups.label("demo:core-key"), "tokens.title", "the core's key");
  assert.equal(groups.label("demo:plain"), "Plain words");
  assert.equal(groups.label("demo:none"), "demo:none", "no label: the id");
  assert.equal(groups.label("demo:none", "tokens.title"), groups.label("demo:core-key"), "no label: the core's fallback key");
  assert.equal(groups.label("demo:gone"), "demo:gone");
  assert.equal(groups.label(undefined), "");
});

test("an installed content plugin's cloth patterns show its own names, in the page's language", async () => {
  const { dir, manifest } = example("sea-patterns");
  for (const [lang, waves] of [["en", "Waves"], ["de", "Wellen"]]) {
    const mounted = await mountPlugin(manifest, { dir, registries, host: fakeHost({ lang }) });
    try {
      assert.equal(registries.registry("clothPatterns").label("sea-patterns:waves"), waves, lang);
      const controls = new PatternControls({ update() {} });
      controls._buildSwatches();
      const swatch = [...controls.buttons.entries()].find(([key]) => key === "sea-patterns:waves")?.[1];
      assert.equal(swatch?.title, waves, `${lang}: the swatch`);
      assert.equal(swatch?.getAttribute("aria-label"), waves);
    } finally {
      await mounted.unmount();
    }
  }
});

test("an installed plugin's table effect shows its own label in the effect pickers", async () => {
  const { dir, manifest } = example("lantern");
  const mounted = await mountPlugin(manifest, { dir, registries, host: fakeHost({ lang: "en" }) });
  try {
    const select = /** @type {any} */ (document.createElement("select"));
    appendEffectOptions(select, (key) => key);
    const texts = shown(select).join(" | ");
    assert.match(texts, /Lantern glow/, texts);
    assert.doesNotMatch(texts, /effect\.glow/, texts);
    // The plugin's own view reads it the same way.
    assert.equal(mounted.ctx.registry.tableEffects.label("lantern:glow"), "Lantern glow");
  } finally {
    await mounted.unmount();
  }
});

test("dice skins, effects and their groups read their owners' labels", (t) => {
  t.after(setPluginLabels("bone-dice", { "skin.bone": "Bone", "group.old": "Old things", "fx.dust": "Dust" }));
  t.after(registries.groups.register("bone-dice:old", { label: "group.old", order: 99 }, "bone-dice"));
  const skins = registries.registry("diceSkins");
  t.after(skins.register("bone-dice:bone", { label: "skin.bone", group: "bone-dice:old", base: "light", faces: {} }, "bone-dice"));
  const effects = registries.registry("diceEffects");
  const effect = effects.has("bone-dice:dust") ? null : effects.register("bone-dice:dust", { label: "fx.dust", group: "bone-dice:old", play() {} }, "bone-dice");
  if (effect) t.after(effect);
  assert.equal(diceSkinText("bone-dice:bone"), "Bone");
  assert.equal(diceSkinGroupText("bone-dice:old"), "Old things");
  assert.equal(diceSkinGroupText(null), null);
  if (effect) assert.equal(diceEffectText("bone-dice:dust"), "Dust");
});

// The dice skins (decision D7b): the core draws any skin of the `diceSkins` registry and falls
// back to the default, dice-skins:light, for an unknown name; the bundled plugin dice-skins brings
// 43 skins in seven families, sea-pack the nine seafaring ones, each under its prefix (N1). The pickers list the
// same skins in the same families as before the skins became plugins.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { mountPlugin, readManifest } from "../../../../testkit/index.js";
import { DEFAULT_SKIN, diceSkin, diceSkinFamily, diceSkinGroups, diceSkinLabel, diceSkinNames, onDiceSkinsChange } from "../../static/table/js/diceSkins.js";
import { registries } from "../../static/table/js/plugins/registry.js";

const plugins = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "plugins");
const dir = join(plugins, "dice-skins");
const seaPack = join(plugins, "sea-pack");
const SEA = ["seaglass", "driftwood", "doubloon", "whalebone", "krakenink", "coralreef", "barnacle", "seachart", "jollyroger"];

/** The skin picker's families and skins before the skins became a plugin (S4-E3a). */
const base = (/** @type {string} */ group, /** @type {string[]} */ names) => [`dice-skins:${group}`, names.map((name) => `dice-skins:${name}`)];
const FAMILIES = [
  base("dice-classic", ["light", "dark"]),
  base("dice-gem", ["jade", "pearl", "ruby", "amethyst", "sapphire", "tigerseye", "opal", "malachite", "amber"]),
  base("dice-metal", ["bronze", "clockwork", "gold", "meteorite", "titanium", "rust"]),
  base("dice-nature", ["wood", "obsidian", "frost", "molten", "bone", "marble", "stone", "sakura", "ammonite", "honeycomb"]),
  base("dice-arcane", ["galaxy", "aurora", "toxic", "bloodmoon", "dragonscale", "sigil"]),
  base("dice-crafted", ["lacquer", "glass", "parchment", "cloisonne", "porcelain", "kintsugi"]),
  base("dice-tech", ["neon", "carbon", "circuit", "pixel"]),
  ["sea-pack:dice-seafaring", SEA.map((name) => `sea-pack:${name}`)],
];

test("without the plugins the core has no skins and draws any as plain light", () => {
  assert.equal(DEFAULT_SKIN, "dice-skins:light");
  assert.deepEqual(diceSkinGroups(), []);
  for (const name of ["dice-skins:light", "light", "nonsense", null, undefined]) {
    const { name: drawn, skin } = diceSkin(name);
    assert.equal(drawn, "dice-skins:light");
    assert.deepEqual([skin.face, skin.pip, skin.paint], ["#f3ecdc", "#262019", undefined]);
  }
  assert.equal(diceSkinFamily("nonsense"), null);
});

test("with the plugins the pickers list the same skins in the same families as before", async () => {
  let changes = 0;
  const off = onDiceSkinsChange(() => changes++);
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true, registries });
  await Promise.resolve();
  assert.equal(changes, 1, "the registrations of one activation are one change for the pickers");
  const sea = await mountPlugin(readManifest(seaPack), { dir: seaPack, bundled: true, registries });
  assert.deepEqual(
    diceSkinGroups().map(({ group, label, names }) => [group, label, names]),
    FAMILIES.map(([group, names]) => [group, `dice.family.${group.slice(group.lastIndexOf("dice-") + 5)}`, names]),
  );
  assert.equal(diceSkinNames().length, 52);
  assert.equal(diceSkinFamily("dice-skins:pixel"), "dice-skins:dice-tech");
  assert.equal(diceSkinFamily("sea-pack:jollyroger"), "sea-pack:dice-seafaring");
  assert.equal(diceSkinLabel("sea-pack:whalebone"), "dice.skin.whalebone");
  assert.equal(diceSkinLabel("dice-skins:kintsugi"), "dice.skin.kintsugi");
  // An unknown skin is drawn as light, which is now the plugin's. A bare id is unknown: the
  // server's migration (0003) renamed what was stored, the reader keeps no aliases (N1).
  for (const name of ["no-such-skin", "doubloon", "kintsugi"]) {
    const unknown = diceSkin(name);
    assert.equal(unknown.name, "dice-skins:light");
    assert.equal(unknown.skin, registries.registry("diceSkins").get("dice-skins:light"));
  }
  await sea.unmount();
  await mounted.unmount();
  off();
  assert.equal(diceSkin("dice-skins:galaxy").name, "dice-skins:light", "a skin of a stopped plugin is drawn as light");
});

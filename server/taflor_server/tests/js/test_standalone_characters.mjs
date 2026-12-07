// The standalone characters app's host plugin (standalone/characters/table_plugins/
// standalone-characters, design-ex §6): its manifest, its two token overlays in the page's registry
// and how a token draws them for the GM and for a player, in English and German.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { Element } from "./dom.mjs";

const { assertRegisteredAsDeclared, fakeHost, manifestProblems, mountPlugin, readManifest } = await import("../../../../testkit/index.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { activeOverlays, hideSwitches, hideSwitchLabel, TokenOverlays } = await import("../../static/table/js/objects/tokenOverlays.js");
await import("../../static/table/js/objects/builtinOverlays.js");

const dir = fileURLToPath(new URL("../../standalone/characters/table_plugins/standalone-characters/", import.meta.url));
const manifest = readManifest(dir);
const { conditionOf, isNpc, overlays } = await import(new URL("main.js", new URL(`file://${dir}`)).href);

const CONDITION = "standalone-characters:condition";
const NPC = "standalone-characters:npc";

/** A token's object data, as the page holds it. */
const token = (data = {}, meta = undefined) => ({
  id: "t-1",
  kind: "token",
  name: "Goblin",
  layer: "tokens",
  x: 0,
  y: 0,
  width: 64,
  height: 64,
  z: 1,
  data,
  ...(meta ? { meta } : {}),
});

/** The plugin started in the page's registries, as a host plugin (bundled), stopped after `t`. */
async function mounted(t, lang = "en") {
  const plugin = await mountPlugin(manifest, { dir, bundled: true, registries, host: fakeHost({ lang }) });
  t.after(() => plugin.unmount());
  return plugin;
}

/** A token's overlays drawn for `object`: the elements by overlay id. */
function drawn(object) {
  const overlays = new TokenOverlays(new Element("div"));
  overlays.render(object);
  return overlays;
}

test("the manifest is valid and declares both overlays", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.id, "standalone-characters");
  assert.deepEqual(manifest.contributes, { tokenOverlays: ["condition", "npc"] });
  assert.deepEqual(manifest.styles, ["overlays.css"]);
  assert.deepEqual(Object.keys(overlays((key) => key)), manifest.contributes.tokenOverlays);
});

test("it registers the condition down the right edge with the GM's switch, and the NPC mark above", async (t) => {
  const plugin = await mounted(t);
  assertRegisteredAsDeclared(plugin.registry, { ...manifest, bundled: true });
  const info = new Map(activeOverlays().map((overlay) => [overlay.id, overlay.info]));
  assert.deepEqual({ ...info.get(CONDITION) }, { id: CONDITION, label: "condition", slot: "right", key: "condition", hiddenBy: "hide_condition" });
  assert.deepEqual({ ...info.get(NPC) }, { id: NPC, label: "NPC mark", slot: "above", key: null, hiddenBy: null });
  const hide = hideSwitches().find((item) => item.key === "hide_condition");
  assert.deepEqual(hide?.keys, ["condition"]);
  assert.equal(hideSwitchLabel(/** @type {any} */ (hide)), "Players see condition");
  await plugin.unmount();
  assert.equal(registries.registry("tokenOverlays").has(CONDITION), false);
  assert.equal(registries.registry("tokenOverlays").has(NPC), false);
});

test("a token with a condition shows it on the right, as text, with the whole of it in the title", async (t) => {
  await mounted(t);
  const overlays = drawn(token({ condition: "Poisoned <b>badly</b>" }));
  const element = overlays.elements.get(CONDITION);
  assert.equal(element?.hidden, false);
  assert.equal(element.dataset.overlay, "standalone-characters--condition");
  assert.equal(element.textContent, "Poisoned <b>badly</b>");
  assert.equal(element.children.length, 0, "no markup from the data");
  assert.equal(element.title, "Condition: Poisoned <b>badly</b>");
  assert.ok(overlays.slots.get("right")?.children.includes(element));
  assert.equal(element.classList.contains("is-hidden-from-players"), false);
});

test("without a condition, or a blank one, the token shows none", async (t) => {
  await mounted(t);
  for (const data of [{}, { condition: "" }, { condition: "   " }, { condition: null }, { condition: 3 }]) {
    const element = drawn(token(data)).elements.get(CONDITION);
    assert.ok(!element || element.hidden, JSON.stringify(data));
  }
  const overlays = drawn(token({ condition: "Hidden in the barrel" }));
  const object = token({ condition: "" });
  overlays.render(object);
  assert.equal(overlays.elements.get(CONDITION)?.hidden, true, "it goes when the condition does");
});

test("while the GM's switch is on, the GM sees the condition dimmed", async (t) => {
  await mounted(t);
  const element = drawn(token({ condition: "Poisoned", hide_condition: true })).elements.get(CONDITION);
  assert.equal(element?.hidden, false);
  assert.ok(element.classList.contains("is-hidden-from-players"));
  assert.equal(element.title, "Condition: Poisoned (hidden from players)");
});

test("only a token the host marked as an NPC shows the mark, which only the GM's state carries", async (t) => {
  await mounted(t);
  const gm = drawn(token({}, { standalone: { npc: true } })).elements.get(NPC);
  assert.equal(gm?.hidden, false);
  assert.equal(gm.textContent, "NPC");
  assert.equal(gm.title, "Played by the game master");
  // A player's state has no meta for it (extend_object gives players {}), nor has a player character.
  for (const meta of [undefined, {}, { standalone: {} }, { standalone: { npc: "yes" } }, { other: { npc: true } }]) {
    const element = drawn(token({}, meta)).elements.get(NPC);
    assert.ok(!element || element.hidden, JSON.stringify(meta));
  }
});

test("both overlays at once: the mark above, the condition on the right", async (t) => {
  await mounted(t);
  const overlays = drawn(token({ condition: "Asleep" }, { standalone: { npc: true } }));
  assert.ok(overlays.slots.get("above")?.children.includes(overlays.elements.get(NPC)));
  assert.ok(overlays.slots.get("right")?.children.includes(overlays.elements.get(CONDITION)));
});

test("German labels: the switch, the mark and the title", async (t) => {
  await mounted(t, "de");
  const hide = hideSwitches().find((item) => item.key === "hide_condition");
  assert.equal(hide?.label, "den Zustand");
  const overlays = drawn(token({ condition: "Vergiftet" }, { standalone: { npc: true } }));
  assert.equal(overlays.elements.get(NPC)?.textContent, "NSC");
  assert.equal(overlays.elements.get(NPC)?.title, "Gespielt von der Spielleitung");
  assert.equal(overlays.elements.get(CONDITION)?.title, "Zustand: Vergiftet");
});

test("the helpers read the token defensively", () => {
  assert.equal(conditionOf(undefined), "");
  assert.equal(conditionOf({ data: { condition: "  Prone " } }), "Prone");
  assert.equal(isNpc({ meta: { standalone: { npc: true } } }), true);
  assert.equal(isNpc({ meta: null }), false);
});

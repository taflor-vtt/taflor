// The dice part of the inspector redraws its skin list when the dice skins change, through the
// plugin's own listeners (`ctx.registry`): guarded, and gone when the plugin stops (review
// S4-E8e, minor 1). The core's `kinds.dice` has no listener of its own to hand out.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";

const { Element } = await import("../../../tests/js/dom.mjs");

const { fakeStore, fakeTable, mountPlugin, readManifest } = await import("../../../../../testkit/index.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true, registries });
const api = await import("@taflor/api");
const { attached, attach } = await import("../main.js");

/** A dice skin of another plugin's, `other:test-skin` (only its id and group matter here). */
const SKIN = { label: "Test skin", face: "#ffffff", edge: "#000000", pip: "#000000", oneColor: "#ff0000", roughness: 0.5, metalness: 0 };

/** The skin ids the inspector part offers. */
function offered(fieldset) {
  return fieldset.skinSelect.options.map((option) => option.value);
}

/** Wait for the batched redraw (one microtask per task). */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("the skin list follows the dice skins while the plugin runs, and nothing after it stopped", async () => {
  assert.equal(api.kinds.dice.onSkinsChange, undefined, "no core listener in the public API");
  const store = fakeStore({ me: { user_id: 1, is_gm: true }, table: { id: 1 }, objects: [] });
  const table = fakeTable({ store, root: new Element("div"), overlay: new Element("div") });
  const detach = attach(table);
  const { fieldset } = attached.get(table);
  assert.ok(!offered(fieldset).includes("other:test-skin"));
  const skins = registries.registry("diceSkins");
  try {
    skins.register("other:test-skin", SKIN, "other");
    await settle();
    assert.ok(offered(fieldset).includes("other:test-skin"), "a skin that comes later is offered");
    skins.dropOwner("other");
    await settle();
    assert.ok(!offered(fieldset).includes("other:test-skin"), "and one that goes is not");

    // The plugin stops: its listeners go (its detach too, on the page).
    await mounted.unmount();
    skins.register("other:test-skin", SKIN, "other");
    await settle();
    assert.ok(!offered(fieldset).includes("other:test-skin"), "no redraw after the plugin stopped");
  } finally {
    skins.dropOwner("other");
    detach();
  }
});

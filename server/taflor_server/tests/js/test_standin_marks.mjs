// The stand-in host's token overlays (testing/standin/table_plugins/standin-marks, a test
// fixture): the civic stars and status discs the core drew itself until 0.9.0 (D4), now a host's
// plugin, so the client side of the stand-in's data-key policies (`hide_civic`, `hide_status`)
// keeps a client. Through the testkit, as a host's own tests would run.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  assertRegisteredAsDeclared,
  drawOverlays,
  fakeHost,
  hideSwitches,
  hideSwitchLabel,
  manifestProblems,
  mountPlugin,
  overlayLabel,
  pageRegistries,
  readManifest,
} from "../../../../testkit/index.js";

const dir = fileURLToPath(new URL("../../testing/standin/table_plugins/standin-marks/", import.meta.url));
const manifest = readManifest(dir);
const { readCivic, readStatusEffects } = await import(new URL("main.js", new URL(`file://${dir}`)).href);

const CIVIC = "standin-marks:civic";
const STATUS = "standin-marks:status";
const STARS = { civic: { score: 62, stars: 3 } };
const EFFECTS = (count) => ({
  status_effects: Array.from({ length: count }, (_, i) => ({ name: { en: `E${i}`, de: `Z${i}` }, icon: "fas fa-tint", color: "danger", value: i === 0 ? 2 : 1 })),
});
const token = (data = {}) => ({ id: "t-1", kind: "token", name: "Mira", layer: "tokens", x: 0, y: 0, width: 64, height: 64, z: 1, data });

/** The plugin started in the page's registries, stopped after `t`. */
async function mounted(t, lang = "en") {
  const plugin = await mountPlugin(manifest, { dir, registries: pageRegistries, host: fakeHost({ lang }) });
  t.after(() => plugin.unmount());
  return plugin;
}

test("the manifest is valid and declares both overlays", async (t) => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  const plugin = await mounted(t);
  assertRegisteredAsDeclared(plugin.registry, manifest);
});

test("the data is checked before it is drawn", () => {
  assert.deepEqual(readCivic({ civic: { score: 140, stars: 9 } }), { score: 100, stars: 5 });
  assert.equal(readCivic({ civic: { score: "x", stars: 1 } }), null);
  assert.deepEqual(
    readStatusEffects({ status_effects: [{ name: { en: "Ok" }, icon: "fas fa-tint", color: "nope", value: 300 }, { name: { en: "Bad" }, icon: "x onclick" }] }),
    [{ name: "Ok", icon: "fas fa-tint", color: "white", value: 99 }],
  );
});

test("a character draws its stars above and its status discs on the right", async (t) => {
  await mounted(t);
  const drawn = drawOverlays(token({ ...STARS, ...EFFECTS(6) }));
  const [stars] = drawn.shown("above");
  assert.equal(stars, drawn.element(CIVIC));
  assert.equal(stars.title, "Civic score 62 (3 of 5 stars)");
  assert.deepEqual(stars.querySelectorAll("path").map((path) => path.classList.contains("is-lit")), [true, true, true, false, false]);
  const [discs] = drawn.shown("right");
  assert.equal(discs, drawn.element(STATUS));
  assert.equal(discs.children.length, 4, "three effects and a +3");
  assert.equal(discs.children[0].getAttribute("aria-label"), "E0: 2");
  assert.equal(discs.children.at(-1).textContent, "+3");
  assert.equal(discs.children.at(-1).getAttribute("aria-label"), "3 more status effects");
  // Unrated: five unlit stars.
  drawOverlays(token({ civic: { score: 0, stars: 0 } }), { into: drawn.overlays });
  assert.ok(stars.classList.contains("is-unrated"));
  assert.equal(stars.title, "Civic score: unrated");
});

test("hidden from players, the GM sees them dimmed, and gets the two switches", async (t) => {
  await mounted(t);
  const drawn = drawOverlays(token({ ...STARS, ...EFFECTS(1), hide_civic: true }));
  assert.ok(drawn.element(CIVIC).classList.contains("is-hidden-from-players"));
  assert.equal(drawn.element(STATUS).classList.contains("is-hidden-from-players"), false);
  assert.deepEqual(
    hideSwitches().map((one) => [one.key, one.keys, hideSwitchLabel(one)]),
    [
      ["hide_status", ["status_effects"], "Players see status effects"],
      ["hide_civic", ["civic"], "Players see civic stars"],
    ],
  );
  // What players get: the server left the hidden key out.
  const player = drawOverlays(token({ ...EFFECTS(1) }));
  assert.equal(player.element(CIVIC), null);
  assert.equal(player.shown("right").length, 1);
});

test("in German, with the names in the page's language", async (t) => {
  const lang = document.documentElement.lang;
  document.documentElement.lang = "de";
  t.after(() => (document.documentElement.lang = lang));
  await mounted(t, "de");
  const drawn = drawOverlays(token({ ...STARS, ...EFFECTS(5) }));
  assert.equal(drawn.element(CIVIC).title, "Bürgerwert 62 (3 von 5 Sternen)");
  assert.equal(drawn.element(STATUS).children[0].getAttribute("aria-label"), "Z0: 2");
  assert.equal(drawn.element(STATUS).children.at(-1).getAttribute("aria-label"), "2 weitere Statuseffekte");
  // The switches' labels in the plugin's German (the core's sentence around them is the page's).
  assert.deepEqual(hideSwitches().map(overlayLabel), ["Statuseffekte", "Bürgerwert-Sterne"]);
});

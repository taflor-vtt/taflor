// An overlay's label (registries.md, Token overlays): a key of the plugin's own labels, read in its
// labels file through the plugin context while it runs, else a key of the core's, else plain text.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import "./dom.mjs";

const { fakeHost, mountPlugin } = await import("../../../../testkit/index.js");
const { registries } = await import("../../static/table/js/plugins/registry.js");
const { labelFrom, setPluginLabels } = await import("../../static/table/js/i18n.js");
const { hideSwitches, hideSwitchLabel, overlayLabel, TOKEN_OVERLAYS } = await import("../../static/table/js/objects/tokenOverlays.js");

const render = () => {};

test("labelFrom: the plugin's own key, else the core's, else the text", (t) => {
  const off = setPluginLabels("demo", { "wounds.label": "wounds", "tokens.hiddenFromPlayers": "own note", "wounds.title": "{count} wounds", odd: 3 });
  t.after(off);
  assert.equal(labelFrom("demo", "wounds.label"), "wounds");
  assert.equal(labelFrom("demo", "tokens.hiddenFromPlayers"), "own note", "the plugin's own key comes first");
  assert.equal(labelFrom("other", "tokens.hiddenFromPlayers"), "hidden from players", "the core's key");
  assert.equal(labelFrom("core", "tokens.hiddenFromPlayers"), "hidden from players");
  assert.equal(labelFrom("demo", "Wounds taken"), "Wounds taken", "plain text stays");
  assert.equal(labelFrom("demo", "odd"), "odd", "a label that isn't text is no label");
  assert.equal(labelFrom("demo", "wounds.title", { count: 2 }), "2 wounds");
  off();
  assert.equal(labelFrom("demo", "wounds.label"), "wounds.label", "gone once the plugin stops");
});

test("a later plugin of the same id keeps its labels when the earlier one's are taken back", (t) => {
  const first = setPluginLabels("demo", { a: "first" });
  const second = setPluginLabels("demo", { a: "second" });
  t.after(second);
  first();
  assert.equal(labelFrom("demo", "a"), "second");
});

test("the GM's switch reads the overlay's label in its owner's labels, the core's or as text", (t) => {
  t.after(setPluginLabels("demo", { "wounds.label": "wounds" }));
  for (const [id, label, key] of [
    ["demo:wounds", "wounds.label", "wounds"],
    ["demo:note", "tokens.hiddenFromPlayers", "note"],
    ["demo:marks", "marks of the hunt", "marks"],
  ]) {
    t.after(TOKEN_OVERLAYS.register(id, { label, render, slot: "left", key, hiddenBy: `hide_${key}` }, "demo"));
  }
  const labels = Object.fromEntries(hideSwitches().map((one) => [one.key, hideSwitchLabel(one)]));
  assert.equal(labels.hide_wounds, "Players see wounds");
  assert.equal(labels.hide_note, "Players see hidden from players", "a core key");
  assert.equal(labels.hide_marks, "Players see marks of the hunt");
  assert.deepEqual(Object.keys(labels), ["hide_wounds", "hide_note", "hide_marks"], "the core has no switches of its own");
  assert.equal(overlayLabel({ label: "wounds.label", owner: "demo" }), "wounds");
});

test("a mounted plugin's label keys come from its labels file in the page's language", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "taflor-overlay-labels-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const dir = join(root, "wound-marks");
  mkdirSync(join(dir, "i18n"), { recursive: true });
  const manifest = {
    manifestVersion: 2,
    id: "wound-marks",
    version: "1.0.0",
    kind: "client",
    title: { en: "Wound marks" },
    api: "^1.0",
    entry: "main.js",
    labels: { en: "i18n/en.json", de: "i18n/de.json" },
    contributes: { tokenOverlays: ["wounds"] },
  };
  writeFileSync(join(dir, "table-plugin.json"), JSON.stringify(manifest));
  writeFileSync(join(dir, "i18n", "en.json"), JSON.stringify({ "wounds.label": "wounds" }));
  writeFileSync(join(dir, "i18n", "de.json"), JSON.stringify({ "wounds.label": "Wunden" }));
  writeFileSync(
    join(dir, "main.js"),
    `export default { activate(ctx) { ctx.registry.tokenOverlays.register("wounds", { label: "wounds.label", slot: "left", key: "wounds", hiddenBy: "hide_wounds", render(token, element) { element.textContent = String(token.data.wounds); } }); } };`,
  );
  for (const [lang, text] of [["en", "wounds"], ["de", "Wunden"]]) {
    const mounted = await mountPlugin(manifest, { dir, registries, host: fakeHost({ lang }) });
    const hide = hideSwitches().find((one) => one.key === "hide_wounds");
    assert.equal(hide?.owner, "wound-marks");
    assert.equal(overlayLabel(/** @type {any} */ (hide)), text, lang);
    await mounted.unmount();
    assert.equal(labelFrom("wound-marks", "wounds.label"), "wounds.label", `${lang}: taken back on unmount`);
  }
});

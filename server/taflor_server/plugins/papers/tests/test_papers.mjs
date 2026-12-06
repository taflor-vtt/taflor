// papers, the note papers, fonts and inks (SPEC §7.16 row 4): a skin plugin, data and CSS with its
// fonts, no code. The core's note reader (noteStyles.js) finds them in the registries, and a
// note whose paper, font or ink is not registered shows the defaults.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const read = (/** @type {string} */ file) => JSON.parse(readFileSync(join(dir, file), "utf8"));
/** An entry's id in the registries and in a note's data. */
const id = (/** @type {string} */ name) => `papers:${name}`;

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { noteFonts, noteInks, notePapers, pickerIds, readNoteLook } = await import("../../../static/table/js/objects/noteStyles.js");

test("the manifest is a valid skin: data files and a stylesheet, no code", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "skin");
  assert.equal(manifest.entry, undefined);
  assert.deepEqual(manifest.styles, ["papers.css"]);
  for (const [registry, file] of [["notePapers", "papers.json"], ["noteFonts", "fonts.json"], ["noteInks", "inks.json"]]) {
    assert.equal(manifest.contributes[registry].data, file);
    assert.deepEqual(manifest.contributes[registry].names, Object.keys(read(file)));
  }
  // Every paper's font is one of the fonts, named by its full id. Every font file the CSS loads is
  // there, with a licence.
  const fonts = Object.keys(read("fonts.json"));
  for (const [name, paper] of Object.entries(read("papers.json"))) assert.ok(fonts.map(id).includes(paper.font), name);
  const css = readFileSync(join(dir, "papers.css"), "utf8");
  // Each with its own `?v=<hash>` (the server's PluginStylesheetTests checks the hash).
  const files = [...css.matchAll(/url\("?(fonts\/[\w.-]+\.woff2)\?v=[0-9a-f]{12}"?\)/g)].map((match) => match[1]);
  assert.equal(files.length, 8);
  for (const file of files) assert.ok(existsSync(join(dir, file)), file);
  assert.doesNotMatch(css, /url\("?(\/|\.\.|https?:)/, "the CSS loads only its own files");
  // The core writes a note's ids into its data attributes through cssId: `papers--<name>`.
  const names = { style: Object.keys(read("papers.json")), font: fonts, ink: Object.keys(read("inks.json")) };
  const hooks = [...css.matchAll(/\[data-note-(style|font|ink)="([^"]*)"\]/g)];
  assert.ok(hooks.length > 0);
  for (const [hook, part, value] of hooks) assert.ok(names[part].some((name) => value === `papers--${name}`), hook);
});

test("papers, fonts and inks register as papers:<name> before the core's own, and notes read them", async () => {
  // The defaults are the plugin's sticky paper, default font and light ink.
  const defaults = { style: id("sticky"), font: id("default"), size: "m", align: "left", ink: id("light"), color: null };
  // Without the plugin: the core's text label, and the defaults.
  assert.deepEqual(pickerIds(notePapers()), ["label"]);
  assert.deepEqual(readNoteLook({ style: id("slate"), font: id("chalk"), ink: id("red") }), defaults);

  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    assert.deepEqual(pickerIds(notePapers()), [...manifest.contributes.notePapers.names.map(id), "label"]);
    assert.deepEqual(pickerIds(noteFonts()), manifest.contributes.noteFonts.names.map(id));
    assert.deepEqual(pickerIds(noteInks()), manifest.contributes.noteInks.names.map(id));
    assert.equal(notePapers().get(id("slate"))?.label, "note.style.slate");
    // A paper brings its own font, and the core's label its size, alignment and the plugin's old
    // print. Unknown ids get the defaults.
    assert.deepEqual(readNoteLook({ style: id("slate") }), { ...defaults, style: id("slate"), font: id("chalk") });
    assert.deepEqual(readNoteLook({ style: "label", ink: id("red") }), { style: "label", font: id("oldprint"), size: "xl", align: "center", ink: id("red"), color: null });
    assert.deepEqual(readNoteLook({ style: "papyrus", font: "comic", ink: "gold" }), defaults);
    // A bare name is the core's, and the core has no slate, chalk or red.
    assert.deepEqual(readNoteLook({ style: "slate", font: "chalk", ink: "red" }), defaults);
  } finally {
    await mounted.unmount();
  }
  assert.deepEqual(pickerIds(notePapers()), ["label"]);
});

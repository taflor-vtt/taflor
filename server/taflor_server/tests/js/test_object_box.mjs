// The box of an object's content (FX-1, FX-2): it draws nothing of its own, so a marker's glyph
// or a prop's model shows without the rectangle around it, on the map layer too, and a marker
// without a ground shadow under it; cards (notes, placeholders, the media players) and pictures
// give themselves their shadow, on the map layer a battlemap's halo. And the table's styles select
// kinds by ids that exist: `[data-kind="marker"]` outlived the markers plugin's `markers:marker`
// and left markers on a shadowed box.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../", import.meta.url));
const plugins = join(root, "plugins");

/** The core's kinds (objects/registry.js) and the preview's veil (preview/veil.js). */
const CORE_KINDS = ["image", "map", "note", "token", "prop", "veil"];

/** The core's style sheets and the bundled plugins' own (not their bundles), as [path, text]. */
function styleSheets() {
  const sheets = [];
  const css = join(root, "static", "table", "css");
  for (const name of readdirSync(css)) if (name.endsWith(".css")) sheets.push(join(css, name));
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      if (name === "_bundle" || name === "node_modules" || name === "tests") continue;
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (name.endsWith(".css")) sheets.push(path);
    }
  };
  walk(plugins);
  return sheets.map((path) => [path.slice(root.length), readFileSync(path, "utf8")]);
}

/** Every kind id there is: the core's and `<plugin>:<name>` for each bundled plugin's kind. */
function kindIds() {
  const ids = new Set(CORE_KINDS);
  for (const id of readdirSync(plugins)) {
    let manifest;
    try {
      manifest = JSON.parse(readFileSync(join(plugins, id, "table-plugin.json"), "utf8"));
    } catch {
      continue;
    }
    for (const name of Object.keys(manifest.contributes?.objectKinds ?? {})) ids.add(`${manifest.id}:${name}`);
  }
  return ids;
}

/**
 * The declarations of the rule whose selector is exactly `selector`.
 * @param {string} text
 * @param {string} selector
 */
function declarations(text, selector) {
  const start = text.search(new RegExp(`^${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} \\{`, "m"));
  assert.notEqual(start, -1, `no rule ${selector}`);
  return text.slice(text.indexOf("{", start) + 1, text.indexOf("}", start));
}

test("the content's box draws no shadow, background, border or outline of its own", () => {
  const table = readFileSync(join(root, "static", "table", "css", "table.css"), "utf8");
  const body = declarations(table, ".table-object__content");
  for (const property of ["box-shadow", "background", "border:", "border-color", "border-width", "outline", "filter"]) {
    assert.ok(!body.includes(property), `.table-object__content sets ${property}`);
  }
});

/**
 * The rules of a style sheet as [selector, declarations], in their order; nested ones (in @media)
 * as their innermost rule.
 * @param {string} text
 */
function rules(text) {
  const plain = text.replace(/\/\*[\s\S]*?\*\//g, "");
  return [...plain.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((match) => [match[1].trim().replace(/\s+/g, " "), match[2]]);
}

const HALO = "0 0 60px";

test("cards and pictures keep their shadow, on the map layer the halo; props and markers have neither", () => {
  const table = rules(readFileSync(join(root, "static", "table", "css", "table.css"), "utf8"));
  const media = rules(readFileSync(join(plugins, "media", "media.css"), "utf8"));
  const shadowed = (sheet, shadow) => sheet.filter(([, body]) => body.includes("box-shadow:") && body.includes(shadow)).map(([selector]) => selector);
  const card = "0 10px 28px";
  assert.deepEqual(shadowed(table, card).filter((selector) => selector.includes(".table-note")), [
    '.table-note, .table-fallback, .table-object:is([data-kind="image"], [data-kind="map"]) > .table-object__content',
  ]);
  assert.deepEqual(shadowed(media, card), [".table-audio, .table-video"]);
  const halo = [...shadowed(table, HALO), ...shadowed(media, HALO)];
  assert.deepEqual(halo, [
    '.table-object[data-layer="map"] > .table-note, .table-object[data-layer="map"]:not([data-kind="prop"]) > .table-fallback, ' +
      '.table-object[data-layer="map"]:is([data-kind="image"], [data-kind="map"]) > .table-object__content',
    '.table-object[data-layer="map"] > :is(.table-audio, .table-video)',
  ]);
  // The map layer's rule for every object sets only the corners.
  const layer = table.find(([selector]) => selector === '.table-object[data-layer="map"] > .table-object__content');
  assert.doesNotMatch(layer[1], /box-shadow/);
  // A label lies on the map without a halo: its rule is as specific as the notes' halo and comes later.
  const index = (selector) => table.findIndex(([found]) => found === selector);
  const label = index(".table-object.is-label > .table-object__content");
  assert.ok(label > index(halo[0]), "the label rule comes before the notes' halo");
  assert.match(table[label][1], /box-shadow: none/);
});

test("a marker shows only its glyph: no box and no ground shadow, on the table and in the picker", () => {
  const sheets = ["markers.css", "marker-effects.css"].map((name) => rules(readFileSync(join(root, "static", "table", "css", name), "utf8")));
  for (const [selector, body] of sheets.flat()) {
    // The picker shows an effect on a dark tile of its own, so that pale effects show.
    if (!/table-marker/.test(selector) || selector === ".table-marker-picker__swatch--effect") continue;
    assert.doesNotMatch(selector, /::?(before|after)/, `${selector} draws a pseudo-element`);
    assert.doesNotMatch(body, /box-shadow:(?!\s*none)|background(-color)?:(?!\s*(transparent|none))/, `${selector} draws a box`);
  }
});

test("the style sheets select only kinds that exist", () => {
  const ids = kindIds();
  assert.ok(ids.has("markers:marker") && ids.has("paths:path"), "the plugins' kinds were not found");
  const stale = [];
  for (const [path, text] of styleSheets()) {
    for (const match of text.matchAll(/\[data-kind\s*=\s*"?([^"\]\s]+)"?\s*\]/g)) {
      if (!ids.has(match[1])) stale.push(`${path}: ${match[0]}`);
    }
  }
  assert.deepEqual(stale, []);
});

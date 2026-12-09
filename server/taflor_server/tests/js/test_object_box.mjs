// The box of an object's content (FX-1): it draws nothing of its own, so a marker's glyph or a
// prop's model shows without the rectangle around it, on the map layer too; cards (notes,
// placeholders, the media players) and pictures give themselves their shadow. And the table's
// styles select kinds by ids that exist: `[data-kind="marker"]` outlived the markers plugin's
// `markers:marker` and left markers on a shadowed box.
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

test("cards and pictures keep their shadow, only pictures and battlemaps the map layer's halo", () => {
  const table = readFileSync(join(root, "static", "table", "css", "table.css"), "utf8");
  const picture = ':is([data-kind="image"], [data-kind="map"]) > .table-object__content';
  assert.match(declarations(table, `.table-note,\n.table-fallback,\n.table-object${picture}`), /box-shadow:/);
  assert.match(declarations(table, `.table-object[data-layer="map"]${picture}`), /box-shadow:/);
  assert.doesNotMatch(declarations(table, '.table-object[data-layer="map"] > .table-object__content'), /box-shadow/);
  const media = readFileSync(join(plugins, "media", "media.css"), "utf8");
  assert.match(declarations(media, ".table-audio,\n.table-video"), /box-shadow:/);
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

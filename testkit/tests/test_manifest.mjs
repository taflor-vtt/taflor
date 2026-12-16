// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// The manifest validator: @taflor/protocol's manifest schema, and the files a manifest names.
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { assertValidManifest, MANIFEST_FILE, manifestProblems, readManifest } from "../index.js";

const minimal = {
  manifestVersion: 2,
  id: "sea-pack",
  version: "1.0.0",
  kind: "client",
  title: { en: "Sea pack" },
  api: "^1.0",
  entry: "main.js",
  contributes: { tableEffects: ["calm"], objectKinds: { buoy: { dataSchema: "kinds/buoy.json" } } },
};

/** A plugin folder with these files; removed after the test. */
function folder(t, files) {
  const dir = mkdtempSync(join(tmpdir(), "testkit-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (const [path, content] of Object.entries(files)) {
    mkdirSync(join(dir, path, ".."), { recursive: true });
    writeFileSync(join(dir, path), typeof content === "string" ? content : JSON.stringify(content));
  }
  return dir;
}

test("a valid manifest has no problems", () => {
  assert.deepEqual(manifestProblems(minimal), []);
  assertValidManifest(minimal);
});

test("schema problems, one line each, as the server words them", () => {
  const { title, ...untitled } = minimal;
  const problems = manifestProblems({ ...untitled, id: "Sea Pack", colour: "blue" });
  assert.ok(problems.includes("the top level in table-plugin.json: must have required property 'title'"), problems.join("\n"));
  assert.ok(problems.includes('the top level in table-plugin.json: unknown field "colour"'), problems.join("\n"));
  assert.ok(problems.some((problem) => problem.startsWith('/id in table-plugin.json: "Sea Pack" is not valid: ')), problems.join("\n"));
  assert.throws(() => assertValidManifest({ ...minimal, contributes: { weather: ["rain"] } }), /invalid plugin manifest:\n {2}\/contributes/);
});

test("a skin runs no code: no entry, sheets, frames or csp, named as the server names them", () => {
  const { entry, api, contributes, ...rest } = minimal;
  const skin = { ...rest, kind: "skin", styles: ["skin.css"] };
  assert.deepEqual(manifestProblems(skin), []);
  assert.deepEqual(manifestProblems({ ...skin, entry: "main.js" }), [
    "the top level in table-plugin.json: not allowed here: entry (Skin plugins (T1) run no code: no entry, sheets, frames or csp; CSS, fonts and data only (SPEC §7.2, §10.4).)",
  ]);
  assert.ok(
    manifestProblems({ ...skin, csp: { "connect-src": ["https://example.org"] } }).some((problem) => problem.includes("not allowed here: csp (Skin plugins")),
  );
});

test("with the folder: the named files exist inside it, and named schemas compile", (t) => {
  const good = folder(t, { "main.js": "export default {};", "kinds/buoy.json": { type: "object" } });
  assert.deepEqual(manifestProblems(minimal, { dir: good }), []);
  const bad = folder(t, { "kinds/buoy.json": "{ not json" });
  assert.deepEqual(manifestProblems(minimal, { dir: bad }), [
    '/entry in table-plugin.json: "main.js" is not a file of the plugin',
    `/contributes/objectKinds/buoy/dataSchema in table-plugin.json: "kinds/buoy.json" is no JSON Schema (${(() => {
      try {
        JSON.parse("{ not json");
      } catch (error) {
        return error.message;
      }
    })()})`,
  ]);
  const notASchema = folder(t, { "main.js": "", "kinds/buoy.json": { type: "colour" } });
  assert.match(manifestProblems(minimal, { dir: notASchema })[0], /dataSchema in table-plugin.json: "kinds\/buoy.json" is no JSON Schema/);
});

test("a document type's schema is a named file that must compile", (t) => {
  const withTypes = { ...minimal, types: { "plugin-state": { page: { schema: "schemas/page.json", schemaVersion: 1 } } } };
  const good = folder(t, { "main.js": "", "kinds/buoy.json": {}, "schemas/page.json": { type: "object" } });
  assert.deepEqual(manifestProblems(withTypes, { dir: good }), []);
  const missing = folder(t, { "main.js": "", "kinds/buoy.json": {} });
  assert.deepEqual(manifestProblems(withTypes, { dir: missing }), [
    '/types/plugin-state/page/schema in table-plugin.json: "schemas/page.json" is not a file of the plugin',
  ]);
});

test("readManifest reads a folder's manifest and throws on problems", (t) => {
  const dir = folder(t, { [MANIFEST_FILE]: minimal, "main.js": "", "kinds/buoy.json": {} });
  assert.deepEqual(readManifest(dir), minimal);
  const broken = folder(t, { [MANIFEST_FILE]: { ...minimal, entry: "gone.js" }, "kinds/buoy.json": {} });
  assert.throws(() => readManifest(broken), /"gone.js" is not a file of the plugin/);
});

test("two sheets for one kind are refused, as the table and the server refuse them", () => {
  const sheet = (kind, url) => ({ kind, url });
  const manifest = {
    manifestVersion: 2, id: "saga", version: "1.0.0", kind: "system", title: { en: "Saga" }, description: { en: "A saga." }, license: "MPL-2.0", api: "^1.0",
    frames: "frames/",
    sheets: [sheet("actor", "frames/a.html"), sheet("item", "frames/i.html"), sheet("actor", "frames/b.html")],
  };
  assert.deepEqual(manifestProblems(manifest), [
    "sheets[2].kind in table-plugin.json: 'actor' has a sheet already (sheets[0]): a kind opens one page, which can show each subtype in its own way",
  ]);
  assert.deepEqual(manifestProblems({ ...manifest, sheets: manifest.sheets.slice(0, 2) }), []);
});

// The same checks as test_schemas.py, with ajv: a second, independent 2020-12 implementation.
// Run: npm test (in protocol/).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, basename, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import YAML from "yaml";
import { API_VERSION, BASE_URI, PROTOCOL_VERSION, capabilities, conformanceDir, loadSchemas } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));

function makeAjv() {
  // strictTuples off: a content def's tuple may end in an optional item ([classes, path, transform?]
  // in content/v1/markerStyles.json), which strict mode reads as a forgotten bound.
  const ajv = new Ajv2020({ allErrors: true, strict: true, strictTypes: false, strictRequired: false, strictTuples: false });
  addFormats(ajv);
  // Annotations of this package: SPEC gaps (x-taflor-open), not validation keywords.
  ajv.addKeyword({ keyword: "x-taflor-open", schemaType: "string" });
  for (const schema of loadSchemas().values()) ajv.addSchema(schema);
  return ajv;
}

const ajv = makeAjv();
const validate = (name) => ajv.getSchema(name.startsWith("https://") ? name : BASE_URI + name);

function fixtures() {
  const out = [];
  for (const file of readdirSync(join(here, "fixtures")).sort()) {
    if (!file.endsWith(".json")) continue;
    for (const entry of JSON.parse(readFileSync(join(here, "fixtures", file), "utf8"))) out.push([file, entry]);
  }
  return out;
}

test("versions", () => {
  assert.equal(PROTOCOL_VERSION, 3);
  assert.match(API_VERSION, /^\d+\.\d+\.\d+$/);
  const py = readFileSync(join(here, "..", "taflor_protocol", "__init__.py"), "utf8");
  const pkg = JSON.parse(readFileSync(join(here, "..", "package.json"), "utf8"));
  const pyVersion = py.match(/^__version__ = "([^"]*)"$/m)[1];
  // scripts/version.py keeps both equal to VERSION, in each ecosystem's form.
  assert.equal(pkg.version, pyVersion.replace(/\.dev(\d+)$/, "-dev.$1"));
  assert.ok(py.includes(`PROTOCOL_VERSION = ${PROTOCOL_VERSION}\n`));
  assert.ok(py.includes(`API_VERSION = "${API_VERSION}"\n`));
});

test("version.js is browser-safe: no imports, so no Node API", async () => {
  const source = readFileSync(join(here, "..", "version.js"), "utf8");
  assert.doesNotMatch(source, /^\s*import\b|\bimport\(|\brequire\(/m);
  const constants = await import("../version.js");
  assert.equal(constants.PROTOCOL_VERSION, PROTOCOL_VERSION);
  assert.equal(constants.API_VERSION, API_VERSION);
});

test("every schema compiles", () => {
  for (const id of loadSchemas().keys()) assert.ok(validate(id), id);
});

test("fixtures validate as expected", () => {
  for (const [file, entry] of fixtures()) {
    const check = validate(entry.schema);
    assert.ok(check, `${file}: no schema ${entry.schema}`);
    entry.valid.forEach((data, index) => {
      assert.ok(check(data), `${entry.schema} valid[${index}]: ${ajv.errorsText(check.errors)}`);
    });
    for (const { why, data } of entry.invalid) {
      assert.equal(check(data), false, `${entry.schema} accepted invalid: ${why}`);
    }
  }
});

test("dispatchers agree with the message schemas", () => {
  for (const [, entry] of fixtures()) {
    for (const direction of ["client", "server"]) {
      const mine = entry.schema.startsWith(`protocol/v3/${direction}/`) ||
        (direction === "server" && ["protocol/v3/state.json", "protocol/v3/error.json"].includes(entry.schema));
      if (!mine) continue;
      const dispatch = validate(`protocol/v3/${direction}-message.json`);
      for (const data of entry.valid) assert.ok(dispatch(data), `${entry.schema}: ${ajv.errorsText(dispatch.errors)}`);
      for (const { why, data } of entry.invalid) {
        if (data.type === entry.valid[0].type) assert.equal(dispatch(data), false, `${entry.schema}: ${why}`);
      }
    }
  }
  const client = validate("protocol/v3/client-message.json");
  assert.equal(client({ type: "object.upserted", object: {} }), false);
  // A namespaced message: its envelope, any payload.
  assert.equal(client({ type: "x.sea-pack.gull-cry", payload: [1] }), true);
  assert.equal(client({ type: "x.sea-pack.gull-cry", anything: [1] }), false);
});

test("entry and kind ids: '<plugin>:<name>' for a plugin's, bare for the core's", () => {
  const def = (name) => ajv.compile({ $ref: `${BASE_URI}common/v1.json#/$defs/${name}` });
  const entry = def("entryId");
  const kind = def("kindId");
  for (const value of ["dice-skins:light", "sea-pack:handout-card", "markers:marker"]) {
    assert.ok(entry(value), value);
    assert.ok(kind(value), value);
  }
  for (const value of ["token", "image", "map", "note", "prop"]) {
    assert.equal(entry(value), false, value);
    assert.ok(kind(value), value);
  }
  for (const value of ["sea-pack.handout-card", "a:b:c", "x:marker", ":marker", "markers:", "Markers:marker", "markers:" + "m".repeat(33), ""]) {
    assert.equal(entry(value), false, value);
    assert.equal(kind(value), false, value);
  }
});

test("capability catalogue", () => {
  const data = JSON.parse(readFileSync(join(here, "..", "data", "capabilities.json"), "utf8"));
  assert.equal(data.$schema, `${BASE_URI}protocol/v${PROTOCOL_VERSION}/capabilities.json`);
  const check = validate(`protocol/v${PROTOCOL_VERSION}/capabilities.json`);
  assert.ok(check(data), ajv.errorsText(check.errors));
  assert.deepEqual([...capabilities().keys()],
    ["core", "players", "fog", "combat", "dice", "paths", "gminfo", "presence", "cursors", "view-pull", "docs", "rolls"]);
});

test("server hook catalogue", () => {
  // SPEC §9.3: server-hooks.json is valid and its names are unique.
  const data = JSON.parse(readFileSync(join(here, "..", "data", "server-hooks.json"), "utf8"));
  const check = validate("hooks/server/v1.json");
  assert.ok(check(data), ajv.errorsText(check.errors));
  const names = data.hooks.map((entry) => entry.name);
  assert.equal(new Set(names).size, names.length);
});

test("hook catalogue", () => {
  // SPEC §7.10.2: hooks.json is valid, names are unique, and every payload schema compiles with
  // its $refs resolved.
  const data = JSON.parse(readFileSync(join(here, "..", "data", "hooks.json"), "utf8"));
  const check = validate("manifest/hooks/v1.json");
  assert.ok(check(data), ajv.errorsText(check.errors));
  const names = data.hooks.map((entry) => entry.name);
  assert.equal(new Set(names).size, names.length);
  for (const entry of data.hooks) {
    assert.equal(entry.perFrame, false, entry.name);
    for (const key of ["payload", "context", "returns"]) {
      if (entry[key]) assert.doesNotThrow(() => ajv.compile(entry[key]), `${entry.name} ${key}`);
    }
  }
});

test("conformance scenarios", () => {
  const check = validate("conformance/v3/scenario.json");
  let count = 0;
  for (const version of readdirSync(conformanceDir).filter((d) => /^v\d+$/.test(d))) {
    for (const capability of readdirSync(join(conformanceDir, version))) {
      for (const file of readdirSync(join(conformanceDir, version, capability)).filter((f) => f.endsWith(".yaml"))) {
        const scenario = YAML.parse(readFileSync(join(conformanceDir, version, capability, file), "utf8"));
        assert.ok(check(scenario), `${file}: ${ajv.errorsText(check.errors)}`);
        assert.equal(scenario.scenario, basename(file, ".yaml"));
        assert.equal(scenario.capability, capability);
        assert.equal(`v${scenario.protocol}`, version);
        count += 1;
      }
    }
  }
  assert.ok(count >= 3);
});

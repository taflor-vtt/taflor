// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// The `skins` registry's defs (SPEC §7.6): a skin's tokens reach CSS custom properties, so each
// value matches its token's grammar, and nothing shaped like markup, url() or a declaration passes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const { SKIN_TOKENS, isSkinTokenValue, skinDefProblem } = await import("../../static/table/js/plugins/skinDefs.js");
const { Registries, RegistryError } = await import("../../static/table/js/plugins/registry.js");

const harbour = JSON.parse(readFileSync(new URL("../fixtures/plugins/fixture-skin/skins.json", import.meta.url), "utf8")).harbour;

test("the fixture skin is fine, and so is a skin with only a label", () => {
  assert.equal(skinDefProblem(harbour), null);
  assert.equal(skinDefProblem({ label: "skin.plain" }), null);
});

test("each token type has a strict grammar", () => {
  /** @type {Record<string, [string[], unknown[]]>} */
  const cases = {
    colour: [["#2f8f9d", "#2F8F9D", "#2f8f9dcc"], ["red", "#fff", "#2f8f9", "rgb(1, 2, 3)", "#2f8f9d;", " #2f8f9d", "#2f8f9d\n", 0x2f8f9d, null]],
    rgb: [["47, 143, 157", "0,0,0", "255, 255, 255"], ["256, 0, 0", "1, 2", "1, 2, 3, 4", "-1, 2, 3", "1 2 3", "1, 2, 3;", "rgb(1, 2, 3)"]],
    length: [["12px", "1.5rem", "420px", "2em", "2000px"], ["12", "12 px", "-4px", "2001px", "121rem", "calc(1px + 2px)", "1e3px", "12vw", "12px;"]],
    font: [["Georgia", "serif", '"IM Fell English", Georgia, serif', "Times New Roman, serif", "system-ui"],
      ["", "Georgia;", '"Georgia', "'Georgia'", "url(x)", "Georgia\\,", "a, b, c, d, e", "Georgia /**/", "1Font", "inherit", "var(--x)",
        "Georgia\n", "\nGeorgia", "Georgia,\nserif", "Georgia\u2028", "\ufeffGeorgia", "Georgia,  serif", " Georgia", "Georgia ,serif", "Georgia,\tserif"]],
  };
  for (const [type, [good, bad]] of Object.entries(cases)) {
    for (const value of good) assert.ok(isSkinTokenValue(/** @type {any} */ (type), value), `${type}: ${value}`);
    for (const value of bad) assert.ok(!isSkinTokenValue(/** @type {any} */ (type), value), `${type}: ${JSON.stringify(value)}`);
  }
  // Every token has one of these types.
  assert.ok(Object.values(SKIN_TOKENS).every((type) => type in cases));
});

test("injection-shaped values are refused, whichever token carries them", () => {
  const payloads = [
    "red;background:url(https://evil.example/x)",
    "#000}body{background:url(https://evil.example/x)",
    "url(https://evil.example/x)",
    "image-set(\"https://evil.example/x\" 1x)",
    "#000\\3b background:red",
    "</style><script>alert(1)</script>",
    'x"),url(https://evil.example/y',
    "#000/**/",
    "expression(alert(1))",
    "var(--table-cloth)",
  ];
  for (const token of Object.keys(SKIN_TOKENS)) {
    for (const value of payloads) {
      assert.match(String(skinDefProblem({ label: "x", tokens: { [token]: value } })), /which is not a \w+ value/, `${token}: ${value}`);
    }
  }
});

test("only known tokens, fields, defaults and a .css stylesheet", () => {
  const problem = (/** @type {Record<string, unknown>} */ change) => skinDefProblem({ ...harbour, ...change });
  assert.match(String(problem({ tokens: { "--table-z-menu": "1" } })), /not a skin token/);
  assert.match(String(problem({ tokens: { "--bs-primary": "#ffffff" } })), /not a skin token/);
  assert.match(String(problem({ tokens: { "--table-accent;color": "#ffffff" } })), /not a skin token/);
  assert.match(String(problem({ tokens: ["#ffffff"] })), /tokens that are not an object/);
  assert.match(String(problem({ markup: "<b>x</b>" })), /may have only label, stylesheet, tokens, defaults, not markup/);
  assert.match(String(problem({ label: 3 })), /needs a label/);
  assert.match(String(problem({ defaults: { frame: "<img src=x>" } })), /not an id/);
  assert.match(String(problem({ defaults: { frame: "classic", music: "jig" } })), /only frame and pattern/);
  for (const stylesheet of ["skin.css", "/static/table/plugins/x/skin.css?v=1.0.0-ab", "https://cdn.example/x/skin.css?v=1"]) {
    assert.equal(problem({ stylesheet }), null, stylesheet);
  }
  for (const stylesheet of ["javascript:alert(1)//.css", "data:text/css,body{}.css", "skin.js", 'skin.css");}', "skin .css", "skin.css#x", 3,
    "//evil.example/skin.css", "//evil.example/skin.css?v=1"]) {
    assert.match(String(problem({ stylesheet })), /not a \.css file/, String(stylesheet));
  }
});

test("the skins registry refuses a bad def and keeps a frozen copy of a good one", () => {
  const skins = new Registries().registry("skins");
  assert.equal(skins.dataDefs, true);
  assert.throws(() => skins.register("x:evil", { label: "x", tokens: { "--table-accent": "url(x)" } }, "x"),
    (error) => error instanceof RegistryError && /^skins: x:evil sets --table-accent/.test(error.message));
  const def = structuredClone(harbour);
  skins.register("x:harbour", def, "x");
  def.tokens["--table-accent"] = "url(x)";
  assert.equal(skins.get("x:harbour").tokens["--table-accent"], "#2f8f9d");
  assert.ok(Object.isFrozen(skins.get("x:harbour").tokens));
});

// markers, the marker styles as a bundled plugin (SPEC §7.16 row 4): the loader registers its
// data (the styles are data, not code), the core's readers (markerStyles.js, effectArt.js) find
// the styles in the registry, and the core's checks refuse a def that is not data. The marker
// kind it brings since row 8 (S4-E8c) has its own tests (test_kind.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const STYLES = JSON.parse(readFileSync(join(dir, "styles.json"), "utf8"));
const POSITION = ["pin", "bone", "ground-arrow", "banner", "footprint", "target", "exclamation", "treasure", "waypoint", "warning"];
const EFFECT = ["fire", "light", "smoke", "sparks", "magic-circle", "mist", "poison", "frost", "lightning", "portal", "clouds"];
/** A style's id in the registry and in a marker's data. */
const id = (/** @type {string} */ name) => `markers:${name}`;

// A small DOM: the art the core builds from the defs.
class Element {
  constructor(tag) {
    this.tag = tag;
    this.attributes = {};
    this.children = [];
    this.dataset = {};
    this.properties = {};
    this.classes = new Set();
    this.style = { setProperty: (key, value) => (this.properties[key] = value) };
    this.classList = { add: (...names) => names.forEach((name) => this.classes.add(name)) };
  }
  set className(value) {
    this.classes = new Set(value.split(" "));
  }
  setAttribute(key, value) {
    this.attributes[key] = value;
  }
  append(...children) {
    this.children.push(...children);
  }
  cloneNode() {
    const clone = new Element(this.tag);
    Object.assign(clone, { attributes: { ...this.attributes }, dataset: { ...this.dataset }, properties: { ...this.properties } });
    clone.classes = new Set(this.classes);
    clone.children = this.children.map((child) => child.cloneNode(true));
    return clone;
  }
}
globalThis.document = /** @type {any} */ ({
  documentElement: { lang: "en" },
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
});

const { registries, RegistryError } = await import("../../../static/table/js/plugins/registry.js");
const { MARKER_STYLES, checkMarkerDef, markerArt, markerStyleLabel, resolveMarkerStyle } = await import("../../../static/table/js/objects/markerStyles.js");
const { effectArt } = await import("../../../static/table/js/objects/effectArt.js");

test("the manifest declares its styles and data, the kind's code and its stylesheets", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client", "the marker kind is code (row 8); the styles stay data");
  assert.equal(manifest.entry, "main.js");
  assert.deepEqual(manifest.styles, ["effects.css", "picker.css"]);
  assert.deepEqual(manifest.contributes.markerStyles.names, [...POSITION, ...EFFECT]);
  assert.deepEqual(Object.keys(STYLES), [...POSITION, ...EFFECT], "the data has every declared style, in order");
  // The data names its styles and labels by the short name, and the core's groups stay bare.
  for (const [name, def] of Object.entries(STYLES)) {
    assert.equal(def.group, POSITION.includes(name) ? "marker-position" : "marker-effect", name);
    assert.equal(def.label, `marker.style.${name}`);
  }
});

test("the loader registers the 21 styles in their order", async () => {
  // The core has none of its own (the sea's are sea-pack's, D18).
  assert.deepEqual(MARKER_STYLES.position, [], "before: none");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assert.equal(mounted.state, "active");
    const styles = registries.registry("markerStyles");
    const bundled = { ...manifest, bundled: true };
    assertRegisteredAsDeclared(registries, bundled);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, bundled);
    for (const name of [...POSITION, ...EFFECT]) {
      assert.equal(styles.owner(id(name)), "markers", name);
      assert.equal(styles.has(name), false, `${name}: a bare name is the core's`);
    }
    assert.deepEqual(MARKER_STYLES.position, POSITION.map(id));
    assert.deepEqual(MARKER_STYLES.effect, EFFECT.map(id));
    assert.equal(markerStyleLabel(id("ground-arrow")), "Ground arrow");

    // The art, built from the data: a position glyph of paths, an effect of layers and a drawing.
    const banner = markerArt("position", id("banner"));
    assert.equal(banner.tag, "svg");
    assert.ok(banner.classes.has("table-marker__glyph--sway"));
    assert.equal(banner.children.length, STYLES.banner.parts.length);
    assert.deepEqual(banner.children.map((part) => part.attributes.d), STYLES.banner.parts.map(([, d]) => d));
    const frost = effectArt(id("frost"));
    // The core writes the id into the class through cssId, as the plugin's stylesheet names it.
    assert.ok(frost.classes.has("table-effect--markers--frost"));
    assert.equal(frost.children.filter((child) => child.tag === "span").length, 7);
    const drawing = frost.children.at(-1);
    assert.equal(drawing.tag, "svg");
    assert.equal(drawing.attributes.viewBox, "0 0 100 100");
    const lightning = effectArt(id("lightning")).children.at(-1);
    assert.deepEqual(lightning.children.map((bolt) => bolt.properties["--i"]), ["0", "1", "2"], "--vars set custom properties");

    // An unknown style falls back (R-2): the pin, a light, the group's first for a stored marker.
    assert.ok(markerArt("position", "gone").classes.has("table-marker__glyph--sway"));
    assert.equal(markerArt("position", "gone").children.length, STYLES.pin.parts.length);
    assert.ok(effectArt("gone").classes.has("table-effect--markers--light"));
    assert.ok(effectArt("frost").classes.has("table-effect--markers--light"), "a bare name is the core's, which has no frost");
    assert.deepEqual(resolveMarkerStyle("effect", "gone"), { group: "effect", style: id("fire") });
    assert.deepEqual(resolveMarkerStyle("position", id("fire")), { group: "position", style: id("pin") }, "a style of the other group");
    assert.deepEqual(resolveMarkerStyle("nope", id("banner")), { group: "position", style: id("banner") });
  } finally {
    await mounted.unmount();
  }
  // Without the plugin no style is left: a stored one names none, and the art is empty.
  assert.deepEqual(MARKER_STYLES.position, []);
  assert.deepEqual(MARKER_STYLES.effect, []);
  assert.deepEqual(resolveMarkerStyle("position", id("pin")), { group: "position", style: "" });
  assert.equal(effectArt(id("fire")).children.length, 0);
});

test("a def that is not data of the allowed shape is refused", () => {
  const refused = (def, why) => assert.throws(() => checkMarkerDef(def, "x"), RegistryError, why);
  const effect = (drawing) => ({ group: "marker-effect", layers: [["glow", 1]], drawing });
  const svg = (...children) => ["svg", { viewBox: "0 0 100 100" }, children];
  // Every style of the plugin passes.
  for (const [name, def] of Object.entries(STYLES)) checkMarkerDef(def, id(name));
  refused(null, "no object");
  refused({ group: "marker-other", motion: "bob", parts: [["mk-m", "M0 0Z"]] }, "an unknown group");
  refused({ group: "marker-position", motion: "spin", parts: [["mk-m", "M0 0Z"]] }, "an unknown motion");
  refused({ group: "marker-position", motion: "bob", parts: [] }, "no parts");
  refused({ group: "marker-position", motion: "bob", parts: [["mk-m", "M0 0Z", "url(#x)"]] }, "a transform that is no transform");
  refused({ group: "marker-position", motion: "bob", parts: [["mk-m\"onload", "M0 0Z"]] }, "a class with a quote");
  refused({ group: "marker-position", motion: "bob", parts: [["mk-m", "javascript:alert(1)"]] }, "a path that is no path");
  refused({ group: "marker-effect", layers: [["glow", 99]] }, "too many layers of a kind");
  refused({ group: "marker-effect", layers: [] }, "neither layers nor a drawing");
  refused(effect(["g", {}]), "a drawing whose root is no svg");
  // The whitelist: no script, foreign content, links, styles or event handlers.
  refused(effect(svg(["script", {}])), "a script");
  refused(effect(svg(["foreignObject", {}])), "foreign content");
  refused(effect(svg(["use", { href: "#a" }])), "a use element");
  refused(effect(svg(["path", { d: "M0 0", onclick: "alert(1)" }])), "an event handler");
  refused(effect(svg(["path", { d: "M0 0", onload: "alert(1)" }])), "an event handler");
  refused(effect(svg(["a", { href: "https://example.org" }])), "a link");
  refused(effect(svg(["path", { d: "M0 0", href: "#a" }])), "an href, even a local one");
  refused(effect(svg(["path", { d: "M0 0", "xlink:href": "#a" }])), "an xlink:href");
  refused(effect(svg(["path", { d: "M0 0", style: "fill:red" }])), "a style attribute");
  refused(effect(svg(["path", { d: "M0 0", fill: "url(https://x)" }])), "an attribute off the list");
  refused(effect(svg(["path", { class: "a\" onload=\"x" }])), "a quote in a value");
  refused(effect(svg(["path", { class: "Fire(1)" }])), "a class off the class pattern");
  refused(effect(svg(["g", { "--vars": { color: "red" } }])), "a variable that is no custom property");
  refused(effect(svg(["g", { "--vars": { "--i": "1;background:url(x)" } }])), "a variable value that is no number");
  let deep = ["g", {}];
  for (let level = 0; level < 10; level++) deep = ["g", {}, [deep]];
  refused(effect(svg(deep)), "a drawing nested too deep");
  refused(effect(svg(...Array.from({ length: 700 }, () => ["path", { d: "M0 0" }]))), "a drawing too large");
  // And the registry applies the check to every registration, a plugin's or the core's.
  assert.throws(() => registries.registry("markerStyles").register("x:evil", effect(svg(["script", {}])), "x"), RegistryError);
  assert.equal(registries.registry("markerStyles").has("x:evil"), false);
});

test("the registry keeps a frozen copy of each def: what was checked is what stays", () => {
  const styles = registries.registry("markerStyles");
  const parts = [["mk-m", "M0 0Z"]];
  // A frozen top with a live inside, and a getter that would answer differently later.
  let calls = 0;
  const def = Object.freeze({ group: "marker-position", motion: "bob", parts, get label() { return ++calls > 1 ? "x".repeat(500) : "marker.style.pin"; } });
  const drop = styles.register("x:frozen-test", def, "x");
  try {
    const stored = styles.get("x:frozen-test");
    assert.notEqual(stored, def);
    assert.equal(stored.label, "marker.style.pin");
    assert.ok(Object.isFrozen(stored) && Object.isFrozen(stored.parts) && Object.isFrozen(stored.parts[0]));
    parts[0][1] = "javascript:alert(1)";
    assert.equal(stored.parts[0][1], "M0 0Z", "the caller's later change does not reach the registry");
    assert.throws(() => { stored.parts[0][1] = "M1 1Z"; }, TypeError);
  } finally {
    drop();
  }
  assert.throws(() => styles.register("x:fn", { group: "marker-position", motion: "bob", parts, build() {} }, "x"), RegistryError, "no functions");
});

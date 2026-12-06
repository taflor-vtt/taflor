// The bundled plugin paths through @taflor/testkit (SPEC §7.15): it registers the path styles,
// motions and end markers it declares, in the core's groups and in the menus' order, and the
// core draws them (`pathSwatch.js`, the renderer of the picker and the table).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

await import("../../../tests/js/dom.mjs");
// The motions watch the page's visibility.
Object.assign(document.documentElement, { classList: { toggle() {} } });
const { pathStyle, pathStyleIds } = await import("../../../static/table/js/objects/pathStyles.js");
const { motionFits, pathMotionIds } = await import("../../../static/table/js/objects/pathMotions.js");
const { pathMarkerIds, renderPathExtras } = await import("../../../static/table/js/objects/pathExtras.js");
const { pathStyleSwatch } = await import("../../../static/table/js/objects/pathSwatch.js");
// The page's registries, which the core's readers above use.
const { registries } = await import("../../../static/table/js/plugins/registry.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `paths:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };
const { pathStyles: STYLES, pathMotions: MOTIONS, pathMarkers: MARKERS } = manifest.contributes;
/** An entry's id in the registries and in a path's data. */
const id = (/** @type {string} */ name) => `paths:${name}`;
// The core has no styles of its own (the sea's are sea-pack's, D18).
const CORE_STYLES = [];

test("the manifest: a client plugin with code, its stylesheet and the names it registers", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client");
  assert.deepEqual(manifest.styles, ["paths.css"]);
  assert.equal(STYLES.length, 34);
  assert.equal(MOTIONS.length, 15);
  assert.deepEqual(MARKERS, ["arrow", "dot", "cross", "flag"]);
});

test("it registers what it declares, in the core's groups, between the core's entries", async () => {
  assert.deepEqual(pathStyleIds(), CORE_STYLES, "before: the core's styles only");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assertRegisteredAsDeclared(mounted.registry, plugin);
    assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
    const registry = mounted.registry;
    for (const [name, names, prefix] of /** @type {const} */ ([["pathStyles", STYLES, "style"], ["pathMotions", MOTIONS, "motion"], ["pathMarkers", MARKERS, "marker"]])) {
      for (const short of names) {
        const def = registry.registry(name).get(id(short));
        assert.equal(registry.registry(name).owner(id(short)), manifest.id, short);
        assert.equal(registry.registry(name).has(short), false, `${short}: a bare name is the core's`);
        assert.equal(def.label, `path.${prefix}.${short}`, short);
        // The groups are the core's, so they stay bare.
        if (def.group) assert.ok(registry.groups.has(def.group), `${short}: group ${def.group}`);
      }
    }
    for (const short of STYLES) assert.match(pathStyle(id(short)).group, /^path-(lines|tracks|nature|magic|directional|map)$/, short);
    // The menus: the plugin's in its order, the core's fallbacks first (`none` and `own` are the core's).
    assert.deepEqual(pathStyleIds(), [...STYLES.map(id), ...CORE_STYLES]);
    assert.deepEqual(pathMotionIds(), ["none", "own", ...MOTIONS.map(id)]);
    assert.deepEqual(pathMarkerIds(), ["none", ...MARKERS.map(id)]);
    // An unknown style draws as solid (R-2), the plugin's.
    assert.equal(pathStyle("gone"), pathStyle(id("solid")));
  } finally {
    await mounted.unmount();
  }
  assert.deepEqual(pathStyleIds(), CORE_STYLES, "unmounted: the core's styles remain");
  const plain = pathStyle(id("footprints"));
  assert.equal(plain.label, "path.style.solid", "and an unknown style draws as a plain line");
  const svg = pathStyleSwatch(id("footprints"), { seed: "test", data: {} });
  assert.equal(svg.children[0].children.length, 1, "one stroke");
});

test("every style draws, still and with its own motion, and every marker at both ends", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    for (const short of STYLES) {
      for (const motion of ["none", "own"]) {
        if (!motionFits(pathStyle(id(short)), motion)) continue;
        const svg = pathStyleSwatch(id(short), { seed: "test", data: { motion } });
        const drawing = svg.children[0];
        assert.ok(drawing.children.length > 0, `${short} (${motion}) draws nothing`);
      }
    }
    for (const short of MARKERS) {
      const svg = pathStyleSwatch(id("solid"), { seed: "test", data: { start: id(short), end: id(short) }, render: renderPathExtras });
      const uses = (/** @type {any} */ node) => (node.tagName === "USE" ? 1 : 0) + node.children.reduce((sum, child) => sum + uses(child), 0);
      assert.equal(uses(svg), 2, `${short}: one stamp at each end`);
    }
  } finally {
    await mounted.unmount();
  }
});

test("every stamp the styles and markers name is the plugin's own artwork", () => {
  const source = ["styles.js", "markers.js"].map((file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8")).join("\n");
  const stamps = readFileSync(new URL("../stamps.js", import.meta.url), "utf8");
  const defined = new Set([...stamps.matchAll(/^ {2}([a-zA-Z]+): \{/gm)].map((match) => match[1]));
  const named = new Set([...source.matchAll(/name: "([a-zA-Z]+)"/g), ...source.matchAll(/mark\(ctx, "([a-zA-Z]+)"/g)].map((match) => match[1]));
  // track(ctx, "<stamp>", ...) names a stamp too.
  for (const match of source.matchAll(/track\(ctx, "([a-zA-Z]+)"/g)) named.add(match[1]);
  assert.ok(named.size > 20, [...named].join());
  for (const name of named) assert.ok(defined.has(name), `stamp ${name}`);
});

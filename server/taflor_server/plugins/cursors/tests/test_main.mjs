// The bundled plugin cursors through @taflor/testkit (SPEC §7.15): its ghost cursor styles and
// their stylesheet.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `cursors:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };
const { SHAPES } = await import("../shapes.js");

test("the manifest is valid and declares every style it draws", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.cursorStyles, Object.keys(SHAPES));
  assert.deepEqual(manifest.styles, ["cursors.css"]);
});

test("it registers its styles as cursors:<name> after the core's, with their trails, and takes them back", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, plugin);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
  const styles = mounted.registry.registry("cursorStyles");
  // The core's arrow comes first (the seafaring styles are sea-pack's).
  assert.deepEqual(styles.list().slice(0, 2).map((entry) => entry.id), ["arrow", `cursors:${manifest.contributes.cursorStyles[0]}`]);
  for (const name of manifest.contributes.cursorStyles) {
    const id = `cursors:${name}`;
    const def = styles.get(id);
    assert.equal(styles.owner(id), "cursors", id);
    assert.equal(def.label, `cursor.style.${name}`, id);
    assert.equal(def.hotspot.length, 2, id);
    assert.doesNotMatch(def.svg, /<script|\son\w+=|javascript:/i, id);
  }
  // A trail is the core's ghost trail, not a registry entry, so it stays bare.
  assert.equal(styles.get("cursors:wand").trail, "sparkle");
  assert.equal(styles.get("cursors:comet").trail, "comet");
  assert.equal(styles.has("hand"), false, "a bare name is the core's");
  await mounted.unmount();
  assert.equal(styles.has("cursors:hand"), false);
  assert.equal(styles.has("arrow"), true);
});

test("the stylesheet paints the parts only its styles use", () => {
  const css = readFileSync(new URL("../cursors.css", import.meta.url), "utf8");
  const core = readFileSync(new URL("../../../static/table/css/table.css", import.meta.url), "utf8");
  for (const [id, { svg }] of Object.entries(SHAPES)) {
    for (const [, name] of svg.matchAll(/class="([^"]+)"/g)) {
      for (const part of name.split(" ")) assert.ok(css.includes(`.${part}`) || core.includes(`.${part}`), `${id}: ${part}`);
    }
  }
  // The core's class carries a style's id through cssId: `table-cursor--cursors--<name>`.
  for (const name of Object.keys(SHAPES)) {
    assert.ok(!new RegExp(`\\.table-cursor--${name}(?![\\w-])`).test(css), `${name}: a selector on the bare class .table-cursor--${name} is left`);
  }
  assert.ok(/\.table-cursor--cursors--wisp[\s.{:]/.test(css));
  assert.ok(!css.includes("\\:"), "no escaped colons");
});

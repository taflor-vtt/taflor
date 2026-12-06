// The bundled plugin pings through @taflor/testkit (SPEC §7.15): its ping styles, their markup
// and their stylesheet.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `pings:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };
// After the kit: it resolves `@taflor/api` for the plugin's modules.
const { STYLES } = await import("../styles.js");
const css = readFileSync(new URL("../pings.css", import.meta.url), "utf8");

test("the manifest is valid and declares every style it draws", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.pingStyles, Object.keys(STYLES));
  assert.deepEqual(manifest.styles, ["pings.css"]);
});

test("it registers its styles as pings:<name> after the core's, and takes them back", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, plugin);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
  const styles = mounted.registry.registry("pingStyles");
  // The core's ripple comes first (the seafaring styles are sea-pack's).
  assert.deepEqual(styles.list().slice(0, 2).map((entry) => entry.id), ["ripple", `pings:${manifest.contributes.pingStyles[0]}`]);
  for (const name of manifest.contributes.pingStyles) {
    const id = `pings:${name}`;
    assert.equal(styles.owner(id), "pings", id);
    assert.equal(styles.get(id).label, `ping.style.${name}`, id);
  }
  assert.equal(styles.has("beacon"), false, "a bare name is the core's");
  await mounted.unmount();
  assert.equal(styles.has("pings:beacon"), false);
  assert.equal(styles.has("ripple"), true);
});

test("the stylesheet names its styles as the core's class carries them: table-ping--pings--<name>", () => {
  for (const name of manifest.contributes.pingStyles) {
    assert.ok(!new RegExp(`\\.table-ping--${name}(?![\\w-])`).test(css), `${name}: a selector on the bare class .table-ping--${name} is left`);
  }
  assert.ok(/\.table-ping--pings--beacon[\s.{:]/.test(css));
  assert.ok(!css.includes("\\:"), "no escaped colons");
});

test("each style's markup is fixed: the same parts every time, no user data, nothing to run", () => {
  for (const [id, markup] of Object.entries(STYLES)) {
    const html = markup();
    assert.equal(markup(), html, id);
    assert.ok(html.length > 0, id);
    assert.doesNotMatch(html, /<script|\son\w+=|javascript:/i, id);
    // Every part class the markup uses has a rule here or in the core.
    for (const [, name] of html.matchAll(/class="([^"]+)"/g)) {
      for (const part of name.split(" ")) assert.ok(css.includes(`.${part}`) || CORE_PARTS.has(part), `${id}: ${part}`);
    }
  }
});

/** The parts the core styles (table.css): the helpers' shape, box, ring and dot, and the parts the sea pings share. */
const CORE_PARTS = new Set(["table-ping__shape", "table-ping__circle", "table-ping__box", "table-ping__ring", "table-ping__dot",
  "table-ping__ground", "table-ping__drop", "table-ping__flash", "table-ping__north", "table-ping__rachis"]);

// The bundled plugin props-basic through @taflor/testkit (SPEC §7.15): it registers the candle and
// the lamp the server's props name as `procedural`, and the core builds them with three.js;
// without the plugin such a prop draws as a neutral placeholder.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const THREE = await import("../../../static/table/js/vendor/three-0.169.0.module.min.js");
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { buildProcedural, proceduralBuilder } = await import("../../../static/table/js/props/procedural.js");

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `props-basic:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };

/** @param {any} object */
const meshes = (object) => {
  let count = 0;
  object.traverse((/** @type {any} */ child) => (count += child.isMesh ? 1 : 0));
  return count;
};

test("the manifest: a client plugin with code that builds the candle and the lamp", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client");
  assert.deepEqual(manifest.contributes, { props: ["candle", "lamp"] });
});

test("it registers its builders as props-basic:<name>, and the core builds them; without it a placeholder", async () => {
  assert.equal(proceduralBuilder("props-basic:candle"), null);
  const before = buildProcedural(THREE, "props-basic:candle", 0.12);
  assert.equal(meshes(before.object), 1, "the placeholder: one plain drum");
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assertRegisteredAsDeclared(mounted.registry, plugin);
    assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
    for (const name of manifest.contributes.props) {
      assert.equal(registries.registry("props").owner(`props-basic:${name}`), manifest.id, name);
      assert.equal(typeof proceduralBuilder(`props-basic:${name}`), "function", name);
      assert.equal(proceduralBuilder(name), null, `${name}: a bare name is the core's`);
    }
    const candle = buildProcedural(THREE, "props-basic:candle", 0.12);
    assert.equal(meshes(candle.object), 10, "dish, rim, pillar, four drips, wick, the flame and its core");
    assert.deepEqual(candle.anchor.toArray(), [0, 0.125, 0]);
    const lamp = buildProcedural(THREE, "props-basic:lamp", 0.35);
    assert.equal(meshes(lamp.object), 7);
    assert.deepEqual(lamp.anchor.toArray(), [0, 0.3, 0]);
  } finally {
    await mounted.unmount();
  }
  assert.equal(proceduralBuilder("props-basic:lamp"), null, "unmounted: gone again");
});

test("the candle's flame flickers with the noise; the lamp stays still", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    const candle = buildProcedural(THREE, "props-basic:candle", 0.12);
    const flame = candle.object.children.at(-1);
    candle.flicker(1);
    assert.deepEqual(flame.scale.toArray().map((v) => Math.round(v * 100) / 100), [0.92, 1.22, 0.92]);
    assert.equal(Math.round(flame.rotation.z * 100) / 100, 0.06);
    candle.flicker(0);
    assert.deepEqual(flame.scale.toArray(), [1, 1, 1]);
    const lamp = buildProcedural(THREE, "props-basic:lamp", 0.35);
    const json = JSON.stringify(lamp.object.toJSON().object);
    lamp.flicker(1);
    assert.equal(JSON.stringify(lamp.object.toJSON().object), json);
  } finally {
    await mounted.unmount();
  }
});

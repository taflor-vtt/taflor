// The bundled plugin effects-wonders through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  assertOwnNamespace,
  assertRegisteredAsDeclared,
  mountPlugin,
  readManifest,
  runEffect,
} from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// A bundled base plugin: its ids are `<plugin>:<name>` like any plugin's.
const plugin = { ...manifest, bundled: true };

test("it registers the effects it declares, in the core's groups, stilled by table-effect", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, plugin);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, plugin);
  const effects = mounted.registry.registry("tableEffects");
  for (const name of manifest.contributes.tableEffects) {
    const id = `${manifest.id}:${name}`;
    const def = effects.get(id);
    assert.equal(effects.owner(id), manifest.id, id);
    assert.equal(effects.has(name), false, `${name}: a bare name is the core's`);
    // The perf key and the groups are the core's, so they stay bare.
    assert.equal(def.perfKey, "table-effect", id);
    assert.match(def.group, /^effect-[a-z-]+$/, id);
    assert.ok(mounted.registry.groups.has(def.group), `${id}: group ${def.group}`);
    assert.equal(def.label, `effect.${name}`, id);
  }
  await mounted.unmount();
  assert.deepEqual(effects.list().filter((entry) => entry.owner === manifest.id), []);
});

test("every effect draws its frames and a still, on both layers, weak and strong", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  const effects = mounted.registry.registry("tableEffects");
  for (const name of manifest.contributes.tableEffects) {
    for (const [layer, intensity, width, height] of /** @type {const} */ ([["below", 0.1, 390, 844], ["above", 1, 1920, 1080]])) {
      const run = runEffect(effects.get(`${manifest.id}:${name}`), { frames: 30, layer, intensity, width, height, camX: 120, camY: -40, zoom: 1.5 });
      assert.ok(run.calls.size > 0, `${name} draws nothing`);
    }
  }
  await mounted.unmount();
});

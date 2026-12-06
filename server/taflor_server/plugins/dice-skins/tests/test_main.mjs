// The dice-skins plugin's own tests, through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";
import { FAMILIES, SKINS } from "../skins.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");

test("the manifest is valid and declares every skin and family it registers", () => {
  const manifest = readManifest(dir);
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.deepEqual(manifest.contributes.diceSkins, Object.keys(SKINS));
  assert.deepEqual(manifest.contributes.groups, FAMILIES.map((family) => `dice-${family}`));
});

test("it registers its skins and groups as dice-skins:<name>, each skin in its family's group, and the groups in order", async () => {
  const mounted = await mountPlugin(readManifest(dir), { dir, bundled: true });
  const manifest = { ...readManifest(dir), bundled: true };
  assertRegisteredAsDeclared(mounted.registry, manifest);
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, manifest);
  const skins = mounted.registry.registry("diceSkins");
  assert.equal(skins.list().filter((entry) => entry.owner === "dice-skins").length, 43);
  const groups = mounted.registry.groups;
  assert.deepEqual(
    FAMILIES.map((family) => groups.get(`dice-skins:dice-${family}`)),
    FAMILIES.map((family, order) => ({ label: `dice.family.${family}`, order })),
  );
  assert.equal(groups.has("dice-gem"), false, "a bare group is the core's");
  const light = skins.get("dice-skins:light");
  assert.deepEqual([light.label, light.group, light.face], ["dice.skin.light", "dice-skins:dice-classic", "#f3ecdc"]);
  assert.equal(skins.has("light"), false, "a bare name is the core's");
  for (const name of Object.keys(SKINS)) {
    const def = skins.get(`dice-skins:${name}`);
    assert.ok(FAMILIES.includes(def.group.replace(/^dice-skins:dice-/, "")), `${name} is in one of the families`);
    assert.match(def.face, /^#[0-9a-f]{6}$/);
    assert.equal(typeof def.roughness, "number");
  }
  // The pixel skin measures its own numerals for the core and needs no halo.
  const pixel = skins.get("dice-skins:pixel");
  assert.equal(pixel.halo, false);
  const box = pixel.numeralBox("12");
  assert.ok(box.left < 0.5 && box.right > 0.5 && box.top < 0.53 && box.bottom > 0.53);
  await mounted.unmount();
  assert.equal(skins.list().filter((entry) => entry.owner === "dice-skins").length, 0);
});

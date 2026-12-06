// The standard plugin's own tests, through @taflor/testkit (SPEC §7.15).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";
import { evaluate, initiative, MAX_DICE, parse } from "../standard.js";

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");

/** A random source that returns these values in turn. */
const sequence = (...values) => () => values.shift() ?? 0;

test("the manifest is valid; it registers the system standard as standard:standard", async () => {
  const manifest = readManifest(dir);
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, { ...manifest, bundled: true });
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, { ...manifest, bundled: true });
  const systems = mounted.registry.registry("diceSystems");
  assert.deepEqual(systems.get("standard:standard"), { parse, evaluate, initiative });
  assert.equal(systems.has("standard"), false, "a bare name is the core's");
  await mounted.unmount();
  assert.equal(systems.get("standard:standard"), undefined);
});

test("it parses NdS and NdS±M like the server's core, and nothing else", () => {
  assert.deepEqual(parse(" 2d6+1 "), { expression: "2d6+1", count: 2, sides: 6, modifier: 1 });
  assert.deepEqual(parse("d20"), { expression: "d20", count: 1, sides: 20, modifier: 0 });
  assert.deepEqual(parse("3W6 - 2"), { expression: "3W6 - 2", count: 3, sides: 6, modifier: -2 });
  assert.equal(parse(`${MAX_DICE}d6`).count, MAX_DICE);
  for (const bad of ["", "2d", "d1", "0d6", `${MAX_DICE + 1}d6`, "2d6!", "2d6+1d4", "d6x2", null]) {
    assert.throws(() => parse(/** @type {any} */ (bad)), RangeError, String(bad));
  }
});

test("it sums the faces and the modifier; nothing explodes and there are no classes", () => {
  const result = evaluate(parse("3d6-1"), {}, sequence(0, 0.999, 0.5));
  assert.deepEqual(result, {
    expression: "3d6-1",
    dice: [
      { sides: 6, value: 1, exploded: false },
      { sides: 6, value: 6, exploded: false },
      { sides: 6, value: 4, exploded: false },
    ],
    total: 10,
    classes: [],
    detail: { modifier: -1 },
  });
  const d20 = evaluate(parse("d20"), {}, sequence(0.999));
  assert.deepEqual([d20.dice, d20.total], [[{ sides: 20, value: 20, exploded: false }], 20]);
});

test("initiative is entered by hand unless the source's record names its own", () => {
  assert.equal(initiative(null), null);
  assert.equal(initiative({ name: "Sir Aldric" }), null);
  assert.deepEqual(initiative({ initiative: { expression: "1d6+2", tiebreak: [3] } }), { expression: "1d6+2", tiebreak: [3] });
});

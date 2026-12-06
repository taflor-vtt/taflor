// objectSource.js: the one reader of the v2 object fields `source`, `owner` and `meta` (SPEC §5.4,
// §6.5): provider kinds and picker groups, the host's meta key from the page config, and the
// owner parsed once per upsert (P-7).
import assert from "node:assert/strict";
import test from "node:test";

const {
  CHARACTER_KINDS, FOE_KINDS, hostMeta, isCharacter, isOwner, isPcSource, ownerOf, rollActor, sameSource, setHostId,
  sourceGroup, sourceIdOf, sourceRef,
} = await import("../../static/table/js/objectSource.js");

test("kinds: the provider's own and the picker's names both count", () => {
  for (const kind of ["character", "npc"]) assert.ok(CHARACTER_KINDS.has(kind), kind);
  for (const kind of ["foe", "plot_foe", "world_foe"]) assert.ok(FOE_KINDS.has(kind), kind);
  const npc = { source: sourceRef("p", "character", 21) };
  assert.equal(sourceIdOf(npc, CHARACTER_KINDS), "21");
  assert.equal(isCharacter(npc, 21), true);
  assert.equal(isCharacter({ source: sourceRef("p", "pet", 21) }, 21), false);
  assert.equal(sourceGroup({ kind: "character", group: "npc" }), "npc");
  assert.equal(sourceGroup({ kind: "pet" }), "pet");
  assert.equal(isPcSource({ kind: "character" }), true);
  assert.equal(isPcSource({ kind: "character", group: "npc" }), false);
  assert.equal(isPcSource({ kind: "pet" }), false);
  assert.ok(sameSource(sourceRef("p", "foe", 5), { provider: "p", kind: "foe", id: "5" }));
  assert.ok(!sameSource(sourceRef("p", "foe", 5), { provider: "q", kind: "foe", id: "5" }));
  assert.deepEqual(rollActor({ source: sourceRef("p", "pet", 9) }), sourceRef("p", "pet", 9));
  assert.equal(rollActor({ source: sourceRef("p", "foe", 9) }), null);
});

test("the owner is read once per upsert and never trusted beyond integers", () => {
  const wire = { user_ids: [3, "4", 5.5, 6], frame_user_id: "3" };
  const object = { owner: wire };
  const owner = ownerOf(object);
  assert.deepEqual(owner, { userIds: [3, 6], frameUserId: null });
  assert.equal(ownerOf({ ...object }), owner, "a shallow copy of the same upsert answers from the cache");
  assert.notEqual(ownerOf({ owner: { ...wire } }), owner, "a new upsert is read again");
  assert.equal(isOwner(object, 6), true);
  assert.equal(isOwner(object, 4), false);
  assert.equal(isOwner({ owner: null }, 3), false);
  assert.deepEqual(ownerOf({}), { userIds: [], frameUserId: null });
});

test("the host's additions are read under the page config's host id", () => {
  const object = { meta: { host: { mark: 1 }, standin: { mark: 2 } } };
  assert.deepEqual(hostMeta(object), { mark: 1 }, "the default key is the server's default host id");
  setHostId("standin");
  assert.deepEqual(hostMeta(object), { mark: 2 });
  setHostId(null);
  assert.deepEqual(hostMeta(object), { mark: 2 }, "a missing host id leaves the key alone");
  assert.deepEqual(hostMeta({}), {});
  setHostId("host");
});

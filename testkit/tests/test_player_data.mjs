// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// playerData against the cases the server is tested with (tests/test_ext_policies.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { playerData } from "../index.js";

const CASES = new URL("../../server/taflor_server/tests/fixtures/player_data.json", import.meta.url);

for (const { name, dataPolicies, object, data } of JSON.parse(readFileSync(CASES, "utf8"))) {
  test(name, () => {
    const before = structuredClone(object);
    assert.deepEqual(playerData({ id: "p", dataPolicies }, object), data);
    assert.deepEqual(object, before);
  });
}

test("other plugins' parts stay, and an unknown when field throws", () => {
  const object = { kind: "token", data: { ext: { p: { a: 1 }, other: { a: 1 } } } };
  const policy = { kind: "token", key: "a", visible_to: "gm" };
  assert.deepEqual(playerData({ id: "p", dataPolicies: [policy] }, object), { ext: { other: { a: 1 } } });
  assert.throws(() => playerData({ id: "p", dataPolicies: [{ ...policy, when: { "data.a": 1 } }] }, object), /data\.a/);
});

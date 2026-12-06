// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// fakeHost(): a ClientHost as the client's own readClientHost builds it.
import assert from "node:assert/strict";
import test from "node:test";

import { fakeHost } from "../index.js";

test("a GM at the offline table by default, with the offline capabilities", () => {
  const host = fakeHost();
  assert.deepEqual(host.identity.me, { userId: 1, role: "gm", name: "Tester", locked: false });
  assert.deepEqual(host.identity.gmIds, [1]);
  assert.deepEqual(host.identity.members, [{ userId: 1, role: "gm", name: "Tester" }]);
  assert.ok(host.capabilities instanceof Set && host.capabilities.has("core") && host.capabilities.has("fog"));
  assert.deepEqual([host.i18n, host.theme, host.prefs, host.files], [{ lang: "en" }, { skin: "" }, null, null]);
  assert.equal(host.tokens, undefined, "a provider the options don't name is missing");
});

test("roles, members, capabilities and providers as the page config has them", () => {
  const host = fakeHost({
    role: "player",
    userId: 7,
    members: [{ userId: 3, role: "gm", name: "GM" }, { userId: 7, role: "player", name: "Ada" }],
    capabilities: ["core"],
    lang: "de",
    host: { tokens: { sourcesUrl: "/sources/" }, rolls: { url: "/rolls/" }, files: { uploadUrl: "/up/" } },
  });
  assert.deepEqual([host.identity.me.role, host.identity.me.userId, host.identity.gmIds], ["player", 7, []]);
  assert.equal(host.identity.members.length, 2);
  assert.deepEqual([...host.capabilities], ["core"]);
  assert.equal(host.i18n.lang, "de");
  // The providers have the client's methods; their URLs stay inside them.
  assert.deepEqual(Object.keys(host.tokens).sort(), ["list", "portrait"]);
  assert.equal(typeof host.rolls?.page, "function");
  assert.equal(host.files?.maxUploadMb, 50);
  assert.equal(typeof host.files?.upload, "function");
  assert.equal(host.files?.setCloth, undefined);
  // Read like a real page config: what isn't a provider is dropped.
  assert.equal(fakeHost({ host: { tokens: { sourcesUrl: "" } } }).tokens, undefined);
  assert.deepEqual(fakeHost({ role: "viewer", userId: null }).identity.members, []);
});

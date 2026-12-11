// The clocks example's own tests, as a plugin repository has them (docs/extending/testing.md).
// Run with `node --test tests/*.mjs`; server/taflor_server/tests/js/test_docs_examples.mjs runs them
// in Taflor's checks. The server extension's half is tested with the tutorial,
// server/taflor_server/standalone/tests/test_first_server_extension.py.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";

// In a plugin repository of its own: from "@taflor/testkit".
import { assertOwnNamespace, assertRegisteredAsDeclared, fakeHost, installDom, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);

/** The plugin mounted for `role`, its commands answered by `answer(type, payload)`. */
async function mounted(role, answer = () => Promise.resolve(null)) {
  const plugin = await mountPlugin(manifest, { dir, host: fakeHost({ role }) });
  const sent = [];
  plugin.sync.sendMessage = (type, payload) => {
    sent.push([type, payload]);
    return answer(type, payload);
  };
  return { plugin, sent, kind: plugin.registry.registry("objectKinds").get("clocks:clock") };
}

test("the manifest is valid, and every file it names is there", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
});

test("it starts, registers the clock kind and writes only its own names", async () => {
  const { plugin } = await mounted("gm");
  try {
    assertRegisteredAsDeclared(plugin.registry, manifest);
    assertOwnNamespace(plugin, manifest);
  } finally {
    await plugin.unmount();
  }
});

test("a clock draws its segments, the filled ones red", async () => {
  const { plugin, kind } = await mounted("gm");
  try {
    // The few DOM globals a table object needs outside a browser.
    installDom();
    const clock = new kind.Class({ id: "c1", kind: "clocks:clock", x: 0, y: 0, width: 96, height: 96, data: { segments: 6, filled: 2 } });
    const segments = clock.content.querySelectorAll("path");
    assert.equal(segments.length, 6);
    assert.deepEqual(segments.map((one) => one.getAttribute("fill")), ["#b3261e", "#b3261e", "#f4efe6", "#f4efe6", "#f4efe6", "#f4efe6"]);
  } finally {
    await plugin.unmount();
  }
});

test("the game master's menu sends the commands, and a refusal becomes a notice", async () => {
  const full = Object.assign(new Error("the clock is full"), { code: "x.clocks.full" });
  const { plugin, sent, kind } = await mounted("gm", (type) => (type === "x.clocks.tick" ? Promise.reject(full) : Promise.resolve({ filled: 1 })));
  try {
    const items = kind.menu({ id: "c1" }, [], { x: 0, y: 0 }, null);
    assert.deepEqual(items.map((item) => item.label), ["Fill a segment", "Clear a segment"]);
    await items[0].action();
    assert.deepEqual(sent, [["x.clocks.tick", { id: "c1", by: 1 }]]);
    assert.deepEqual(plugin.notices.at(-1), ["The clock is full.", "error"]);
  } finally {
    await plugin.unmount();
  }
});

test("players get no menu entries", async () => {
  const { plugin, kind } = await mounted("player");
  try {
    assert.deepEqual(kind.menu({ id: "c1" }, [], { x: 0, y: 0 }, null), []);
  } finally {
    await plugin.unmount();
  }
});

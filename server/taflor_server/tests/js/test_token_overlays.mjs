// Token overlays (SPEC §7.6, since 0.8.0): the `tokenOverlays` registry's defs drawn in slots on
// a token, a plugin's def for the key of a core def in its place, the GM's look of hidden data and
// the `token.overlays` filter. Since 0.9.0 the core draws none of its own (D4): the overlays here
// are a host's, registered by the tests.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const { hooks } = await import("../../static/table/js/plugins/hooks.js");
const { CORE_OWNER, RegistryError } = await import("../../static/table/js/plugins/registry.js");
const { activeOverlays, TOKEN_OVERLAYS, TokenOverlays } = await import("../../static/table/js/objects/tokenOverlays.js");
const { createObject } = await import("../../static/table/js/objects/registry.js");

/** A token's object data. */
const token = (data = {}) => ({ id: "t-1", kind: "token", name: "Wren", layer: "tokens", x: 0, y: 0, width: 64, height: 64, z: 1, data });
const RENOWN = { renown: 3 };
const CONDITIONS = (count) => ({ conditions: Array.from({ length: count }, (_, i) => `C${i}`) });

/** The overlays of a fresh token content, rendered for `object`. */
function rendered(object) {
  const content = new Element("div");
  const overlays = new TokenOverlays(content);
  overlays.render(object);
  return { content, overlays };
}
/** The shown overlay elements of a slot, in order. */
const inSlot = (overlays, name) => overlays.slots.get(name)?.children.filter((element) => !element.hidden) ?? [];

/**
 * Register `def` as plugin `owner`'s overlay for the test, removed afterwards.
 * @param {import("node:test").TestContext} t
 */
function plugin(t, id, def, owner = "host") {
  const off = TOKEN_OVERLAYS.register(id, def, owner);
  t.after(off);
}

/**
 * A host's two overlays: its characters' conditions as discs down the right edge, their renown as
 * stars above the head, each hidden from players by a GM switch.
 * @param {import("node:test").TestContext} t
 */
function marks(t) {
  plugin(t, "host:conditions", {
    label: "conditions",
    slot: "right",
    key: "conditions",
    hiddenBy: "hide_conditions",
    when: (view) => Array.isArray(view.data.conditions) && view.data.conditions.length > 0,
    render: (view, element) => {
      element.replaceChildren(...view.data.conditions.map((name) => {
        const disc = new Element("span");
        disc.textContent = name;
        return disc;
      }));
    },
  });
  plugin(t, "host:renown", {
    label: "renown",
    key: "renown",
    hiddenBy: "hide_renown",
    when: (view) => Number.isInteger(view.data.renown),
    render: (view, element) => {
      element.textContent = "★".repeat(view.data.renown);
      element.title = `Renown ${view.data.renown}`;
    },
  });
}

test("without plugins the core draws nothing on a token: no stars, no discs", () => {
  assert.deepEqual(activeOverlays(), []);
  const { overlays } = rendered(token({ ...RENOWN, ...CONDITIONS(2) }));
  assert.equal(overlays.slots.size, 0);
  assert.equal(overlays.elements.size, 0);
});

test("a host's overlays draw in their slots", (t) => {
  marks(t);
  assert.deepEqual(
    activeOverlays().map((overlay) => [overlay.id, overlay.owner, overlay.info.slot, overlay.info.key, overlay.info.hiddenBy]),
    [
      ["host:conditions", "host", "right", "conditions", "hide_conditions"],
      ["host:renown", "host", "above", "renown", "hide_renown"],
    ],
  );
  const { overlays } = rendered(token({ ...RENOWN, ...CONDITIONS(2) }));
  const [stars] = inSlot(overlays, "above");
  assert.equal(stars.dataset.overlay, "host--renown");
  assert.equal(stars.textContent, "★★★");
  assert.equal(stars.title, "Renown 3");
  const [discs] = inSlot(overlays, "right");
  assert.deepEqual(discs.children.map((disc) => disc.textContent), ["C0", "C1"]);
});

test("a token without the data shows neither, and the slots hide", (t) => {
  marks(t);
  const { overlays } = rendered(token({ renown: "x", conditions: [] }));
  assert.equal(overlays.slots.size, 0, "no slot is made before an overlay shows");
  const object = token(RENOWN);
  overlays.render(object);
  assert.equal(overlays.slots.get("above").hidden, false);
  object.data = {};
  overlays.render(object);
  assert.equal(overlays.slots.get("above").hidden, true);
  assert.equal(overlays.elements.get("host:renown").hidden, true, "kept for the next time");
});

test("data hidden from players looks dimmed to the GM, with a note in the title", (t) => {
  marks(t);
  const { overlays } = rendered(token({ ...RENOWN, ...CONDITIONS(1), hide_renown: true }));
  const stars = overlays.elements.get("host:renown");
  assert.ok(stars.classList.contains("is-hidden-from-players"));
  assert.equal(stars.title, "Renown 3 (hidden from players)");
  const discs = overlays.elements.get("host:conditions");
  assert.equal(discs.classList.contains("is-hidden-from-players"), false);
  assert.equal(discs.title, "");
  const object = token({ ...RENOWN, ...CONDITIONS(1), hide_conditions: true });
  overlays.render(object);
  assert.equal(stars.classList.contains("is-hidden-from-players"), false);
  assert.doesNotMatch(stars.title, /hidden from players/, "the note doesn't pile up");
  assert.equal(discs.title, "hidden from players");
});

test("a plugin's overlay for the key of a core def takes its place, and gives it back", (t) => {
  // The core registers none since 0.9.0; one it might add steps aside the same way.
  plugin(t, "renown", { label: "renown", key: "renown", render: (_view, element) => (element.textContent = "core") }, CORE_OWNER);
  /** @type {any[]} */
  const seen = [];
  const off = TOKEN_OVERLAYS.register(
    "demo:stars",
    {
      label: "demo.stars",
      key: "renown",
      hiddenBy: "hide_renown",
      render: (view, element) => {
        seen.push(view);
        element.textContent = `${view.data.renown} stars`;
        element.title = "Stars";
      },
    },
    "demo",
  );
  t.after(off);
  assert.deepEqual(activeOverlays().map((overlay) => overlay.id), ["demo:stars"]);
  const object = token({ ...RENOWN, hide_renown: true });
  const { overlays } = rendered(object);
  const [stars] = inSlot(overlays, "above");
  assert.equal(stars.dataset.overlay, "demo--stars");
  assert.equal(stars.textContent, "3 stars");
  assert.equal(stars.title, "Stars (hidden from players)");
  assert.ok(stars.classList.contains("is-hidden-from-players"));
  assert.equal(overlays.elements.has("renown"), false);
  assert.notEqual(seen[0], object, "a plugin gets a copy");
  assert.ok(Object.isFrozen(seen[0]) && Object.isFrozen(seen[0].data));

  off();
  overlays.render(object);
  assert.deepEqual([...overlays.elements.keys()], ["renown"], "the plugin's element is gone, the core's is back");
  assert.equal(stars.parentElement, null);
});

test("overlays in one slot stack in registration order, and when() decides", (t) => {
  plugin(t, "demo:first", { label: "demo.first", slot: "left", render: (_view, element) => (element.textContent = "1") });
  plugin(t, "demo:second", {
    label: "demo.second",
    slot: "left",
    when: (view) => view.data.second === true,
    render: (_view, element) => (element.textContent = "2"),
  });
  const object = token({ second: true });
  const { overlays } = rendered(object);
  assert.deepEqual(inSlot(overlays, "left").map((element) => element.textContent), ["1", "2"]);
  object.data = {};
  overlays.render(object);
  assert.deepEqual(inSlot(overlays, "left").map((element) => element.textContent), ["1"]);
});

test("an overlay that throws is hidden on the token and reported once", (t) => {
  marks(t);
  const errors = [];
  t.mock.method(console, "error", (...args) => errors.push(args[0]));
  plugin(t, "demo:broken", { label: "demo.broken", render: () => { throw new Error("boom"); } }, "demo");
  plugin(t, "demo:moody", { label: "demo.moody", slot: "left", when: () => { throw new Error("no"); }, render: () => {} }, "demo");
  const { overlays } = rendered(token(RENOWN));
  overlays.render(token(RENOWN));
  assert.equal(overlays.elements.get("demo:broken").hidden, true);
  assert.equal(overlays.elements.has("demo:moody"), false);
  assert.equal(inSlot(overlays, "above").length, 1, "the host's stars still show");
  assert.deepEqual(errors, ["[plugin demo] token overlay demo:broken failed", "[plugin demo] token overlay demo:moody failed"]);
});

test("the token.overlays filter may drop and reorder a token's overlays", (t) => {
  marks(t);
  plugin(t, "demo:badge", { label: "demo.badge", render: (_view, element) => (element.textContent = "B") }, "demo");
  /** @type {any[]} */
  const calls = [];
  hooks.filter(
    "token.overlays",
    (list, context) => {
      calls.push([list, context]);
      return context.data.plain ? list.filter((entry) => entry.key !== "renown") : [...list].reverse();
    },
    {},
    "demo",
  );
  t.after(() => hooks.dropOwner("demo"));
  const { overlays } = rendered(token({ ...RENOWN, plain: true }));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["demo--badge"]);
  const [list, context] = calls[0];
  assert.ok(Object.isFrozen(list) && Object.isFrozen(context));
  assert.deepEqual(list[1], { id: "host:renown", label: "renown", slot: "above", key: "renown", hiddenBy: "hide_renown" });

  overlays.render(token(RENOWN));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["demo--badge", "host--renown"]);
});

test("a filter that returns no list leaves the overlays as they are", (t) => {
  marks(t);
  t.mock.method(console, "error", () => {});
  hooks.filter("token.overlays", () => "nope", {}, "demo");
  t.after(() => hooks.dropOwner("demo"));
  const { overlays } = rendered(token(RENOWN));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["host--renown"]);
});

test("a def the core can't place is refused", (t) => {
  const render = () => {};
  for (const [name, def] of [
    ["nolabel", { render }],
    ["norender", { label: "x" }],
    ["slot", { label: "x", render, slot: "below" }],
    ["key", { label: "x", render, key: "Renown Stars" }],
    ["hidden", { label: "x", render, hiddenBy: "" }],
    ["when", { label: "x", render, when: true }],
    ["switch without a key", { label: "x", render, hiddenBy: "hide_x" }],
  ]) {
    assert.throws(() => TOKEN_OVERLAYS.register(`demo:${name}`, def, "demo"), RegistryError, name);
  }
  plugin(t, "demo:fine", { label: "x", render, slot: "right", key: "wounds", hiddenBy: "hide_wounds", when: () => true }, "demo");
});

test("a token object draws its overlays in its content, and none without plugins", (t) => {
  const plain = createObject(token({ ...RENOWN, ...CONDITIONS(2) }));
  assert.deepEqual(plain.content.children.filter((child) => child.classList.contains("table-token__slot")), []);
  marks(t);
  const object = createObject(token({ ...RENOWN, ...CONDITIONS(2) }));
  const slots = object.content.children.filter((child) => child.classList.contains("table-token__slot"));
  assert.deepEqual(slots.map((slot) => slot.className), ["table-token__slot table-token__slot--right", "table-token__slot table-token__slot--above"]);
});

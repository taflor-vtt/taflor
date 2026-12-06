// Token overlays (SPEC §7.6, since 0.8.0): the `tokenOverlays` registry's defs drawn in slots on
// a token, the core's civic stars and status discs as two of them, a plugin's def for the same key
// in their place, the GM's look of hidden data and the `token.overlays` filter.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const { hooks } = await import("../../static/table/js/plugins/hooks.js");
const { RegistryError } = await import("../../static/table/js/plugins/registry.js");
const { activeOverlays, TOKEN_OVERLAYS, TokenOverlays } = await import("../../static/table/js/objects/tokenOverlays.js");
await import("../../static/table/js/objects/builtinOverlays.js");
const { createObject } = await import("../../static/table/js/objects/registry.js");

/** A token's object data. */
const token = (data = {}) => ({ id: "t-1", kind: "token", name: "Wren", layer: "tokens", x: 0, y: 0, width: 64, height: 64, z: 1, data });
const CIVIC = { civic: { score: 62, stars: 3 } };
const EFFECTS = (count) => ({
  status_effects: Array.from({ length: count }, (_, i) => ({ name: { en: `E${i}` }, icon: "fas fa-tint", color: "danger", value: 1 })),
});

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
function plugin(t, id, def, owner = "demo") {
  const off = TOKEN_OVERLAYS.register(id, def, owner);
  t.after(off);
}

test("the core draws civic stars above and status discs on the right", () => {
  assert.deepEqual(
    activeOverlays().map((overlay) => [overlay.id, overlay.owner, overlay.info.slot, overlay.info.key, overlay.info.hiddenBy]),
    [
      ["status", "core", "right", "status_effects", "hide_status"],
      ["civic", "core", "above", "civic", "hide_civic"],
    ],
  );
  const { overlays } = rendered(token({ ...CIVIC, ...EFFECTS(6) }));
  const [stars] = inSlot(overlays, "above");
  assert.ok(stars.classList.contains("table-token__civic"));
  assert.equal(stars.dataset.overlay, "civic");
  assert.equal(stars.title, "Civic score 62 (3 of 5 stars)");
  const [discs] = inSlot(overlays, "right");
  assert.ok(discs.classList.contains("table-token__status"));
  assert.equal(discs.children.length, 4, "three effects and a +3");
  assert.equal(discs.children.at(-1).textContent, "+3");
});

test("a token without the data shows neither, and the slots hide", () => {
  const { overlays } = rendered(token({ civic: { score: "x" }, status_effects: [] }));
  assert.equal(overlays.slots.size, 0, "no slot is made before an overlay shows");
  const object = token(CIVIC);
  overlays.render(object);
  assert.equal(overlays.slots.get("above").hidden, false);
  object.data = {};
  overlays.render(object);
  assert.equal(overlays.slots.get("above").hidden, true);
  assert.equal(overlays.elements.get("civic").hidden, true, "kept for the next time");
});

test("data hidden from players looks dimmed to the GM, with a note in the title", () => {
  const { overlays } = rendered(token({ ...CIVIC, ...EFFECTS(1), hide_civic: true }));
  const stars = overlays.elements.get("civic");
  assert.ok(stars.classList.contains("is-hidden-from-players"));
  assert.match(stars.title, /\(hidden from players\)$/);
  const discs = overlays.elements.get("status");
  assert.equal(discs.classList.contains("is-hidden-from-players"), false);
  assert.equal(discs.title, "");
  const object = token({ ...CIVIC, ...EFFECTS(1), hide_status: true });
  overlays.render(object);
  assert.equal(stars.classList.contains("is-hidden-from-players"), false);
  assert.doesNotMatch(stars.title, /hidden from players/, "the note doesn't pile up");
  assert.equal(discs.title, "hidden from players");
});

test("a plugin's overlay for the same key takes the core's place, and gives it back", (t) => {
  /** @type {any[]} */
  const seen = [];
  const off = TOKEN_OVERLAYS.register(
    "demo:stars",
    {
      label: "demo.stars",
      key: "civic",
      hiddenBy: "hide_civic",
      render: (view, element) => {
        seen.push(view);
        element.textContent = `${view.data.civic.stars} stars`;
        element.title = "Stars";
      },
    },
    "demo",
  );
  t.after(off);
  assert.deepEqual(activeOverlays().map((overlay) => overlay.id), ["status", "demo:stars"]);
  const object = token({ ...CIVIC, hide_civic: true });
  const { overlays } = rendered(object);
  const [stars] = inSlot(overlays, "above");
  assert.equal(stars.dataset.overlay, "demo--stars");
  assert.equal(stars.textContent, "3 stars");
  assert.equal(stars.title, "Stars (hidden from players)");
  assert.ok(stars.classList.contains("is-hidden-from-players"));
  assert.equal(overlays.elements.has("civic"), false);
  assert.notEqual(seen[0], object, "a plugin gets a copy");
  assert.ok(Object.isFrozen(seen[0]) && Object.isFrozen(seen[0].data.civic));

  off();
  overlays.render(object);
  assert.deepEqual([...overlays.elements.keys()], ["civic"], "the plugin's element is gone, the core's is back");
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
  const errors = [];
  t.mock.method(console, "error", (...args) => errors.push(args[0]));
  plugin(t, "demo:broken", { label: "demo.broken", render: () => { throw new Error("boom"); } });
  plugin(t, "demo:moody", { label: "demo.moody", slot: "left", when: () => { throw new Error("no"); }, render: () => {} });
  const { overlays } = rendered(token(CIVIC));
  overlays.render(token(CIVIC));
  assert.equal(overlays.elements.get("demo:broken").hidden, true);
  assert.equal(overlays.elements.has("demo:moody"), false);
  assert.equal(inSlot(overlays, "above").length, 1, "the core's stars still show");
  assert.deepEqual(errors, ["[plugin demo] token overlay demo:broken failed", "[plugin demo] token overlay demo:moody failed"]);
});

test("the token.overlays filter may drop and reorder a token's overlays", (t) => {
  plugin(t, "demo:badge", { label: "demo.badge", render: (_view, element) => (element.textContent = "B") });
  /** @type {any[]} */
  const calls = [];
  hooks.filter(
    "token.overlays",
    (list, context) => {
      calls.push([list, context]);
      return context.data.plain ? list.filter((entry) => entry.key !== "civic") : [...list].reverse();
    },
    {},
    "demo",
  );
  t.after(() => hooks.dropOwner("demo"));
  const { overlays } = rendered(token({ ...CIVIC, plain: true }));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["demo--badge"]);
  const [list, context] = calls[0];
  assert.ok(Object.isFrozen(list) && Object.isFrozen(context));
  assert.deepEqual(list[1], { id: "civic", label: "tokens.civicStars", slot: "above", key: "civic", hiddenBy: "hide_civic" });

  overlays.render(token(CIVIC));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["demo--badge", "civic"]);
});

test("a filter that returns no list leaves the overlays as they are", (t) => {
  t.mock.method(console, "error", () => {});
  hooks.filter("token.overlays", () => "nope", {}, "demo");
  t.after(() => hooks.dropOwner("demo"));
  const { overlays } = rendered(token(CIVIC));
  assert.deepEqual(inSlot(overlays, "above").map((element) => element.dataset.overlay), ["civic"]);
});

test("a def the core can't place is refused", (t) => {
  const render = () => {};
  for (const [name, def] of [
    ["nolabel", { render }],
    ["norender", { label: "x" }],
    ["slot", { label: "x", render, slot: "below" }],
    ["key", { label: "x", render, key: "Civic Stars" }],
    ["hidden", { label: "x", render, hiddenBy: "" }],
    ["when", { label: "x", render, when: true }],
    ["switch without a key", { label: "x", render, hiddenBy: "hide_x" }],
  ]) {
    assert.throws(() => TOKEN_OVERLAYS.register(`demo:${name}`, def, "demo"), RegistryError, name);
  }
  plugin(t, "demo:fine", { label: "x", render, slot: "right", key: "wounds", hiddenBy: "hide_wounds", when: () => true });
});

test("a token object draws its overlays in its content", () => {
  const object = createObject(token({ ...CIVIC, ...EFFECTS(2) }));
  const slots = object.content.children.filter((child) => child.classList.contains("table-token__slot"));
  assert.deepEqual(slots.map((slot) => slot.className), ["table-token__slot table-token__slot--right", "table-token__slot table-token__slot--above"]);
});

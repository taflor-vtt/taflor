// The GM's "Players see …" switches (D2): one per `hiddenBy` of the token overlays, in the
// inspector and the context menu, on the tokens that have the overlays' data. The core's two
// overlays give today's two switches; a plugin's overlay adds its own or takes the core's place.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const { hideSwitches, hideSwitchHint, hideSwitchLabel, hideSwitchTokens, TOKEN_OVERLAYS } = await import(
  "../../static/table/js/objects/tokenOverlays.js"
);
await import("../../static/table/js/objects/builtinOverlays.js");
const { Inspector } = await import("../../static/table/js/Inspector.js");
const { TableMenu } = await import("../../static/table/js/TableMenu.js");

/** A table object as the menus see it. */
const object = (id, kind, data = {}) => ({ id, kind, data: { id, kind, data } });
const render = () => {};

/**
 * Register a plugin overlay for the test, removed afterwards.
 * @param {import("node:test").TestContext} t
 */
function plugin(t, id, def) {
  t.after(TOKEN_OVERLAYS.register(id, { label: id, render, ...def }, "demo"));
}

/** What `setTokenHide` was called with. */
function recorder() {
  /** @type {[string[], string, boolean][]} */
  const calls = [];
  return { calls, actions: { setTokenHide: (ids, key, hide) => calls.push([[...ids], key, hide]) } };
}

/** The menu's switches for `objects`, with a table whose actions record. */
function menuItems(objects) {
  const { calls, actions } = recorder();
  const items = TableMenu.prototype.playerViewItems.call({ table: { actions } }, objects);
  return { calls, items };
}

/** The inspector's switches for `objects`: shown labels with their state. */
function inspectorFields(objects, part = null) {
  const { calls, actions } = recorder();
  const inspector = part ?? { playerView: new Element("div"), playerViewFields: [], playerViewFor: null, actions };
  inspector.objects = objects;
  Inspector.prototype._showPlayerView.call(inspector, objects);
  const shown = inspector.playerViewFields
    .filter(({ field }) => !field.hidden)
    .map(({ field, box }) => [field.children[0].textContent, box.checked, box.indeterminate]);
  return { calls, inspector, shown };
}

test("the core's overlays give today's two switches, status effects first", () => {
  assert.deepEqual(
    hideSwitches().map((hideSwitch) => [hideSwitch.key, hideSwitch.keys, hideSwitchLabel(hideSwitch)]),
    [
      ["hide_status", ["status_effects"], "Players see status effects"],
      ["hide_civic", ["civic"], "Players see civic stars"],
    ],
  );
  assert.equal(
    hideSwitchHint(),
    "Players don't get this data where the host's data policy uses this switch. Otherwise they still see it, and it only looks dimmed to you.",
  );
});

test("a switch is for the tokens with its data, set or still empty", () => {
  const [status] = hideSwitches();
  const objects = [
    object("pc", "token", { status_effects: [] }),
    object("foe", "token", { status_effects: [{ icon: "fas fa-tint" }] }),
    object("plain", "token", {}),
    object("note", "note", { status_effects: [] }),
  ];
  assert.deepEqual(hideSwitchTokens(status, objects).map((one) => one.id), ["pc", "foe"]);
});

test("the menu offers each switch where a token has its data, and flips it on all of them", () => {
  const objects = [object("a", "token", { civic: { score: 1, stars: 1 }, hide_civic: true }), object("b", "token", { civic: { score: 0, stars: 0 } })];
  const { calls, items } = menuItems(objects);
  assert.deepEqual(items.map((item) => [item.label, item.checked]), [["Players see civic stars", false]]);
  assert.equal(items[0].title, hideSwitchHint());
  items[0].action();
  assert.deepEqual(calls, [[["a", "b"], "hide_civic", false]], "not all see it: a click shows it on all");
});

test("a plugin's overlay with hiddenBy brings its own switch, and one for the same key takes the core's", (t) => {
  plugin(t, "demo:wounds", { label: "wounds", key: "wounds", hiddenBy: "hide_wounds", slot: "left" });
  plugin(t, "demo:rank", { label: "rank", key: "civic", hiddenBy: "hide_civic" });
  plugin(t, "demo:scars", { label: "scars", key: "scars", hiddenBy: "hide_wounds" });
  plugin(t, "demo:mood", { label: "mood", key: "mood" });
  assert.deepEqual(
    hideSwitches().map((hideSwitch) => [hideSwitch.key, hideSwitch.keys, hideSwitchLabel(hideSwitch)]),
    [
      ["hide_status", ["status_effects"], "Players see status effects"],
      ["hide_wounds", ["wounds", "scars"], "Players see wounds"],
      ["hide_civic", ["civic"], "Players see rank"],
    ],
    "one switch per hiddenBy, labelled by its first overlay; none without hiddenBy",
  );
  const { calls, items } = menuItems([object("a", "token", { scars: 2, hide_wounds: true }), object("b", "token", { wounds: 1 })]);
  assert.deepEqual(items.map((item) => [item.label, item.checked]), [["Players see wounds", false]]);
  items[0].action();
  assert.deepEqual(calls, [[["a", "b"], "hide_wounds", false]]);
});

test("the inspector shows the same switches and writes the switch of its box", (t) => {
  const tokens = [object("a", "token", { status_effects: [], civic: { score: 1, stars: 1 }, hide_civic: true }), object("b", "token", { civic: null })];
  const { calls, inspector, shown } = inspectorFields(tokens);
  assert.deepEqual(shown, [
    ["Players see status effects", true, false],
    ["Players see civic stars", false, false],
  ]);
  const fields = inspector.playerViewFields.map(({ field }) => field);
  assert.ok(fields.every((field) => field.classList.contains("table-inspector__gm") && field.title === hideSwitchHint()));
  assert.deepEqual(inspector.playerView.children, fields);
  const civic = inspector.playerViewFields[1].box;
  civic.checked = true;
  civic.listeners.change[0]();
  assert.deepEqual(calls, [[["a"], "hide_civic", false]]);

  // A plugin's switch joins once the overlays change; the fields are built again only then.
  const before = inspector.playerViewFields;
  inspectorFields(tokens, inspector);
  assert.equal(inspector.playerViewFields, before, "nothing changed, nothing rebuilt");
  plugin(t, "demo:wounds", { label: "wounds", key: "wounds", hiddenBy: "hide_wounds" });
  const withWounds = [...tokens, object("c", "token", { wounds: 3 })];
  assert.deepEqual(inspectorFields(withWounds, inspector).shown, [
    ["Players see status effects", true, false],
    ["Players see civic stars", false, false],
    ["Players see wounds", true, false],
  ]);
  assert.equal(inspector.playerView.children.length, 3);
});

test("mixed states show as indeterminate in the inspector", () => {
  const tokens = [object("a", "token", { status_effects: [], hide_status: true }), object("b", "token", { status_effects: [] })];
  assert.deepEqual(inspectorFields(tokens).shown, [["Players see status effects", false, true]]);
});

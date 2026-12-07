// The GM's "Players see …" switches (D2): one per `hiddenBy` of the token overlays, in the
// inspector and the context menu, on the tokens that have the overlays' data. Since 0.9.0 the core
// has no overlays of its own (D4), so without plugins there are no switches.
import assert from "node:assert/strict";
import test from "node:test";

import { Element } from "./dom.mjs";

const { hideSwitches, hideSwitchHint, hideSwitchLabel, hideSwitchTokens, TOKEN_OVERLAYS } = await import(
  "../../static/table/js/objects/tokenOverlays.js"
);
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

/**
 * Two plugin overlays a host might register: a character's conditions down the right edge and its
 * renown above the head, each with a GM switch.
 * @param {import("node:test").TestContext} t
 */
function marks(t) {
  plugin(t, "demo:conditions", { label: "conditions", key: "conditions", hiddenBy: "hide_conditions", slot: "right" });
  plugin(t, "demo:renown", { label: "renown", key: "renown", hiddenBy: "hide_renown" });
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

test("without plugin overlays there are no switches, with them one per hiddenBy in their order", (t) => {
  assert.deepEqual(hideSwitches(), []);
  assert.deepEqual(menuItems([object("a", "token", { conditions: [] })]).items, []);
  marks(t);
  assert.deepEqual(
    hideSwitches().map((hideSwitch) => [hideSwitch.key, hideSwitch.keys, hideSwitchLabel(hideSwitch)]),
    [
      ["hide_conditions", ["conditions"], "Players see conditions"],
      ["hide_renown", ["renown"], "Players see renown"],
    ],
  );
  assert.equal(
    hideSwitchHint(),
    "Players don't get this data where the host's data policy uses this switch. Otherwise they still see it, and it only looks dimmed to you.",
  );
});

test("a switch is for the tokens with its data, set or still empty", (t) => {
  marks(t);
  const [conditions] = hideSwitches();
  const objects = [
    object("pc", "token", { conditions: [] }),
    object("foe", "token", { conditions: ["prone"] }),
    object("plain", "token", {}),
    object("note", "note", { conditions: [] }),
  ];
  assert.deepEqual(hideSwitchTokens(conditions, objects).map((one) => one.id), ["pc", "foe"]);
});

test("the menu offers each switch where a token has its data, and flips it on all of them", (t) => {
  marks(t);
  const objects = [object("a", "token", { renown: 1, hide_renown: true }), object("b", "token", { renown: 0 })];
  const { calls, items } = menuItems(objects);
  assert.deepEqual(items.map((item) => [item.label, item.checked]), [["Players see renown", false]]);
  assert.equal(items[0].title, hideSwitchHint());
  items[0].action();
  assert.deepEqual(calls, [[["a", "b"], "hide_renown", false]], "not all see it: a click shows it on all");
});

test("overlays that share a hiddenBy share one switch, labelled by the first; none without hiddenBy", (t) => {
  plugin(t, "demo:wounds", { label: "wounds", key: "wounds", hiddenBy: "hide_wounds", slot: "left" });
  plugin(t, "demo:scars", { label: "scars", key: "scars", hiddenBy: "hide_wounds" });
  plugin(t, "demo:mood", { label: "mood", key: "mood" });
  assert.deepEqual(
    hideSwitches().map((hideSwitch) => [hideSwitch.key, hideSwitch.keys, hideSwitchLabel(hideSwitch)]),
    [["hide_wounds", ["wounds", "scars"], "Players see wounds"]],
  );
  const { calls, items } = menuItems([object("a", "token", { scars: 2, hide_wounds: true }), object("b", "token", { wounds: 1 })]);
  assert.deepEqual(items.map((item) => [item.label, item.checked]), [["Players see wounds", false]]);
  items[0].action();
  assert.deepEqual(calls, [[["a", "b"], "hide_wounds", false]]);
});

test("the inspector shows the same switches and writes the switch of its box", (t) => {
  marks(t);
  const tokens = [object("a", "token", { conditions: [], renown: 1, hide_renown: true }), object("b", "token", { renown: null })];
  const { calls, inspector, shown } = inspectorFields(tokens);
  assert.deepEqual(shown, [
    ["Players see conditions", true, false],
    ["Players see renown", false, false],
  ]);
  const fields = inspector.playerViewFields.map(({ field }) => field);
  assert.ok(fields.every((field) => field.classList.contains("table-inspector__gm") && field.title === hideSwitchHint()));
  assert.deepEqual(inspector.playerView.children, fields);
  const renown = inspector.playerViewFields[1].box;
  renown.checked = true;
  renown.listeners.change[0]();
  assert.deepEqual(calls, [[["a"], "hide_renown", false]]);

  // Another plugin's switch joins once the overlays change; the fields are built again only then.
  const before = inspector.playerViewFields;
  inspectorFields(tokens, inspector);
  assert.equal(inspector.playerViewFields, before, "nothing changed, nothing rebuilt");
  plugin(t, "demo:wounds", { label: "wounds", key: "wounds", hiddenBy: "hide_wounds" });
  const withWounds = [...tokens, object("c", "token", { wounds: 3 })];
  assert.deepEqual(inspectorFields(withWounds, inspector).shown, [
    ["Players see conditions", true, false],
    ["Players see renown", false, false],
    ["Players see wounds", true, false],
  ]);
  assert.equal(inspector.playerView.children.length, 3);
});

test("mixed states show as indeterminate in the inspector", (t) => {
  marks(t);
  const tokens = [object("a", "token", { conditions: [], hide_conditions: true }), object("b", "token", { conditions: [] })];
  assert.deepEqual(inspectorFields(tokens).shown, [["Players see conditions", false, true]]);
});

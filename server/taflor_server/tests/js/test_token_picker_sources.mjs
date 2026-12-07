// The token picker on the provider's kinds (TokenPicker): headings from the kinds' labels in the
// provider's order, the kind select and the chosen kind's filters, the search, kind and filters
// sent to the provider instead of narrowing locally, and a row's type, badges and health.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
globalThis.HTMLElement ??= Element;
const { TokenPicker } = await import("../../static/table/js/TokenPicker.js");

const ROLE = { id: "role", label: "Role", choices: [["bruiser", "Bruiser"], ["skulk", "Skulk"]] };
const TIER = { id: "tier", label: "Tier", choices: [] };
const LEVEL = { id: "level", label: "Tier", choices: [["1", "1"], ["3", "3"]] };
const KINDS = [
  { provider: "p", kind: "character", label: "Heroes", group: "people", filters: [] },
  { provider: "p", kind: "npc", label: "Townsfolk", group: "people", filters: [] },
  { provider: "p", kind: "world_foe", label: "World foes", group: "foes", filters: [ROLE, TIER] },
  { provider: "p", kind: "plot_foe", label: "Plot foes", group: "foes", filters: [LEVEL] },
];
const SOURCES = [
  { provider: "p", kind: "foe", group: "world_foe", id: "7", name: "Ghoul", type: "Undead", role: "bruiser", role_display: "Bruiser", tier: 3, health: { value: 12, max: 15 } },
  { provider: "p", kind: "character", id: "1", name: "Mira", detail: "Ann's" },
  { provider: "p", kind: "character", group: "npc", id: "2", name: "Innkeeper" },
  { provider: "q", kind: "beast", id: "9", name: "Owl" },
  // Badges of the host (SourceEntry.badges) win over the deprecated role and tier.
  {
    provider: "p", kind: "foe", group: "world_foe", id: "8", name: "Wight", role: "skulk", tier: 4,
    badges: [
      { label: "<b>Lurker</b>", title: "Hides in shadows", meter: null },
      { label: "Tier 2", title: "", meter: { value: 2, max: 4 } },
      { label: "", meter: { value: 1, max: 2 } },
      { label: "Odd meter", meter: { value: 5, max: 4 } },
    ],
  },
];

/** A picker whose provider answers `KINDS` and `SOURCES`; `asked` collects what it was asked. */
function picker() {
  const asked = [];
  const tokens = {
    async list(where) {
      asked.push(where);
      return { kinds: KINDS, sources: SOURCES };
    },
    portrait: async () => null,
  };
  const root = new Element("div");
  const viewport = new Element("div");
  const camera = { center: () => ({ x: 0, y: 0 }), screenToWorld: () => ({ x: 0, y: 0 }) };
  const sync = { create() {} };
  const instance = new TokenPicker({ root, viewport, camera, sync, tokens, onError: (message) => assert.fail(message) });
  return { picker: instance, asked };
}

/** The texts of `root`'s descendants with `className`. */
function texts(root, className) {
  return root.querySelectorAll(`.${className}`).map((node) => node.textContent);
}

/** Choose `value` in `select` and fire its change. */
function choose(select, value) {
  select.value = value;
  for (const listener of select.listeners?.change ?? []) listener({});
}

test("the provider's kinds head the list in its order; a new group of kinds is marked", async () => {
  const { picker: tokens } = picker();
  await tokens.load();
  const headings = tokens.list.querySelectorAll(".table-token-picker__group");
  assert.deepEqual(
    headings.map((node) => node.textContent),
    ["Heroes", "Townsfolk", "World foes", "beast"],
  );
  // "World foes" starts the group "foes", the unlisted kind comes last on its own.
  assert.deepEqual(
    headings.map((node) => node.classList.contains("is-group-start")),
    [false, false, true, true],
  );
  assert.deepEqual(texts(tokens.list, "table-token-picker__name"), ["Mira", "Innkeeper", "Ghoul", "Wight", "Owl"]);
});

test("the search, the kind and its filters go to the provider", async () => {
  const { picker: tokens, asked } = picker();
  await tokens.load();
  assert.deepEqual(asked, [{ q: "", kind: "", filters: {} }]);
  // Without a kind chosen there is only the kind select.
  let selects = tokens.narrow.querySelectorAll("select");
  assert.equal(selects.length, 1);
  assert.deepEqual(selects[0].options.map((option) => option.textContent), ["All kinds", "Heroes", "Townsfolk", "World foes", "Plot foes"]);

  choose(selects[0], "world_foe");
  await tokens.load();
  assert.deepEqual(asked.at(-1), { q: "", kind: "world_foe", filters: {} });
  // The chosen kind's filters: a select for one with choices, a text field for one without.
  selects = tokens.narrow.querySelectorAll("select");
  // Each choice under the filter's name, so a chosen one says what it narrows.
  assert.deepEqual(selects[1].options.map((option) => option.textContent), ["Role: Any", "Role: Bruiser", "Role: Skulk"]);
  choose(selects[1], "bruiser");
  const tier = tokens.narrow.querySelector("input");
  assert.equal(tier.dataset.filter, "tier");
  tier.value = "3";
  for (const listener of tier.listeners.change) listener({});
  tokens.search.value = " ghoul ";
  await tokens.load();
  assert.deepEqual(asked.at(-1), { q: "ghoul", kind: "world_foe", filters: { role: "bruiser", tier: "3" } });

  // Another kind drops the filters; "Any" drops one.
  choose(tokens.narrow.querySelectorAll("select")[1], "");
  await tokens.load();
  assert.deepEqual(asked.at(-1).filters, { tier: "3" });
  choose(tokens.narrow.querySelectorAll("select")[0], "npc");
  await tokens.load();
  assert.deepEqual(asked.at(-1), { q: "ghoul", kind: "npc", filters: {} });
});

test("a row shows the source's type and detail, its deprecated role and tier as badges, and its health", async () => {
  const { picker: tokens } = picker();
  await tokens.load();
  assert.deepEqual(texts(tokens.list, "table-token-picker__about"), ["Ann's", "Undead"]);
  const ghoul = tokens.list.querySelectorAll(".table-token-picker__item").find((item) => item.dataset.sourceId === "7");
  assert.deepEqual(texts(ghoul, "table-foe-badge").length, 2);
  assert.equal(ghoul.querySelector(".table-foe-badge").textContent, "Bruiser");
  assert.ok(ghoul.querySelector(".table-foe-tier").classList.contains("is-tier-3"));
  assert.equal(ghoul.querySelector(".table-token-picker__health").textContent, "12/15");
  // A character without role or tier has no badges.
  const mira = tokens.list.querySelectorAll(".table-token-picker__item").find((item) => item.dataset.sourceId === "1");
  assert.equal(mira.querySelector(".table-foe-badges"), null);
});

test("an entry with badges shows exactly those, labels as text, a meter as 'N of M'", async () => {
  const { picker: tokens } = picker();
  await tokens.load();
  const wight = tokens.list.querySelectorAll(".table-token-picker__item").find((item) => item.dataset.sourceId === "8");
  // Not the role and tier it also sent.
  assert.equal(wight.querySelector(".table-foe-badges"), null);
  const badges = wight.querySelectorAll(".table-picker-badge");
  // The badge without a label is left out; the one whose meter doesn't fit keeps its label.
  assert.equal(badges.length, 3);
  const [lurker, tier, odd] = badges;
  assert.equal(lurker.title, "Hides in shadows");
  assert.equal(lurker.children.length, 1);
  assert.equal(lurker.children[0].textContent, "<b>Lurker</b>", "set as text, never as markup");
  assert.ok(!lurker.classList.contains("has-meter"));
  assert.equal(tier.title, "");
  assert.ok(tier.classList.contains("has-meter"));
  const meter = tier.querySelector(".table-picker-badge__meter");
  assert.equal(meter.getAttribute("aria-hidden"), "true");
  assert.deepEqual(meter.children.map((bar) => bar.classList.contains("is-on")), [true, true, false, false]);
  assert.equal(tier.children[1].textContent, "Tier 2");
  assert.equal(tier.querySelector(".table-visually-hidden").textContent, "2 of 4");
  assert.equal(tier.children[1].getAttribute("aria-hidden"), null, "without a title the label is read");
  assert.equal(odd.querySelector(".table-picker-badge__meter"), null);
  assert.equal(odd.children[0].textContent, "Odd meter");
});

test("a badge with a meter and a title is read by its title alone", async () => {
  const { pickerBadge } = await import("../../static/table/js/pickerBadges.js");
  const tier = pickerBadge({ label: "Tier 2", title: "Tier 2 of 4", meter: { value: 2, max: 4 } });
  const [meter, label, spoken] = tier.children;
  // The tooltip sits on the hidden parts, so the title isn't read again as a description.
  assert.equal(tier.title, "");
  assert.equal(meter.title, "Tier 2 of 4");
  assert.equal(label.title, "Tier 2 of 4");
  assert.equal(meter.getAttribute("aria-hidden"), "true");
  assert.equal(label.textContent, "Tier 2");
  assert.equal(label.getAttribute("aria-hidden"), "true", "not 'Tier 2, Tier 2 of 4'");
  assert.equal(spoken.textContent, "Tier 2 of 4");
  assert.equal(spoken.className, "table-visually-hidden");
});

test("badges that draw nothing leave no empty row of badges", async () => {
  const { pickerBadges } = await import("../../static/table/js/pickerBadges.js");
  assert.equal(pickerBadges({ provider: "p", kind: "foe", id: "1", name: "X", image_url: null, owner_user_id: null, health: null, badges: [{ label: " " }] }), null);
  // An empty list falls back to the deprecated fields, as an entry of a host before 0.8.0.
  const fallback = pickerBadges({ provider: "p", kind: "foe", id: "1", name: "X", image_url: null, owner_user_id: null, health: null, badges: [], role: "solo" });
  assert.ok(fallback?.classList.contains("table-foe-badges"));
});

test("an answer that arrives after a newer request is dropped", async () => {
  const { picker: tokens } = picker();
  /** @type {((value: any) => void)[]} */
  const pending = [];
  tokens.tokens = { list: () => new Promise((resolve) => pending.push(resolve)), portrait: async () => null };
  const first = tokens.load();
  const second = tokens.load();
  pending[1]({ kinds: [], sources: [{ provider: "p", kind: "character", id: "2", name: "New" }] });
  await second;
  pending[0]({ kinds: [], sources: [{ provider: "p", kind: "character", id: "1", name: "Old" }] });
  await first;
  assert.deepEqual(tokens.sources.map((source) => source.name), ["New"]);
});

test("the kind or filter the GM changed keeps the focus once the list reloads", async (context) => {
  const { picker: tokens } = picker();
  await tokens.load();
  /** @type {any} */
  let focused = null;
  context.mock.method(Element.prototype, "focus", function () {
    focused = this;
  });
  context.after(() => (document.activeElement = null));
  /** Change `control` the way the GM does: it has the focus. */
  async function change(control, value) {
    document.activeElement = control;
    focused = null;
    choose(control, value);
    await tokens.load();
  }

  const kind = tokens.narrow.querySelector("select");
  await change(kind, "world_foe");
  // The kind select was rebuilt, and the new one has the focus.
  assert.notEqual(focused, kind);
  assert.equal(focused, tokens.narrow.querySelectorAll("select")[0]);
  await change(tokens.narrow.querySelectorAll("select")[1], "skulk");
  assert.equal(focused.dataset.control, "filter.role");
  assert.equal(focused.value, "skulk");
  const tier = tokens.narrow.querySelector("input");
  document.activeElement = tier;
  focused = null;
  tier.value = "2";
  for (const listener of tier.listeners.change) listener({});
  await tokens.load();
  assert.equal(focused.dataset.control, "filter.tier");

  // Focus elsewhere on the page stays where it is.
  document.activeElement = new Element("button");
  focused = null;
  await tokens.load();
  assert.equal(focused, null);
});

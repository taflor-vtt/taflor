// The client registries (SPEC §7.6): rules R-1 to R-5, fallbacks, groups, rollback by owner and
// the plugin's namespaced view.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";

import {
  CORE_OWNER,
  declaredNames,
  DEFAULT_IDS,
  persistedId,
  Registries,
  Registry,
  RegistryError,
  REGISTRY_NAMES,
} from "../../static/table/js/plugins/registry.js";

const MANIFEST_SCHEMA = new URL("../../../../protocol/schemas/manifest/v2.json", import.meta.url);

test("the registries are the manifest's contributes", { skip: !existsSync(MANIFEST_SCHEMA) && "no protocol/ next to the server" }, () => {
  const schema = JSON.parse(readFileSync(MANIFEST_SCHEMA, "utf8"));
  assert.deepEqual([...REGISTRY_NAMES], Object.keys(schema.$defs.contributes.properties));
  const registries = new Registries();
  for (const name of [...REGISTRY_NAMES, "performance"]) assert.equal(registries.registry(name).name, name);
  assert.throws(() => registries.registry("weather"), RegistryError);
  for (const name of Object.keys(DEFAULT_IDS)) assert.ok(REGISTRY_NAMES.includes(name), name);
});

test("register, get, list, unregister, and a change for each", () => {
  const registry = new Registry("trails");
  const changes = [];
  registry.on("change", (change) => changes.push(change));
  const off = registry.register("wake", { label: "trail.wake" });
  registry.register("steps", { label: "trail.steps" }, "trails");
  assert.deepEqual(registry.get("wake"), { label: "trail.wake" });
  assert.equal(registry.owner("wake"), CORE_OWNER);
  assert.deepEqual(registry.ids(), ["wake", "steps"]);
  assert.deepEqual(
    registry.list().map((entry) => [entry.id, entry.owner]),
    [
      ["wake", "core"],
      ["steps", "trails"],
    ],
  );
  off();
  off();
  assert.equal(registry.get("wake"), undefined);
  assert.deepEqual(changes, [
    { type: "added", id: "wake", owner: "core" },
    { type: "added", id: "steps", owner: "trails" },
    { type: "removed", id: "wake", owner: "core" },
  ]);
  assert.throws(() => registry.register("", {}), TypeError);
  assert.throws(() => registry.register("x", null), TypeError);
});

test("R-5: an id is registered once; the second owner is refused, naming both", () => {
  const registry = new Registry("pingStyles");
  registry.register("ripple", {}, "pings");
  assert.throws(() => registry.register("ripple", {}, "more-pings"), /ripple is registered by pings already, more-pings/);
  const off = registry.register("anchor", {}, "pings");
  off();
  // A stale unregister of an old entry leaves the new one alone.
  registry.register("anchor", { again: true }, "pings");
  off();
  assert.deepEqual(registry.get("anchor"), { again: true });
});

test("R-2: an unknown id resolves to the default and nothing is written", () => {
  const registry = new Registry("cursorStyles", { defaultId: "arrow" });
  assert.equal(registry.resolve("hook"), null);
  registry.register("arrow", { label: "cursor.style.arrow" });
  registry.register("hook", { label: "cursor.style.hook" });
  assert.equal(registry.resolve("hook")?.id, "hook");
  assert.equal(registry.resolve("cutlass")?.id, "arrow");
  assert.equal(registry.resolve(null)?.id, "arrow");
  assert.deepEqual(registry.ids(), ["arrow", "hook"]);
  assert.equal(new Registry("icons").resolve("x"), null);
});

test("R-3: entries listed by group order, unknown groups last", () => {
  const registries = new Registries();
  const groups = registries.groups;
  groups.register("weather", { label: "effect.group.weather", order: 2 });
  groups.register("magic", { label: "effect.group.magic", order: 1 });
  groups.register("sea", { label: "effect.group.sea", order: 2 });
  const styles = registries.registry("pathStyles");
  styles.register("rain", { group: "weather" });
  styles.register("glow", { group: "magic" });
  styles.register("odd", { group: "nowhere" });
  styles.register("wake", { group: "sea" });
  styles.register("snow", { group: "weather" });
  styles.register("plain", {});
  assert.deepEqual(
    styles.grouped(groups).map(({ group, entries }) => [group, entries.map((entry) => entry.id)]),
    [
      ["magic", ["glow"]],
      ["weather", ["rain", "snow"]],
      ["sea", ["wake"]],
      [null, ["odd", "plain"]],
    ],
  );
});

test("R-4: an animated def names a registered perf key", () => {
  const registries = new Registries();
  const effects = registries.registry("tableEffects");
  assert.throws(() => effects.register("rain", { label: "effect.rain" }), /animated and names no perfKey/);
  assert.throws(() => effects.register("rain", { perfKey: "table-effect" }), /not registered/);
  registries.performance.register("table-effect", { cost: { blink: "low", gecko: "high" }, reduced: true });
  effects.register("rain", { perfKey: "table-effect" });
  const frames = registries.registry("imageFrames");
  frames.register("plain", { animated: false });
  assert.throws(() => frames.register("ember", { animated: true }), RegistryError);
  frames.register("ember", { animated: true, perfKey: "table-effect" });
  assert.equal(effects.get("rain")?.perfKey, "table-effect");
});

test("rollback: everything of one owner goes, in every registry", () => {
  const registries = new Registries();
  registries.performance.register("seagulls", { cost: { blink: "low", gecko: "low" }, reduced: true }, "sea-pack");
  registries.registry("tokenFrames").register("sea-pack:porthole", {}, "sea-pack");
  registries.registry("tokenFrames").register("classic", {});
  assert.equal(registries.dropOwner("sea-pack"), 2);
  assert.deepEqual(registries.registry("tokenFrames").ids(), ["classic"]);
  assert.equal(registries.performance.has("seagulls"), false);
});

test("R-1 and §7.11: a plugin registers declared short names under its namespace", () => {
  const registries = new Registries();
  const plugin = {
    id: "sea-pack",
    contributes: {
      tokenFrames: ["porthole", "lifebuoy"],
      diceSkins: { names: ["seaglass"], data: "data/skins.json" },
      objectKinds: { "handout-card": { layer: "objects" } },
    },
  };
  const view = registries.forPlugin(plugin);
  assert.ok(Object.isFrozen(view) && Object.isFrozen(view.tokenFrames));
  view.tokenFrames.register("porthole", { label: "porthole" });
  view.diceSkins.register("seaglass", {});
  view.objectKinds.register("handout-card", {});
  assert.equal(registries.registry("tokenFrames").owner("sea-pack:porthole"), "sea-pack");
  assert.ok(registries.registry("diceSkins").has("sea-pack:seaglass"));
  assert.ok(registries.registry("objectKinds").has("sea-pack:handout-card"));
  assert.deepEqual(view.tokenFrames.get("sea-pack:porthole"), { label: "porthole" });
  assert.throws(() => view.tokenFrames.register("helm", {}), /helm is not declared in contributes.tokenFrames/);
  assert.throws(() => view.pingStyles.register("anchor", {}), /not declared/);
  assert.throws(() => view.tokenFrames.register("Porthole", {}), /not a short name/);
  assert.throws(() => view.tokenFrames.register("sea-pack:lifebuoy", {}), /not a short name/);

  // A bundled plugin's ids are prefixed too (N1): a bare id is the core's.
  const bundled = registries.forPlugin({ id: "token-frames", bundled: true, contributes: { tokenFrames: ["crystal"] } });
  bundled.tokenFrames.register("crystal", {});
  assert.equal(registries.registry("tokenFrames").owner("token-frames:crystal"), "token-frames");
  assert.equal(registries.registry("tokenFrames").has("crystal"), false);
  // ... so two plugins' same short name doesn't conflict (R-5 needs the same plugin id).
  const other = registries.forPlugin({ id: "frames-too", bundled: true, contributes: { tokenFrames: ["crystal"] } });
  other.tokenFrames.register("crystal", {});
  assert.equal(registries.registry("tokenFrames").owner("frames-too:crystal"), "frames-too");
});

test("persisted ids and declared names", () => {
  assert.equal(persistedId({ id: "sea-pack" }, "pingStyles", "anchor"), "sea-pack:anchor");
  assert.equal(persistedId({ id: "sea-pack" }, "objectKinds", "buoy"), "sea-pack:buoy");
  assert.equal(persistedId({ id: "pings", bundled: true }, "pingStyles", "anchor"), "pings:anchor");
  assert.equal(persistedId({ id: "dice", bundled: true }, "objectKinds", "die"), "dice:die");
  assert.deepEqual([...declaredNames(["a", "b", 3])], ["a", "b"]);
  assert.deepEqual([...declaredNames({ names: ["a"], data: "d.json" })], ["a"]);
  assert.deepEqual([...declaredNames({ data: "d.json" })], []);
  assert.deepEqual([...declaredNames({ data: {}, names: {} }, "objectKinds")], ["data", "names"]);
  assert.deepEqual([...declaredNames(undefined)], []);
});

test("R-4 with §7.11: a plugin names its own perf key by its short name", () => {
  const registries = new Registries();
  registries.performance.register("table-effect", { cost: { blink: "low", gecko: "high" }, reduced: true });
  const plugin = {
    id: "sea-pack",
    contributes: { tableEffects: ["sparkle", "calm", "shine"] },
    performance: ["glow"],
  };
  const offPerf = registries.registerPerformance(plugin, [{ key: "glow", cost: { blink: "low", gecko: "medium" } }]);
  assert.deepEqual(registries.performance.get("sea-pack:glow"), { cost: { blink: "low", gecko: "medium" }, reduced: true });
  assert.equal(registries.performance.owner("sea-pack:glow"), "sea-pack");

  const view = registries.forPlugin(plugin);
  assert.equal(view.performance, undefined, "switches come from the manifest only");
  const def = { label: "sparkle", perfKey: "glow" };
  view.tableEffects.register("sparkle", def);
  assert.equal(registries.registry("tableEffects").get("sea-pack:sparkle")?.perfKey, "sea-pack:glow");
  assert.equal(def.perfKey, "glow", "the plugin's def is not changed");
  // Any other key names a core switch, bare.
  view.tableEffects.register("calm", { perfKey: "table-effect" });
  assert.equal(registries.registry("tableEffects").get("sea-pack:calm")?.perfKey, "table-effect");
  // A short key the manifest doesn't declare (and the core doesn't have) is refused.
  assert.throws(() => view.tableEffects.register("shine", { perfKey: "shimmer" }), /perf key shimmer, which is not registered/);

  offPerf();
  assert.equal(registries.performance.has("sea-pack:glow"), false);

  // A bundled plugin's own key is prefixed like any other (N1).
  const bundled = { id: "effects-sea", bundled: true, contributes: { tableEffects: ["seagulls"] }, performance: ["gulls"] };
  registries.registerPerformance(bundled, [{ key: "gulls", cost: { blink: "low", gecko: "low" }, reduced: false }]);
  registries.forPlugin(bundled).tableEffects.register("seagulls", { perfKey: "gulls" });
  assert.equal(registries.registry("tableEffects").get("effects-sea:seagulls")?.perfKey, "effects-sea:gulls");
  assert.equal(registries.performance.get("effects-sea:gulls")?.reduced, false);
});

test("a manifest's performance list registers all or nothing", () => {
  const registries = new Registries();
  const plugin = { id: "sea-pack" };
  assert.throws(
    () =>
      registries.registerPerformance(plugin, [
        { key: "glow", cost: { blink: "low", gecko: "low" } },
        { key: "Bad Key", cost: { blink: "low", gecko: "low" } },
      ]),
    /not a short name for performance/,
  );
  assert.deepEqual(registries.performance.ids(), []);
});

test("checks run in order: the registry's own, then each added one; the first that throws refuses", () => {
  /** @type {string[]} */
  const ran = [];
  const registry = new Registry("trails", { check: (def) => (ran.push("own"), def.bad === "own" && assert.fail("refused by own")) });
  registry.addCheck((def) => {
    ran.push("first");
    if (def.bad === "first") throw new RegistryError("first");
  });
  registry.addCheck(() => ran.push("second"));
  registry.register("fine", {});
  assert.deepEqual(ran.splice(0), ["own", "first", "second"]);
  assert.throws(() => registry.register("refused", { bad: "first" }), /first/);
  assert.deepEqual(ran, ["own", "first"]);
  assert.equal(registry.has("refused"), false);
});

test("lazyRecord: every name is listed; each value is made at its first read and kept", async () => {
  const { lazyRecord } = await import("../../static/table/js/plugins/registry.js");
  /** @type {string[]} */
  const made = [];
  const record = lazyRecord(["a", "b"], (name) => (made.push(name), { name }));
  assert.deepEqual(Object.keys(record), ["a", "b"]);
  assert.ok(Object.isFrozen(record));
  assert.deepEqual(made, []);
  assert.equal(record.b, record.b);
  assert.deepEqual(made, ["b"]);
  assert.deepEqual({ ...record }, { a: { name: "a" }, b: { name: "b" } });
  assert.deepEqual(made, ["b", "a"]);
  // Another record of the same names has values and getters of its own.
  const other = lazyRecord(["a", "b"], (name) => ({ name, other: true }));
  assert.notEqual(other.a, record.a);
  assert.deepEqual(other.a, { name: "a", other: true });
  const getter = /** @type {any} */ (Object.getOwnPropertyDescriptor(record, "a")).get;
  assert.notEqual(getter, /** @type {any} */ (Object.getOwnPropertyDescriptor(other, "a")).get);
  // The getters need no `this`: a Proxy of the record, an object made from it and the getter
  // alone read the record's values. They are frozen.
  assert.equal(new Proxy(record, {}).a, record.a);
  assert.equal(Object.create(record).b, record.b);
  assert.equal(getter.call({}), record.a);
  assert.ok(Object.isFrozen(getter));
  assert.throws(() => {
    getter.extra = 1;
  }, TypeError);
  assert.deepEqual(made, ["b", "a"]);
});

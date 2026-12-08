// OfflineSync speaks the v2 shapes and roles of the server (T22's follow-ups): the state's
// `plugins`, `extensions`, `presence`, a complete `me` and `looks`; objects with `meta`, notes
// with `html`, maps with `fog`; a viewer's changes refused with `role.viewer`; and `roll` of
// standard expressions like the core without a dice system (`dice.roll_expression`).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
const { ERROR } = await import("../../static/table/js/errorCodes.js");
const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");

const objects = () => [
  { id: "t1", kind: "token", layer: "tokens", x: 0, y: 0, width: 100, height: 100, controlled_by: [2], data: {} },
  { id: "n1", kind: "note", layer: "objects", x: 0, y: 0, width: 100, height: 100, data: { text: "*hi*" } },
  { id: "m1", kind: "image", layer: "map", x: 0, y: 0, width: 400, height: 400, data: {} },
];
const sources = [
  { provider: "test", kind: "character", id: "7", name: "Zora", owner_user_id: 2, image_url: null },
  { provider: "test", kind: "character", id: "8", name: "Ash", owner_user_id: 3, image_url: null },
];
const ref = (id) => ({ provider: "test", kind: "character", id });

/** What the sync sends while `send` runs, once its replies (a timer each) have arrived. */
async function answers(sync, send) {
  const messages = [];
  const listener = (message) => messages.push(message);
  sync.on("message", listener);
  await send();
  await new Promise((resolve) => setTimeout(resolve, 5));
  sync.off?.("message", listener);
  return messages;
}

test("the state carries what the v2 schema requires", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: objects() });
  const [state] = await answers(sync, () => sync.connect());
  assert.deepEqual([state.plugins, state.extensions], [[], {}]);
  assert.deepEqual(state.me, { user_id: 2, is_gm: false, role: "player", presence_key: "u2" });
  // Only the user is at an offline table (report-T26): one person, their key, one socket.
  assert.deepEqual(state.presence, [{ key: "u2", user_id: 2, name: null, role: "player", color: null, rtt: null, count: 1 }]);
  assert.deepEqual(state.looks, { gm: "classic", gm_id: null, frames: {}, colors: {}, trails: {} });
  const byId = Object.fromEntries(state.objects.map((object) => [object.id, object]));
  assert.ok(Object.values(byId).every((object) => typeof object.meta === "object"));
  // No markup renderer offline: the note shows its text as typed.
  assert.equal(byId.n1.html, "");
  assert.equal(byId.m1.fog, null);
  assert.ok(!("html" in byId.t1) && !("fog" in byId.t1));
  // The stored objects keep none of it.
  assert.ok(!("meta" in sync.objects.get("n1")));
  // An anonymous viewer gets a random key; a given role and key stay.
  const anonymous = new OfflineSync({ table: { id: 1 }, me: { user_id: null, is_gm: false, role: "viewer" } });
  assert.match(anonymous.me.presence_key, /^a[0-9a-f]{12}$/);
  const [seen] = await answers(anonymous, () => anonymous.connect());
  assert.deepEqual(seen.presence.map(({ key, user_id, role }) => [key, user_id, role]), [[anonymous.me.presence_key, null, "viewer"]]);
  // Named, and empty without the capability (as the server) or for a preview (no protocol role).
  const named = new OfflineSync({ table: { id: 1 }, name: "Mara" });
  assert.equal((await answers(named, () => named.connect()))[0].presence[0].name, "Mara");
  // Without an account there is no name, whatever the page passes (the server's anonymous entries).
  const nameless = new OfflineSync({ table: { id: 1 }, me: { user_id: null, is_gm: false, role: "viewer" }, name: "Mara" });
  assert.equal((await answers(nameless, () => nameless.connect()))[0].presence[0].name, null);
  const without = new OfflineSync({ table: { id: 1 }, capabilities: ["core"] });
  assert.deepEqual((await answers(without, () => without.connect()))[0].presence, []);
  const preview = new OfflineSync({ table: { id: 1 }, me: { user_id: null, is_gm: false, role: "preview" } });
  assert.deepEqual((await answers(preview, () => preview.connect()))[0].presence, []);
  assert.equal(new OfflineSync({ table: { id: 1 } }).me.role, "gm");
});

test("upserts carry the shape too", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, objects: objects() });
  const [upsert] = await answers(sync, () => sync.update("n1", { x: 10 }));
  assert.equal(upsert.type, "object.upserted");
  assert.deepEqual([upsert.object.meta, upsert.object.html], [{}, ""]);
});

test("a viewer changes nothing: every change is refused with role.viewer", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, me: { user_id: 4, is_gm: false, role: "viewer" }, objects: objects(), sources });
  const calls = {
    update: () => sync.update("t1", { x: 5 }),
    create: () => sync.create("note", { x: 0, y: 0 }),
    delete: () => sync.delete("t1"),
    die: () => sync.die("t1", "roll"),
    updateTable: () => sync.updateTable({ name: "Mine" }),
    setSavedViews: () => sync.setSavedViews([]),
    fogReset: () => sync.fogReset("m1"),
    removeBattlemap: () => sync.removeBattlemap("m1"),
    convert: () => sync.convert(["n1"], "gminfo:gminfo"),
    duplicate: () => sync.duplicate(["t1"], 0, 0),
    showcase: () => sync.showcase(null),
    combat: () => sync.combat({ action: "start" }),
    roll: () => sync.roll({ expression: "d20" }),
  };
  for (const [name, call] of Object.entries(calls)) {
    const messages = await answers(sync, call);
    assert.deepEqual(messages.map((message) => message.code), [ERROR.roleViewer], name);
  }
  const [error] = await answers(sync, calls.update);
  assert.equal(error.id, "t1");
  assert.equal(sync.objects.get("t1").x, 0);
  assert.equal(sync.objects.size, 3);
  await assert.rejects(sync.setCloth(null), /viewers cannot change the table/);
});

test("roll: a named roll of the page's dice spec, as the server's SpecSystem rolls it", async () => {
  const spec = { rolls: { act: { expression: "2d6", label: { en: "Act" } } } };
  const gm = new OfflineSync({ table: { id: 1 }, sources, diceSpec: spec });
  const [rolled] = await answers(gm, () => gm.roll({ expression: "@act+1", label: "Act" }));
  assert.equal(rolled.type, "dice.rolled");
  assert.equal(rolled.dice.length, 2);
  assert.equal(rolled.total, rolled.dice.reduce((sum, face) => sum + face.value, 0) + 1);
  const [unknown] = await answers(gm, () => gm.roll({ expression: "@nope" }));
  assert.equal(unknown.type, "error");
  // Without a spec a named roll can't be rolled.
  const plain = new OfflineSync({ table: { id: 1 }, sources });
  const [refused] = await answers(plain, () => plain.roll({ expression: "@act" }));
  assert.equal(refused.type, "error");
});

test("roll: NdS±M like the core, for an owned source, as a system roll", async () => {
  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, sources });
  for (let i = 0; i < 20; i++) {
    const [rolled] = await answers(player, () => player.roll({ expression: " 3d6-2 ", label: "Attack" }));
    assert.equal(rolled.type, "dice.rolled");
    assert.equal(rolled.roll_string, "3d6-2");
    assert.equal(rolled.header, "Attack");
    assert.deepEqual([rolled.modifier, rolled.classes, rolled.by_user_id, rolled.roller, rolled.actor], [-2, [], 2, null, null]);
    assert.equal(rolled.dice.length, 3);
    for (const die of rolled.dice) {
      assert.equal(die.sides, 6);
      assert.equal(die.exploded, false);
      assert.ok(die.value >= 1 && die.value <= 6);
    }
    assert.equal(rolled.total, rolled.dice.reduce((sum, die) => sum + die.value, 0) - 2);
  }
  const [own] = await answers(player, () => player.roll({ expression: "w20", actor: ref("7") }));
  assert.deepEqual([own.roller, own.actor, own.dice[0].sides], ["Zora", ref("7"), 20]);
  // Someone else's character, an unknown one: role.denied alike; the GM gets "unknown".
  for (const actor of [ref("8"), ref("99")]) {
    const [error] = await answers(player, () => player.roll({ expression: "d6", actor }));
    assert.equal(error.code, ERROR.roleDenied);
  }
  const gm = new OfflineSync({ table: { id: 1 }, sources });
  const [unknown] = await answers(gm, () => gm.roll({ expression: "d6", actor: ref("99") }));
  assert.equal(unknown.code, ERROR.payloadInvalid);
  for (const expression of ["d1", "0d6", "101d6", "2d6+1d4", "fireball", ""]) {
    const [error] = await answers(gm, () => gm.roll({ expression }));
    assert.deepEqual([error.type, error.code], ["error", ERROR.payloadInvalid], expression);
  }
});

test("a kind's own offline rules (KindOffline): create, refuse and update run where the server's cleaner would", async () => {
  const { registries } = await import("../../static/table/js/plugins/registry.js");
  const { TableObject } = await import("../../static/table/js/objects/TableObject.js");
  const kinds = registries.forPlugin({ id: "gm-tools", bundled: true, contributes: { objectKinds: { lamp: {} } } }).objectKinds;
  const off = kinds.register("lamp", {
    Class: TableObject,
    offline: {
      create: (props, me) => (me.is_gm ? { ...props, width: 32, height: 32, data: { lit: false, ...props.data } } : { refused: { message: "lamps are the GM's", code: ERROR.roleDenied } }),
      refuse: (_object, patch) => (patch.data && "oil" in patch.data ? "lamps take no oil" : null),
      update: (object, patch) => {
        if (patch.width !== undefined) object.height = object.width;
      },
    },
  });
  try {
    const gm = new OfflineSync({ table: { id: 1 }, objects: [] });
    const [created] = await answers(gm, () => gm.create("gm-tools:lamp", { x: 5, y: 6, data: { lit: true } }));
    assert.equal(created.type, "object.upserted");
    assert.deepEqual([created.object.kind, created.object.width, created.object.height, created.object.data], ["gm-tools:lamp", 32, 32, { lit: true }]);
    const id = created.object.id;
    const [refused] = await answers(gm, () => gm.update(id, { data: { oil: 3 } }));
    assert.deepEqual([refused.type, refused.code, refused.message], ["error", ERROR.payloadInvalid, "lamps take no oil"]);
    await answers(gm, () => gm.update(id, { width: 50 }));
    assert.deepEqual([gm.objects.get(id).width, gm.objects.get(id).height], [50, 50]);

    const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: [] });
    const [denied] = await answers(player, () => player.create("gm-tools:lamp", { x: 0, y: 0 }));
    assert.deepEqual([denied.type, denied.code, denied.message], ["error", ERROR.roleDenied, "lamps are the GM's"]);
    assert.equal(player.objects.size, 0);
  } finally {
    off();
  }
});

test("a plugin kind's offline rules run through its guard: one that throws refuses and takes nothing half done", async () => {
  const { mountPlugin } = await import("../../../../testkit/index.js");
  const { registries } = await import("../../static/table/js/plugins/registry.js");
  const { TableObject } = await import("../../static/table/js/objects/TableObject.js");
  const manifest = {
    manifestVersion: 2, id: "gm-lamps", version: "1.0.0", kind: "client", title: { en: "GM lamps" }, api: "^1.0", entry: "main.js",
    contributes: { objectKinds: { lantern: { dataSchema: "data/lantern.schema.json" } } },
  };
  let seen = null;
  const mounted = await mountPlugin(manifest, {
    bundled: true,
    registries,
    plugin: {
      activate(ctx) {
        ctx.registry.objectKinds.register("lantern", {
          Class: TableObject,
          offline: {
            create(props, me) {
              seen = me;
              me.is_gm = false;
              if (props.data?.broken) throw new Error("no wick");
              return props;
            },
            refuse(_object, patch) {
              if (patch.data?.oil) throw new Error("spilled");
              return null;
            },
            update(object, patch) {
              object.width = 1;
              if (patch.x === 99) throw new Error("tipped over");
            },
          },
        });
      },
    },
  });
  try {
    const sync = new OfflineSync({ table: { id: 1 }, objects: [] });
    const [broken] = await answers(sync, () => sync.create("gm-lamps:lantern", { x: 0, y: 0, data: { broken: true } }));
    assert.deepEqual([broken.type, broken.code, broken.message], ["error", ERROR.payloadInvalid, "object kind gm-lamps:lantern: its offline rules failed"]);
    const [created] = await answers(sync, () => sync.create("gm-lamps:lantern", { x: 0, y: 0, width: 40, height: 40 }));
    assert.equal(created.type, "object.upserted");
    assert.equal(sync.me.is_gm, true, "create gets a copy of me");
    // What the server knows of the creator: their role and dice skin.
    assert.deepEqual(seen, { is_gm: false, user_id: 1, dice_skin: "dice-skins:light" });
    const id = created.object.id;
    const [spilled] = await answers(sync, () => sync.update(id, { data: { oil: 1 } }));
    assert.deepEqual([spilled.type, spilled.code, spilled.message], ["error", ERROR.payloadInvalid, "object kind gm-lamps:lantern: its offline rules failed"]);
    const kept = structuredClone(sync.objects.get(id));
    const [tipped] = await answers(sync, () => sync.update(id, { x: 99 }));
    assert.deepEqual([tipped.type, tipped.code, tipped.id], ["error", ERROR.payloadInvalid, id]);
    assert.deepEqual(sync.objects.get(id), kept, "the update is taken back");
    assert.deepEqual(mounted.reports.map((report) => [report.where, report.message]), [
      ["offline", "Error: no wick"], ["offline", "Error: spilled"], ["offline", "Error: tipped over"],
    ]);
  } finally {
    await mounted.unmount();
  }
});

test("without the gminfo plugin a GM info stays the GM's offline: the player view leaves it out by its wire name", async () => {
  const { kindDef } = await import("../../static/table/js/objects/registry.js");
  assert.equal(kindDef("gminfo:gminfo").gmOnly, false, "no plugin here: the fallback kind");
  const info = { id: "g1", kind: "gminfo:gminfo", layer: "objects", x: 0, y: 0, width: 32, height: 32, hidden: false, data: { text: "secret" } };
  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: [...objects(), info] });
  const [state] = await answers(player, () => player.connect());
  assert.deepEqual(state.objects.map((object) => object.id).sort(), ["m1", "n1", "t1"]);
  const gm = new OfflineSync({ table: { id: 1 }, objects: [info] });
  const [gmState] = await answers(gm, () => gm.connect());
  assert.deepEqual(gmState.objects.map((object) => object.id), ["g1"]);
});

test("an unknown kind, a bare plugin kind among them, and images are refused like the server's kind_creatable", async () => {
  const gm = new OfflineSync({ table: { id: 1 }, objects: [] });
  for (const kind of ["die", "gminfo", "image", "sea-pack:buoy"]) {
    const [refused] = await answers(gm, () => gm.create(/** @type {any} */ (kind), { x: 0, y: 0 }));
    assert.deepEqual([refused.type, refused.code, refused.message], ["error", ERROR.kindUnavailable, "unknown kind"], kind);
  }
  assert.equal(gm.objects.size, 0);
  const [created] = await answers(gm, () => gm.create("note", { x: 0, y: 0, data: { text: "" } }));
  assert.equal(created.type, "object.upserted");
});

/** The state the sync sends on connecting, however long it takes to send it. */
function stateOf(sync) {
  return new Promise((resolve) => {
    sync.on("message", (message) => message.type === "state" && resolve(message));
    sync.connect();
  });
}

test("a scene's explored fog (the maps' `fog`) is read before the state: objects on explored ground aren't fogged", async () => {
  const { deflateSync } = await import("node:zlib");
  const { decodeMask, isExplored } = await import("../../static/table/js/objects/fog.js");
  // The left half of a 400 × 400 map explored (256 × 256 samples), compressed like the server's.
  const bits = new Uint8Array((256 * 256) / 8);
  for (let row = 0; row < 256; row++) bits.fill(0xff, row * 32, row * 32 + 16);
  const wire = { cols: 256, rows: 256, explored: deflateSync(bits).toString("base64") };
  const scene = () => [
    { id: "m1", kind: "image", layer: "map", x: 0, y: 0, width: 400, height: 400, fog: wire, data: { grid: { enabled: true, size: 10 }, fog: { enabled: true } } },
    { id: "west", kind: "image", layer: "objects", x: 50, y: 50, width: 40, height: 40, data: {} },
    { id: "east", kind: "image", layer: "objects", x: 300, y: 50, width: 40, height: 40, data: {} },
    // A player character in the unexplored south-east: it explores around it too.
    { id: "pc", kind: "token", layer: "tokens", x: 340, y: 340, width: 20, height: 20, source: ref("7"), data: {} },
  ];
  const gm = new OfflineSync({ table: { id: 1 }, objects: scene(), sources });
  const state = await stateOf(gm);
  const fogged = Object.fromEntries(state.objects.map((object) => [object.id, object.fogged]));
  assert.deepEqual([fogged.west, fogged.east], [false, true]);
  // The map's `fog` now holds both: what the scene explored and the character's surroundings.
  const mask = await decodeMask(state.objects.find((object) => object.id === "m1").fog);
  assert.deepEqual([isExplored(mask, 10, 10), isExplored(mask, 200, 10), isExplored(mask, 224, 224)], [true, false, true]);

  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: scene(), sources });
  const seen = await stateOf(player);
  assert.deepEqual(seen.objects.map((object) => object.id).sort(), ["m1", "pc", "west"]);
});

test("explored fog that doesn't decode starts unexplored, with a warning", async () => {
  const warned = [];
  const warn = console.warn;
  console.warn = (...args) => warned.push(args[0]);
  try {
    const sync = new OfflineSync({
      table: { id: 1 },
      objects: [
        { id: "m1", kind: "image", layer: "map", x: 0, y: 0, width: 400, height: 400, fog: { cols: 256, rows: 256, explored: "bm90IHpsaWI=" }, data: { grid: { enabled: true, size: 10 }, fog: { enabled: true } } },
        { id: "crate", kind: "image", layer: "objects", x: 50, y: 50, width: 40, height: 40, data: {} },
      ],
    });
    const state = await stateOf(sync);
    const byId = Object.fromEntries(state.objects.map((object) => [object.id, object]));
    assert.equal(byId.m1.fog, null);
    assert.equal(byId.crate.fogged, true);
    assert.deepEqual(warned, [`[table] the explored fog of m1 is not readable: it starts unexplored`]);
  } finally {
    console.warn = warn;
  }
});

test("long objects: a path, measure, image or note is fogged when any part of its box is, a token or die by its centre (M3-15)", async () => {
  const { isFogged, emptyMask } = await import("../../static/table/js/objects/fog.js");
  // A 400 × 400 fog map with its left half explored (x < 200).
  const mask = emptyMask({ cols: 256, rows: 256 });
  for (let row = 0; row < 256; row++) mask.bits.fill(0xff, row * 32, row * 32 + 16);
  const map = { id: "m1", kind: "image", layer: "map", x: 0, y: 0, z: 0, width: 400, height: 400, rotation: 0, controlled_by: [], data: { grid: { enabled: true, size: 10 }, fog: { enabled: true } } };
  const object = (id, kind, x, y, width, height, rotation = 0) => ({ id, kind, layer: kind === "token" ? "tokens" : "objects", x, y, width, height, rotation, z: 1, controlled_by: [], data: {} });
  const fogged = (objects, ...items) => items.map((item) => isFogged([...objects, ...items], item, (id) => (id === "m1" ? mask : null), () => false));
  const items = [
    // Centre at x 120 (explored), the far end at 230 in the fog.
    object("path", "paths:path", 10, 40, 220, 20),
    object("ruler", "measure:measure", 20, 100, 200, 8),
    object("image", "image", 150, 150, 60, 60),
    object("note", "note", 20, 300, 100, 60),
    // A thin measure turned 90°: its box stands upright in the explored half.
    object("upright", "measure:measure", 50, 200, 200, 4, 90),
    // Upright at x 170 to 174 it would be explored; turned 30° its ends reach x 127 and 217.
    object("turned", "measure:measure", 170, 200, 4, 180, 30),
    // Tokens and dice reach into the fog, but their centre is explored.
    object("token", "token", 170, 20, 50, 50),
    object("die", "dice:die", 170, 80, 40, 40),
  ];
  assert.deepEqual(fogged([map], ...items), [true, true, true, false, false, true, false, false]);
  // An object that ends at the edge of the explored half touches the fog but isn't in it.
  assert.deepEqual(fogged([map], object("edge", "note", 100, 20, 100, 40)), [false]);
  // A map without fog above covers the unexplored part: nothing there is fogged.
  const cover = { ...map, id: "m2", z: 1, x: 190, width: 210, data: { grid: { enabled: true, size: 10 } } };
  assert.deepEqual(fogged([map, cover], items[0], items[2]), [false, false]);
  // A map above without a grid is no battlemap and covers nothing.
  const picture = { ...cover, id: "m3", data: {} };
  assert.deepEqual(fogged([map, picture], items[0]), [true]);
});

test("a player's state leaves out a path that reaches into the fog (M3-15)", async () => {
  const { deflateSync } = await import("node:zlib");
  const bits = new Uint8Array((256 * 256) / 8);
  for (let row = 0; row < 256; row++) bits.fill(0xff, row * 32, row * 32 + 16);
  const wire = { cols: 256, rows: 256, explored: deflateSync(bits).toString("base64") };
  const scene = () => [
    { id: "m1", kind: "image", layer: "map", x: 0, y: 0, width: 400, height: 400, fog: wire, data: { grid: { enabled: true, size: 10 }, fog: { enabled: true } } },
    { id: "road", kind: "paths:path", layer: "objects", x: 10, y: 40, width: 220, height: 20, data: { nodes: [{ x: 0, y: 10 }, { x: 220, y: 10 }] } },
    { id: "lane", kind: "paths:path", layer: "objects", x: 10, y: 100, width: 150, height: 20, data: { nodes: [{ x: 0, y: 10 }, { x: 150, y: 10 }] } },
  ];
  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: scene(), sources });
  const seen = await stateOf(player);
  assert.deepEqual(seen.objects.map((object) => object.id).sort(), ["lane", "m1"]);
});

// The conformance scenarios of the protocol package (protocol/conformance, SPEC §13.2) against
// OfflineSync, the client's in-memory authority: the in-process JS runner. Every scenario of a
// capability OfflineSync offers (`OFFLINE_CAPABILITIES`) passes, or is in SERVER_ONLY with the
// reason it can't run offline, or in OFFLINE_GAPS until OfflineSync or this target does what it
// asks. The scenarios of the other capabilities (`docs`) are skipped.
//
// OfflineSync is one user's table. The target below gives every seat its own OfflineSync with
// the seat's `me`, over one shared table (objects, fog, settings), and turns the wire messages
// of a scenario into the Sync calls a SyncClient would answer with (SPEC §3.5, types.js `Sync`):
// what one seat's sync publishes, every other seat's sync publishes too, as the server's
// broadcasts would. Needs protocol/'s node packages (`npm ci` in protocol/; scripts/check.sh's
// client unit installs them).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
const { OFFLINE_CAPABILITIES, OfflineSync } = await import("../../static/table/js/OfflineSync.js");
const { emptyMask, encodeMask, maskSize, revealCapsule } = await import("../../static/table/js/objects/fog.js");
const { toLocal } = await import("../../static/table/js/objects/grid.js");
// The kinds come with their bundled plugins, as on the offline pages (`plugins/offline.js`): a
// scenario that creates `dice:die` needs the dice plugin's kind, and a bare `die` is nobody's.
await (await import("./bundled.mjs")).startBundled("dice", "gminfo", "markers", "measure", "media", "paths");
const { PROTOCOL_VERSION } = await import("../../../../protocol/version.js");
const { ConformanceFailure, clientMessageValidator, loadScenarios, runScenario, serverMessageValidator } = await import("../../../../protocol/conformance.js");
const { default: Ajv2020 } = await import("../../../../protocol/node_modules/ajv/dist/2020.js");

/** Scenarios (`<capability>/<name>`) that only a server can pass, and why. */
const SERVER_ONLY = new Map([
  ["core/gm-only-key", "OfflineSync has no data-key policies (SPEC §5.3): a table can't declare the fixture's policies offline, so nothing filters a `visible_to: gm` key."],
  ["core/protocol-mismatch", "OfflineSync is the client's own code: there is no `?v=` handshake and no socket to close with 4426 (SPEC §6.2)."],
  ["core/unset-frames", "OfflineSync's looks come from its page (`looks`), members' preferences included: it has no users' preferences of its own to say who chose no frame (`frames_unset`)."],
  ["players/controlled-by-members", "OfflineSync has no denied users: an offline page belongs to whoever opened it, so there is no user without a seat to refuse as a controller."],
  ["presence/ping-pong", "`presence.ping` is the socket's keepalive (SPEC §6.4): OfflineSync has no socket, and its Sync interface no heartbeat to answer."],
]);

/**
 * Scenarios OfflineSync or this target fails although it claims their capability (SPEC §13.2):
 * bugs to fix, with what goes wrong. Each still runs and must fail its steps (a ConformanceFailure,
 * not a crash), so a fixed one fails its test until it leaves the list. Empty: OfflineSync passes
 * every scenario it claims, and 1.0 needs it so.
 */
const OFFLINE_GAPS = new Map(/** @type {[string, string][]} */ ([]));

/**
 * Where OfflineSync's messages still lack what the v2 schemas require, as `<path>: <property>`
 * (array indexes as `*`). A divergence not listed here fails the scenario, and a listed one that
 * no scenario meets any more fails the last test, so the list can't go stale. Empty: OfflineSync
 * sends the v2 shapes.
 */
const SHAPE_GAPS = new Set(/** @type {string[]} */ ([]));
/** The gaps the scenarios met. */
const metGaps = new Set();
const knownGap = (/** @type {any} */ error) => {
  const gap = `${error.instancePath.replace(/\/\d+/g, "/*")}: ${error.params.missingProperty}`;
  if (error.keyword !== "required" || !SHAPE_GAPS.has(gap)) return false;
  metGaps.add(gap);
  return true;
};

/** Messages everyone at the table gets from whoever's change caused them. */
const BROADCAST = new Set(["table.updated", "combat", "showcase", "dice.rolled"]);
/** The client's combat requests, sent as they are (`SyncClient.combat`). */
const COMBAT = new Set(["combat.add", "combat.remove", "combat.roll", "combat.set_initiative", "combat.activate", "combat.begin", "combat.next", "combat.prev", "combat.end"]);
const proto = OfflineSync.prototype;

/** The kinds' defaults the fixture leaves to the authority (the server's `CREATE_DEFAULTS`). */
const KIND_DEFAULTS = /** @type {Record<string, object>} */ ({
  token: { layer: "tokens", width: 100, height: 100 },
  map: { layer: "map", width: 1024, height: 1024 },
});

/**
 * A map's `explored` fixture areas as the explored fog it comes with (`fog`, the wire shape):
 * every sample whose centre lies within the radius of a point, or all of them.
 * @param {any} map  the fixture object with its kind's defaults
 * @param {"all" | {x: number, y: number, radius: number}[]} explored
 */
function exploredFog(map, explored) {
  if (map.layer !== "map") throw new Error(`${map.ref}: only a map-layer object has explored fog`);
  const box = { x: 0, y: 0, rotation: 0, ...map };
  const mask = emptyMask(maskSize(box.width, box.height));
  if (explored === "all") {
    const count = mask.cols * mask.rows;
    for (let i = 0; i < count; i++) mask.bits[i >> 3] |= 1 << (i & 7);
  } else {
    for (const { x, y, radius } of explored) {
      const point = toLocal(box, x, y);
      revealCapsule(mask, box.width, box.height, point, point, radius);
    }
  }
  return encodeMask(mask);
}

/**
 * The fixture's combat as OfflineCombat's seed, its token refs resolved. Equal initiatives keep
 * the fixture's order, as on the server (`tiebreak`), so the seed's random tiebreaks are set
 * after.
 * @param {any} combat
 * @param {Record<string, string>} ids
 */
function combatSeed(combat, ids) {
  const id = (/** @type {string} */ ref, /** @type {string} */ where) => {
    const found = typeof ref === "string" && ref.startsWith("@") ? ids[ref.slice(1)] : undefined;
    if (!found) throw new Error(`${where}: ${ref} is no fixture object`);
    return found;
  };
  return {
    round: combat.round ?? 1,
    started: combat.started ?? false,
    active: combat.active === undefined ? null : id(combat.active, "combat.active"),
    combatants: combat.combatants.map((/** @type {any} */ entry) => ({ token_id: id(entry.token, "combat"), initiative: entry.initiative ?? null })),
  };
}

class OfflineTarget {
  users(seats) {
    let next = 1;
    return Object.fromEntries(Object.entries(seats).map(([ref, seat]) => [ref, seat.anonymous ? null : next++]));
  }

  async open({ table, seats, policies, objects, system, documents, combat, messages }, { deliver }) {
    if (policies.length) throw new Error("OfflineSync has no data-key policies");
    if (system || documents.length) throw new Error("OfflineSync has no document store");
    for (const [ref, seat] of Object.entries(seats)) {
      if (seat.protocol !== PROTOCOL_VERSION) throw new Error(`seat ${ref}: OfflineSync speaks protocol ${PROTOCOL_VERSION} only`);
      if (seat.role === "denied") throw new Error(`seat ${ref}: OfflineSync has no denied users`);
    }
    const ids = Object.fromEntries(objects.map((object) => [object.ref, crypto.randomUUID()]));
    const fixtureObjects = objects.map(({ ref, explored, ...fields }) => {
      const object = { ...KIND_DEFAULTS[fields.kind], ...fields, id: ids[ref] };
      if (explored !== undefined) object.fog = exploredFog({ ref, ...object }, explored);
      return object;
    });
    const seed = combat && combatSeed(combat, ids);
    const tableInfo = { id: 1, name: table.name ?? "Table", settings: table.settings ?? {} };
    const capabilities = table.capabilities ?? OFFLINE_CAPABILITIES;
    // The fixture's namespaced messages, each payload checked against its schema with ajv: the
    // check a page gives OfflineSync for its plugins' schemas.
    const namespaced = Object.fromEntries(
      messages.map(({ type, schema, ...declared }) => {
        const validate = new Ajv2020({ strict: false }).compile(schema);
        return [type, { ...declared, check: (/** @type {unknown} */ payload) => (validate(payload) ? null : `the payload doesn't match ${type}`) }];
      }),
    );
    /** @type {Map<string, any>} seat ref → its OfflineSync, in connecting order */
    this.syncs = new Map();
    /** @type {any[]} the syncs that connected so far, in order */
    const seated = [];
    const room = { state: /** @type {any} */ (null), fogLoading: /** @type {Promise<void> | null} */ (null), before: /** @type {Map<any, Map<string, boolean>> | null} */ (null), publishing: false, request: /** @type {string | undefined} */ (undefined) };
    for (const [ref, seat] of Object.entries(seats)) {
      if (seat.connect === false) continue;
      const me = { user_id: seat.user_id, role: seat.role, is_gm: seat.role === "gm" };
      const first = !room.state;
      const sync = new OfflineSync({ table: tableInfo, me, objects: first ? fixtureObjects : [], capabilities, combat: first ? seed : null, messages: namespaced });
      // One table for everyone: the first seat's state, shared by reference.
      if (first) {
        const combatState = sync.combatRules.state;
        combatState?.combatants.forEach((/** @type {any} */ entry, /** @type {number} */ index) => (entry.tiebreak = combatState.combatants.length - index));
        room.state = { objects: sync.objects, fogMasks: sync.fogMasks, table: sync.table, currentShowcase: null, combat: combatState };
        room.fogLoading = sync._fogLoading;
      } else {
        // Every seat's state waits for the explored fog the first seat's maps came with.
        sync._fogLoading = room.fogLoading;
      }
      for (const key of ["objects", "fogMasks", "table", "currentShowcase"]) {
        Object.defineProperty(sync, key, { get: () => room.state[key], set: (value) => (room.state[key] = value), configurable: true });
      }
      // One combat too: every seat's rules work on the same state and objects.
      Object.defineProperty(sync.combatRules, "state", { get: () => room.state.combat, set: (value) => (room.state.combat = value), configurable: true });
      Object.defineProperty(sync.combatRules, "objects", { get: () => room.state.objects, configurable: true });
      const syncs = this.syncs;
      // Who saw what before a change, for every seat at once (the sender's own `_visibility`).
      sync._visibility = () => {
        room.before = new Map([...syncs.values()].map((other) => [other, proto._visibility.call(other)]));
        return room.before.get(sync);
      };
      // A change reaches every seat shaped for it, like the server's broadcasts.
      sync._publish = (ids, visibility, extras) => {
        room.publishing = true;
        try {
          for (const other of syncs.values()) {
            const before = other === sync ? visibility : room.before?.get(other) ?? proto._visibility.call(other);
            proto._publish.call(other, ids, before, extras);
          }
        } finally {
          room.publishing = false;
        }
      };
      sync._reply = (message) => {
        if (room.publishing) return deliver(ref, message);
        if (message.type === "combat") {
          // Every seat its own snapshot: players' leave out hidden combatants (SPEC §6.7).
          for (const [other, otherSync] of syncs) deliver(other, { type: "combat", combat: otherSync.combatRules.snapshot() });
        } else if (BROADCAST.has(message.type)) {
          // The sender's copy of a roll answers its request (`dice.broadcast_roll`'s `reply_to`).
          const answer = message.type === "dice.rolled" && room.request !== undefined ? { ...message, request: room.request } : message;
          for (const other of syncs.keys()) deliver(other, other === ref ? answer : message);
        } else if (message.type === "object.deleted") {
          // Everyone who could see the object.
          for (const [other, otherSync] of syncs) {
            if (other === ref || room.before?.get(otherSync)?.get(message.id)) deliver(other, message);
          }
        } else {
          // An answer: the sender's alone, an error echoing the request (SPEC §6.3).
          deliver(ref, message.type === "error" && room.request !== undefined ? { ...message, request: room.request } : message);
        }
      };
      // A combat for the players alone (the server's `groups=("players",)`): each player seat its
      // own snapshot, whoever made the change.
      sync._refreshPlayersCombat = () => {
        for (const [other, otherSync] of syncs) {
          if (!otherSync.me.is_gm) deliver(other, { type: "combat", combat: otherSync.combatRules.snapshot() });
        }
      };
      // What the server sends to everyone else (previews, pings): the other seats, by role.
      sync._share = (message, { gm = true, players = true } = {}) => {
        for (const [other, otherSync] of syncs) {
          if (other !== ref && (otherSync.me.is_gm ? gm : players)) deliver(other, message);
        }
      };
      // The presence list: every seat at the table so far, in connecting order, each its own entry.
      sync._presence = () => seated.slice(0, seated.indexOf(sync) + 1).flatMap((other) => proto._presence.call(other));
      this.syncs.set(ref, sync);
    }
    this.room = room;
    this.deliver = deliver;
    const refs = [...this.syncs.keys()];
    for (const sync of this.syncs.values()) {
      seated.push(sync);
      sync.connect();
      // Like a server, which has its fog before it reads a message: the next seat connects, and
      // the steps start, once the explored fog is read and this seat's state is out.
      await room.fogLoading;
      // A newcomer reaches everyone already there (`presence.broadcast`); it has its state.
      const people = sync._presence();
      if (people.length) for (const other of refs.slice(0, seated.length - 1)) deliver(other, { type: "presence", people });
    }
    return ids;
  }

  async send(seat, message) {
    const sync = this.syncs.get(seat);
    const { type, request } = message;
    this.room.request = request;
    try {
      switch (type) {
        case "object.update":
          return sync.update(message.id, message.patch, message.fling);
        case "object.create": {
          const { type: _type, request: _request, kind, ...props } = message;
          const id = await sync.create(kind, props);
          if (id && request !== undefined) this.deliver(seat, { type: "object.created", request, id });
          return;
        }
        case "object.delete":
          return sync.delete(message.id);
        case "object.preview":
          return sync.preview(message.id, message.patch);
        case "object.convert": {
          const ids = await sync.convert(message.ids, message.to);
          if (ids.length && request !== undefined) this.deliver(seat, { type: "object.converted", request, ids });
          return;
        }
        case "ping":
          return sync.ping(message.x, message.y);
        case "table.update":
          return sync.updateTable(message.patch);
        case "saved_views.set":
          return sync.setSavedViews(message.saved_views);
        case "fog.reset":
          return sync.fogReset(message.id);
        case "battlemap.remove":
          return sync.removeBattlemap(message.id);
        case "roll":
          return sync.roll(message);
        case "die.set":
          return sync.die(message.id, "set", message.value);
        case "die.roll":
          return sync.die(message.id, "roll");
        case "cursor":
          return sync.cursor(message.x, message.y);
        case "cursor.leave":
          return sync.cursorLeave();
        case "view.pull": {
          const { rect } = message;
          // Without a point the rectangle stays where it is (`protocol.centre_rect`).
          const center = { x: message.x ?? rect.x + rect.width / 2, y: message.y ?? rect.y + rect.height / 2 };
          return sync.pullView(rect, center);
        }
        default:
          if (type.startsWith("x.")) {
            // A namespaced message: its refusal is OfflineSync's error, the answer the sync's.
            const answered = await sync.sendMessage(type, message.payload).then(() => true, () => false);
            if (answered && request !== undefined) this.deliver(seat, { type: "message.done", request });
            return;
          }
          if (COMBAT.has(type)) {
            const { request: _request, ...combat } = message;
            return sync.combat(combat);
          }
          this.deliver(seat, { type: "error", code: "type.unknown", message: `OfflineSync does not answer ${type}`, ...(request === undefined ? {} : { request }) });
      }
    } finally {
      this.room.request = undefined;
    }
  }
}

const scenarios = await loadScenarios();
const validate = await serverMessageValidator({ ignore: knownGap });
const validateSend = await clientMessageValidator();
const key = (scenario) => `${scenario.capability}/${scenario.name}`;

test("the server-only and gap lists name scenarios that exist", () => {
  const names = new Set(scenarios.map(key));
  for (const name of [...SERVER_ONLY.keys(), ...OFFLINE_GAPS.keys()]) assert.ok(names.has(name), `${name} is no scenario`);
});

for (const scenario of scenarios) {
  const offered = OFFLINE_CAPABILITIES.includes(scenario.capability);
  const reason = offered ? SERVER_ONLY.get(key(scenario)) : `OfflineSync doesn't offer ${scenario.capability}`;
  const gap = OFFLINE_GAPS.get(key(scenario));
  test(`${key(scenario)}: ${scenario.title}`, { skip: reason ? `server only: ${reason}` : false }, async () => {
    const run = runScenario(scenario, new OfflineTarget(), { validate, validateSend });
    if (!gap) return await run;
    await assert.rejects(run, (/** @type {any} */ error) => error instanceof ConformanceFailure, `${key(scenario)} passes now: drop it from OFFLINE_GAPS`);
  });
}

/** A scenario of the fixture probes below: a GM and two players, then `steps`. */
const probe = (/** @type {any[]} */ steps, /** @type {object} */ fixture) => ({
  scenario: "probe",
  title: "probe",
  capability: "core",
  protocol: PROTOCOL_VERSION,
  file: "probe",
  fixture: { seats: { gm: { role: "gm" }, alice: { role: "player" }, bob: { role: "player" } }, ...fixture },
  steps,
});
const GRID = { enabled: true, size: 50, offsetX: 0, offsetY: 0 };
const fogMap = (/** @type {any} */ explored) => ({
  ref: "cave", kind: "map", layer: "map", x: 0, y: 0, width: 1000, height: 1000,
  data: { grid: GRID, fog: { enabled: true } }, explored,
});
const play = (/** @type {any} */ scenario) => runScenario(scenario, new OfflineTarget(), { validate, validateSend });

test("fixture: explored areas decide what players get", async () => {
  const objects = [
    fogMap([{ x: 100, y: 100, radius: 200 }]),
    { ref: "near", kind: "token", x: 50, y: 50, width: 50, height: 50 },
    { ref: "far", kind: "token", x: 800, y: 800, width: 50, height: 50 },
  ];
  await play(probe([
    { expect: { to: "gm", message: { type: "state", objects: { "@contains": [{ id: "@near" }, { id: "@far" }] } } } },
    { expect: { to: "alice", message: { type: "state", objects: { "@contains": [{ id: "@near" }], "@excludes": [{ id: "@far" }] } } } },
  ], { objects }));
  await play(probe([
    { expect: { to: "alice", message: { type: "state", objects: { "@contains": [{ id: "@far" }] } } } },
  ], { objects: [fogMap("all"), objects[2]] }));
});

test("fixture: a combat in its order", async () => {
  const objects = ["wolf", "mira", "late"].map((ref, index) => ({ ref, kind: "token", x: index * 200, y: 0 }));
  const combat = {
    round: 2, started: true, active: "@mira",
    combatants: [{ token: "@late" }, { token: "@wolf", initiative: 12 }, { token: "@mira", initiative: 12 }],
  };
  await play(probe([
    {
      expect: {
        to: "all",
        message: {
          type: "state",
          combat: {
            round: 2, started: true, active: "@mira",
            combatants: [{ token_id: "@wolf", initiative: 12 }, { token_id: "@mira", initiative: 12 }, { token_id: "@late", initiative: null, rolled: false }],
          },
        },
      },
    },
  ], { objects, combat }));
});

test("fixture: documents need a server", async () => {
  const documents = [{ ref: "rook", type: "actor", subtype: "character", name: "Rook" }];
  await assert.rejects(play(probe([{ expect: { to: "gm", message: { type: "state" } } }], { system: "conformance", documents })), /no document store/);
});

test("every listed shape gap still occurs in a scenario", () => {
  assert.deepEqual([...SHAPE_GAPS].filter((gap) => !metGaps.has(gap)), [], "OfflineSync sends these now: drop them from SHAPE_GAPS");
});

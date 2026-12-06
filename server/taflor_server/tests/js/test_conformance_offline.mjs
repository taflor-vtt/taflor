// The conformance scenarios of the protocol package (protocol/conformance, SPEC §13.2) against
// OfflineSync, the client's in-memory authority: the in-process JS runner. Every scenario passes
// or is in SERVER_ONLY with the reason it can't run offline.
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
// The kinds come with their bundled plugins, as on the offline pages (`plugins/offline.js`): a
// scenario that creates `dice:die` needs the dice plugin's kind, and a bare `die` is nobody's.
await (await import("./bundled.mjs")).startBundled("dice", "gminfo", "markers", "measure", "media", "paths");
const { PROTOCOL_VERSION } = await import("../../../../protocol/version.js");
const { clientMessageValidator, loadScenarios, runScenario, serverMessageValidator } = await import("../../../../protocol/conformance.js");

/** Scenarios (`<capability>/<name>`) that only a server can pass, and why. */
const SERVER_ONLY = new Map([
  ["core/gm-only-key", "OfflineSync has no data-key policies (SPEC §5.3): a table can't declare the fixture's policies offline, so nothing filters a `visible_to: gm` key."],
  ["core/protocol-mismatch", "OfflineSync is the client's own code: there is no `?v=` handshake and no socket to close with 4426 (SPEC §6.2)."],
  ["core/unset-frames", "OfflineSync's looks come from its page (`looks`), members' preferences included: it has no users' preferences of its own to say who chose no frame (`frames_unset`)."],
]);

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
const proto = OfflineSync.prototype;

/** The kinds' defaults the fixture leaves to the authority (the server's `CREATE_DEFAULTS`). */
const KIND_DEFAULTS = /** @type {Record<string, object>} */ ({ token: { layer: "tokens", width: 100, height: 100 } });

class OfflineTarget {
  users(seats) {
    let next = 1;
    return Object.fromEntries(Object.entries(seats).map(([ref, seat]) => [ref, seat.anonymous ? null : next++]));
  }

  open({ table, seats, policies, objects }, { deliver }) {
    if (policies.length) throw new Error("OfflineSync has no data-key policies");
    for (const [ref, seat] of Object.entries(seats)) {
      if (seat.protocol !== PROTOCOL_VERSION) throw new Error(`seat ${ref}: OfflineSync speaks protocol ${PROTOCOL_VERSION} only`);
      if (seat.role === "denied") throw new Error(`seat ${ref}: OfflineSync has no denied users`);
    }
    const ids = Object.fromEntries(objects.map((object) => [object.ref, crypto.randomUUID()]));
    const fixtureObjects = objects.map(({ ref, ...fields }) => ({ ...KIND_DEFAULTS[fields.kind], ...fields, id: ids[ref] }));
    const tableInfo = { id: 1, name: table.name ?? "Table", settings: table.settings ?? {} };
    const capabilities = table.capabilities ?? OFFLINE_CAPABILITIES;
    /** @type {Map<string, any>} seat ref → its OfflineSync, in connecting order */
    this.syncs = new Map();
    const room = { state: /** @type {any} */ (null), before: /** @type {Map<any, Map<string, boolean>> | null} */ (null), publishing: false, request: /** @type {string | undefined} */ (undefined) };
    for (const [ref, seat] of Object.entries(seats)) {
      if (seat.connect === false) continue;
      const me = { user_id: seat.user_id, role: seat.role, is_gm: seat.role === "gm" };
      const first = !room.state;
      const sync = new OfflineSync({ table: tableInfo, me, objects: first ? fixtureObjects : [], capabilities });
      // One table for everyone: the first seat's state, shared by reference.
      if (first) room.state = { objects: sync.objects, fogMasks: sync.fogMasks, table: sync.table, currentShowcase: null };
      for (const key of ["objects", "fogMasks", "table", "currentShowcase"]) {
        Object.defineProperty(sync, key, { get: () => room.state[key], set: (value) => (room.state[key] = value), configurable: true });
      }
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
        if (BROADCAST.has(message.type)) {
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
      this.syncs.set(ref, sync);
    }
    this.room = room;
    this.deliver = deliver;
    for (const sync of this.syncs.values()) sync.connect();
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
        default:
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

test("the server-only list names scenarios that exist", () => {
  const names = new Set(scenarios.map(key));
  for (const name of SERVER_ONLY.keys()) assert.ok(names.has(name), `${name} is no scenario`);
});

for (const scenario of scenarios) {
  const reason = SERVER_ONLY.get(key(scenario));
  test(`${key(scenario)}: ${scenario.title}`, { skip: reason ? `server only: ${reason}` : false }, async () => {
    await runScenario(scenario, new OfflineTarget(), { validate, validateSend });
  });
}

test("every listed shape gap still occurs in a scenario", () => {
  assert.deepEqual([...SHAPE_GAPS].filter((gap) => !metGaps.has(gap)), [], "OfflineSync sends these now: drop them from SHAPE_GAPS");
});

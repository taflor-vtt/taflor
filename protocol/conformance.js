/**
 * The conformance runner for JavaScript (SPEC §13.2): loads the scenarios of this package and
 * plays them against a target, with the matcher of conformance/FORMAT.md. A target is the server
 * or authority under test behind four methods; the in-process runner against `OfflineSync` and
 * later P2P authorities are targets, as a network target will be (1.x, §14.5).
 *
 * ```js
 * const target = {
 *   // The users of the fixture's seats: seat ref → user id (null for an anonymous visitor).
 *   async users(seats) {},
 *   // Set up the table with the objects (seat refs resolved), the game's system, documents,
 *   // combat and namespaced messages (FORMAT.md, Fixture; their seat refs resolved, object and
 *   // document refs as given),
 *   // connect the seats with `connect` true in the order given, and return fixture object and
 *   // document ref → id. From then on the target reports every message a seat receives with
 *   // `deliver(seat, message)`, and a closed socket with `close(seat, code)`; a seat closed
 *   // while connecting is closed before `open` returns. A target that can't build a fixture
 *   // throws.
 *   async open({ table, seats, policies, objects, system, documents, combat, messages }, { deliver, close }) {},
 *   // The seat sends the message (refs resolved).
 *   async send(seat, message) {},
 *   async shut() {}, // optional: the scenario is over
 * };
 * await runScenario(scenario, target, { validate, validateSend });
 * ```
 *
 * It plays a scenario like the in-process Python runner (`taflor_server.testing.conformance`):
 * `to: all` is every seat whose socket is still open once all seats have connected, a value bound with
 * `@=name` is compared once it is bound (binding a seat or object ref is a ScenarioError), a `never` resolves its refs with the values bound before
 * its step (a name only a later step binds is a ScenarioError), and booleans are no numbers.
 * Needs Node, and the package's dev dependencies `yaml` (loadScenarios) and `ajv` (validators).
 */
import { readFileSync, readdirSync } from "node:fs";
import { basename, join } from "node:path";

import { conformanceDir } from "./index.js";
import { PROTOCOL_VERSION } from "./version.js";

/** A scenario that does not follow FORMAT.md: an undefined ref, an unknown step or seat. */
export class ScenarioError extends Error {}

/** The target did not show the behaviour a step asks for. */
export class ConformanceFailure extends Error {}

/**
 * The scenarios of a protocol version, sorted by capability and name. Each carries `file`, the
 * path below conformance/ (`v3/core/join.yaml`).
 * @param {number} [version]
 * @returns {Promise<any[]>}
 */
export async function loadScenarios(version = PROTOCOL_VERSION) {
  const { default: YAML } = await import("yaml");
  const root = join(conformanceDir, `v${version}`);
  const scenarios = [];
  for (const capability of readdirSync(root).sort()) {
    for (const name of readdirSync(join(root, capability)).sort()) {
      if (!name.endsWith(".yaml")) continue;
      const scenario = YAML.parse(readFileSync(join(root, capability, name), "utf8"));
      scenarios.push({ ...scenario, file: `v${version}/${capability}/${name}`, name: basename(name, ".yaml") });
    }
  }
  return scenarios;
}

const isObject = (/** @type {any} */ value) => !!value && typeof value === "object" && !Array.isArray(value);

/**
 * The values `@ref` strings stand for: seats' user ids, fixture objects' ids and values bound with
 * `@=name`. Seats, objects and bindings share one namespace.
 */
export class Refs {
  constructor() {
    /** @type {Map<string, any>} */
    this.values = new Map();
    /** The seat and fixture object refs, which no `@=name` may bind. @type {Set<string>} */
    this.fixture = new Set();
  }

  /**
   * @param {string} name @param {any} value
   * @param {boolean} [fixture]  a seat or fixture object ref, not a binding
   */
  define(name, value, fixture = false) {
    if (this.values.has(name)) throw new ScenarioError(`the ref @${name} is defined twice`);
    this.values.set(name, value);
    if (fixture) this.fixture.add(name);
  }

  /** A copy that later bindings don't reach. */
  snapshot() {
    const copy = new Refs();
    for (const [name, value] of this.values) copy.values.set(name, value);
    for (const name of this.fixture) copy.fixture.add(name);
    return copy;
  }

  /** @param {string} name */
  get(name) {
    if (!this.values.has(name)) throw new ScenarioError(`the ref @${name} is not defined`);
    return this.values.get(name);
  }

  /**
   * A message or fixture value with every `@ref` replaced by its value and `@@text` by `@text`.
   * @param {any} value
   * @returns {any}
   */
  resolve(value) {
    if (typeof value === "string" && value.startsWith("@")) return value.startsWith("@@") ? value.slice(1) : this.get(value.slice(1));
    if (Array.isArray(value)) return value.map((item) => this.resolve(item));
    if (isObject(value)) return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, this.resolve(item)]));
    return value;
  }
}

const OPERATORS = ["@contains", "@excludes"];

/** @param {string} name */
const rebinding = (name) => new ScenarioError(`a binding must not reuse a seat or object ref: @=${name}`);

/**
 * Throws ScenarioError for an `@=name` in the pattern whose name is a seat or fixture object ref,
 * and with `defined` also for a `@ref` that `refs` don't define (the other special patterns are no
 * refs).
 * @param {any} pattern @param {Refs} refs @param {boolean} [defined]
 */
function checkRefs(pattern, refs, defined = true) {
  if (typeof pattern === "string") {
    if (pattern.startsWith("@=") && refs.fixture.has(pattern.slice(2))) throw rebinding(pattern.slice(2));
    if (defined && pattern.startsWith("@") && !pattern.startsWith("@@") && !pattern.startsWith("@=") && pattern !== "@*" && pattern !== "@absent") refs.get(pattern.slice(1));
  } else if (Array.isArray(pattern)) {
    for (const item of pattern) checkRefs(item, refs, defined);
  } else if (isObject(pattern)) {
    for (const item of Object.values(pattern)) checkRefs(item, refs, defined);
  }
}

/**
 * Whether `value` matches the pattern (FORMAT.md, "Matcher"). Bindings of `@=name` go into
 * `bound` (a Map) and are only kept by the caller when the whole message matched; a name bound
 * already, in `refs` or earlier in this match, keeps its first value.
 * @param {any} pattern
 * @param {any} value
 * @param {Refs} refs
 * @param {Map<string, any>} [bound]
 * @returns {boolean}
 */
export function matches(pattern, value, refs, bound = new Map()) {
  if (typeof pattern === "string" && pattern.startsWith("@")) {
    if (pattern === "@*") return value !== undefined;
    if (pattern === "@absent") throw new ScenarioError("@absent is only allowed as the value of an object key");
    if (pattern.startsWith("@@")) return value === pattern.slice(1);
    if (pattern.startsWith("@=")) {
      const name = pattern.slice(2);
      if (refs.fixture.has(name)) throw rebinding(name);
      if (value === undefined) return false;
      if (bound.has(name)) return equal(bound.get(name), value);
      if (refs.values.has(name)) return equal(refs.get(name), value);
      bound.set(name, value);
      return true;
    }
    const name = pattern.slice(1);
    const expected = bound.has(name) ? bound.get(name) : refs.get(name);
    return equal(expected, value);
  }
  if (Array.isArray(pattern)) {
    return Array.isArray(value) && value.length === pattern.length && pattern.every((item, i) => matches(item, value[i], refs, bound));
  }
  if (isObject(pattern)) {
    const keys = Object.keys(pattern);
    if (keys.length && keys.every((key) => key.startsWith("@"))) {
      for (const key of keys) if (!OPERATORS.includes(key)) throw new ScenarioError(`unknown operator ${key}`);
      if (!Array.isArray(value)) return false;
      if ("@excludes" in pattern && pattern["@excludes"].some((/** @type {any} */ p) => value.some((item) => matches(p, item, refs, new Map(bound))))) return false;
      return !("@contains" in pattern) || containsAll(pattern["@contains"], value, refs, bound);
    }
    if (!isObject(value)) return false;
    return keys.every((key) => (pattern[key] === "@absent" ? !(key in value) : key in value && matches(pattern[key], value[key], refs, bound)));
  }
  return equal(pattern, value);
}

/**
 * Every pattern matches a different element, in any order (a small backtracking search).
 * @param {any[]} patterns @param {any[]} values @param {Refs} refs @param {Map<string, any>} bound
 */
function containsAll(patterns, values, refs, bound) {
  /** @param {number} index @param {Set<number>} used */
  const search = (index, used) => {
    if (index === patterns.length) return true;
    for (let i = 0; i < values.length; i += 1) {
      if (used.has(i)) continue;
      const trial = new Map(bound);
      if (!matches(patterns[index], values[i], refs, trial)) continue;
      used.add(i);
      if (search(index + 1, used)) {
        for (const [key, item] of trial) bound.set(key, item);
        return true;
      }
      used.delete(i);
    }
    return false;
  };
  return search(0, new Set());
}

/** Scalars by value and type (1 is 1.0, but true is no 1), objects and arrays deeply. */
function equal(/** @type {any} */ a, /** @type {any} */ b) {
  if (a === b) return true;
  if (Array.isArray(a)) return Array.isArray(b) && a.length === b.length && a.every((item, i) => equal(item, b[i]));
  if (isObject(a) && isObject(b)) {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((key) => key in b && equal(a[key], b[key]));
  }
  return false;
}

/** @param {number} ms */
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Play one scenario against a target; throws ConformanceFailure (or ScenarioError) on the first
 * step that fails.
 * @param {any} scenario  as loadScenarios gives it
 * @param {any} target  see the module's doc
 * @param {{timeout?: number, settle?: number, validate?: (message: any) => string | null,
 *   validateSend?: (message: any) => string | null}} [options]  `timeout`: how long an `expect`
 *   waits, ms; `settle`: the quiet time before the `never`s are checked, ms; `validate`: the
 *   schema check of every received message, `validateSend` of every sent one (a send that fails
 *   is a ScenarioError); each returns an error text or null
 */
export async function runScenario(scenario, target, { timeout = 2000, settle = 50, validate, validateSend } = {}) {
  const fixture = scenario.fixture || {};
  const seatDefs = fixture.seats || {};
  if ("all" in seatDefs) throw new ScenarioError("the seat ref all is reserved");
  const refs = new Refs();
  const users = await target.users(seatDefs);
  for (const ref of Object.keys(seatDefs)) refs.define(ref, users[ref] ?? null, true);
  /** @type {Map<string, {messages: any[], cursor: number, closed: number | null}>} */
  const inboxes = new Map();
  const connected = Object.keys(seatDefs).filter((ref) => seatDefs[ref].connect !== false);
  for (const ref of connected) inboxes.set(ref, { messages: [], cursor: 0, closed: null });
  /** @type {string[]} */
  const invalid = [];
  let lastArrival = Date.now();
  const inbox = (/** @type {string} */ seat) => {
    const box = inboxes.get(seat);
    if (!box) throw new ScenarioError(`the target reported seat ${seat}, which is not connected`);
    return box;
  };
  const deliver = (/** @type {string} */ seat, /** @type {any} */ message) => {
    const copy = structuredClone(message);
    inbox(seat).messages.push(copy);
    lastArrival = Date.now();
    const error = validate?.(copy);
    if (error) invalid.push(`${seat} received a message that fails the schema (${error}): ${JSON.stringify(copy)}`);
  };
  const close = (/** @type {string} */ seat, /** @type {number} */ code) => {
    inbox(seat).closed = code;
    lastArrival = Date.now();
  };
  const objects = (fixture.objects || []).map((/** @type {any} */ object) => {
    const { ref, ...fields } = object;
    if (typeof ref !== "string") throw new ScenarioError("every fixture object needs a ref");
    return { ref, ...refs.resolve(fields) };
  });
  const seats = Object.fromEntries(
    Object.entries(seatDefs).map(([ref, seat]) => [ref, { role: "player", connect: true, protocol: scenario.protocol, ...seat, user_id: refs.get(ref) }]),
  );
  // A document's owner is a seat ref, resolved here. Its parent is a document ref and its access
  // is keyed by seat refs: the target resolves those, as it does the combat's token refs. Its data
  // is taken as given, refs and all (FORMAT.md).
  const documents = (fixture.documents || []).map((/** @type {any} */ document) => {
    const { ref, owner, ...fields } = document;
    if (typeof ref !== "string") throw new ScenarioError("every fixture document needs a ref");
    return { ref, ...fields, ...(owner === undefined ? {} : { owner: refs.resolve(owner) }) };
  });
  const ids = await target.open(
    { table: fixture.table || {}, seats, policies: fixture.policies || [], objects, system: fixture.system ?? null, documents, combat: fixture.combat ?? null, messages: fixture.messages || [] },
    { deliver, close },
  );
  // `all`: the seats still at the table once everyone connected (not the ones closed meanwhile).
  const all = connected.filter((seat) => inbox(seat).closed === null);
  for (const item of [...objects, ...documents]) refs.define(item.ref, ids[item.ref], true);

  /** @param {any} to */
  const recipients = (to) => {
    const list = to === "all" ? all : Array.isArray(to) ? to : [to];
    for (const seat of list) if (!inboxes.has(seat)) throw new ScenarioError(`step names seat ${seat}, which is not connected`);
    return list;
  };
  /** Where each seat's inbox stood at the last send: the start of a `never`'s window. */
  let sentAt = new Map(connected.map((seat) => [seat, 0]));
  /** @type {{seats: string[], message: any, from: Map<string, number>, step: number, refs: Refs}[]} */
  const nevers = [];
  const fail = (/** @type {number} */ step, /** @type {string} */ text) => {
    throw new ConformanceFailure(`${scenario.file}, step ${step + 1}: ${text}`);
  };

  try {
    for (const [index, step] of (scenario.steps || []).entries()) {
      const keys = Object.keys(step);
      if (keys.length !== 1) throw new ScenarioError(`step ${index + 1} must have exactly one key`);
      const [kind] = keys;
      const body = step[kind];
      if (kind === "send") {
        const from = inboxes.get(body.from);
        if (!from || from.closed !== null) throw new ScenarioError(`step ${index + 1} sends from ${body.from}, which is not at the table`);
        const message = refs.resolve(body.message);
        const error = validateSend?.(message);
        if (error) throw new ScenarioError(`step ${index + 1} sends a message that fails the schema (${error}): ${JSON.stringify(message)}`);
        sentAt = new Map([...inboxes].map(([seat, box]) => [seat, box.messages.length]));
        await target.send(body.from, message);
      } else if (kind === "expect") {
        // Refs are resolved as the message matches (a pattern may bind and use a name); bindings
        // of fixture refs are refused up front.
        checkRefs(body.message, refs, false);
        for (const seat of recipients(body.to)) {
          const box = inbox(seat);
          const deadline = Date.now() + timeout;
          for (;;) {
            const found = box.messages.findIndex((message, i) => {
              if (i < box.cursor) return false;
              const bound = new Map();
              if (!matches(body.message, message, refs, bound)) return false;
              for (const [name, value] of bound) if (!refs.values.has(name)) refs.define(name, value);
              return true;
            });
            if (found >= 0) {
              box.cursor = found + 1;
              break;
            }
            if (Date.now() > deadline) {
              const seen = box.messages.slice(box.cursor).map((message) => JSON.stringify(message));
              fail(index, `${seat} received no message matching ${JSON.stringify(body.message)}; after its last match it got:\n  ${seen.join("\n  ") || "(nothing)"}`);
            }
            await sleep(5);
          }
        }
      } else if (kind === "never") {
        const seats = recipients(body.to);
        const snapshot = refs.snapshot();
        checkRefs(body.message, snapshot);
        nevers.push({ seats, message: body.message, from: sentAt, step: index, refs: snapshot });
      } else if (kind === "expectClose") {
        for (const seat of recipients(body.to)) {
          const box = inbox(seat);
          const deadline = Date.now() + timeout;
          while (box.closed === null && Date.now() <= deadline) await sleep(5);
          if (box.closed !== body.code) fail(index, `${seat}'s socket was ${box.closed === null ? "not closed" : `closed with ${box.closed}`}, expected ${body.code}`);
        }
      } else {
        throw new ScenarioError(`step ${index + 1} has the unknown kind ${kind}`);
      }
    }
    // Settling: no message for `settle` ms, then the nevers.
    while (Date.now() - lastArrival < settle) await sleep(settle);
    for (const never of nevers) {
      for (const seat of never.seats) {
        const messages = inbox(seat).messages.slice(never.from.get(seat) ?? 0);
        const hit = messages.find((message) => matches(never.message, message, never.refs));
        if (hit) fail(never.step, `${seat} received ${JSON.stringify(hit)}, which matches the never ${JSON.stringify(never.message)}`);
      }
    }
    if (invalid.length) throw new ConformanceFailure(`${scenario.file}: ${invalid.join("\n")}`);
  } finally {
    await target.shut?.();
  }
}

/**
 * The schema check of sent messages for runScenario: `protocol/v<version>/client-message.json`.
 * @param {{version?: number}} [options]
 */
export function clientMessageValidator({ version = PROTOCOL_VERSION } = {}) {
  return messageValidator("client-message.json", { version });
}

/**
 * The schema check of received messages for runScenario: `protocol/v<version>/server-message.json`
 * with ajv (a dev dependency of this package). `ignore` drops errors a target knows it has (ajv
 * error objects); when only `if`/`then` errors are left, they followed from the dropped ones.
 * @param {{version?: number, ignore?: (error: import("ajv").ErrorObject) => boolean}} [options]
 */
export function serverMessageValidator({ version = PROTOCOL_VERSION, ignore } = {}) {
  return messageValidator("server-message.json", { version, ignore });
}

/**
 * @param {string} schema  a dispatcher of `protocol/v<version>/`
 * @param {{version: number, ignore?: (error: import("ajv").ErrorObject) => boolean}} options
 * @returns {Promise<(message: any) => string | null>}
 */
async function messageValidator(schema, { version, ignore }) {
  const [{ default: Ajv2020 }, { default: addFormats }, { BASE_URI, loadSchemas }] = await Promise.all([
    import("ajv/dist/2020.js"),
    import("ajv-formats"),
    import("./index.js"),
  ]);
  const ajv = new Ajv2020({ allErrors: true, strict: true, strictTypes: false, strictRequired: false });
  addFormats(ajv);
  ajv.addKeyword({ keyword: "x-taflor-open", schemaType: "string" });
  for (const schema of loadSchemas().values()) ajv.addSchema(schema);
  const check = ajv.getSchema(`${BASE_URI}protocol/v${version}/${schema}`);
  if (!check) throw new Error(`no ${schema} for protocol ${version}`);
  return (message) => {
    if (check(message)) return null;
    let errors = check.errors || [];
    if (ignore) {
      errors = errors.filter((error) => !ignore(error));
      if (errors.every((error) => error.keyword === "if")) return null;
    }
    return ajv.errorsText(errors);
  };
}

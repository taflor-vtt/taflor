// The JS conformance runner (conformance.js): the matcher of conformance/FORMAT.md and the steps,
// against a scripted target. Run: npm test (in protocol/).
import { test } from "node:test";
import assert from "node:assert/strict";

import { ConformanceFailure, Refs, ScenarioError, clientMessageValidator, loadScenarios, matches, runScenario, serverMessageValidator } from "../conformance.js";

const refs = (values = {}) => {
  const out = new Refs();
  for (const [name, value] of Object.entries(values)) out.define(name, value);
  return out;
};

test("objects match partially, arrays element by element with the same length", () => {
  const r = refs();
  assert.ok(matches({ a: 1 }, { a: 1, b: 2 }, r));
  assert.ok(!matches({ a: 1, c: 3 }, { a: 1, b: 2 }, r));
  assert.ok(matches({ a: { b: [1, 2] } }, { a: { b: [1, 2], c: 0 } }, r));
  assert.ok(!matches([1, 2], [1, 2, 3], r));
  assert.ok(!matches([{ a: 1 }], [{ a: 2 }], r));
  assert.ok(matches(1, 1.0, r));
  assert.ok(!matches("1", 1, r));
  assert.ok(!matches({ a: 1 }, [1], r));
  assert.ok(matches(null, null, r));
  assert.ok(!matches(true, 1, r));
  assert.ok(!matches(0, false, r));
  assert.ok(matches({ on: false }, { on: false }, r));
});

test("@ patterns: refs, any, absent, literal @", () => {
  const r = refs({ alice: 2, mira: "id-1" });
  assert.ok(matches({ by: "@alice", id: "@mira" }, { by: 2, id: "id-1" }, r));
  assert.ok(!matches({ by: "@alice" }, { by: 3 }, r));
  assert.ok(matches({ total: "@*" }, { total: 0 }, r));
  assert.ok(matches({ total: "@*" }, { total: null }, r));
  assert.ok(!matches({ total: "@*" }, {}, r));
  assert.ok(matches({ request: "@absent" }, { type: "x" }, r));
  assert.ok(!matches({ request: "@absent" }, { request: "r1" }, r));
  assert.ok(matches({ name: "@@home" }, { name: "@home" }, r));
  assert.throws(() => matches({ id: "@nobody" }, { id: 1 }, r), ScenarioError);
});

test("@=name binds the first value and later patterns use it", () => {
  const r = refs();
  const bound = new Map();
  assert.ok(matches({ id: "@=clue" }, { id: "abc" }, r, bound));
  assert.equal(bound.get("clue"), "abc");
  assert.ok(matches({ id: "@=clue", other: "@clue" }, { id: "x", other: "x" }, r));
  assert.ok(!matches({ id: "@=clue" }, {}, r));
  // Once bound, @=name compares like @name.
  assert.ok(!matches({ id: "@=clue" }, { id: "y" }, refs({ clue: "x" })));
  assert.ok(matches({ id: "@=clue" }, { id: "x" }, refs({ clue: "x" })));
});

test("@contains needs a different element per pattern, @excludes none", () => {
  const r = refs({ trap: "t" });
  const objects = [{ id: "m" }, { id: "t", hidden: true }];
  assert.ok(matches({ "@contains": [{ id: "t", hidden: true }, { id: "m" }] }, objects, r));
  assert.ok(!matches({ "@contains": [{ id: "m" }, { id: "m" }] }, objects, r));
  assert.ok(matches({ "@contains": [{ id: "m" }], "@excludes": [{ id: "x" }] }, objects, r));
  assert.ok(!matches({ "@excludes": [{ id: "@trap" }] }, objects, r));
  assert.ok(!matches({ "@contains": [] }, "no array", r));
  assert.throws(() => matches({ "@has": [] }, [], r), ScenarioError);
});

/**
 * A target that answers each send with what `script(seat, message, deliver)` delivers.
 * @param {(seat: string, message: any, io: {deliver: Function, close: Function}) => void} script
 */
function scripted(script, { state = true } = {}) {
  let io;
  return {
    users: (seats) => Object.fromEntries(Object.keys(seats).map((ref, i) => [ref, i + 1])),
    open: ({ seats, objects }, callbacks) => {
      io = callbacks;
      for (const [ref, seat] of Object.entries(seats)) {
        if (!seat.connect) continue;
        if (seat.role === "denied") io.close(ref, 4403);
        else if (state) io.deliver(ref, { type: "state", me: { user_id: seat.user_id } });
      }
      return Object.fromEntries(objects.map((object, i) => [object.ref, `o${i}`]));
    },
    send: (seat, message) => script(seat, message, io),
  };
}

const scenario = (steps, seats = { gm: { role: "gm" }, alice: { role: "player" } }) => ({
  file: "test.yaml",
  protocol: 3,
  fixture: { seats, objects: [{ ref: "mira", kind: "token", controlled_by: ["@alice"] }] },
  steps,
});
const options = { timeout: 50, settle: 10 };
const echoToAll = (_seat, message, { deliver }) => {
  deliver("gm", { type: "object.upserted", object: { id: message.id, ...message.patch } });
  deliver("alice", { type: "object.upserted", object: { id: message.id, ...message.patch } });
};

test("a scenario passes when every seat gets what it expects, in its order", async () => {
  await runScenario(
    scenario([
      { expect: { to: "all", message: { type: "state" } } },
      { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 1 } } } },
      { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 2 } } } },
      { expect: { to: "gm", message: { type: "object.upserted", object: { id: "@mira", x: 1 } } } },
      { expect: { to: "gm", message: { type: "object.upserted", object: { id: "@mira", x: 2 } } } },
      { expect: { to: ["alice"], message: { type: "object.upserted", object: { x: 2 } } } },
    ]),
    scripted(echoToAll),
    options,
  );
});

test("an expect fails when the seat's messages come in another order or not at all", async () => {
  const steps = [
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 1 } } } },
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 2 } } } },
    { expect: { to: "gm", message: { type: "object.upserted", object: { x: 2 } } } },
    { expect: { to: "gm", message: { type: "object.upserted", object: { x: 1 } } } },
  ];
  await assert.rejects(runScenario(scenario(steps), scripted(echoToAll), options), ConformanceFailure);
  const missing = [{ expect: { to: "alice", message: { type: "error" } } }];
  await assert.rejects(runScenario(scenario(missing), scripted(echoToAll), options), /alice received no message matching/);
});

test("a never covers the messages from the last send on, and after the step too", async () => {
  const steps = [
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 1 } } } },
    { never: { to: "gm", message: { type: "object.upserted", object: { x: 2 } } } },
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 2 } } } },
  ];
  await assert.rejects(runScenario(scenario(steps), scripted(echoToAll), options), /matches the never/);
  // What came before the last send is outside its window.
  const earlier = [
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 2 } } } },
    { send: { from: "alice", message: { type: "object.update", id: "@mira", patch: { x: 1 } } } },
    { never: { to: "gm", message: { type: "object.upserted", object: { x: 2 } } } },
  ];
  await runScenario(scenario(earlier), scripted(echoToAll), options);
});

test("expectClose waits for the code; bound values reach later steps", async () => {
  const target = scripted((seat, message, { deliver, close }) => {
    if (message.type === "object.create") deliver(seat, { type: "object.created", request: message.request, id: "new-1" });
    else if (message.type === "object.delete") {
      deliver(seat, { type: "object.deleted", id: message.id });
      close(seat, 4403);
    }
  });
  await runScenario(
    scenario([
      { send: { from: "gm", message: { type: "object.create", request: "c1", kind: "note" } } },
      { expect: { to: "gm", message: { type: "object.created", request: "c1", id: "@=clue" } } },
      { send: { from: "gm", message: { type: "object.delete", id: "@clue" } } },
      { expect: { to: "gm", message: { type: "object.deleted", id: "@clue" } } },
      { expectClose: { to: "gm", code: 4403 } },
    ]),
    target,
    options,
  );
  await assert.rejects(runScenario(scenario([{ expectClose: { to: "gm", code: 4426 } }]), target, options), /not closed/);
});

test("a never resolves its refs with the values bound before it", async () => {
  const target = scripted((seat, message, { deliver }) => {
    if (message.type === "object.create") {
      deliver(seat, { type: "object.created", request: message.request, id: "new-1" });
      deliver("alice", { type: "object.upserted", object: { id: "new-1" } });
    }
  });
  const create = { send: { from: "gm", message: { type: "object.create", request: "c1", kind: "note" } } };
  const bind = { expect: { to: "gm", message: { type: "object.created", id: "@=clue" } } };
  const never = { never: { to: "alice", message: { type: "object.upserted", object: { id: "@clue" } } } };
  // Bound after the never: a scenario error, not a match against the later value.
  await assert.rejects(runScenario(scenario([create, never, bind]), target, options), ScenarioError);
  await assert.rejects(runScenario(scenario([create, bind, never]), target, options), /matches the never/);
});

test("to: all is the seats still open once everyone connected; a closed one is named", async () => {
  const seats = { gm: { role: "gm" }, alice: { role: "player" }, eve: { role: "denied" } };
  await runScenario(scenario([{ expect: { to: "all", message: { type: "state" } } }, { expectClose: { to: "eve", code: 4403 } }], seats), scripted(() => {}), options);
  await assert.rejects(runScenario(scenario([{ send: { from: "eve", message: { type: "ping", x: 0, y: 0 } } }], seats), scripted(() => {}), options), ScenarioError);
});

test("scenario errors: undefined refs, unknown steps, seats that are not connected", async () => {
  const target = scripted(() => {});
  await assert.rejects(runScenario(scenario([{ send: { from: "gm", message: { type: "x", id: "@nobody" } } }]), target, options), ScenarioError);
  await assert.rejects(runScenario(scenario([{ wait: 1 }]), target, options), ScenarioError);
  const offline = { gm: { role: "gm" }, alice: { role: "player", connect: false } };
  await assert.rejects(runScenario(scenario([{ expect: { to: "alice", message: {} } }], offline), target, options), ScenarioError);
});

test("a binding must not reuse a seat or object ref", async () => {
  const fixture = new Refs();
  fixture.define("alice", 2, true);
  assert.throws(() => matches({ by: "@=alice" }, { by: 2 }, fixture), /must not reuse a seat or object ref: @=alice/);
  // Up front, whether a message ever comes: in an expect and in a never, for seats and objects.
  const target = scripted(() => {});
  for (const step of [{ expect: { to: "gm", message: { by: "@=alice" } } }, { never: { to: "gm", message: { id: "@=mira" } } }]) {
    await assert.rejects(runScenario(scenario([step]), target, options), (error) => error instanceof ScenarioError && /must not reuse/.test(error.message));
  }
});

test("received messages are checked against the server-message schema", async () => {
  const validate = await serverMessageValidator();
  const id = "5a0e8f61-3c2b-4d7e-9f10-2b3c4d5e6f70";
  assert.equal(validate({ type: "object.deleted", id }), null);
  assert.ok(validate({ type: "object.deleted" }));
  const target = scripted((seat, _message, { deliver }) => deliver(seat, { type: "object.deleted" }), { state: false });
  await assert.rejects(
    runScenario(scenario([{ send: { from: "gm", message: { type: "object.delete", id: "@mira" } } }]), target, { ...options, validate }),
    /fails the schema/,
  );
  const lenient = await serverMessageValidator({ ignore: (error) => error.params?.missingProperty === "id" });
  assert.equal(lenient({ type: "object.deleted" }), null);
  const validateSend = await clientMessageValidator();
  assert.equal(validateSend({ type: "object.delete", id }), null);
  await assert.rejects(
    runScenario(scenario([{ send: { from: "gm", message: { type: "object.delete" } } }]), scripted(() => {}), { ...options, validateSend }),
    ScenarioError,
  );
});

test("loadScenarios reads every scenario with its file and name", async () => {
  const scenarios = await loadScenarios();
  assert.ok(scenarios.length > 0);
  for (const each of scenarios) {
    assert.equal(each.scenario, each.name);
    assert.equal(each.file, `v3/${each.capability}/${each.name}.yaml`);
  }
});

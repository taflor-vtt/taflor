// loadtrace.mjs (tools/perf, the analysis of perf.mjs's loadtrace phase): fixture traces, so a change
// to the trace format or the attribution needs no browser to check.
import assert from "node:assert/strict";
import { test } from "node:test";

import { decodeMappings, shortFrame, summariseLoadTrace } from "../../tools/perf/loadtrace.mjs";

const PAGE = "http://127.0.0.2:8000/table/1/";
const PID = 7;
const MAIN = 1;
const WORKER = 2;
const STATIC = "http://127.0.0.2:8000/static/table";

/** A profile node: id, parent, function, URL. */
const node = (id, parent, functionName, url = "") => ({ id, parent, callFrame: { functionName, url, lineNumber: 0, columnNumber: 0 } });

/**
 * A trace: navigation at 1 ms, the main thread's events, and CPU profiles as `{id, tid, nodes,
 * samples}` with one sample per ms from navigation start.
 */
function trace({ complete = [], profiles = [] } = {}) {
  return [
    { ph: "M", name: "thread_name", pid: PID, tid: MAIN, args: { name: "CrRendererMain" } },
    { ph: "M", name: "thread_name", pid: PID, tid: WORKER, args: { name: "DedicatedWorker thread" } },
    { ph: "I", name: "navigationStart", pid: PID, tid: MAIN, ts: 1000, args: { data: { documentLoaderURL: PAGE } } },
    ...complete.map(([name, ts, dur, tid = MAIN]) => ({ ph: "X", name, pid: PID, tid, ts: 1000 + ts * 1000, dur: dur * 1000 })),
    ...profiles.flatMap(({ id, tid, nodes, samples }) => [
      { name: "Profile", id, pid: PID, tid, ts: 1000, args: { data: { startTime: 1000 } } },
      { name: "ProfileChunk", id, pid: PID, tid, ts: 1001, args: { data: { cpuProfile: { nodes, samples }, timeDeltas: samples.map((_, i) => (i ? 1000 : 0)) } } },
    ]),
  ];
}

test("self time per event: children's time comes off, the window clips, other threads don't count", () => {
  const summary = summariseLoadTrace(
    trace({
      complete: [
        ["ParseHTML", 0, 4],
        ["v8.evaluateModule", 1, 2],
        ["Layout", 8, 4],
        ["RunMicrotasks", 0, 9, WORKER],
      ],
    }),
    PAGE,
    10,
  );
  assert.equal(summary.window, 10);
  assert.equal(summary.busy, 6);
  assert.deepEqual(summary.self, { ParseHTML: 2, "v8.evaluateModule": 2, Layout: 2 });
  assert.deepEqual(summary.groups, { html: 2, evaluate: 2, styleLayoutPaint: 2 });
});

test("the profile: sources, plugins' activate(), the loader; node ids count per profile, only the main thread's", () => {
  const main = [
    node(1, undefined, "(root)"),
    node(2, 1, "_activate", `${STATIC}/js/plugins/loader.js`),
    node(3, 2, "activate", `${STATIC}/plugins/token-frames/_bundle/main.js?v=1`),
    // The core's js/plugins/ is core, even called from a plugin.
    node(4, 3, "register", `${STATIC}/js/plugins/registry.js`),
    node(5, 1, "start", `${STATIC}/js/Table.js`),
    node(6, 1, "(program)"),
    node(7, 1, "activate", `${STATIC}/plugins/dice/main.js`),
  ];
  // The same node ids in a worker's profile must not mix with the main thread's.
  const worker = [node(1, undefined, "(root)"), node(4, 1, "busy", `${STATIC}/js/worker.js`)];
  const summary = summariseLoadTrace(
    trace({
      profiles: [
        { id: "0x1", tid: MAIN, nodes: main, samples: [4, 4, 3, 2, 5, 5, 6, 7, 7, 7] },
        { id: "0x2", tid: WORKER, nodes: worker, samples: [4, 4, 4, 4, 4, 4, 4, 4, 4, 4] },
      ],
    }),
    PAGE,
    9,
  );
  // A sample lasts until the next one: the last in the window (at 9 ms) adds nothing.
  assert.deepEqual(summary.cpu, { sampled: 9, core: 4, plugins: 3, loader: 1, "(program)": 1, underActivate: 5, underLoader: 4, profiles: 1 });
  assert.deepEqual(summary.activateByPlugin, { "token-frames": 3, dice: 2 });
});

test("per function, per file, per plugin, and where the core entered plugin code", () => {
  const nodes = [
    node(1, undefined, "(root)"),
    node(2, 1, "start", `${STATIC}/js/Table.js`),
    node(3, 2, "renderContent", `${STATIC}/js/objects/TokenObject.js`),
    node(4, 3, "build", `${STATIC}/plugins/token-frames/_bundle/main.js?v=1`),
    // Core code the plugin calls, and plugin code that calls back: the outermost plugin frame counts.
    node(5, 4, "ring", `${STATIC}/js/api/frames.js`),
    node(6, 5, "helper", `${STATIC}/plugins/token-frames/_bundle/main.js?v=1`),
    // A module's top level, run by the browser.
    node(7, 1, "", `${STATIC}/plugins/dice/main.js`),
  ];
  // A bundle's frames resolve to their source module (here: line 100 of the bundle is frames.js:20).
  const resolve = (frame) => (frame.url.includes("/_bundle/") ? { file: "plugins/token-frames/frames.js", line: frame.lineNumber - 80 } : shortFrame(frame));
  nodes[3].callFrame.lineNumber = 100;
  nodes[5].callFrame.lineNumber = 120;
  const summary = summariseLoadTrace(trace({ profiles: [{ id: "0x1", tid: MAIN, nodes, samples: [6, 5, 4, 4, 7, 7] }] }), PAGE, 5, resolve);
  assert.deepEqual(summary.functions, {
    "plugins/token-frames/frames.js:build:20": 2,
    "plugins/dice/main.js:(anonymous):1": 1,
    "plugins/token-frames/frames.js:helper:40": 1,
    "js/api/frames.js:ring:1": 1,
  });
  assert.deepEqual(summary.files, { "plugins/token-frames/frames.js": 3, "plugins/dice/main.js": 1, "js/api/frames.js": 1 });
  assert.deepEqual(summary.leafByPlugin, { "token-frames": 3, dice: 1 });
  assert.deepEqual(summary.entries, {
    "plugins/token-frames/frames.js:build:20 <- js/objects/TokenObject.js:renderContent:1": 4,
    "plugins/dice/main.js:(anonymous):1 <- (top)": 1,
  });
});

test("source maps: VLQ mappings per generated line, files below /static/table/", () => {
  // Line 0: column 0 from source 0 line 0. Line 1: columns 0 and 4 from line 1. Line 2: none.
  // Line 3: column 0 from source 1, line 2.
  assert.deepEqual(decodeMappings("AAAA;AACA,IAAI;;ACCA"), [[[0, 0, 0]], [[0, 0, 1], [4, 0, 1]], [], [[0, 1, 2]]]);
  // Negative deltas and values over 15 (continuation digits).
  assert.deepEqual(decodeMappings("AAgBA,EAFA"), [[[0, 0, 16], [2, 0, 14]]]);
  assert.deepEqual(shortFrame({ url: "http://127.0.0.2:8000/static/table/plugins/x/_bundle/main.js?v=1", lineNumber: 4 }), { file: "plugins/x/_bundle/main.js", line: 5 });
  assert.deepEqual(shortFrame({ url: "not a url", lineNumber: 0 }), { file: "not a url", line: 1 });
});

test("a trace without the page's navigation says so", () => {
  assert.deepEqual(summariseLoadTrace(trace(), "http://127.0.0.1:1/other/", 10), { error: "no navigationStart for the page" });
});

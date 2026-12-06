// The analysis of perf.mjs's loadtrace phase: one cold load's Chrome trace (timeline events and the
// V8 CPU profile) summarised as self time per trace event, per source, per plugin, per JS function
// and per call site into plugin code, with bundle frames resolved through the bundles' source
// maps. No browser here, so tests/js/test_perf_loadtrace.mjs can feed it fixture traces.

/** A profile frame's file below /static/table/ (or its URL) and 1-based line, as served. */
export function shortFrame(frame) {
  let file = frame.url;
  try {
    const { pathname } = new URL(frame.url);
    file = pathname.replace(/^.*?\/static\/table\//, "");
  } catch {}
  return { file, line: frame.lineNumber + 1 };
}

const BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

/** A source map's mappings: per generated line, [column, source index, source line] sorted by column. */
export function decodeMappings(mappings) {
  const lines = [];
  let source = 0;
  let sourceLine = 0;
  let sourceColumn = 0;
  for (const text of mappings.split(";")) {
    const segments = [];
    let column = 0;
    for (const segment of text.split(",")) {
      if (!segment) continue;
      const values = [];
      let shift = 0;
      let value = 0;
      for (const char of segment) {
        const digit = BASE64.indexOf(char);
        value += (digit & 31) << shift;
        if (digit & 32) shift += 5;
        else {
          values.push(value & 1 ? -(value >>> 1) : value >>> 1);
          value = 0;
          shift = 0;
        }
      }
      column += values[0];
      if (values.length >= 4) {
        source += values[1];
        sourceLine += values[2];
        sourceColumn += values[3];
        segments.push([column, source, sourceLine]);
      }
    }
    lines.push(segments);
  }
  return lines;
}

/**
 * One load's trace: the main thread of the page's renderer between navigation start and the first
 * rendered state (`ready`, ms after navigation start). Self time per event name (nested complete
 * events, each event's own time without its children's), the CPU profile's samples in the window by
 * the source of the leaf frame and by what is on the stack, and the window itself.
 */
export function summariseLoadTrace(events, url, ready, resolve = shortFrame) {
  const threads = new Map();
  for (const event of events) {
    if (event.ph === "M" && event.name === "thread_name") threads.set(`${event.pid}:${event.tid}`, event.args.name);
  }
  const start = events.find((event) => event.name === "navigationStart" && (event.args?.data?.documentLoaderURL ?? "").startsWith(url));
  if (!start) return { error: "no navigationStart for the page" };
  const pid = start.pid;
  const main = [...threads].find(([key, name]) => key.startsWith(`${pid}:`) && name === "CrRendererMain")?.[0];
  const from = start.ts;
  const to = from + ready * 1000;
  // Self time per name on the main thread, clipped to the window.
  const complete = events
    .filter((event) => `${event.pid}:${event.tid}` === main && event.ph === "X" && event.dur && event.ts < to && event.ts + event.dur > from)
    .sort((a, b) => a.ts - b.ts || b.dur - a.dur);
  const self = {};
  const stack = [];
  const clip = (a, b) => Math.max(0, Math.min(b, to) - Math.max(a, from));
  let busy = 0;
  for (const event of complete) {
    while (stack.length && stack.at(-1).end <= event.ts) stack.pop();
    const own = clip(event.ts, event.ts + event.dur);
    if (stack.length) self[stack.at(-1).name] = (self[stack.at(-1).name] ?? 0) - own;
    else busy += own;
    self[event.name] = (self[event.name] ?? 0) + own;
    stack.push({ name: event.name, end: event.ts + event.dur });
  }
  // The CPU profiles of the renderer, one per profiled thread (the trace event's id): nodes and
  // samples come in chunks, node ids count per profile. The main thread's, where it says which.
  const profiles = new Map();
  for (const event of events.filter((e) => e.pid === pid && (e.name === "Profile" || e.name === "ProfileChunk")).sort((a, b) => a.ts - b.ts)) {
    const profile = profiles.get(event.id) ?? { tid: null, at: null, nodes: new Map(), samples: [] };
    profiles.set(event.id, profile);
    const data = event.args?.data ?? {};
    if (event.name === "Profile") {
      profile.tid = event.tid;
      profile.at = data.startTime ?? profile.at;
    }
    for (const node of data.cpuProfile?.nodes ?? []) profile.nodes.set(node.id, node);
    const ids = data.cpuProfile?.samples ?? [];
    const deltas = data.timeDeltas ?? [];
    for (let i = 0; i < ids.length; i++) {
      profile.at = (profile.at ?? event.ts) + (deltas[i] ?? 0);
      profile.samples.push([profile.at, ids[i]]);
    }
  }
  const onMain = [...profiles.values()].filter((profile) => `${pid}:${profile.tid}` === main);
  const used = onMain.length ? onMain : [...profiles.values()];
  /** A plugin's file: /static/table/plugins/<id>/…, not the core's js/plugins/. */
  const PLUGIN_URL = /\/table\/plugins\/([^/]+)\//;
  const LOADER_URL = "/js/plugins/loader.js";
  const source = (frame) => {
    const name = frame.functionName;
    if (["(idle)", "(program)", "(garbage collector)", "(root)"].includes(name)) return name;
    const where = frame.url ?? "";
    if (!where) return "(native)";
    if (where.includes(LOADER_URL)) return "loader";
    if (PLUGIN_URL.test(where)) return "plugins";
    if (where.includes("/vendor/")) return "vendor";
    return "core";
  };
  const bySource = {};
  /** A JS frame's key, file:function:line (sources through the bundles' maps). */
  const keys = new Map();
  const keyOf = (node) => {
    if (!keys.has(node)) {
      const { file, line } = resolve(node.callFrame);
      keys.set(node, `${file}:${node.callFrame.functionName || "(anonymous)"}:${line}`);
    }
    return keys.get(node);
  };
  /** Self time per JS function and per JS file. */
  const byFunction = {};
  const byFile = {};
  /** Plugin code's self time per plugin. */
  const leafByPlugin = {};
  /**
   * Time with plugin code on the stack, by the outermost plugin frame (where the plugin was
   * entered) and the JS frame that entered it (the core's call site, or "(top)" for a module's
   * top level run by the browser).
   */
  const byEntry = {};
  /** Samples under each plugin's activate(), by plugin id (from the frame's URL). */
  const byPlugin = {};
  let inActivate = 0;
  let inLoader = 0;
  let sampled = 0;
  for (const { nodes, samples } of used) for (let i = 0; i < samples.length; i++) {
    const [time, id] = samples[i];
    if (time < from || time > to) continue;
    const next = samples[i + 1]?.[0] ?? time;
    const span = Math.min(next, to) - time;
    sampled += span;
    const leaf = nodes.get(id);
    if (!leaf) continue;
    const key = source(leaf.callFrame);
    bySource[key] = (bySource[key] ?? 0) + span;
    if (leaf.callFrame.url) {
      const name = keyOf(leaf);
      byFunction[name] = (byFunction[name] ?? 0) + span;
      const file = name.slice(0, name.indexOf(":"));
      byFile[file] = (byFile[file] ?? 0) + span;
      const leafPlugin = PLUGIN_URL.exec(leaf.callFrame.url)?.[1];
      if (leafPlugin) leafByPlugin[leafPlugin] = (leafByPlugin[leafPlugin] ?? 0) + span;
    }
    let entered = null;
    let caller = null;
    for (let node = leaf; node; node = nodes.get(node.parent)) {
      if (!node.callFrame.url) continue;
      if (PLUGIN_URL.test(node.callFrame.url)) {
        entered = node;
        caller = null;
      } else if (entered && !caller) caller = node;
    }
    if (entered) {
      const entry = `${keyOf(entered)} <- ${caller ? keyOf(caller) : "(top)"}`;
      byEntry[entry] = (byEntry[entry] ?? 0) + span;
    }
    let activate = false;
    let loader = false;
    for (let node = leaf; node; node = nodes.get(node.parent)) {
      const frame = node.callFrame;
      const plugin = PLUGIN_URL.exec(frame.url ?? "")?.[1];
      if (!activate && frame.functionName === "activate" && plugin) {
        activate = true;
        byPlugin[plugin] = (byPlugin[plugin] ?? 0) + span;
      }
      if ((frame.url ?? "").includes(LOADER_URL)) loader = true;
    }
    if (activate) inActivate += span;
    if (loader) inLoader += span;
  }
  const ms = (value) => Math.round(value / 10) / 100;
  /** The largest `count` of a tally, in ms. */
  const top = (tally, count) =>
    Object.fromEntries(Object.entries(tally).filter(([, value]) => value > 0).sort((a, b) => b[1] - a[1]).slice(0, count).map(([name, value]) => [name, ms(value)]));
  // The trace events' self time in groups (names as Chrome 158 writes them).
  const GROUPS = [
    ["html", /^(ParseHTML|HTMLDocumentParser::|DecodedDataDocumentParser::)/],
    ["compile", /^(V8\.(Parse|Compile|OffThreadFinalization|FinalizeBaseline|Maglev|Turbofan|PreParse)|v8\.compile|FlushInstructionCache|V8\.CompileIgnition)/],
    ["moduleFetchLink", /^(DocumentModuleScriptFetcher|ModuleTreeLinker|ModuleScriptLoader|v8\.instantiateModule|ModuleMap)/],
    ["evaluate", /^(v8\.evaluateModule|FunctionCall|EvaluateScript|RunMicrotasks|v8\.run|V8\.Execute|TimerFire|FireAnimationFrame|EventDispatch|BlinkScheduler_PerformMicrotaskCheckpoint)/],
    ["styleLayoutPaint", /^(Layout|UpdateLayoutTree|ParseAuthorStyleSheet|Paint|PrePaint|Layerize|Commit|UpdateLayer|HitTest|ScheduleStyleRecalculation)/],
    ["gc", /(GC|MinorGC|MajorGC)/],
  ];
  const groups = {};
  for (const [name, value] of Object.entries(self)) {
    const group = GROUPS.find(([, pattern]) => pattern.test(name))?.[0] ?? "other";
    groups[group] = (groups[group] ?? 0) + value;
  }
  const topSelf = Object.entries(self).filter(([, value]) => value > 200).sort((a, b) => b[1] - a[1]).slice(0, 40);
  return {
    window: ms(to - from),
    busy: ms(busy),
    groups: Object.fromEntries(Object.entries(groups).map(([key, value]) => [key, ms(value)])),
    self: Object.fromEntries(topSelf.map(([name, value]) => [name, ms(value)])),
    functions: top(byFunction, 400),
    files: top(byFile, Infinity),
    leafByPlugin: top(leafByPlugin, 40),
    entries: top(byEntry, 60),
    activateByPlugin: Object.fromEntries(Object.entries(byPlugin).sort((a, b) => b[1] - a[1]).map(([id, value]) => [id, ms(value)])),
    cpu: { sampled: ms(sampled), ...Object.fromEntries(Object.entries(bySource).map(([key, value]) => [key, ms(value)])), underActivate: ms(inActivate), underLoader: ms(inLoader), profiles: used.length },
  };
}

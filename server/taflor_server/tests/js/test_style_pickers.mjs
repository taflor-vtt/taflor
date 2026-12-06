// The ping, cursor and trail styles when their plugins register after the table arrived (the
// page's order: state first, then the plugins): the Appearance tab's tiles show the stored style
// once its plugin registers it, an unknown style draws as the default, and the stored name stays.
import assert from "node:assert/strict";
import test from "node:test";

const { Element } = await import("./dom.mjs");
const { LooksPanel } = await import("../../static/table/js/LooksPanel.js");
const { CursorSection } = await import("../../static/table/js/CursorSection.js");
const { PING_STYLES, pingElement, readPingStyle } = await import("../../static/table/js/Ping.js");
const { cursorElement, cursorTrail, readCursorStyle } = await import("../../static/table/js/cursorStyles.js");
const { readTrailStyle, setUserTrails, userTrail } = await import("../../static/table/js/userTrails.js");
const { startBundled } = await import("./bundled.mjs");
await import("../../static/table/js/objects/noteStyles.js");
await import("../../static/table/js/clothPatterns.js");
const PING_REGISTRIES = await import("../../static/table/js/plugins/registry.js");

/** Start a bundled plugin as the page does; returns what stops it again. @param {string} id */
async function start(id) {
  const [mounted] = await startBundled(id);
  return () => mounted.unmount();
}

/** @param {Map<string, {checked: boolean}>} inputs */
const checked = (inputs) => [...inputs].filter(([, input]) => input.checked).map(([id]) => id);

test("the Appearance tab ticks the stored ping style and trail once their plugins register them", async (t) => {
  const pings = [];
  const trails = [];
  const panel = new LooksPanel({
    prefs: { initial: { ping_style: "pings:bell", trail_style: "trails:petals" } },
    onPingStyle: (style) => pings.push(style),
    onTrailStyle: (style) => trails.push(style),
    notify() {},
  });
  panel.show();
  // Before the plugins: the core's styles; the stored ones show as the defaults (R-2) and stay.
  assert.deepEqual([...panel.pingInputs.keys()], ["ripple"]);
  assert.deepEqual(checked(panel.pingInputs), ["ripple"]);
  assert.deepEqual([...panel.trailInputs.keys()], ["none"]);
  assert.deepEqual(checked(panel.trailInputs), [], "the default trails:steps has no tile yet");
  assert.equal(panel.saved.ping_style, "pings:bell", "the stored id stays");
  assert.equal(panel.saved.trail_style, "trails:petals");

  t.after(await start("pings"));
  t.after(await start("trails"));
  t.after(await start("sea-pack"));
  assert.equal(panel.pingInputs.size, 18);
  assert.deepEqual([...panel.pingInputs.keys()].slice(-3), ["sea-pack:anchor", "sea-pack:cannonball", "sea-pack:spyglass"]);
  assert.deepEqual(checked(panel.pingInputs), ["pings:bell"]);
  assert.equal(panel.trailInputs.size, 12);
  assert.deepEqual(checked(panel.trailInputs), ["trails:petals"]);
  assert.equal(panel.trailSection.current.textContent, "Petals");
});

test("the cursor section ticks the stored style once its plugin registers it", async (t) => {
  const panel = new LooksPanel({ prefs: { initial: {} }, notify() {} });
  const section = new CursorSection({ looks: panel, userId: () => 1 });
  section.show({ token_frame: "classic", ping_style: "ripple", color: "", cursor_style: "cursors:lantern", trail_style: "trails:steps" });
  assert.deepEqual([...section.inputs.keys()], ["arrow"]);
  assert.deepEqual(checked(section.inputs), ["arrow"]);

  t.after(await start("cursors"));
  t.after(await start("sea-pack"));
  assert.equal(section.inputs.size, 18);
  assert.deepEqual(checked(section.inputs), ["cursors:lantern"]);
  assert.equal(section.previews.length, 18);
});

test("unknown styles draw as the defaults; known ones as themselves", async (t) => {
  assert.equal(readPingStyle("nonsense"), "ripple");
  assert.equal(readCursorStyle(42), "arrow");
  assert.equal(readTrailStyle("mud"), "trails:steps");
  assert.match(pingElement("nonsense", "#123456", false).className, /table-ping--ripple$/);
  assert.match(pingElement("pings:bell", "#123456", true).className, /table-ping--still$/, "reduced motion: the still ping");
  assert.match(cursorElement("cursors:lantern", "#123456").className, /table-cursor--arrow$/);
  setUserTrails({ 3: "trails:ghosts" });
  assert.equal(userTrail(3), "trails:steps", "until the trails register");

  t.after(await start("pings"));
  t.after(await start("cursors"));
  t.after(await start("trails"));
  // The class names the id with -- for : (cssId, D6), so the plugin's CSS needs no escapes.
  assert.match(pingElement("pings:bell", "#123456", false).className, /table-ping--pings--bell$/);
  assert.match(cursorElement("cursors:lantern", "#123456").className, /table-cursor--cursors--lantern$/);
  assert.equal(cursorTrail("cursors:wand"), "sparkle");
  assert.equal(cursorTrail("nonsense"), null);
  assert.equal(userTrail(3), "trails:ghosts");
});

test("a style is read by its id only: a bare sea id is nobody's, the plugin's id draws (N1)", async (t) => {
  t.after(await start("sea-pack"));
  assert.equal(readPingStyle("anchor"), "ripple");
  assert.equal(readPingStyle("sea-pack:anchor"), "sea-pack:anchor");
  assert.match(pingElement("sea-pack:cannonball", "#123456", false).className, /table-ping--sea-pack--cannonball$/);
  assert.equal(readCursorStyle("hook"), "arrow");
  assert.match(cursorElement("sea-pack:cutlass", "#123456").className, /table-cursor--sea-pack--cutlass$/);
  assert.equal(readTrailStyle("wake"), "trails:steps");
  assert.equal(readTrailStyle("sea-pack:wake"), "sea-pack:wake");
  setUserTrails({ 4: "sea-pack:wake" });
  assert.equal(userTrail(4), "sea-pack:wake");
});

test("a ping style whose markup fails draws as the ripple", (t) => {
  // The panels of the tests above draw its tile too.
  const warn = t.mock.method(console, "warn", () => {});
  PING_STYLES.register("broken", { label: "ping.style.broken", markup: () => { throw new Error("no"); } }, "test");
  t.after(() => PING_STYLES.dropOwner("test"));
  const before = warn.mock.callCount();
  const element = pingElement("broken", "#123456", false);
  assert.match(element.className, /table-ping--ripple$/);
  assert.equal(warn.mock.callCount(), before + 1);
});

test("the core's checks refuse defs that are not of their registry's shape", () => {
  const { registries } = PING_REGISTRIES;
  const refused = (/** @type {string} */ name, /** @type {any} */ def) =>
    assert.throws(() => registries.registry(name).register("odd", def, "test"), { name: "RegistryError" }, name);
  refused("pingStyles", { label: "Odd", markup: "<b>odd</b>" });
  refused("cursorStyles", { label: "Odd", svg: "<path/>", hotspot: ["1", 0] });
  refused("trails", { label: "Odd", spacing: 10, lifetime: 900, scatter: 0, html: "<b>" });
  refused("notePapers", { label: "Odd", size: "huge" });
  refused("noteFonts", { label: "Odd", family: "serif" });
  refused("noteInks", { label: "Odd", color: "red" });
  refused("clothPatterns", { label: "Odd", tile: "t.svg", size: [8], detail: 8 });
  for (const name of ["pingStyles", "cursorStyles", "trails", "notePapers", "noteFonts", "noteInks", "clothPatterns"]) {
    assert.equal(registries.registry(name).has("odd"), false, name);
  }
});

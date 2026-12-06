// The fog overlay's first drawing (objects/fogOverlay.js): a style's textures are built after the
// first frame, the plain fog stands in until then, and for players the unexplored map is opaque
// in every drawing. A small software canvas stands in for the browser's: it keeps premultiplied
// RGBA per pixel and composites solid fills and images as the overlay uses them.
import assert from "node:assert/strict";
import test from "node:test";

/** Callbacks of requestAnimationFrame and requestIdleCallback, run by `nextFrame` and `idle`. */
const frames = [];
const idles = [];
const nextFrame = () => frames.splice(0).forEach((callback) => callback(0));
const idle = () => idles.splice(0).forEach((callback) => callback({ didTimeout: false, timeRemaining: () => 50 }));
/** Lets promise callbacks run. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
/** Callbacks of the canvases' toBlob, run by `blobs`. */
const toBlobs = [];
/** Hands out the canvases' blobs, and lets what they start (the layers' images) finish. */
async function blobs() {
  while (toBlobs.length) {
    for (const callback of toBlobs.splice(0)) callback(new Blob(["png"]));
    await settle();
  }
}

/** "#000", "rgb(r, g, b)" or "rgba(r, g, b, a)" as premultiplied [r, g, b, a] in 0..1. */
function parseColour(text) {
  if (text === "#000") return [0, 0, 0, 1];
  const match = /^rgba?\(([\d.]+), ([\d.]+), ([\d.]+)(?:, ([\d.]+))?\)$/.exec(text);
  assert.ok(match, `a colour the fake canvas knows: ${text}`);
  const alpha = match[4] === undefined ? 1 : Number(match[4]);
  return [1, 2, 3].map((i) => (Number(match[i]) / 255) * alpha).concat(alpha);
}

class FakeContext {
  constructor(canvas) {
    this.canvas = canvas;
    this.fillStyle = "#000";
    this.globalAlpha = 1;
    this.globalCompositeOperation = "source-over";
    this._saved = [];
  }
  get pixels() {
    const { width, height } = this.canvas;
    if (!this._pixels || this._pixels.length !== width * height * 4) this._pixels = new Float64Array(width * height * 4);
    return this._pixels;
  }
  save() {
    this._saved.push([this.fillStyle, this.globalAlpha, this.globalCompositeOperation]);
  }
  restore() {
    [this.fillStyle, this.globalAlpha, this.globalCompositeOperation] = this._saved.pop();
  }
  clearRect() {
    this.pixels.fill(0);
  }
  /** One source pixel (premultiplied) onto pixel `i` by the composite operation. */
  _composite(i, source) {
    const d = this.pixels;
    const sa = source[3] * this.globalAlpha;
    const s = source.slice(0, 3).map((value) => value * this.globalAlpha);
    const da = d[i + 3];
    const op = this.globalCompositeOperation;
    for (let k = 0; k < 4; k++) {
      const sk = k === 3 ? sa : s[k];
      if (op === "source-over") d[i + k] = sk + d[i + k] * (1 - sa);
      else if (op === "destination-over") d[i + k] = d[i + k] + sk * (1 - da);
      else if (op === "destination-out") d[i + k] = d[i + k] * (1 - sa);
      else assert.fail(`a composite operation the fake canvas knows: ${op}`);
    }
  }
  fillRect(x, y, width, height) {
    const colour = parseColour(this.fillStyle);
    const { width: w, height: h } = this.canvas;
    for (let row = Math.max(0, y); row < Math.min(h, y + height); row++) {
      for (let col = Math.max(0, x); col < Math.min(w, x + width); col++) this._composite((row * w + col) * 4, colour);
    }
  }
  drawImage(image, x, y, width, height) {
    const { width: w, height: h } = this.canvas;
    assert.deepEqual([x, y, width, height, image.width, image.height], [0, 0, w, h, w, h], "the overlay draws same-size images");
    const source = image.getContext("2d").pixels;
    for (let i = 0; i < w * h * 4; i += 4) this._composite(i, source.subarray(i, i + 4));
  }
  createImageData(width, height) {
    return { width, height, data: new Uint8ClampedArray(width * height * 4) };
  }
  putImageData(image) {
    const d = this.pixels;
    for (let i = 0; i < image.data.length; i += 4) {
      const alpha = image.data[i + 3] / 255;
      for (let k = 0; k < 3; k++) d[i + k] = (image.data[i + k] / 255) * alpha;
      d[i + 3] = alpha;
    }
  }
}

class FakeElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.isConnected = true;
    const properties = {};
    this.style = { setProperty: (name, value) => (properties[name] = value), getPropertyValue: (name) => properties[name] ?? "" };
    const classes = (this.classes = new Set());
    this.classList = { add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name) };
  }
  set className(value) {
    this.classes.clear();
    for (const name of value.split(" ")) this.classes.add(name);
  }
  append(...children) {
    for (const child of children) {
      child.parent = this;
      this.children.push(child);
    }
  }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
  }
}

class FakeCanvas extends FakeElement {
  constructor() {
    super("canvas");
    this.width = 300;
    this.height = 150;
    this._context = new FakeContext(this);
  }
  getContext() {
    return this._context;
  }
  toBlob(callback) {
    toBlobs.push(callback);
  }
}

globalThis.document = /** @type {any} */ ({
  documentElement: { lang: "en" },
  createElement: (tag) => (tag === "canvas" ? new FakeCanvas() : new FakeElement(tag)),
});
globalThis.getComputedStyle = /** @type {any} */ (() => ({ getPropertyValue: () => "" }));
globalThis.requestAnimationFrame = /** @type {any} */ ((callback) => frames.push(callback));
globalThis.requestIdleCallback = /** @type {any} */ ((callback) => idles.push(callback));
globalThis.Image = /** @type {any} */ (
  class {
    decode() {
      return Promise.resolve();
    }
  }
);

const { registries } = await import("../../static/table/js/plugins/registry.js");
const { FogOverlay } = await import("../../static/table/js/objects/fogOverlay.js");
const { emptyMask, encodeMask, isExplored, maskSize, revealCapsule } = await import("../../static/table/js/objects/fog.js");

/** The map: 512 world px square with 64 px cells. */
const MAP = { width: 512, height: 512, cell: 64 };
const { cols, rows } = maskSize(MAP.width, MAP.height);

/** PLAIN_FOG over black: the theme's fog colour (the fallback 22, 26, 34) darkened by 38 %. */
const PLAIN = [22, 26, 34].map((value) => (value / 255) * 0.62);
const RED = [200 / 255, 0, 0];

let styles = 0;
/**
 * A style of its own per test (the overlay remembers which styles it has built): a red base and
 * a still layer, counting how often each is drawn.
 */
function countedStyle() {
  const id = `counted-${++styles}`;
  const counts = { paint: 0, tile: 0 };
  const style = {
    id,
    paint({ ctx, width, height }) {
      counts.paint += 1;
      ctx.fillStyle = "rgb(200, 0, 0)";
      ctx.fillRect(0, 0, width, height);
    },
    layers: [{ texture: `${id}-tile`, size: 4, draw: () => (counts.tile += 1), cells: 2, motion: "still" }],
  };
  registries.registry("fogStyles").register(id, style);
  return { id, counts };
}

/** A mask with a disc explored around the map's centre, and the sample at its centre. */
function exploredDisc(radius = 160) {
  const mask = emptyMask({ cols, rows });
  const centre = { x: MAP.width / 2, y: MAP.height / 2 };
  revealCapsule(mask, MAP.width, MAP.height, centre, centre, radius);
  return { mask, wire: encodeMask(mask), centre: [Math.floor(cols / 2), Math.floor(rows / 2)] };
}

/** Every sample `mask` leaves unexplored is opaque on the canvas: the players' rule. */
function assertHiddenOpaque(overlay, mask, what) {
  let hidden = 0;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (isExplored(mask, c, r)) continue;
      hidden += 1;
      if (pixel(overlay, c, r)[3] !== 1) assert.fail(`${what}: the hidden sample (${c}, ${r}) shows through`);
    }
  }
  assert.ok(hidden > 0, `${what}: some of the map is hidden`);
}

/** The canvas's pixel at (c, r): premultiplied [r, g, b, a]. */
function pixel(overlay, c, r) {
  const i = (r * cols + c) * 4;
  return [...overlay.canvas.getContext("2d").pixels.subarray(i, i + 4)];
}

/** Every pixel of the canvas outside the explored disc (or every one) is opaque and `colour`. */
function assertCovered(overlay, colour, what) {
  const { pixels } = overlay.canvas.getContext("2d");
  assert.equal(pixels.length, cols * rows * 4);
  let covered = 0;
  for (let i = 0; i < pixels.length; i += 4) {
    if (pixels[i + 3] < 1 - 1e-9) continue;
    covered += 1;
    for (let k = 0; k < 3; k++) assert.ok(Math.abs(pixels[i + k] - colour[k]) < 1e-6, `${what}: the fog's colour`);
  }
  return covered;
}

const corners = (overlay) => [pixel(overlay, 0, 0), pixel(overlay, cols - 1, rows - 1)].map((p) => p[3]);

test("before its textures the fog is the plain fill, opaque all over, and the style follows after the first frame", async () => {
  const { id, counts } = countedStyle();
  const overlay = new FogOverlay();
  overlay.update({ wire: null, style: id, ...MAP });
  // The first drawing: no texture built, the whole map covered by the plain fog.
  assert.equal(counts.paint, 0);
  assert.equal(counts.tile, 0);
  assert.equal(assertCovered(overlay, PLAIN, "plain"), cols * rows);
  assert.ok(overlay.element.classList.contains("is-drawn"));
  const motion = overlay.element.children.find((child) => child.classes.has("table-fog__motion"));
  assert.ok(!motion.classes.has("is-masked"), "the moving layers wait for the style's base");
  // Not before the frame is on screen and the thread is idle.
  await settle();
  assert.equal(counts.paint, 0);
  nextFrame();
  assert.equal(counts.paint, 0);
  idle();
  // The style's base and its layer's tile, the map still covered all over.
  assert.equal(counts.paint, 1);
  assert.equal(counts.tile, 1);
  assert.equal(assertCovered(overlay, RED, "textured"), cols * rows);
  await blobs();
  assert.ok(motion.classes.has("is-masked"), "the layers get the textured base as their mask");
  assert.match(motion.children[0].style.backgroundImage, /^url\("blob:/);
});

test("an explored area is cut out of the plain fill and of the textured fog alike, the rest stays opaque", async () => {
  const { id, counts } = countedStyle();
  const { wire, centre } = exploredDisc();
  const overlay = new FogOverlay();
  const decoded = overlay.update({ wire, style: id, ...MAP });
  // Until the mask is decoded the layer's CSS background covers the map.
  assert.ok(!overlay.element.classList.contains("is-drawn"));
  await decoded;
  assert.ok(overlay.element.classList.contains("is-drawn"));
  const plain = assertCovered(overlay, PLAIN, "plain");
  assert.ok(plain > 0 && plain < cols * rows);
  assert.equal(pixel(overlay, ...centre)[3], 0, "the explored centre is clear");
  assert.deepEqual(corners(overlay), [1, 1]);
  nextFrame();
  idle();
  assert.equal(counts.paint, 1);
  assert.equal(assertCovered(overlay, RED, "textured"), plain, "the same samples covered, now with the style");
  assert.equal(pixel(overlay, ...centre)[3], 0);
});

test("a style built once is painted at once by the next overlay", () => {
  const { id, counts } = countedStyle();
  const first = new FogOverlay();
  first.update({ wire: null, style: id, ...MAP });
  nextFrame();
  idle();
  assert.equal(counts.paint, 1);
  const second = new FogOverlay();
  second.update({ wire: null, style: id, ...MAP });
  assert.equal(counts.paint, 2);
  assert.equal(assertCovered(second, RED, "second"), cols * rows);
  // Its layer's tile is cached: shown after the frame, not drawn again.
  nextFrame();
  idle();
  assert.deepEqual(counts, { paint: 2, tile: 1 });
});

test("drawings that keep coming before the idle callback don't keep the style off", async () => {
  const { id, counts } = countedStyle();
  const overlay = new FogOverlay();
  overlay.update({ wire: null, style: id, ...MAP });
  nextFrame();
  // A newer drawing (another cell size) before the thread is idle.
  overlay.update({ wire: null, style: id, ...MAP, cell: 32 });
  assert.equal(assertCovered(overlay, PLAIN, "plain again"), cols * rows);
  nextFrame();
  idle();
  assert.equal(counts.paint, 1);
  assert.equal(assertCovered(overlay, RED, "textured"), cols * rows);
});

test("an overlay gone before the idle callback paints nothing", () => {
  const { id, counts } = countedStyle();
  const overlay = new FogOverlay();
  overlay.update({ wire: null, style: id, ...MAP });
  overlay.destroy();
  nextFrame();
  idle();
  assert.equal(counts.paint, 0);
  assert.equal(assertCovered(overlay, PLAIN, "left as it was"), cols * rows);
});

test("a reveal still decoding when the idle callback comes is painted with the style, and nothing hidden shows meanwhile", async () => {
  const { id, counts } = countedStyle();
  const small = exploredDisc(120);
  const large = exploredDisc(200);
  const overlay = new FogOverlay();
  await overlay.update({ wire: small.wire, style: id, ...MAP });
  assertHiddenOpaque(overlay, small.mask, "plain, the first reveal");
  const before = assertCovered(overlay, PLAIN, "plain, the first reveal");
  nextFrame();
  // A token walks on: the larger reveal is decoding when the thread goes idle.
  const decoded = overlay.update({ wire: large.wire, style: id, ...MAP });
  idle();
  // The callback finds the older drawing current: it paints nothing and leaves it as it was.
  assert.equal(counts.paint, 0);
  assert.equal(assertCovered(overlay, PLAIN, "still the first reveal"), before);
  assertHiddenOpaque(overlay, small.mask, "still the first reveal");
  // The decoded reveal paints the style itself, with its own cut-out.
  await decoded;
  assert.equal(counts.paint, 1);
  const after = assertCovered(overlay, RED, "the style, the second reveal");
  assert.ok(after < before, "more of the map is clear");
  assertHiddenOpaque(overlay, large.mask, "the style, the second reveal");
  assert.equal(pixel(overlay, ...large.centre)[3], 0);
  assert.deepEqual(corners(overlay), [1, 1]);
  // No second build.
  nextFrame();
  idle();
  assert.equal(counts.paint, 1);
});

test("a style switched during the wait, to another and back, builds only the one shown, and hides the map all along", async () => {
  const a = countedStyle();
  const b = countedStyle();
  const { mask, wire } = exploredDisc();
  const overlay = new FogOverlay();
  const show = (style) => overlay.update({ wire, style: style.id, ...MAP });
  await show(a);
  nextFrame();
  // A to B before the idle callback: A's build is dropped, B's waits for a frame of its own.
  show(b);
  assertHiddenOpaque(overlay, mask, "B, plain");
  idle();
  assert.deepEqual([a.counts.paint, b.counts.paint], [0, 0]);
  assertCovered(overlay, PLAIN, "B, plain");
  nextFrame();
  idle();
  assert.deepEqual([a.counts.paint, b.counts.paint], [0, 1]);
  assertCovered(overlay, RED, "B");
  assertHiddenOpaque(overlay, mask, "B");
  // Back to A, never built: plain again until the thread is idle, then A.
  show(a);
  assertCovered(overlay, PLAIN, "A, plain");
  assertHiddenOpaque(overlay, mask, "A, plain");
  nextFrame();
  idle();
  assert.deepEqual([a.counts.paint, b.counts.paint], [1, 1]);
  assertHiddenOpaque(overlay, mask, "A");
  // A, B and A again before any idle callback: A is built once, B never.
  const c = countedStyle();
  const d = countedStyle();
  show(c);
  nextFrame();
  show(d);
  show(c);
  assertHiddenOpaque(overlay, mask, "C, plain");
  idle();
  nextFrame();
  idle();
  assert.deepEqual([c.counts.paint, d.counts.paint], [1, 0]);
  assertCovered(overlay, RED, "C");
  assertHiddenOpaque(overlay, mask, "C");
});

test("invalidate draws the same view again, with the theme's colours as they are now (a skin)", (t) => {
  const id = `themed-${++styles}`;
  /** @type {string[]} */
  const seen = [];
  registries.registry("fogStyles").register(id, {
    id,
    paint({ ctx, width, height, colors }) {
      seen.push(colors.fog);
      ctx.fillStyle = "rgb(200, 0, 0)";
      ctx.fillRect(0, 0, width, height);
    },
  });
  let fog = "";
  const computed = globalThis.getComputedStyle;
  globalThis.getComputedStyle = /** @type {any} */ (() => ({ getPropertyValue: (name) => (name === "--table-fog-rgb" ? fog : "") }));
  t.after(() => { globalThis.getComputedStyle = computed; });
  const overlay = new FogOverlay();
  overlay.update({ wire: null, style: id, ...MAP });
  nextFrame();
  idle();
  assert.deepEqual(seen, ["22, 26, 34"]);
  // A skin sets --table-fog-rgb: the same view draws nothing new until it is invalidated.
  fog = "16, 32, 40";
  overlay.update({ wire: null, style: id, ...MAP });
  assert.deepEqual(seen, ["22, 26, 34"]);
  overlay.invalidate();
  overlay.update({ wire: null, style: id, ...MAP });
  assert.deepEqual(seen, ["22, 26, 34", "16, 32, 40"]);
});

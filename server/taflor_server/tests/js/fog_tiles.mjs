// The tiles of the fog plugins' styles (fog-styles, sea-pack) under a recording canvas: what a tile
// shows is the list of calls that drew it. With it a plugin's test checks `sharedTile` (their
// main.js): a layer whose key its base painted gets a copy of that tile, which must be the
// picture the layer's own `draw` paints. One key, one picture.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

/** What a value passed to the context is, for the log: a picture's hash for a canvas or pixels. */
function describe(value) {
  if (value?.recorded) return `canvas ${picture(value)}`;
  if (value?.data instanceof Uint8ClampedArray) return `pixels ${createHash("sha256").update(value.data).digest("hex")}`;
  if (value?.made) return value.made;
  if (typeof value === "function") return "function";
  return value;
}

/** A pattern or gradient: what made it, and calls on it go to the log too. */
function madeBy(log, made) {
  return {
    made,
    setTransform: (matrix) => log.push(["setTransform", made, matrix?.values]),
    addColorStop: (...args) => log.push(["addColorStop", made, ...args]),
  };
}

/** A canvas whose 2D context logs every call and every property set, in order. */
export function recordingCanvas(width = 300, height = 150) {
  const log = [];
  const state = { globalAlpha: 1, fillStyle: "#000", strokeStyle: "#000", lineWidth: 1, font: "10px sans-serif" };
  const ctx = new Proxy(state, {
    get(target, name) {
      if (name === "canvas") return canvas;
      if (typeof name === "symbol" || name in target) return target[name];
      return (...args) => {
        const entry = [name, ...args.map(describe)];
        log.push(entry);
        if (name === "createImageData") return { width: args[0], height: args[1], data: new Uint8ClampedArray(args[0] * args[1] * 4) };
        if (name.startsWith("create")) return madeBy(log, `${log.length} ${JSON.stringify(entry)}`);
        if (name === "measureText") return { width: 0 };
        return undefined;
      };
    },
    set(target, name, value) {
      target[name] = value;
      log.push(["set", name, describe(value)]);
      return true;
    },
  });
  const canvas = { width, height, recorded: log, getContext: () => ctx };
  return canvas;
}

/** A hash of what a recorded canvas shows: its size and every call that drew it. */
export function picture(canvas) {
  assert.ok(canvas.recorded, "a tile from a recording canvas (made by `withRecordingCanvases`)");
  return createHash("sha256").update(JSON.stringify([canvas.width, canvas.height, canvas.recorded])).digest("hex");
}

/**
 * Runs `body` with `document.createElement("canvas")` making recording canvases (and a
 * `DOMMatrix` for the patterns), and gives it the canvases made so far.
 * @param {(made: ReturnType<typeof recordingCanvas>[]) => Promise<void> | void} body
 */
export async function withRecordingCanvases(body) {
  const doc = /** @type {any} */ (globalThis.document);
  const createElement = doc.createElement;
  const Matrix = globalThis.DOMMatrix;
  const made = [];
  doc.createElement = (/** @type {string} */ tag) => {
    if (tag !== "canvas") return createElement.call(doc, tag);
    const canvas = recordingCanvas();
    made.push(canvas);
    return canvas;
  };
  globalThis.DOMMatrix = /** @type {any} */ (
    class {
      constructor(values) {
        this.values = values;
      }
    }
  );
  try {
    await body(made);
  } finally {
    doc.createElement = createElement;
    globalThis.DOMMatrix = Matrix;
  }
}

/**
 * Paints the base of each registered style, then draws its layers' tiles the way the core does.
 * A tile copied from a canvas that was there before (the base's) must be the picture of the
 * layer's own `draw` in the style's module (`originals`). Returns the shared keys.
 * @param {Record<string, any>} registered  the styles as registered, by name
 * @param {Record<string, any>} originals  the styles' modules, by name
 */
export async function sharedTiles(registered, originals) {
  const shared = [];
  await withRecordingCanvases((made) => {
    for (const [name, style] of Object.entries(registered)) {
      const base = recordingCanvas(8, 8);
      style.paint({ ctx: base.getContext("2d"), width: 8, height: 8, scale: 1, cell: 1, colors: { fog: "22, 26, 34", black: "0, 0, 0" } });
      (style.layers ?? []).forEach((layer, index) => {
        const before = new Set(made);
        const target = recordingCanvas(layer.size, layer.size);
        layer.draw(target.getContext("2d"), layer.size);
        const copied = target.recorded.find(([call]) => call === "drawImage");
        const source = made.find((canvas) => copied?.[1] === `canvas ${picture(canvas)}` && before.has(canvas));
        if (!source) return;
        const own = recordingCanvas(layer.size, layer.size);
        originals[name].layers[index].draw(own.getContext("2d"), layer.size);
        assert.equal(picture(source), picture(own), `${name}: the tile under ${layer.texture} is the layer's own picture`);
        assert.equal(made.length, before.size, `${name}: ${layer.texture} is not generated again`);
        shared.push(layer.texture);
      });
    }
  });
  return shared;
}

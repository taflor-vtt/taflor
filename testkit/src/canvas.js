// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
import "./env.js";

/**
 * A 2D canvas for Node that draws nothing: every method of its context exists and does nothing
 * (gradients and patterns are objects of the same kind), every property can be read and set. It
 * counts the calls, so a test sees that a frame drew; `createImageData` gives real pixel arrays.
 * Where Node has none, `document.createElement("canvas")` makes one, and `DOMMatrix` and
 * `Path2D` are stand-ins, as far as the table effects use them (`@taflor/api` `effects`).
 */

/** @param {Map<string, number>} calls */
function recorder(calls) {
  /** @type {Record<string | symbol, unknown>} */
  const values = {};
  /** @type {any} */
  const handler = {
    get(/** @type {any} */ _target, /** @type {string | symbol} */ name) {
      if (name in values) return values[name];
      if (typeof name === "symbol" || name === "then") return undefined;
      return (/** @type {any[]} */ ...args) => {
        calls.set(name, (calls.get(name) ?? 0) + 1);
        if (name === "createImageData" || name === "getImageData") {
          const [width, height] = name === "createImageData" ? args : args.slice(2);
          return { width, height, data: new Uint8ClampedArray(Math.max(0, width * height * 4)) };
        }
        return name.startsWith("create") || name === "measureText" ? recorder(calls) : undefined;
      };
    },
    set(/** @type {any} */ _target, /** @type {string | symbol} */ name, /** @type {unknown} */ value) {
      values[name] = value;
      return true;
    },
  };
  return new Proxy({}, handler);
}

/**
 * @param {number} [width]
 * @param {number} [height]
 * @returns {{width: number, height: number, style: Record<string, string>, hidden: boolean, className: string,
 *   classList: Record<string, Function>, calls: Map<string, number>, getContext: (kind: string) => any,
 *   setAttribute: () => void, remove: () => void}}
 */
export function fakeCanvas(width = 300, height = 150) {
  /** @type {Map<string, number>} */
  const calls = new Map();
  const context = recorder(calls);
  return {
    width,
    height,
    style: {},
    hidden: false,
    className: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    calls,
    getContext: () => context,
    setAttribute() {},
    remove() {},
  };
}

class FakeMatrix {
  /** @returns {this} */
  translateSelf() {
    return this;
  }
  /** @returns {this} */
  scaleSelf() {
    return this;
  }
  /** @returns {this} */
  rotateSelf() {
    return this;
  }
}

const root = /** @type {any} */ (globalThis);
root.DOMMatrix ??= FakeMatrix;
root.Path2D ??= function Path2D() {
  return recorder(new Map());
};
/**
 * The `document.createElement` this module puts in place where there is none: a fake canvas for
 * "canvas", a bare stand-in for the rest. `installDom()` (dom.js) replaces it with real elements.
 * @param {string} tag
 */
export function canvasOnlyCreateElement(tag) {
  return tag === "canvas" ? fakeCanvas() : { tagName: tag.toUpperCase(), style: {}, setAttribute() {}, append() {} };
}
root.document.createElement ??= canvasOnlyCreateElement;

/**
 * Run a `tableEffects` def (SPEC §7.6) as the core's engine does, on a fake canvas: `create`,
 * `resize`, `frames` calls of `frame` (1/60 s apart), then `still`. Throws what the def throws.
 * @param {{create: () => {resize: Function, frame: Function, still: Function}}} def
 * @param {{frames?: number, width?: number, height?: number, intensity?: number,
 *   layer?: "below" | "above", camX?: number, camY?: number, zoom?: number}} [options]
 * @returns {{frames: number, avgMs: number, maxMs: number, calls: Map<string, number>}}
 *   `avgMs`, `maxMs` per frame, timed for real; `calls` the context's calls by method
 */
export function runEffect(def, { frames = 60, width = 1920, height = 1080, intensity = 0.6, layer = "below", camX = 0, camY = 0, zoom = 1 } = {}) {
  const canvas = fakeCanvas(width, height);
  const ctx = canvas.getContext("2d");
  const view = { width, height, intensity, camX, camY, zoom, layer };
  const effect = def.create();
  effect.resize(view);
  let total = 0;
  let max = 0;
  for (let index = 0; index < frames; index++) {
    const started = performance.now();
    effect.frame(ctx, index / 60, 1 / 60, view);
    const spent = performance.now() - started;
    total += spent;
    max = Math.max(max, spent);
  }
  effect.still(ctx, view);
  return { frames, avgMs: frames ? total / frames : 0, maxMs: max, calls: canvas.calls };
}

// @ts-check
import { effectEnabled, EFFECTS_EVENT, onMotionReducedChange } from "./effectSettings.js";
import { ImageObject } from "./objects/ImageObject.js";
import { intersects as onScreen } from "./OffscreenObjects.js";
import { frameScheduler } from "./plugins/frame.js";
import { CORE_OWNER } from "./plugins/registry.js";
import { effectDef, readEffect, TABLE_EFFECTS } from "./TableEffects.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./api/effects.js").EffectDef} EffectDef */
/** @typedef {import("./api/effects.js").EffectView} EffectView */
/** @typedef {import("./api/effects.js").TableEffect} TableEffect */
/** @typedef {import("./plugins/frame.js").FrameScheduler} FrameScheduler */

/**
 * An image's animated effect (`data.effect`): one of the table effects and its strength
 * (0.1–1). The server checks it (`protocol.clean_object_effect`).
 * @typedef {{kind: string, intensity: number}} ImageEffectSetting
 */

const DEFAULT_IMAGE_EFFECT = /** @type {ImageEffectSetting} */ ({ kind: "none", intensity: 0.6 });
/**
 * The effect is laid out on the image in "view" units: world px, but at most this many on the
 * image's longer side, so a big battlemap looks like the table effect on a full-HD screen
 * instead of a blizzard of tiny particles.
 */
const MAX_VIEW_SIDE = 1920;
/** A canvas never holds more pixels than this; zoomed far in, the effect renders softer. */
const MAX_PIXELS = 1280 * 720;
/** Same high-DPI reduction as the table effect (TableEffects.js). */
const HIGH_DPI = 1.75;
const HIGH_DPI_RESOLUTION = 0.75;
/** The canvas resolution moves in steps of this factor, so a zoom does not resize it every frame. */
const RESOLUTION_STEP = Math.SQRT2;
const MAX_DT = 0.05;
/** The image effects' Performance switch, the core's whichever plugin registered the effect. */
const PERF_KEY = "image-effects";

/**
 * @typedef {Object} Entry
 * @property {ImageObject} object
 * @property {HTMLCanvasElement} canvas
 * @property {CanvasRenderingContext2D} ctx
 * @property {string} kind
 * @property {number} intensity
 * @property {EffectDef} def
 * @property {TableEffect} effect
 * @property {number} width  view size, see MAX_VIEW_SIDE
 * @property {number} height
 * @property {number} unit  view units per world px (≤ 1)
 * @property {number} pixelRatio  canvas px per view unit
 * @property {number} time  seconds the effect has played (it pauses off-screen)
 * @property {number} last  time of the last drawn frame, 0 before the first
 * @property {boolean} still  a still frame is drawn and current
 * @property {string} owner  the plugin that registered the effect
 * @property {(() => void) | null} cancel  ends its frame callback while it animates
 */

/**
 * Animated effects on single images and battlemaps (`data.effect`, set by the GM in the
 * inspector). Each one draws into its own canvas inside the image's element, so it is clipped
 * to the image and pans, zooms and rotates with it. The effects are the table effects
 * (`TABLE_EFFECTS`), laid out on the image instead of the screen.
 *
 * Each image on screen that animates has a callback in the page's frame scheduler (SPEC
 * §7.10.3), counted for the plugin that registered its effect. An image that is off-screen keeps
 * its last frame, one hidden from the players (only the GM sees it) shows a still frame, and so
 * does every image with reduced motion; nothing runs while the tab is hidden or no animated image
 * is on screen.
 */
export class ImageEffects {
  /** @param {{store: ObjectStore, camera: Camera, frame?: FrameScheduler}} options */
  constructor({ store, camera, frame = frameScheduler() }) {
    this.store = store;
    this.camera = camera;
    this.frame = frame;
    /** @type {Map<string, Entry>} */
    this.entries = new Map();
    this._scanFrame = 0;
    /** Time spent drawing all image effects, for the performance test (`resetStats` / `stats`). */
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: /** @type {number[]} */ ([]) };
    /** The frame time of the last sample in `stats`: the images of one frame add up to one. */
    this._statsAt = -1;

    const scan = () => {
      if (!this._scanFrame) this._scanFrame = requestAnimationFrame(() => this.scan());
    };
    for (const event of /** @type {const} */ (["added", "changed", "moved", "removed", "state"])) store.on(event, scan);
    // A plugin registered an effect or was stopped: match the canvases again.
    TABLE_EFFECTS.on("change", scan);
    camera.on("change", () => this._schedule());
    // The canvases take the new zoom's resolution once the camera settles: resizing a canvas
    // waits for the GPU, which a timer of its own also did in the middle of a slow zoom.
    camera.on("settle", () => this._updateResolutions());
    const refresh = () => this._refreshMotion();
    onMotionReducedChange(refresh);
    window.addEventListener(EFFECTS_EVENT, refresh);
    window.addEventListener("storage", refresh);
  }

  resetStats() {
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: [] };
  }

  /** Match the canvases to the images and their effects (after store changes). */
  scan() {
    this._scanFrame = 0;
    /** @type {Set<string>} */
    const seen = new Set();
    for (const object of this.store.all()) {
      if (!(object instanceof ImageObject)) continue;
      const setting = readImageEffect(object.data.data);
      if (setting.kind === "none") continue;
      seen.add(object.id);
      this._sync(object, setting);
    }
    for (const [id, entry] of this.entries) {
      if (!seen.has(id) || this.store.get(id) !== entry.object) this._remove(id);
    }
    this._schedule();
  }

  /**
   * @param {ImageObject} object
   * @param {ImageEffectSetting} setting
   */
  _sync(object, setting) {
    let entry = this.entries.get(object.id);
    if (entry && entry.object !== object) {
      this._remove(object.id);
      entry = undefined;
    }
    const def = /** @type {EffectDef} */ (effectDef(setting.kind));
    if (!entry || entry.kind !== setting.kind || entry.def !== def) {
      entry?.cancel?.();
      const canvas = entry?.canvas || createCanvas();
      const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
      entry = {
        object,
        canvas,
        ctx,
        kind: setting.kind,
        intensity: setting.intensity,
        def,
        effect: def.create(),
        width: 0,
        height: 0,
        unit: 1,
        pixelRatio: 0,
        time: 0,
        last: 0,
        still: false,
        owner: TABLE_EFFECTS.owner(setting.kind) ?? CORE_OWNER,
        cancel: null,
      };
      this.entries.set(object.id, entry);
      canvas.style.backgroundColor = def.tint ? def.tint(setting.intensity, "above") : "";
      this._layout(entry, true);
    } else if (entry.intensity !== setting.intensity) {
      entry.intensity = setting.intensity;
      entry.canvas.style.backgroundColor = def.tint ? def.tint(setting.intensity, "above") : "";
      this._layout(entry, true);
    } else {
      this._layout(entry, false);
    }
    // The image's content may have been re-rendered: keep the canvas on the image, below the grid,
    // the fog and the frame.
    const content = object.content;
    if (entry.canvas.parentElement !== content) {
      const above = content.querySelector(":scope > .table-grid, :scope > .table-fog, :scope > .table-image-frame");
      if (above) content.insertBefore(entry.canvas, above);
      else content.append(entry.canvas);
    }
  }

  /**
   * Size the view to the image and the canvas to the image's size on screen.
   * @param {Entry} entry
   * @param {boolean} force  the effect has to be laid out again (new effect or intensity)
   */
  _layout(entry, force) {
    const { width, height } = entry.object.data;
    const unit = Math.min(1, MAX_VIEW_SIDE / Math.max(width, height, 1));
    const viewWidth = Math.max(1, Math.round(width * unit));
    const viewHeight = Math.max(1, Math.round(height * unit));
    const resized = viewWidth !== entry.width || viewHeight !== entry.height;
    entry.width = viewWidth;
    entry.height = viewHeight;
    entry.unit = unit;
    const ratioChanged = this._fitResolution(entry);
    if (resized || force) entry.effect.resize(this._view(entry));
    if (resized || force || ratioChanged) entry.still = false;
  }

  /**
   * Choose the canvas resolution for the current zoom; true when it changed (which clears it).
   * @param {Entry} entry
   */
  _fitResolution(entry) {
    const dpr = window.devicePixelRatio || 1;
    // One canvas px per CSS px on screen at most, like the table effect.
    let ratio = (this.camera.scale / entry.unit) * (entry.def.resolution ?? 1) * (dpr >= HIGH_DPI ? HIGH_DPI_RESOLUTION : 1);
    ratio = Math.min(ratio, Math.sqrt(MAX_PIXELS / (entry.width * entry.height)));
    ratio = RESOLUTION_STEP ** Math.round(Math.log(ratio) / Math.log(RESOLUTION_STEP));
    ratio = Math.min(ratio, Math.sqrt(MAX_PIXELS / (entry.width * entry.height)));
    const canvasWidth = Math.max(1, Math.round(entry.width * ratio));
    const canvasHeight = Math.max(1, Math.round(entry.height * ratio));
    entry.pixelRatio = ratio;
    if (entry.canvas.width === canvasWidth && entry.canvas.height === canvasHeight) return false;
    entry.canvas.width = canvasWidth;
    entry.canvas.height = canvasHeight;
    return true;
  }

  _updateResolutions() {
    for (const entry of this.entries.values()) {
      if (this._fitResolution(entry)) entry.still = false;
    }
    this._schedule();
  }

  /** @param {string} id */
  _remove(id) {
    const entry = this.entries.get(id);
    if (!entry) return;
    entry.cancel?.();
    entry.canvas.remove();
    this.entries.delete(id);
  }

  /**
   * @param {Entry} entry
   * @returns {EffectView}
   */
  _view(entry) {
    // An image effect always lies over the image (the ocean is a translucent sea, not a cloth).
    // The view is already in image space: `zoom` keeps world-anchored textures at their world size.
    return { width: entry.width, height: entry.height, intensity: entry.intensity, camX: 0, camY: 0, zoom: entry.unit, layer: "above" };
  }

  _refreshMotion() {
    for (const entry of this.entries.values()) {
      entry.still = false;
      entry.last = 0;
    }
    this._schedule();
  }

  /** Draw still frames where needed, and give each animated image on screen its frame callback. */
  _schedule() {
    const reduced = !effectEnabled(PERF_KEY);
    const view = this.entries.size ? this.camera.viewRect() : null;
    for (const entry of this.entries.values()) {
      const still = reduced || entry.object.data.hidden;
      // Off-screen images keep their last frame and resume where they paused.
      const animate = !still && !!view && onScreen(entry.object, view);
      if (!animate && entry.cancel) {
        entry.cancel();
        entry.cancel = null;
        entry.last = 0;
      }
      if (still) {
        if (!entry.still) this._drawStill(entry);
      } else if (animate && !entry.cancel) {
        entry.cancel = this.frame.request((now) => this._tick(entry, now), {
          perfKey: PERF_KEY,
          still: () => this._drawStill(entry),
          owner: entry.owner,
        });
      }
    }
  }

  /**
   * @param {Entry} entry
   * @param {number} now  the frame's time (ms)
   */
  _tick(entry, now) {
    const dt = entry.last ? Math.min(MAX_DT, (now - entry.last) / 1000) : 1 / 60;
    entry.last = now;
    entry.time += dt;
    const time = entry.time;
    const effect = entry.effect;
    const started = performance.now();
    this._draw(entry, (ctx, effectView) => effect.frame(ctx, time, dt, effectView));
    entry.still = false;
    const spent = performance.now() - started;
    const stats = this.stats;
    if (now !== this._statsAt) {
      this._statsAt = now;
      stats.frames += 1;
      if (stats.samples.length < 2000) stats.samples.push(spent);
    } else if (stats.samples.length && stats.samples.length < 2000) {
      stats.samples[stats.samples.length - 1] += spent;
    }
    stats.drawMs += spent;
    stats.maxMs = Math.max(stats.maxMs, stats.samples.at(-1) ?? spent);
  }

  /** @param {Entry} entry */
  _drawStill(entry) {
    this._draw(entry, (ctx, view) => entry.effect.still(ctx, view));
    entry.still = true;
  }

  /**
   * @param {Entry} entry
   * @param {(ctx: CanvasRenderingContext2D, view: EffectView) => void} paint
   */
  _draw(entry, paint) {
    const ctx = entry.ctx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, entry.canvas.width, entry.canvas.height);
    ctx.setTransform(entry.pixelRatio, 0, 0, entry.pixelRatio, 0, 0);
    paint(ctx, this._view(entry));
  }
}

/**
 * The image's effect, complete and valid: `none` for an id nothing registered (R-2), a legacy id
 * read as its new one (D3, written by the next change).
 * @param {Record<string, any> | null | undefined} data  the object's `data`
 * @returns {ImageEffectSetting}
 */
export function readImageEffect(data) {
  const value = data && typeof data.effect === "object" && data.effect ? data.effect : {};
  const read = readEffect({ kind: value.kind }).kind;
  const kind = effectDef(read) ? read : DEFAULT_IMAGE_EFFECT.kind;
  const intensity =
    typeof value.intensity === "number" && Number.isFinite(value.intensity)
      ? Math.min(1, Math.max(0.1, value.intensity))
      : DEFAULT_IMAGE_EFFECT.intensity;
  return { kind, intensity };
}

function createCanvas() {
  const canvas = document.createElement("canvas");
  canvas.className = "table-image-effect";
  canvas.setAttribute("aria-hidden", "true");
  return canvas;
}

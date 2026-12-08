// @ts-check
// The core's Performance switches first: the effects name `table-effect` (R-4).
import { perBatch } from "./batch.js";
import "./effectSettings.js";
import { frameScheduler } from "./plugins/frame.js";
import { CORE_OWNER, registries } from "./plugins/registry.js";

/** @typedef {import("./api/effects.js").EffectDef} EffectDef */
/** @typedef {import("./api/effects.js").EffectView} EffectView */
/** @typedef {import("./api/effects.js").TableEffect} TableEffect */
/** @typedef {import("./types.js").TableEffectSetting} TableEffectSetting */
/** @typedef {import("./plugins/registry.js").Registry<EffectDef>} EffectRegistry */
/** @typedef {import("./plugins/frame.js").FrameScheduler} FrameScheduler */

/**
 * The animated effects are the `tableEffects` registry's (SPEC §7.6): the bundled plugins
 * `effects-weather`, `effects-magic`, `effects-water` and `effects-wonders` register theirs, the
 * core the sea's (below). The server accepts the same ids (`table_settings.effect_kinds()`, from
 * the plugins' manifests); `none` is no effect, and so is any id nothing registered (R-2).
 */
export const TABLE_EFFECTS = /** @type {EffectRegistry} */ (registries.registry("tableEffects"));

/**
 * The effect pickers' groups (R-3), in this order: registered by the core, since several plugins
 * share them. Ids `effect-<group>`, labels `effect.group.<group>`.
 */
export const EFFECT_GROUPS = ["weather", "nature", "water", "sky", "magic", "tech"].map((group) => `effect-${group}`);
EFFECT_GROUPS.forEach((id, order) => registries.groups.register(id, { label: `effect.group.${id.slice("effect-".length)}`, order }, CORE_OWNER));

const DEFAULT_EFFECT = /** @type {TableEffectSetting} */ ({ kind: "none", layer: "below", intensity: 0.6 });
/**
 * The canvas never renders finer than one pixel per CSS px: the particles are soft or thin
 * anyway, and on a high-DPI screen a canvas at device resolution costs four times the raster
 * and upload work (see server/taflor_server/tools/effects_perf.mjs).
 */
const MAX_PIXEL_RATIO = 1;
/** From this device pixel ratio on, the canvas renders at HIGH_DPI_RESOLUTION of that. */
const HIGH_DPI = 1.75;
const HIGH_DPI_RESOLUTION = 0.75;
/**
 * Frames longer than this (a stalled tab) are treated as this long; for an effect with a frame
 * rate cap, at least two of its slots, since a capped draw may come two page frames apart.
 */
const MAX_DT = 0.05;

/**
 * The table's animated effect (`table.settings.effect`, set in the GM's settings): one canvas in screen
 * space, either between the cloth and the objects or above everything on the table (below the
 * HUD). It never takes pointer input. The effect's frames run in the page's frame scheduler
 * (SPEC §7.10.3), counted for the plugin that registered it, while an effect is on and the tab is
 * visible; while its Performance switch (`perfKey`, the core's `table-effect`) is off or "reduce
 * effects" covers it, it draws one still frame instead, without lightning.
 */
export class TableEffects {
  /**
   * @param {{viewport: HTMLElement, world: HTMLElement, camera: {x: number, y: number, scale?: number},
   *   frame?: FrameScheduler, effects?: EffectRegistry}} options
   *   the canvas goes before `world` (below the objects) or after it (above)
   */
  constructor({ viewport, world, camera, frame = frameScheduler(), effects = TABLE_EFFECTS }) {
    this.viewport = viewport;
    this.world = world;
    this.camera = camera;
    this.frame = frame;
    this.effects = effects;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "table-effects";
    this.canvas.setAttribute("aria-hidden", "true");
    this.canvas.hidden = true;
    this.ctx = /** @type {CanvasRenderingContext2D} */ (this.canvas.getContext("2d"));
    /** @type {TableEffectSetting} */
    this.setting = { ...DEFAULT_EFFECT };
    /** @type {TableEffect | null} */
    this.effect = null;
    /** @type {EffectDef | null} */
    this.def = null;
    /** The plugin that registered the effect, for the scheduler's statistics. */
    this.owner = CORE_OWNER;
    this.width = 0;
    this.height = 0;
    this.pixelRatio = 1;
    this._start = 0;
    /** @type {(() => void) | null}  ends the effect's frame callback */
    this._cancel = null;
    /** Time spent drawing, for the performance test (`resetStats` / `stats`). */
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: /** @type {number[]} */ ([]) };

    viewport.insertBefore(this.canvas, world);
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => this._resize()).observe(viewport);
    // A plugin that registers the effect later, or is stopped (its entries go): show what is there.
    effects.on("change", ({ id }) => {
      if (id === this.setting.kind) this._restart();
    });
  }

  /**
   * Show the table's effect setting (state or `table.updated`).
   * @param {Partial<TableEffectSetting> | null | undefined} setting
   */
  apply(setting) {
    const next = readEffect(setting);
    const changed = next.kind !== this.setting.kind || next.intensity !== this.setting.intensity;
    this.setting = next;
    const above = next.layer === "above";
    this.canvas.classList.toggle("is-above", above);
    const anchor = above ? this.world.nextSibling : this.world;
    if (this.canvas.nextSibling !== anchor) this.viewport.insertBefore(this.canvas, anchor);
    this._tint();
    if (changed) this._restart();
  }

  resetStats() {
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: [] };
  }

  /** Build the effect for the current setting and size, then animate or draw it once. */
  _restart() {
    const def = effectDef(this.setting.kind, this.effects);
    this.def = def;
    this.owner = (def && this.effects.owner(this.setting.kind)) || CORE_OWNER;
    this.effect = def ? def.create() : null;
    this.canvas.hidden = !def;
    this._tint();
    this._start = performance.now();
    this._resize();
  }

  /** The effect's still colour veil, which may differ above and below the objects. */
  _tint() {
    this.canvas.style.backgroundColor = this.def?.tint ? this.def.tint(this.setting.intensity, this.setting.layer) : "";
  }

  _resize() {
    const rect = this.viewport.getBoundingClientRect();
    this.width = Math.max(1, Math.round(rect.width));
    this.height = Math.max(1, Math.round(rect.height));
    if (!this.effect || !this.def) {
      this._request();
      return;
    }
    // A high-DPI screen composites the canvas at four times the pixels: render it smaller there.
    const highDpi = (window.devicePixelRatio || 1) >= HIGH_DPI;
    this.pixelRatio = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO) * (this.def.resolution ?? 1) * (highDpi ? HIGH_DPI_RESOLUTION : 1);
    this.canvas.width = Math.max(1, Math.round(this.width * this.pixelRatio));
    this.canvas.height = Math.max(1, Math.round(this.height * this.pixelRatio));
    this.effect.resize(this._view());
    this._request();
  }

  /** @returns {EffectView} */
  _view() {
    return {
      width: this.width,
      height: this.height,
      intensity: this.setting.intensity,
      camX: this.camera.x,
      camY: this.camera.y,
      zoom: this.camera.scale ?? 1,
      layer: this.setting.layer,
    };
  }

  /**
   * (Re)start the effect's frame callback. A new size cleared the canvas, so it draws on the next
   * frame even within a capped rate; while paused, the scheduler draws the still frame at once.
   */
  _request() {
    this._cancel?.();
    this._cancel = null;
    const def = this.def;
    if (!this.effect || !def) return;
    this._cancel = this.frame.request((now, dt) => this._tick(now, dt), {
      fps: def.fps,
      perfKey: def.perfKey,
      still: () => this._draw((ctx, view) => this.effect?.still(ctx, view)),
      owner: this.owner,
    });
  }

  /**
   * @param {number} now  the frame's time (ms)
   * @param {number} elapsed  ms since the effect's last frame, 0 on its first
   */
  _tick(now, elapsed) {
    const effect = this.effect;
    if (!effect) return;
    const fps = this.def?.fps;
    const maxDt = fps ? Math.max(MAX_DT, 2 / fps) : MAX_DT;
    const dt = elapsed ? Math.min(maxDt, elapsed / 1000) : 1 / 60;
    const time = (now - this._start) / 1000;
    const started = performance.now();
    this._draw((ctx, view) => effect.frame(ctx, time, dt, view));
    const spent = performance.now() - started;
    const stats = this.stats;
    stats.frames += 1;
    stats.drawMs += spent;
    stats.maxMs = Math.max(stats.maxMs, spent);
    if (stats.samples.length < 2000) stats.samples.push(spent);
  }

  /** @param {(ctx: CanvasRenderingContext2D, view: EffectView) => void} paint */
  _draw(paint) {
    const ctx = this.ctx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.setTransform(this.pixelRatio, 0, 0, this.pixelRatio, 0, 0);
    paint(ctx, this._view());
  }
}

/**
 * The def of an effect id, or null: `none`, and an id nothing registered (R-2).
 * @param {string} kind
 * @param {EffectRegistry} [effects]
 * @returns {EffectDef | null}
 */
export function effectDef(kind, effects = TABLE_EFFECTS) {
  return (kind !== "none" && effects.get(kind)) || null;
}

/**
 * Whether a picker may offer `kind`: `none` or a registered effect.
 * @param {string} kind
 */
export function isEffectKind(kind) {
  return kind === "none" || TABLE_EFFECTS.has(kind);
}

/**
 * Fill an effect picker: "none" first, then every registered effect under its group's heading
 * (groups in their order, effects in the order they were registered), and again once per batch
 * of registry changes (`perBatch`). The picker keeps its value where it can. Labels are read in
 * their owners' labels (`Registry.label`), so an installed plugin's effects show its own texts.
 * @param {HTMLSelectElement} select
 * @param {(key: string) => string} translate  the core's labels, for "none"
 */
export function appendEffectOptions(select, translate) {
  const fill = () => {
    const value = select.value;
    select.replaceChildren(new Option(translate("effect.none"), "none"));
    for (const { group, entries } of TABLE_EFFECTS.grouped(registries.groups)) {
      const optgroup = document.createElement("optgroup");
      optgroup.label = group ? registries.groups.label(group) : "";
      for (const { id } of entries) optgroup.append(new Option(TABLE_EFFECTS.label(id), id));
      select.append(optgroup);
    }
    if (value) select.value = value;
  };
  fill();
  TABLE_EFFECTS.on("change", perBatch(fill));
}

/**
 * A complete effect setting. The id is kept as stored, unknown or not (R-2: `effectDef` reads an
 * unknown one as none).
 * @param {Partial<TableEffectSetting> | null | undefined} setting
 * @returns {TableEffectSetting}
 */
export function readEffect(setting) {
  const value = setting && typeof setting === "object" ? setting : {};
  const kind = typeof value.kind === "string" && value.kind ? value.kind : DEFAULT_EFFECT.kind;
  const layer = value.layer === "above" ? "above" : "below";
  const intensity =
    typeof value.intensity === "number" && Number.isFinite(value.intensity)
      ? Math.min(1, Math.max(0.1, value.intensity))
      : DEFAULT_EFFECT.intensity;
  return { kind, layer, intensity };
}

/**
 * `readEffect` with an id nothing registered read as `none`: what the pickers show and what a
 * change writes (like the server's `table_settings.table_effect`).
 * @param {Partial<TableEffectSetting> | null | undefined} setting
 * @returns {TableEffectSetting}
 */
export function knownEffect(setting) {
  const effect = readEffect(setting);
  return isEffectKind(effect.kind) ? effect : { ...effect, kind: DEFAULT_EFFECT.kind };
}

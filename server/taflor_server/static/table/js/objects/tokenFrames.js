// @ts-check
// The Performance switches first: the seafaring frames name `token-frames` (R-4).
import { cssId } from "../plugins/ids.js";
import { perBatch } from "../batch.js";
import "../effectSettings.js";
import { Emitter } from "../Emitter.js";
import { round2 } from "../math.js";
import { ownerOf } from "../objectSource.js";
import { CORE_OWNER, registries } from "../plugins/registry.js";
import { SVG_NS } from "../svg.js";

/**
 * Token frames: the decoration around a token, chosen per user in the settings
 * (`taflor_server.preferences`). A player's frame shows on the tokens whose frame is theirs
 * (`owner.frame_user_id`: their characters, pets and vehicles), the GM's on every other token, unless the GM gave the token a frame of its own (`data.frame`,
 * set in the inspector). `tokenLooks` holds who chose which (the state's and the `looks`
 * message's `looks`) and resolves a token's frame.
 *
 * The frames are the `tokenFrames` registry's (SPEC §7.6): the core registers `classic` (no
 * decoration, the fallback of an unknown id, R-2), the bundled `token-frames` plugin the others,
 * sea-pack its seafaring ones. A def's `build(outline)` draws the frame
 * (`@taflor/api` `frames.token`).
 *
 * A frame is inline SVG in two layers next to `.table-token__frame`: `.tf-base` stands still,
 * `.tf-anim` carries the frame's slow animation (CSS on the whole layer, transform and opacity
 * only, so the compositor runs it). The markup is drawn along the token's outline, a circle or the
 * rounded square of `data-shape="square"`, in a 0…100 box around the token. Colours come from
 * classes (`tf-f*` fill, `tf-s*` stroke) whose custom properties each frame sets in its CSS
 * (`.table-token[data-frame="<cssId(id)>"]`), mixed with the token's `--token-color`.
 */

/** @typedef {import("../api/tokenFrames.js").TokenShape} TokenShape */
/** @typedef {import("../api/tokenFrames.js").Spot} Spot */
/** @typedef {import("../api/tokenFrames.js").FrameMarkup} FrameMarkup */
/** @typedef {string} TokenFrame  a `tokenFrames` id */
/**
 * @typedef {Object} TokenFrameDef
 * @property {string} label  a label key (`frame.<id>` for the core's and the bundled ones)
 * @property {string} [group]
 * @property {boolean} [animated]  with `perfKey` (R-4): the frames with an animated layer
 * @property {string} [perfKey]
 * @property {(outline: import("../api/tokenFrames.js").Outline) => FrameMarkup} [build]  none: no decoration
 */

const DEFAULT_FRAME = "classic";

/** The token frames by id (R-1: the plugins' entries under their persisted ids). */
export const TOKEN_FRAMES = /** @type {import("../plugins/registry.js").Registry<TokenFrameDef>} */ (registries.registry("tokenFrames"));

TOKEN_FRAMES.register(DEFAULT_FRAME, { label: "frame.classic" }, CORE_OWNER);

/** The square token's corner radius in % of its size (`border-radius: 12%` in table.css). */
const SQUARE_RADIUS = 12;
/** How far the decoration may reach beyond the token, in % of its size. */
const FRAME_OVERHANG = 14;

/**
 * A frame id as the table shows it: a registered one, else `classic` (R-2).
 * @param {unknown} name
 * @returns {TokenFrame}
 */
export function readFrame(name) {
  return typeof name === "string" && TOKEN_FRAMES.has(name) ? name : DEFAULT_FRAME;
}

/**
 * The frame the GM chose for this token, or null when it follows its player's (or the GM's). An
 * id nothing registered shows as `classic` (R-2) and stays stored.
 * @param {Record<string, any> | null | undefined} data  the token's `data`
 * @returns {TokenFrame | null}
 */
export function readTokenFrame(data) {
  const frame = data && data.frame;
  return typeof frame === "string" && frame ? readFrame(frame) : null;
}

/**
 * The frames to offer, in registration order: `classic` and the core's first, then the plugins'.
 * @returns {TokenFrame[]}
 */
export function tokenFrameIds() {
  return TOKEN_FRAMES.list().map((entry) => entry.id);
}

/**
 * Who chose which frame, from the server's `looks` {gm, gm_id, frames: {user id: frame}}.
 * @extends {Emitter<{change: void}>}
 */
class TokenLooks extends Emitter {
  constructor() {
    super();
    /** The GM's frame id as the looks name it, registered or not. @type {string} */
    this.gm = DEFAULT_FRAME;
    /** @type {number | null} */
    this.gmId = null;
    /** @type {Map<number, string>} user id -> the frame id they chose for the tokens they own */
    this.frames = new Map();
    /** The users in `frames` who chose no frame (`looks.frames_unset`). @type {Set<number>} */
    this.unset = new Set();
    /** The page's skin's default frame (`defaults.frame`, SPEC §7.6), for them. @type {string | null} */
    this.skinFrame = null;
    // A frame's plugin that registers after the looks arrived (or stops): the frames change, once
    // per batch of registrations (the tokens draw again on it).
    TOKEN_FRAMES.on("change", perBatch(() => this.emit("change", undefined)));
  }

  /** @param {any} looks */
  set(looks) {
    // The ids are kept as they came: a frame whose plugin registers later shows once it does.
    this.gm = typeof looks?.gm === "string" ? looks.gm : DEFAULT_FRAME;
    /** Whose frame `gm` is (`looks.gm_id`); null when the looks don't say (the sandbox: the user's own). */
    this.gmId = typeof looks?.gm_id === "number" ? looks.gm_id : null;
    this.frames = new Map(
      Object.entries(looks && typeof looks.frames === "object" && looks.frames ? looks.frames : {}).map(
        ([id, frame]) => [Number(id), typeof frame === "string" ? frame : DEFAULT_FRAME],
      ),
    );
    // Without `frames_unset` (an older server, the sandbox's own looks) every frame is chosen.
    this.unset = new Set(Array.isArray(looks?.frames_unset) ? looks.frames_unset.filter(Number.isInteger) : []);
    this.emit("change", undefined);
  }

  /**
   * The page's skin's default frame, worn instead of the default by the tokens of whoever chose
   * none (`unset`); null: none.
   * @param {string | null | undefined} frame
   */
  setSkinFrame(frame) {
    const next = typeof frame === "string" && frame ? frame : null;
    if (next === this.skinFrame) return;
    // Every plugin's frame goes by "<plugin>:<name>": a bare id the core doesn't have never turns
    // up later, so a skin author hears about it.
    if (next && !next.includes(":") && !TOKEN_FRAMES.get(next)) {
      console.warn(`skin: the default frame ${JSON.stringify(next)} is no frame; a plugin's goes by "<plugin>:<name>", such as "token-frames:vine"`);
    }
    this.skinFrame = next;
    this.emit("change", undefined);
  }

  /**
   * The frame a user's tokens wear without one of their own: the one they chose, else the skin's.
   * @param {number} user
   * @param {string} chosen  their frame as the looks name it
   */
  _of(user, chosen) {
    return this.skinFrame && this.unset.has(user) ? this.skinFrame : chosen;
  }

  /**
   * The frame of a token: its own (`data.frame`), else its default (`defaultFor`).
   * @param {{owner?: import("../types.js").ObjectOwner | null, data?: Record<string, any>}} object
   * @returns {TokenFrame}
   */
  frameFor(object) {
    return readTokenFrame(object.data) || this.defaultFor(object);
  }

  /**
   * The frame a token has without one of its own: the one its owner chose (`owner.frame_user_id`:
   * a character's player, also on the character's pets and vehicles), else the GM's.
   * @param {{owner?: import("../types.js").ObjectOwner | null}} object
   * @returns {TokenFrame}
   */
  defaultFor(object) {
    const user = ownerOf(object).frameUserId;
    const own = user !== null ? this.frames.get(user) : undefined;
    if (user !== null && own) return readFrame(this._of(user, own));
    return readFrame(this.gmId !== null ? this._of(this.gmId, this.gm) : this.gm);
  }
}

export const tokenLooks = new TokenLooks();

/**
 * Put the frame's layers next to a token's `.table-token__frame` (and drop them for "classic").
 * The token element carries `data-frame` and `data-shape` for the CSS.
 * @param {HTMLElement} token  the `.table-token` element
 * @param {HTMLElement} frameElement  its `.table-token__frame`
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
export function applyFrame(token, frameElement, frame, shape) {
  const key = `${frame}/${shape}`;
  watchCamera(token);
  token.dataset.frame = cssId(frame);
  if (token.dataset.frameBuilt === key) return;
  token.dataset.frameBuilt = key;
  token.querySelectorAll(":scope > .tf-layer").forEach((layer) => layer.remove());
  const markup = frameMarkup(frame, shape);
  if (!markup) return;
  const base = layer("tf-base", markup.base);
  const anim = layer(`tf-anim tf-anim--${markup.motion}`, markup.anim);
  frameElement.after(base, anim);
}

/**
 * While the camera moves (`.table-world.is-moving`, set by Camera), the animated layers stand
 * still. A CSS animation that is only paused keeps its compositor layer, and the health bar, the
 * badges and the layer's own paint above it need layers of their own then: about four per token,
 * which Chrome layerizes again on every camera frame (~8 ms per frame for 25 tokens). So the
 * rendered layers are frozen instead: each keeps its current pose as inline style, without an
 * animation. When the camera settles the animation comes back with a negative delay of the time
 * it had played, so it goes on from the same point, as after the pause. Layers of skipped objects
 * (OffscreenObjects) and layers built during a move are held by the CSS pause.
 * @type {Map<SVGElement, number>} frozen layer → active time of its animation in ms
 */
const frozen = new Map();
/** @type {Element | null} the world whose `is-moving` class is watched */
let watchedWorld = null;

/**
 * Start watching the camera, once the table's world exists (pickers have none).
 * @param {HTMLElement} token
 */
function watchCamera(token) {
  if (watchedWorld || typeof MutationObserver === "undefined") return;
  const world = token.closest(".table-world") || document.querySelector(".table-world");
  if (!world) return;
  watchedWorld = world;
  let moving = world.classList.contains("is-moving");
  new MutationObserver(() => {
    const now = world.classList.contains("is-moving");
    if (now === moving) return;
    moving = now;
    if (now) {
      freezeFrames(world);
      return;
    }
    // Wait for the next frame: on a slow machine Camera may settle between two frames of one
    // gesture, and thawing and freezing all layers again then cost more than the pause saves.
    requestAnimationFrame(() => {
      if (!world.classList.contains("is-moving")) thawFrames();
    });
  }).observe(world, { attributes: true, attributeFilter: ["class"] });
}

/** @param {Element} world */
function freezeFrames(world) {
  /** @type {[SVGElement, number, string, string][]} */
  const poses = [];
  for (const layer of /** @type {NodeListOf<SVGElement>} */ (world.querySelectorAll(".tf-anim"))) {
    if (frozen.has(layer) || layer.closest(".table-object--offscreen")) continue;
    const animation = layer.getAnimations().find((item) => item instanceof CSSAnimation);
    const timing = animation?.effect?.getComputedTiming();
    if (!timing || typeof timing.localTime !== "number") continue;
    const computed = getComputedStyle(layer);
    poses.push([layer, timing.localTime - Number(timing.delay || 0), computed.transform, computed.opacity]);
  }
  // Read all poses before writing any, so the style is computed once.
  for (const [layer, active, transform, opacity] of poses) {
    layer.style.animation = "none";
    layer.style.transform = transform;
    layer.style.opacity = opacity;
    frozen.set(layer, active);
  }
}

function thawFrames() {
  for (const [layer, active] of frozen) {
    const style = layer.style;
    style.removeProperty("animation");
    style.removeProperty("transform");
    style.removeProperty("opacity");
    style.animationDelay = `${-Math.round(active)}ms`;
  }
  frozen.clear();
}

/**
 * A small token with a frame, for pickers (the same classes and layers as on the table).
 * `setPreview` changes it later.
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 * @param {string} text  the sigil's letters
 */
export function previewToken(frame, shape, text) {
  const token = document.createElement("div");
  token.className = "table-token table-token-preview";
  const frameElement = document.createElement("div");
  frameElement.className = "table-token__frame";
  const sigil = document.createElement("span");
  sigil.className = "table-token__sigil";
  sigil.textContent = text;
  frameElement.append(sigil);
  token.append(frameElement);
  setPreview(token, frame, shape);
  return token;
}

/**
 * @param {HTMLElement} token  from `previewToken`
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
export function setPreview(token, frame, shape) {
  token.dataset.shape = shape;
  applyFrame(token, /** @type {HTMLElement} */ (token.querySelector(".table-token__frame")), frame, shape);
}

/**
 * @param {string} className
 * @param {string} inner
 */
function layer(className, inner) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `tf-layer ${className}`);
  svg.setAttribute("viewBox", `${-FRAME_OVERHANG} ${-FRAME_OVERHANG} ${100 + 2 * FRAME_OVERHANG} ${100 + 2 * FRAME_OVERHANG}`);
  // A longer token (a vehicle) stretches the frame along, as its CSS outline: the 12 % corners of a
  // square shape stay on the frame.
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = inner;
  return svg;
}

/** @type {Map<string, FrameMarkup | null>} */
const cache = new Map();
// A plugin that stops (or registers again) takes its frames' markup with it.
TOKEN_FRAMES.on("change", ({ id }) => {
  for (const key of [...cache.keys()]) if (key.startsWith(`${id}/`)) cache.delete(key);
});

/**
 * The SVG of a frame for a shape, built once.
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
function frameMarkup(frame, shape) {
  const key = `${frame}/${shape}`;
  if (!cache.has(key)) {
    const build = TOKEN_FRAMES.get(frame)?.build;
    cache.set(key, build ? build(new Outline(shape)) : null);
  }
  return cache.get(key) || null;
}

// ---- Geometry -------------------------------------------------------------------------------

/** The token's outline, offset outward by `d` (inward when negative): what a builder draws along. */
class Outline {
  /** @param {TokenShape} shape */
  constructor(shape) {
    this.shape = shape;
  }

  /** @param {number} d */
  radius(d) {
    return this.shape === "round" ? 50 + d : Math.max(0.5, SQUARE_RADIUS + d);
  }

  /** @param {number} d */
  length(d) {
    if (this.shape === "round") return 2 * Math.PI * (50 + d);
    const r = this.radius(d);
    return 4 * (100 + 2 * d - 2 * r) + 2 * Math.PI * r;
  }

  /**
   * SVG path data of the outline, clockwise from the top middle.
   * @param {number} d
   */
  path(d) {
    const r = this.radius(d);
    if (this.shape === "round") return `M50 ${f(-d)}A${f(r)} ${f(r)} 0 1 1 50 ${f(100 + d)}A${f(r)} ${f(r)} 0 1 1 50 ${f(-d)}Z`;
    const lo = -d;
    const hi = 100 + d;
    return (
      `M50 ${f(lo)}H${f(hi - r)}A${f(r)} ${f(r)} 0 0 1 ${f(hi)} ${f(lo + r)}V${f(hi - r)}` +
      `A${f(r)} ${f(r)} 0 0 1 ${f(hi - r)} ${f(hi)}H${f(lo + r)}A${f(r)} ${f(r)} 0 0 1 ${f(lo)} ${f(hi - r)}` +
      `V${f(lo + r)}A${f(r)} ${f(r)} 0 0 1 ${f(lo + r)} ${f(lo)}Z`
    );
  }

  /**
   * The point at `t` (0…1, clockwise from the top middle) of the outline at `d`.
   * @param {number} t
   * @param {number} d
   * @returns {Spot}
   */
  at(t, d) {
    t = ((t % 1) + 1) % 1;
    if (this.shape === "round") {
      const angle = -90 + 360 * t;
      const rad = (angle * Math.PI) / 180;
      return { x: 50 + (50 + d) * Math.cos(rad), y: 50 + (50 + d) * Math.sin(rad), a: angle + 90 };
    }
    const r = this.radius(d);
    const lo = -d;
    const hi = 100 + d;
    const side = hi - lo - 2 * r;
    const arc = (Math.PI * r) / 2;
    let s = t * this.length(d);
    // Half of the top edge first, then corner, edge, corner, … and the other half of the top.
    /** @type {[number, (s: number) => Spot][]} */
    const pieces = [
      [side / 2, (s) => ({ x: 50 + s, y: lo, a: 0 })],
      [arc, (s) => corner(hi - r, lo + r, r, -90 + (s / arc) * 90)],
      [side, (s) => ({ x: hi, y: lo + r + s, a: 90 })],
      [arc, (s) => corner(hi - r, hi - r, r, (s / arc) * 90)],
      [side, (s) => ({ x: hi - r - s, y: hi, a: 180 })],
      [arc, (s) => corner(lo + r, hi - r, r, 90 + (s / arc) * 90)],
      [side, (s) => ({ x: lo, y: hi - r - s, a: 270 })],
      [arc, (s) => corner(lo + r, lo + r, r, 180 + (s / arc) * 90)],
      [side / 2, (s) => ({ x: lo + r + s, y: lo, a: 360 })],
    ];
    for (const [length, point] of pieces) {
      if (s <= length) return point(s);
      s -= length;
    }
    return { x: 50, y: lo, a: 0 };
  }

  /**
   * `count` evenly spaced points on the outline at `d`.
   * @param {number} count
   * @param {number} d
   * @param {number} [phase]  shift by this fraction of a step
   * @returns {Spot[]}
   */
  spots(count, d, phase = 0) {
    return Array.from({ length: count }, (_, index) => this.at((index + phase) / count, d));
  }

  /**
   * A count that spaces items about `gap` apart on the outline at `d`, at least `min`.
   * @param {number} gap
   * @param {number} d
   * @param {number} [min]
   */
  count(gap, d, min = 4) {
    return Math.max(min, Math.round(this.length(d) / gap));
  }
}

/**
 * @param {number} cx
 * @param {number} cy
 * @param {number} r
 * @param {number} angle  degrees, 0 = right, clockwise
 * @returns {Spot}
 */
function corner(cx, cy, r, angle) {
  const rad = (angle * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad), a: angle + 90 };
}

/** @param {number} value */
function f(value) {
  return String(round2(value));
}

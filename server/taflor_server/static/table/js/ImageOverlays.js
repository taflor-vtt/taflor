// @ts-check
import { CLICK_TOLERANCE } from "./Marquee.js";
import { toLocal } from "./objects/grid.js";
import { frozenCopy } from "./plugins/hooks.js";
import { OVERLAY_KINDS } from "./plugins/mounts.js";
import { isTouch, TOUCH_SLOP } from "./TouchGestures.js";

/** @typedef {import("./access.js").Access} Access */
/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/ImageObject.js").ImageObject} ImageObject */
/** @typedef {import("./plugins/mounts.js").ImageOverlayEntry} ImageOverlayEntry */
/** @typedef {import("./api/imageOverlays.js").OverlayBox} OverlayBox */
/** @typedef {import("./api/imageOverlays.js").OverlayObject} OverlayObject */
/** @typedef {import("./api/imageOverlays.js").OverlayPoint} OverlayPoint */
/** @typedef {import("./api/imageOverlays.js").OverlayView} OverlayView */

/** The class of an overlay's element (table.css). */
export const OVERLAY_CLASS = "table-image-overlay";
/** What lies above the overlays in an image's content: they go before the first of these. */
const ABOVE = ["table-image-effect", "table-grid", "table-fog", "table-image-frame"];
/** On the content of an object that has overlays: the mark of a hidden one lies above them (table.css). */
const HAS_CLASS = "has-overlay";
/** On the object under the pointer while it is over a point: the hand (table.css). */
const OVER_CLASS = "is-over-point";

/** Most points of one overlay, and most boxes of one point. */
export const MAX_POINTS = 2000;
export const MAX_BOXES = 16;
/** A point's hit radius without one of its own, and the least a finger gets (CSS px on screen). */
export const DEFAULT_RADIUS = 12;
export const FINGER_RADIUS = 22;
/** What a finger may miss a box by (CSS px on screen). */
export const FINGER_MARGIN = 10;
/** A press held this long is no click: it pings or opens the menu (`TouchTaps`). */
const HOLD_MS = 500;
/** An object counts as at rest this long after its last move (the camera settles as late). */
const REST_MS = 200;
/** How long a click waits for the browser's own click of the same press. */
const CLICK_WAIT_MS = 100;

/**
 * A point as the table keeps it: `point` is what the plugin gets back, `boxes` are cut to the object.
 * @typedef {{id: string, x: number, y: number, radius: number, boxes: readonly OverlayBox[] | null, point: Readonly<OverlayPoint>}} Point
 */

/**
 * One overlay on one object.
 * @typedef {Object} Overlay
 * @property {ImageOverlayEntry} entry
 * @property {TableObject} object
 * @property {HTMLElement} element
 * @property {AbortController} controller
 * @property {import("./plugins/mounts.js").MountedOverlay | null} mounted  null when `mount` threw
 * @property {Point[]} points
 * @property {string} shown  the view of the last `update`, "" before the first
 * @property {boolean} ended
 */

/**
 * What the table knows of one image or map.
 * @typedef {Object} Rec
 * @property {TableObject} object
 * @property {string | null} url  the file its overlays were made for
 * @property {string} box  its box when it last moved
 * @property {string} asked  the data `match` last saw
 * @property {Readonly<OverlayObject>} view  the copy the plugins get
 * @property {string} viewKey  what `view` was made from
 * @property {Map<string, Overlay | null>} overlays  by overlay id; null: `match` said no
 */

/** @typedef {{overlay: Overlay, point: Point}} Hit */

/**
 * The plugins' overlays on images and maps (`ctx.ui.imageOverlay`, SPEC §7.9): an element per
 * overlay and object, inside the object's content above the picture and below its effect, grid,
 * fog and frame, so it follows the camera and the object for free and lies under the fog.
 *
 * - An overlay hears of its view (`update`) when the camera settled, the viewport or the pixel
 *   ratio changed, or its object changed and came to rest: never per frame (§7.10.3 P-1).
 * - The points a plugin names are hit-tested here, not in the plugin (P-5). A press is only
 *   watched: the tool chain gets it as ever, and a click is reported once it was neither a drag,
 *   nor held, nor a pinch.
 * - Who doesn't see through the fog hits a point only where both its centre and the pointer are
 *   explored, by the mask the fog layer shows.
 *
 * Everything it calls of a plugin's went through the plugin's guard in `Mounts.forPlugin`.
 */
export class ImageOverlays {
  /**
   * @param {{store: ObjectStore, camera: Camera, access: Access,
   *   registry: import("./plugins/registry.js").Registry<ImageOverlayEntry>, busy?: () => boolean,
   *   afterClick?: (fn: () => void) => void}} options
   *   `busy`: a tool or a gesture has the pointer, so nothing is under it; `afterClick`: runs what
   *   a click on a point calls once the browser is done with the press
   */
  constructor({ store, camera, access, registry, busy = () => false, afterClick = afterBrowserClick }) {
    this.store = store;
    this.camera = camera;
    this.access = access;
    this.registry = registry;
    this.busy = busy;
    this._afterClick = afterClick;
    /** @type {Map<string, Rec>} */
    this.recs = new Map();
    /** Objects that moved lately, with the timer that ends it. @type {Map<string, number>} */
    this._moving = new Map();
    /** Objects to look at again; "all" for every one. @type {Set<string> | "all"} */
    this._dirty = new Set();
    this._frame = 0;
    /** The press under way that began on a point. */
    /** @type {{pointerId: number, x: number, y: number, at: number, touch: boolean, tolerance: number, hit: Hit} | null} */
    this._press = null;
    /** Where the mouse or pen last was, null off the table or while a finger is used. */
    /** @type {{x: number, y: number, target: EventTarget | null} | null} */
    this._pointer = null;
    this._hoverFrame = 0;
    /** @type {Hit | null} */
    this._hover = null;

    store.on("added", (object) => this._changed(object));
    store.on("changed", (object) => this._changed(object));
    store.on("moved", (object) => this._moved(object));
    store.on("removed", (object) => this._forget(object.id));
    store.on("state", () => this._look("all"));
    access.on("change", () => {
      // What the user may no longer see goes at once, the rest with the next frame.
      for (const [id, rec] of this.recs) if (!access.sees(rec.object)) this._forget(id);
      this._look("all");
    });
    camera.on("settle", () => {
      this._look("all");
      this.hoverLater();
    });
    camera.on("resize", () => this._look("all"));
    registry.on("change", ({ type, id }) => {
      if (type === "removed") {
        for (const rec of this.recs.values()) {
          const overlay = rec.overlays.get(id);
          rec.overlays.delete(id);
          if (overlay) this._end(overlay);
        }
      }
      this._look("all");
    });
  }

  // ---- Objects ----

  /** Look at an object, or at all, in the next frame. @param {string} what  an id or "all" */
  _look(what) {
    if (what === "all") this._dirty = "all";
    else if (this._dirty !== "all") this._dirty.add(what);
    if (!this._frame) {
      this._frame = requestAnimationFrame(() => {
        this._frame = 0;
        this.flush();
      });
    }
  }

  /** @param {TableObject} object */
  _changed(object) {
    if (!OVERLAY_KINDS.includes(object.kind)) return;
    const rec = this.recs.get(object.id);
    // The old file's overlays never lie on the new picture, not for a frame.
    if (rec && (rec.object !== object || rec.url !== (object.data.url ?? null))) this._forget(object.id);
    else if (rec && this._hover?.overlay.object === object) this._label(this._hover);
    if (this.registry.ids().length) this._look(object.id);
    // The fog may lie differently under a resting pointer now (the GM reset it): at once, and
    // again when a new mask is decoded and drawn.
    if (rec && this._pointer) {
      this.hoverLater();
      void /** @type {ImageObject} */ (object).fogDrawn?.then(() => this.hoverLater());
    }
  }

  /** The object's box changed, maybe per pointer event: its overlays wait until it rests. @param {TableObject} object */
  _moved(object) {
    const rec = this.recs.get(object.id);
    if (!rec) return;
    const box = boxKey(object);
    if (box === rec.box) return;
    rec.box = box;
    window.clearTimeout(this._moving.get(object.id));
    this._rest(object.id);
  }

  /** @param {string} id */
  _rest(id) {
    this._moving.set(
      id,
      window.setTimeout(() => {
        // Held still in a drag: not at rest yet.
        if (this.store.interacting.has(id)) return this._rest(id);
        this._moving.delete(id);
        this._look(id);
      }, REST_MS),
    );
  }

  /** Everything that moved counts as at rest now (the tests, which don't wait). */
  restNow() {
    for (const [id, timer] of [...this._moving]) {
      window.clearTimeout(timer);
      this._moving.delete(id);
      this._look(id);
    }
  }

  /** The object is gone, or gets new overlays. @param {string} id */
  _forget(id) {
    window.clearTimeout(this._moving.get(id));
    this._moving.delete(id);
    const rec = this.recs.get(id);
    if (!rec) return;
    this.recs.delete(id);
    for (const overlay of rec.overlays.values()) if (overlay) this._end(overlay);
  }

  /** Match the overlays to the objects that changed, and tell them what they show now. */
  flush() {
    const dirty = this._dirty;
    this._dirty = new Set();
    const entries = this.registry.list();
    const objects = dirty === "all" ? this.store.all() : [...dirty].flatMap((id) => this.store.get(id) ?? []);
    for (const object of objects) {
      if (!OVERLAY_KINDS.includes(object.kind) || object.data.unfit) continue;
      if (!entries.length || !this.access.sees(object)) {
        this._forget(object.id);
        continue;
      }
      // While it moves its overlays move along; they hear of it when it rests.
      if (this._moving.has(object.id) || this.store.interacting.has(object.id)) {
        if (!this._moving.has(object.id)) this._rest(object.id);
        continue;
      }
      this._sync(object, entries);
    }
  }

  /**
   * @param {TableObject} object
   * @param {import("./plugins/registry.js").RegistryEntry<ImageOverlayEntry>[]} entries
   */
  _sync(object, entries) {
    // The explored area grows with every step of a token and is the fog's business alone.
    const { fog: _fog, ...data } = object.data;
    const { x: _x, y: _y, width: _width, height: _height, rotation: _rotation, ...rest } = data;
    const viewKey = JSON.stringify(data);
    const asked = JSON.stringify(rest);
    let rec = this.recs.get(object.id);
    if (!rec) {
      rec = { object, url: object.data.url ?? null, box: boxKey(object), asked: "", view: /** @type {any} */ (null), viewKey: "", overlays: new Map() };
      this.recs.set(object.id, rec);
    }
    if (rec.viewKey !== viewKey) {
      rec.viewKey = viewKey;
      rec.view = /** @type {Readonly<OverlayObject>} */ (/** @type {unknown} */ (frozenCopy(data)));
    }
    const ask = rec.asked !== asked;
    rec.asked = asked;
    for (const { id, def } of entries) {
      const known = rec.overlays.get(id);
      if (known !== undefined && !ask) continue;
      const wanted = def.kinds.includes(object.kind) && def.match(rec.view);
      if (!wanted) {
        rec.overlays.set(id, null);
        if (known) this._end(known);
      } else if (!known) this._mount(rec, id, def, entries);
      // `mount` or `match` stopped the plugin, or took the object off the table.
      if (this.recs.get(object.id) !== rec) return;
    }
    if (!this.camera.settled) return;
    for (const overlay of [...rec.overlays.values()]) if (overlay && !overlay.ended) this._update(rec, overlay, asked);
  }

  /**
   * @param {Rec} rec
   * @param {string} id
   * @param {ImageOverlayEntry} entry
   * @param {import("./plugins/registry.js").RegistryEntry<ImageOverlayEntry>[]} entries
   */
  _mount(rec, id, entry, entries) {
    const element = document.createElement("div");
    element.className = OVERLAY_CLASS;
    element.setAttribute("aria-hidden", "true");
    element.inert = true;
    /** @type {Overlay} */
    const overlay = { entry, object: rec.object, element, controller: new AbortController(), mounted: null, points: [], shown: "", ended: false };
    rec.overlays.set(id, overlay);
    // Overlays lie in the order they were registered in, whichever object matched first.
    const content = rec.object.content;
    const later = entries.slice(entries.findIndex((one) => one.id === id) + 1).map((one) => rec.overlays.get(one.id)?.element);
    const before = [...content.children].find((child) => later.includes(/** @type {HTMLElement} */ (child)) || ABOVE.some((name) => child.classList.contains(name)));
    content.insertBefore(element, before ?? null);
    content.classList.add(HAS_CLASS);
    const handle = Object.freeze({
      get object() {
        return rec.view;
      },
      signal: overlay.controller.signal,
      setPoints: (/** @type {unknown} */ points) => {
        const list = readPoints(points);
        if (overlay.ended) return;
        overlay.points = list;
        this._pointsChanged(overlay);
      },
    });
    overlay.mounted = entry.mount(element, handle);
    if (overlay.ended) {
      // The plugin was stopped inside `mount`: what it returned still gets its teardown.
      overlay.mounted?.dispose();
    } else if (!overlay.mounted) {
      // It threw: nothing shows, and it is not tried again before a new file or a reload.
      this._end(overlay);
    }
  }

  /**
   * @param {Rec} rec
   * @param {Overlay} overlay
   * @param {string} data  the object's data without its box
   */
  _update(rec, overlay, data) {
    const update = overlay.mounted?.update;
    if (!update) return;
    const visible = visiblePart(rec.object.data, this.camera.viewRect());
    const scale = this.camera.scale;
    const pixelRatio = window.devicePixelRatio || 1;
    // Out of view nothing it could draw for changes with the camera.
    const shown = visible ? JSON.stringify([rec.viewKey, scale, pixelRatio, visible]) : data;
    if (shown === overlay.shown) return;
    overlay.shown = shown;
    const { width, height } = rec.view;
    update(Object.freeze({ object: rec.view, width, height, scale, pixelRatio, visible: visible && Object.freeze(visible) }));
  }

  /** @param {Overlay} overlay */
  _end(overlay) {
    if (overlay.ended) return;
    overlay.ended = true;
    overlay.points = [];
    if (this._press?.hit.overlay === overlay) this._press = null;
    if (this._hover?.overlay === overlay) this._setHover(null);
    overlay.controller.abort();
    overlay.mounted?.dispose();
    overlay.element.remove();
    const content = overlay.object.content;
    if (![...content.children].some((child) => child.classList.contains(OVERLAY_CLASS))) content.classList.remove(HAS_CLASS);
  }

  // ---- Points ----

  /**
   * The point of an object's overlays at a spot, or null. What is hit exactly goes before what a
   * finger only nearly hit, and the upper overlay before the lower one.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @param {boolean} touch
   * @returns {Hit | null}
   */
  hitAt(object, clientX, clientY, touch) {
    const rec = object ? this.recs.get(object.id) : undefined;
    if (!rec || rec.object !== object || ![...rec.overlays.values()].some((overlay) => overlay?.points.length)) return null;
    const world = this.camera.screenToWorld(clientX, clientY);
    const { width, height } = object.data;
    const at = toLocal(object.data, world.x, world.y);
    if (!(at.x >= 0 && at.y >= 0 && at.x <= width && at.y <= height)) return null;
    const image = /** @type {ImageObject} */ (object);
    if (!image.exploredAt(at.x, at.y)) return null;
    const explored = (/** @type {Point} */ point) => image.exploredAt(point.x * width, point.y * height);
    const upper = this.registry.list().reverse().flatMap(({ id }) => rec.overlays.get(id) ?? []);
    for (const near of touch ? [false, true] : [false]) {
      for (const overlay of upper) {
        const point = pointAt(overlay.points, at, { width, height, scale: this.camera.scale, near, explored });
        if (point) return { overlay, point };
      }
    }
    return null;
  }

  /**
   * A left press or a finger that no tool took before the objects (the core tool "image-points",
   * and a read-only table's presses). It is only remembered.
   * @param {PointerEvent} event
   * @param {TableObject | null | undefined} object  what it hit, a small token next to a finger first
   */
  press(event, object) {
    this._press = null;
    if (event.button !== 0 || !event.isPrimary || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
    const touch = isTouch(event);
    const hit = this.hitAt(object, event.clientX, event.clientY, touch);
    if (!hit) return;
    this._press = {
      pointerId: event.pointerId, x: event.clientX, y: event.clientY, at: event.timeStamp, touch,
      tolerance: touch ? TOUCH_SLOP : CLICK_TOLERANCE, hit,
    };
  }

  /** The press became something else (a ping, a pinch, a cancelled pointer): no click follows. */
  dropPress() {
    this._press = null;
  }

  /** @param {PointerEvent} event */
  move(event) {
    const press = this._press;
    if (press && event.pointerId === press.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) >= press.tolerance) {
      this._press = null;
      // It drags now: the point is no longer what the pointer is on.
      this._setHover(null);
    }
    if (isTouch(event)) {
      this.leave();
      return;
    }
    this._pointer = { x: event.clientX, y: event.clientY, target: event.target };
    if (event.buttons === 0 && (this._hover || this.recs.size)) this.hoverLater();
  }

  /** The pointer left the table. */
  leave() {
    this._pointer = null;
    this._setHover(null);
  }

  /**
   * The pointer was released. When the press began on a point and ends there, neither dragged nor
   * held, the point is clicked: its overlay hears of it once the browser is done with the press.
   * @param {PointerEvent} event
   * @returns {boolean}  a point was clicked: the release selects nothing
   */
  release(event) {
    const press = this._press;
    if (!press || event.pointerId !== press.pointerId) return false;
    this._press = null;
    if (!press.touch) this.hoverLater();
    if (event.timeStamp - press.at >= HOLD_MS) return false;
    const { overlay } = press.hit;
    // The plugin may have set its points again meanwhile: the same id is the same point.
    const hit = this.hitAt(overlay.object, event.clientX, event.clientY, press.touch);
    if (!hit || hit.overlay !== overlay || hit.point.id !== press.hit.point.id) return false;
    this._afterClick(() => {
      if (!overlay.ended) overlay.mounted?.click?.(hit.point.point, Object.freeze({ pointerType: event.pointerType || "mouse" }));
    });
    return true;
  }

  // ---- Hovering ----

  /** Look for the point under the pointer again in the next frame. */
  hoverLater() {
    if (this._hoverFrame) return;
    this._hoverFrame = requestAnimationFrame(() => {
      this._hoverFrame = 0;
      this.hoverNow();
    });
  }

  /** Find the point under the pointer again. A press under way keeps the point it is on. */
  hoverNow() {
    if (this._press) return;
    const pointer = this._pointer;
    if (!pointer || this.busy()) {
      this._setHover(null);
      return;
    }
    const target = /** @type {Element | null} */ (pointer.target);
    const id = /** @type {HTMLElement | null | undefined} */ (target?.closest?.("[data-object-id]"))?.dataset.objectId;
    this._setHover(id ? this.hitAt(this.store.get(id), pointer.x, pointer.y, false) : null);
  }

  /**
   * An overlay has new points. The one under the pointer or the press stays it while its id is
   * still there, so nothing flickers; the next frame looks where it lies now.
   * @param {Overlay} overlay
   */
  _pointsChanged(overlay) {
    const again = (/** @type {Hit} */ hit) => overlay.points.find((point) => point.id === hit.point.id);
    const hover = this._hover;
    if (hover?.overlay === overlay) {
      const point = again(hover);
      if (point) {
        hover.point = point;
        this._label(hover);
      }
    }
    this.hoverLater();
  }

  /** @param {Hit | null} hit */
  _setHover(hit) {
    const last = this._hover;
    if (last && hit && last.overlay === hit.overlay && last.point.id === hit.point.id) {
      last.point = hit.point;
      this._label(last);
      return;
    }
    if (!last && !hit) return;
    this._hover = hit;
    if (last && last.overlay.object !== hit?.overlay.object) {
      last.overlay.object.element.classList.remove(OVER_CLASS);
      last.overlay.object.element.title = last.overlay.object.data.name || "";
    }
    if (hit) {
      hit.overlay.object.element.classList.add(OVER_CLASS);
      this._label(hit);
    }
    if (last && last.overlay !== hit?.overlay && !last.overlay.ended) last.overlay.mounted?.hover?.(null);
    hit?.overlay.mounted?.hover?.(hit.point.point);
  }

  /** The point's label as the tooltip, else the object's name as ever. @param {Hit} hit */
  _label({ overlay, point }) {
    const element = overlay.object.element;
    const title = point.point.label || overlay.object.data.name || "";
    if (element.title !== title) element.title = title;
  }
}

/**
 * `fn` once the browser sent the click of the press just released: a window the plugin opens
 * then doesn't get that click. A finger's comes in a task of its own, and some presses make none.
 * @param {() => void} fn
 */
function afterBrowserClick(fn) {
  const run = () => {
    window.removeEventListener("click", clicked, true);
    window.clearTimeout(timer);
    fn();
  };
  const clicked = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(run, 0);
  };
  let timer = window.setTimeout(run, CLICK_WAIT_MS);
  window.addEventListener("click", clicked, true);
}

/** @param {TableObject} object */
function boxKey(object) {
  const { x, y, width, height, rotation } = object.data;
  return `${x} ${y} ${width} ${height} ${rotation}`;
}

/**
 * The part of an object inside a world rectangle: the smallest box around it in the object's own
 * frame, before its rotation, in fractions of its size. Null when nothing of it is inside.
 * @param {import("./objects/grid.js").Transform} object
 * @param {{x: number, y: number, width: number, height: number}} view
 * @returns {OverlayBox | null}
 */
export function visiblePart(object, view) {
  const { width, height } = object;
  if (!(width > 0 && height > 0 && view.width > 0 && view.height > 0)) return null;
  let polygon = [[0, 0], [1, 0], [1, 1], [0, 1]].map(([x, y]) => {
    const local = toLocal(object, view.x + x * view.width, view.y + y * view.height);
    return { x: local.x / width, y: local.y / height };
  });
  for (const axis of /** @type {const} */ (["x", "y"])) {
    polygon = cut(cut(polygon, axis, 0, 1), axis, 1, -1);
  }
  if (!polygon.length) return null;
  const xs = polygon.map((point) => point.x);
  const ys = polygon.map((point) => point.y);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  const box = { x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y };
  return box.width > 0 && box.height > 0 ? box : null;
}

/**
 * The part of a convex polygon on one side of a line across `axis`.
 * @param {{x: number, y: number}[]} polygon
 * @param {"x" | "y"} axis
 * @param {number} at
 * @param {1 | -1} side  1 keeps what is above `at`, -1 what is below
 */
function cut(polygon, axis, at, side) {
  /** @type {{x: number, y: number}[]} */
  const kept = [];
  polygon.forEach((a, index) => {
    const b = polygon[(index + 1) % polygon.length];
    const da = (a[axis] - at) * side;
    const db = (b[axis] - at) * side;
    if (da >= 0) kept.push(a);
    if (da * db < 0) {
      const t = da / (da - db);
      const crossing = { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
      crossing[axis] = at;
      kept.push(crossing);
    }
  });
  return kept;
}

/**
 * The point of one overlay at a spot of the object's own frame (world px).
 *
 * - Exactly: the first point in the list with a box there, else the nearest centre among the
 *   points whose radius reaches there.
 * - `near` (a finger): the point missed by the least, a box by at most `FINGER_MARGIN`, a centre
 *   by at most `FINGER_RADIUS`; of two missed alike the first in the list.
 * @param {Point[]} points
 * @param {{x: number, y: number}} at
 * @param {{width: number, height: number, scale: number, near: boolean, explored: (point: Point) => boolean}} options
 * @returns {Point | null}
 */
export function pointAt(points, at, { width, height, scale, near, explored }) {
  /** @type {Point | null} */
  let best = null;
  let least = Infinity;
  for (const point of points) {
    let miss = Infinity;
    if (point.boxes) {
      for (const box of point.boxes) {
        const dx = Math.max(box.x * width - at.x, 0, at.x - (box.x + box.width) * width);
        const dy = Math.max(box.y * height - at.y, 0, at.y - (box.y + box.height) * height);
        miss = Math.min(miss, Math.hypot(dx, dy) * scale);
      }
      if (!near && miss === 0 && explored(point)) return point;
      if (!near || miss > FINGER_MARGIN) continue;
    } else {
      const distance = Math.hypot(at.x - point.x * width, at.y - point.y * height) * scale;
      if (distance > (near ? Math.max(point.radius, FINGER_RADIUS) : point.radius)) continue;
      // Near, a centre competes with the boxes by what the finger missed its radius by.
      miss = near ? Math.max(0, distance - point.radius) : distance;
    }
    if (miss < least && explored(point)) {
      best = point;
      least = miss;
    }
  }
  return best;
}

/**
 * The points a plugin set, checked and copied; a TypeError names what is wrong.
 * @param {unknown} points
 * @returns {Point[]}
 */
export function readPoints(points) {
  if (!Array.isArray(points)) throw new TypeError("setPoints takes a list of points");
  if (points.length > MAX_POINTS) throw new TypeError(`setPoints takes at most ${MAX_POINTS} points, not ${points.length}`);
  /** @type {Set<string>} */
  const ids = new Set();
  return points.map((raw) => {
    const { id, x, y, radius, label, boxes } = raw ?? {};
    if (typeof id !== "string" || !id) throw new TypeError("a point needs an id");
    const wrong = (/** @type {string} */ what) => new TypeError(`point ${JSON.stringify(id)}: ${what}`);
    if (ids.has(id)) throw wrong("its id is there twice");
    ids.add(id);
    if (!(isFraction(x) && isFraction(y))) throw wrong("x and y are fractions from 0 to 1");
    if (radius !== undefined && !(Number.isFinite(radius) && radius > 0)) throw wrong("its radius is a number above 0");
    if (label !== undefined && typeof label !== "string") throw wrong("its label is text");
    const cutBoxes = boxes === undefined ? null : readBoxes(boxes, wrong);
    return {
      id, x, y, radius: radius ?? DEFAULT_RADIUS, boxes: cutBoxes,
      point: Object.freeze({
        id, x, y,
        ...(radius === undefined ? {} : { radius }),
        ...(label === undefined ? {} : { label }),
        ...(cutBoxes ? { boxes: cutBoxes } : {}),
      }),
    };
  });
}

/** @param {unknown} value */
function isFraction(value) {
  return typeof value === "number" && value >= 0 && value <= 1;
}

/**
 * A point's boxes, cut to the object; one wholly outside it is left out.
 * @param {unknown} boxes
 * @param {(what: string) => TypeError} wrong
 * @returns {readonly OverlayBox[]}
 */
function readBoxes(boxes, wrong) {
  if (!Array.isArray(boxes)) throw wrong("its boxes are a list");
  if (boxes.length > MAX_BOXES) throw wrong(`it has at most ${MAX_BOXES} boxes, not ${boxes.length}`);
  return Object.freeze(boxes.flatMap((box) => {
    const { x, y, width, height } = box ?? {};
    if (![x, y, width, height].every(Number.isFinite) || width < 0 || height < 0) {
      throw wrong("a box is {x, y, width, height} in fractions of the object");
    }
    const left = Math.max(0, x);
    const top = Math.max(0, y);
    const right = Math.min(1, x + width);
    const bottom = Math.min(1, y + height);
    return right >= left && bottom >= top ? [Object.freeze({ x: left, y: top, width: right - left, height: bottom - top })] : [];
  }));
}

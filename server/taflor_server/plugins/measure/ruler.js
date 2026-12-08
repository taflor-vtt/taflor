// @ts-check
/**
 * The ruler tool (SPEC §7.16 row 9, S4-E9a): while it is on, a left drag on the table measures
 * from the press to the pointer instead of selecting or moving. Others see the line live
 * (throttled `ruler` messages, core); on release it fades for them at once and stays here a
 * moment with a "keep" button, which turns it into a line measure. Shift snaps the end to the
 * centre of a cell of the battlemap under the start; right click, another finger or Escape
 * cancel. The lines themselves are the core's `Rulers` (everyone's rulers and a dragged token's
 * trail): the tool only draws its own with them.
 *
 * It needs the table's camera, viewport and sync, which only a kind's `attach(table)` gets
 * (D21): so it is part of the measure plugin, whose kind attaches it, and keeps its lines as that
 * kind's measures.
 */
import { kinds } from "@taflor/api";

const { battlemapAt, toLocal, toWorld } = kinds.grid;

/** @typedef {{x: number, y: number}} Point */

/** As the server (consumers.RULER_MIN_INTERVAL): closer updates would be dropped there. */
const SEND_INTERVAL_MS = 60;
/** A released ruler stays this long with its "keep" button before it fades. */
const LINGER_MS = 2600;
/** Shorter drags (screen px) measure nothing. */
const MIN_DRAG = 4;
/** After a cancelled measurement the right click's context menu stays shut this long. */
const MENU_QUIET_MS = 1000;

/**
 * The core's measuring lines (`Rulers` in the core's `Ruler.js`), as far as the tool uses them.
 * @typedef {Object} RulerLines
 * @property {(key: string, line: {from: Point, to: Point, by: number | null}) => void} show
 * @property {(key: string, onKeep: () => void) => void} offerKeep
 * @property {(key: string, delay?: number) => void} fade
 * @property {(key: string) => void} remove
 * @property {() => any[]} objects  the table's object rows
 */

export class RulerTool {
  /**
   * @param {{rulers: RulerLines, camera: {screenToWorld: (x: number, y: number) => Point},
   *   viewport: HTMLElement, userId: () => number | null, send: (from: Point, to: Point) => void,
   *   clear: () => void, keep: (from: Point, to: Point) => void}} options  `keep`: makes a
   *   released line a measure
   */
  constructor({ rulers, camera, viewport, userId, send, clear, keep }) {
    this.rulers = rulers;
    this.camera = camera;
    this.viewport = viewport;
    this.userId = userId;
    this.send = send;
    this.clear = clear;
    this.keep = keep;
    this.active = false;
    /** @type {{pointerId: number, from: Point, to: Point, startX: number, startY: number, moved: boolean} | null} */
    this.gesture = null;
    /** When a measurement was last cancelled (its right click's context menu stays shut). */
    this.cancelledAt = -Infinity;
    this._sentAt = 0;
    this._pending = 0;
    this._onMove = this._onMove.bind(this);
    this._onUp = this._onUp.bind(this);
    this._onOtherDown = this._onOtherDown.bind(this);
  }

  /** @param {boolean} active */
  setActive(active) {
    if (!active) this.cancel();
    this.active = active;
    this.viewport.classList.toggle("is-measuring", active);
  }

  get isMeasuring() {
    return !!this.gesture;
  }

  /**
   * A press on the table that reached the tool (the tool chain's `pointerDown`, while the ruler
   * is the active tool). While measuring every press is the ruler's: a right click or another
   * pointer cancels. Otherwise a left press starts measuring, unless Space is held (it pans).
   * @param {PointerEvent} event
   * @returns {boolean} whether the ruler took the press
   */
  press(event) {
    if (this.gesture) {
      if (event.button === 2 || !event.isPrimary) {
        event.preventDefault();
        this.cancel();
      }
      return true;
    }
    if (!this.active || event.button !== 0 || this.viewport.classList.contains("is-space-held")) return false;
    this.viewport.focus({ preventScroll: true });
    this.start(event);
    return true;
  }

  /**
   * Start measuring at the press.
   * @param {PointerEvent} event
   */
  start(event) {
    event.preventDefault();
    const from = this.camera.screenToWorld(event.clientX, event.clientY);
    this.rulers.remove("local");
    this.gesture = { pointerId: event.pointerId, from, to: from, startX: event.clientX, startY: event.clientY, moved: false };
    this.viewport.setPointerCapture(event.pointerId);
    this.viewport.addEventListener("pointermove", this._onMove);
    this.viewport.addEventListener("pointerup", this._onUp);
    this.viewport.addEventListener("pointercancel", this._onUp);
    // Another finger (a pinch, which the table never sees) cancels.
    window.addEventListener("pointerdown", this._onOtherDown, true);
  }

  /** Drop the current measurement, here and for everyone else. */
  cancel() {
    const gesture = this.gesture;
    if (!gesture) return;
    this.cancelledAt = performance.now();
    this._stop(gesture);
    this.rulers.remove("local");
    if (gesture.moved) this.clear();
  }

  /**
   * A context menu on the table (window, capture phase): a right click while measuring cancels
   * the measurement, and opens no menu then or shortly after (its press cancelled it). A finger's
   * long press is the table's own.
   * @param {MouseEvent} event
   * @param {boolean} touching  a finger is on the table
   */
  menu(event, touching) {
    const target = /** @type {Node | null} */ (event.target);
    if (!target || !this.viewport.contains(target)) return;
    if (/** @type {PointerEvent} */ (event).pointerType === "touch" || touching) return;
    if (this.gesture) this.cancel();
    if (performance.now() - this.cancelledAt >= MENU_QUIET_MS) return;
    event.preventDefault();
    event.stopPropagation();
  }

  /**
   * A press of another pointer while measuring (window, capture phase): a second finger cancels.
   * A primary pointer of another type (a finger while the mouse measures) goes on to the table,
   * where the ruler swallows it (`press`) and the measurement goes on.
   * @param {PointerEvent} event
   */
  _onOtherDown(event) {
    if (this.gesture && event.pointerId !== this.gesture.pointerId && !event.isPrimary) this.cancel();
  }

  /** @param {PointerEvent} event */
  _onMove(event) {
    const gesture = this.gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    // A right click while the left button is down comes as a chorded move: it cancels.
    if (event.buttons & 2) {
      this.cancel();
      return;
    }
    if (!gesture.moved && Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY) < MIN_DRAG) return;
    gesture.moved = true;
    let to = this.camera.screenToWorld(event.clientX, event.clientY);
    if (event.shiftKey) to = this._snapToCell(gesture.from, to);
    gesture.to = to;
    this.rulers.show("local", { from: gesture.from, to, by: this.userId() });
    this._sendSoon();
  }

  /** @param {PointerEvent} event */
  _onUp(event) {
    const gesture = this.gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    this._stop(gesture);
    if (!gesture.moved || event.type === "pointercancel") {
      this.rulers.remove("local");
      if (gesture.moved) this.clear();
      return;
    }
    this.clear();
    const { from, to } = gesture;
    if (event.altKey) {
      this.rulers.remove("local");
      this.keep(from, to);
      return;
    }
    this.rulers.offerKeep("local", () => this.keep(from, to));
    this.rulers.fade("local", LINGER_MS);
  }

  /** @param {NonNullable<RulerTool["gesture"]>} gesture */
  _stop(gesture) {
    this.gesture = null;
    window.clearTimeout(this._pending);
    this._pending = 0;
    this.viewport.removeEventListener("pointermove", this._onMove);
    this.viewport.removeEventListener("pointerup", this._onUp);
    this.viewport.removeEventListener("pointercancel", this._onUp);
    window.removeEventListener("pointerdown", this._onOtherDown, true);
    if (this.viewport.hasPointerCapture(gesture.pointerId)) this.viewport.releasePointerCapture(gesture.pointerId);
  }

  /** Send the current line, at most every SEND_INTERVAL_MS; the last position always goes out. */
  _sendSoon() {
    if (this._pending) return;
    const wait = Math.max(0, this._sentAt + SEND_INTERVAL_MS - performance.now());
    this._pending = window.setTimeout(() => {
      this._pending = 0;
      const gesture = this.gesture;
      if (!gesture) return;
      this._sentAt = performance.now();
      const round = (/** @type {Point} */ p) => ({ x: Math.round(p.x * 10) / 10, y: Math.round(p.y * 10) / 10 });
      this.send(round(gesture.from), round(gesture.to));
    }, wait);
  }

  /**
   * The centre of the cell under `to`, on the battlemap under the start; `to` itself off the maps.
   * @param {Point} from
   * @param {Point} to
   */
  _snapToCell(from, to) {
    const found = battlemapAt(this.rulers.objects(), from.x, from.y);
    if (!found) return to;
    const { map, grid } = found;
    const local = toLocal(map, to.x, to.y);
    const centre = (/** @type {number} */ value, /** @type {number} */ offset) =>
      Math.floor((value - offset) / grid.size) * grid.size + offset + grid.size / 2;
    return toWorld(map, centre(local.x, grid.offsetX), centre(local.y, grid.offsetY));
  }
}

/**
 * The ruler's entry in the tool chain (SPEC §7.8): a drawing tool with its HUD button (from its
 * label and icon, "tools" group) and key M. It takes part only while a table attached the
 * plugin's kind (`ruler()` is that table's RulerTool) and the table is not read-only.
 * @param {() => RulerTool | null} ruler
 * @param {{activate: (name: string) => boolean, deactivate: (name: string) => void,
 *   isActive: (name: string) => boolean}} tools  the plugin's `ctx.tools`
 * @returns {import("@taflor/api").PluginToolDef}
 */
export function rulerTool(ruler, tools) {
  return {
    id: "ruler",
    slot: "draw",
    label: "ruler.title",
    icon: "ruler",
    readOnlyCancel: true,
    gate: (/** @type {{readOnly: boolean}} */ access) => ruler() !== null && !access.readOnly,
    activate: () => ruler()?.setActive(true),
    deactivate: () => ruler()?.setActive(false),
    pointerDown: (/** @type {PointerEvent} */ event) => ruler()?.press(event) === true,
    keys: [{
      key: "m",
      run: () => {
        if (tools.isActive("ruler")) tools.deactivate("ruler");
        else tools.activate("ruler");
      },
    }],
    escape: () => {
      const tool = ruler();
      if (tool?.isMeasuring) tool.cancel();
      else if (tools.isActive("ruler")) tools.deactivate("ruler");
      else return false;
      return true;
    },
  };
}

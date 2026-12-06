// @ts-check
import { t } from "./i18n.js";
import { formatDistance, measureDistance } from "./objects/grid.js";
import { SVG_NS } from "./svg.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {{x: number, y: number}} Point */

/** Fade-out time; matches the CSS transition. */
const FADE_MS = 300;
/** Someone else's ruler without news for this long is dropped (a lost `clear`). */
const STALE_MS = 6000;

/**
 * @typedef {Object} Line
 * @property {Point} from  world coordinates
 * @property {Point} to
 * @property {SVGGElement} group
 * @property {SVGLineElement} halo
 * @property {SVGLineElement} stroke
 * @property {SVGCircleElement} start
 * @property {SVGCircleElement} end
 * @property {HTMLElement} label
 * @property {HTMLElement} value
 * @property {HTMLElement} name
 * @property {HTMLButtonElement | null} keep
 * @property {number} timer  fade or stale timer
 * @property {number} gap  world px between the end and the label
 */

/**
 * Measuring lines on top of the table, in screen space like pings: the ruler tool's (the measure
 * plugin's, key "local"), everyone else's rulers and the trail of a dragged token. A line is thin, in its owner's ping colour,
 * with a small ring at the start and a dot at the end; the distance (in the units of the
 * battlemap under the start, none off the maps) sits in a pill next to the end. Per camera frame
 * only coordinates change.
 */
export class Rulers {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, objects: () => ObjectData[]}} options
   */
  constructor({ overlay, camera, objects }) {
    this.camera = camera;
    this.objects = objects;
    this.element = document.createElement("div");
    this.element.className = "table-rulers";
    this.svg = document.createElementNS(SVG_NS, "svg");
    this.svg.classList.add("table-rulers__svg");
    this.svg.setAttribute("aria-hidden", "true");
    this.element.append(this.svg);
    overlay.append(this.element);
    /** @type {Map<string, Line>} */
    this.lines = new Map();
    camera.on("change", () => {
      for (const line of this.lines.values()) this._place(line);
    });
  }

  /**
   * Show or move a line.
   * @param {string} key  "local", "trail" or "user-<id>"
   * @param {{from: Point, to: Point, color?: string, by?: number | null, name?: string,
   *   dashed?: boolean, requireMap?: boolean, gap?: number}} line  `color`, else the ping colour
   *   of the user `by`; `requireMap`: hidden entirely off the battlemaps; `gap`: world px between
   *   the end and the label (a dragged token's radius)
   */
  show(key, { from, to, color, by = null, name = "", dashed = false, requireMap = false, gap = 0 }) {
    let line = this.lines.get(key);
    if (!line) {
      line = this._create(color ?? userColor(by), dashed);
      this.lines.set(key, line);
    }
    window.clearTimeout(line.timer);
    line.group.classList.remove("is-fading");
    line.label.classList.remove("is-fading");
    line.from = from;
    line.to = to;
    line.gap = gap;
    const distance = measureDistance(this.objects(), from, to);
    line.value.textContent = distance ? formatDistance(distance.value, distance.unit) : "";
    line.name.textContent = name;
    line.label.hidden = !distance && !name;
    const visible = !requireMap || !!distance;
    line.group.style.display = visible ? "" : "none";
    if (!visible) line.label.hidden = true;
    this._place(line);
    if (key.startsWith("user-")) line.timer = window.setTimeout(() => this.fade(key), STALE_MS);
  }

  /**
   * Offer to keep a released line; the button calls `onKeep` once.
   * @param {string} key
   * @param {() => void} onKeep
   */
  offerKeep(key, onKeep) {
    const line = this.lines.get(key);
    if (!line || line.keep) return;
    const keep = document.createElement("button");
    keep.type = "button";
    keep.className = "table-ruler__keep";
    keep.textContent = t("ruler.keep");
    keep.addEventListener("pointerdown", (event) => event.stopPropagation());
    keep.addEventListener("click", (event) => {
      event.stopPropagation();
      onKeep();
      this.remove(key);
    });
    line.keep = keep;
    line.label.append(keep);
    line.label.hidden = false;
    line.label.classList.add("has-keep");
  }

  /**
   * Fade a line out, after `delay` ms.
   * @param {string} key
   * @param {number} [delay]
   */
  fade(key, delay = 0) {
    const line = this.lines.get(key);
    if (!line) return;
    window.clearTimeout(line.timer);
    line.timer = window.setTimeout(() => {
      line.group.classList.add("is-fading");
      line.label.classList.add("is-fading");
      line.timer = window.setTimeout(() => this.remove(key), FADE_MS);
    }, delay);
  }

  /** @param {string} key */
  remove(key) {
    const line = this.lines.get(key);
    if (!line) return;
    window.clearTimeout(line.timer);
    line.group.remove();
    line.label.remove();
    this.lines.delete(key);
  }

  /**
   * @param {string} color
   * @param {boolean} dashed
   * @returns {Line}
   */
  _create(color, dashed) {
    const group = document.createElementNS(SVG_NS, "g");
    group.classList.add("table-ruler");
    group.classList.toggle("is-dashed", dashed);
    group.style.setProperty("--ruler-color", color);
    const halo = document.createElementNS(SVG_NS, "line");
    halo.classList.add("table-ruler__halo");
    const stroke = document.createElementNS(SVG_NS, "line");
    stroke.classList.add("table-ruler__line");
    const start = document.createElementNS(SVG_NS, "circle");
    start.classList.add("table-ruler__start");
    start.setAttribute("r", "4.5");
    const end = document.createElementNS(SVG_NS, "circle");
    end.classList.add("table-ruler__end");
    end.setAttribute("r", "2.5");
    group.append(halo, stroke, start, end);
    this.svg.append(group);

    const label = document.createElement("div");
    label.className = "table-ruler__label";
    label.style.setProperty("--ruler-color", color);
    const value = document.createElement("span");
    value.className = "table-ruler__value";
    const name = document.createElement("span");
    name.className = "table-ruler__name";
    label.append(value, name);
    this.element.append(label);
    return { from: { x: 0, y: 0 }, to: { x: 0, y: 0 }, group, halo, stroke, start, end, label, value, name, keep: null, timer: 0, gap: 0 };
  }

  /** @param {Line} line */
  _place(line) {
    const a = this.camera.worldToScreen(line.from.x, line.from.y);
    const b = this.camera.worldToScreen(line.to.x, line.to.y);
    for (const segment of [line.halo, line.stroke]) {
      segment.setAttribute("x1", String(a.x));
      segment.setAttribute("y1", String(a.y));
      segment.setAttribute("x2", String(b.x));
      segment.setAttribute("y2", String(b.y));
    }
    line.start.setAttribute("cx", String(a.x));
    line.start.setAttribute("cy", String(a.y));
    line.end.setAttribute("cx", String(b.x));
    line.end.setAttribute("cy", String(b.y));
    // The pill sits beyond the end, away from the line, so it never covers what is measured.
    const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    const ux = (b.x - a.x) / length;
    const uy = (b.y - a.y) / length;
    const offset = 14 + line.gap * this.camera.scale;
    line.label.style.transform = `translate(${b.x + ux * offset}px, ${b.y + uy * offset}px)`;
    line.label.classList.toggle("is-left", ux < -0.3);
    line.label.classList.toggle("is-up", uy < -0.3);
  }
}

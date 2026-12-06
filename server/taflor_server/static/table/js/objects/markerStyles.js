// @ts-check
import { shortName } from "../plugins/ids.js";
import { CORE_OWNER, RegistryError, registries } from "../plugins/registry.js";
import { SVG_NS } from "../svg.js";
import { t } from "../i18n.js";
import { isTrailPlayerColor } from "../trailColors.js";
import { userColor } from "../userColors.js";

/**
 * Marker styles (SPEC §7.6 `markerStyles`): the defs in the registry, from the `markers` plugin's
 * data (`plugins/markers/styles.json`) and the core's own. A def is data, never code, so a content
 * pack can add styles too; `checkMarkerDef` refuses anything else.
 *
 * - `group`: `marker-position` or `marker-effect` (the `groups` entries the core owns), which is
 *   the marker's `data.group` `position` or `effect` (`protocol.MARKER_GROUPS`);
 * - `label`: its label key; `order`: its place in the picker (then registration order);
 * - a position style: `motion` (`bob`, `sway` or `breathe`) and `parts`, `[class, d, transform?]`
 *   per SVG path in a 64×64 box (`markerArt`);
 * - an effect style: `layers`, `[name, count]` per kind of layer span, and optionally `drawing`,
 *   an SVG element tree `[tag, attributes, children?]` over them (`effectArt.js`). Only the tags
 *   and attributes of `TREE_TAGS` and `TREE_ATTRS` pass, plus `--vars` (custom properties): no
 *   `style`, event handlers, links or foreign content.
 */

/** A marker's group (`data.group`) and the registry group of its styles. */
export const MARKER_GROUPS = Object.freeze({ position: "marker-position", effect: "marker-effect" });

/** The style an unknown position style shows. */
const POSITION_FALLBACK = "markers:pin";

/** @returns {import("../plugins/registry.js").Registry<any>} */
export const markerStyleRegistry = () => registries.registry("markerStyles");

/**
 * The style ids of a group (`position` or `effect`), in picker order; empty for anything else.
 * @param {string} group
 * @returns {string[]}
 */
export function markerStyleIds(group) {
  const registryGroup = MARKER_GROUPS[/** @type {keyof typeof MARKER_GROUPS} */ (group)];
  if (!Object.hasOwn(MARKER_GROUPS, group)) return [];
  const entries = markerStyleRegistry().list().map((entry, index) => ({ entry, index }));
  return entries
    .filter(({ entry }) => entry.def.group === registryGroup)
    .sort((a, b) => (a.entry.def.order ?? Infinity) - (b.entry.def.order ?? Infinity) || a.index - b.index)
    .map(({ entry }) => entry.id);
}

/**
 * The registered styles by group, as the server's `protocol.MARKER_STYLES`: read live, so a
 * plugin's styles show up once it has registered them.
 * @type {Readonly<{position: string[], effect: string[]}>}
 */
export const MARKER_STYLES = Object.freeze({
  get position() {
    return markerStyleIds("position");
  },
  get effect() {
    return markerStyleIds("effect");
  },
});

/**
 * The def of a style of `group`, or null when it has none of that group.
 * @param {string} group @param {unknown} style
 */
export function markerStyleDef(group, style) {
  if (!Object.hasOwn(MARKER_GROUPS, group) || typeof style !== "string") return null;
  const def = markerStyleRegistry().get(style);
  return def && def.group === MARKER_GROUPS[/** @type {keyof typeof MARKER_GROUPS} */ (group)] ? def : null;
}

/**
 * What a stored marker shows: its group (unknown: `position`) and its style, an unknown one
 * falling back to the first of the group (R-2: nothing is written back).
 * @param {unknown} group @param {unknown} style
 * @returns {{group: "position" | "effect", style: string}}
 */
export function resolveMarkerStyle(group, style) {
  const known = typeof group === "string" && Object.hasOwn(MARKER_GROUPS, group) ? /** @type {"position" | "effect"} */ (group) : "position";
  if (markerStyleDef(known, style)) return { group: known, style: /** @type {string} */ (style) };
  return { group: known, style: markerStyleIds(known)[0] ?? "" };
}

/**
 * A style's name in the page's language: its def's label, else the core's `marker.style.<id>`.
 * @param {string} style
 */
export function markerStyleLabel(style) {
  const def = markerStyleRegistry().get(style);
  return t(typeof def?.label === "string" ? def.label : `marker.style.${shortName(style)}`);
}

/**
 * A marker's colour: the one it keeps (strict hex or automatic HSL, as for trails), else, when it
 * keeps none (`null`: its creator had no colour of their own), the creator's colour now, like the
 * dice tint. Anything else falls back to the accent.
 * @param {unknown} value
 * @param {number | null} [createdById]
 */
export function markerColor(value, createdById = null) {
  if (isTrailPlayerColor(value)) return value;
  return value == null && createdById != null ? userColor(createdById) : "var(--table-accent)";
}

/**
 * The colour of a marker as the server sends it. A copy from another table (a plot's or a
 * campaign's) names whose colour it shows in `data.color_user_id`, since its creator is the copier.
 * @param {{data?: Record<string, any>, created_by_id?: number | null}} object
 */
export function objectMarkerColor(object) {
  const data = object.data || {};
  const userId = Object.hasOwn(data, "color_user_id") ? data.color_user_id : object.created_by_id;
  return markerColor(data.color, typeof userId === "number" ? userId : null);
}

/** The tags and attributes a def's SVG may use (`parts` are paths of class, d and transform). */
export const TREE_TAGS = Object.freeze(new Set(["svg", "g", "path", "circle", "ellipse", "line", "polygon", "polyline", "rect"]));
export const TREE_ATTRS = Object.freeze(new Set([
  "viewBox", "preserveAspectRatio", "aria-hidden", "class", "d", "cx", "cy", "r", "rx", "ry",
  "x", "y", "x1", "y1", "x2", "y2", "width", "height", "points", "transform",
]));
const MOTIONS = new Set(["bob", "sway", "breathe"]);
const CLASS_RE = /^[a-z0-9_ -]{1,120}$/;
const PATH_RE = /^[MmLlHhVvCcSsQqTtAaZz0-9.,\s+-]{1,8000}$/;
const TRANSFORM_RE = /^[a-z0-9().,\s+-]{0,200}$/i;
const VALUE_RE = /^[^\u0000-\u001f<>"'`\\]{0,8000}$/;
const VAR_NAME_RE = /^--[a-z][a-z0-9-]{0,31}$/;
const VAR_VALUE_RE = /^-?[0-9]{1,6}(\.[0-9]{1,6})?[a-z%]{0,4}$/;
const LAYER_RE = /^[a-z][a-z0-9-]{0,31}$/;
const MAX_TREE_NODES = 600;
const MAX_TREE_DEPTH = 8;

/**
 * Refuse a def that is not a marker style as `checkMarkerDef` describes it (the registry calls
 * it for every registration, the core's and the plugins').
 * @param {any} def @param {string} id
 */
export function checkMarkerDef(def, id) {
  /** @param {string} why */
  const refuse = (why) => {
    throw new RegistryError(`markerStyles: ${id} ${why}`);
  };
  if (!def || typeof def !== "object" || Array.isArray(def)) refuse("is no object");
  const group = Object.entries(MARKER_GROUPS).find(([, name]) => name === def.group)?.[0];
  if (!group) refuse(`names no marker group (${Object.values(MARKER_GROUPS).join(", ")})`);
  if (def.label !== undefined && (typeof def.label !== "string" || def.label.length > 80)) refuse("has a bad label");
  if (def.order !== undefined && !Number.isFinite(def.order)) refuse("has a bad order");
  if (group === "position") {
    if (!MOTIONS.has(def.motion)) refuse("names no motion (bob, sway, breathe)");
    if (!Array.isArray(def.parts) || !def.parts.length || def.parts.length > 64) refuse("has no parts");
    for (const part of def.parts) {
      const [className, d, transform] = Array.isArray(part) ? part : [];
      const fine = Array.isArray(part) && part.length >= 2 && part.length <= 3 &&
        typeof className === "string" && CLASS_RE.test(className) && typeof d === "string" && PATH_RE.test(d) &&
        (transform === undefined || (typeof transform === "string" && TRANSFORM_RE.test(transform)));
      if (!fine) refuse(`has a bad part ${JSON.stringify(part)?.slice(0, 80)}`);
    }
    return;
  }
  const layers = def.layers ?? [];
  if (!Array.isArray(layers) || layers.length > 16) refuse("has bad layers");
  for (const layer of layers) {
    const fine = Array.isArray(layer) && layer.length === 2 && typeof layer[0] === "string" && LAYER_RE.test(layer[0]) &&
      Number.isInteger(layer[1]) && layer[1] >= 1 && layer[1] <= 32;
    if (!fine) refuse(`has a bad layer ${JSON.stringify(layer)?.slice(0, 80)}`);
  }
  if (def.drawing === undefined) {
    if (!layers.length) refuse("has neither layers nor a drawing");
    return;
  }
  let nodes = 0;
  /** @param {unknown} node @param {number} depth */
  const check = (node, depth) => {
    if (++nodes > MAX_TREE_NODES || depth > MAX_TREE_DEPTH) refuse("has a drawing too large");
    if (!Array.isArray(node) || node.length < 2 || node.length > 3) refuse("has a bad drawing node");
    const [tag, attributes, children = []] = /** @type {any[]} */ (node);
    if (!TREE_TAGS.has(tag)) refuse(`draws a ${String(tag).slice(0, 40)}, which is not allowed`);
    if (depth === 0 && tag !== "svg") refuse("has a drawing that is no svg");
    if (!attributes || typeof attributes !== "object" || Array.isArray(attributes)) refuse("has bad drawing attributes");
    for (const [name, value] of Object.entries(attributes)) {
      if (name === "--vars") {
        if (!value || typeof value !== "object" || Array.isArray(value)) refuse("has bad --vars");
        for (const [variable, setting] of Object.entries(value)) {
          if (!VAR_NAME_RE.test(variable) || !VAR_VALUE_RE.test(String(setting))) refuse(`has a bad variable ${variable.slice(0, 40)}`);
        }
      } else if (!TREE_ATTRS.has(name)) {
        refuse(`has the attribute ${name.slice(0, 40)}, which is not allowed`);
      } else if (name === "class" && (typeof value !== "string" || !CLASS_RE.test(value))) {
        refuse("has a bad class");
      } else if ((typeof value !== "string" && typeof value !== "number") || !VALUE_RE.test(String(value))) {
        refuse(`has a bad ${name}`);
      }
    }
    if (!Array.isArray(children)) refuse("has bad drawing children");
    for (const child of children) check(child, depth + 1);
  };
  check(def.drawing, 0);
}

/**
 * The element of a def's drawing tree (checked when it registered).
 * @param {any[]} node
 * @returns {Element}
 */
export function buildTree([tag, attributes, children = []]) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === "--vars") {
      for (const [variable, setting] of Object.entries(value)) /** @type {any} */ (element).style.setProperty(variable, String(setting));
    } else {
      element.setAttribute(name, String(value));
    }
  }
  for (const child of children) element.append(buildTree(child));
  return element;
}

/** @type {Map<string, SVGSVGElement>} the position art per style, cloned for each marker */
const templates = new Map();

const markerStyles = markerStyleRegistry();
markerStyles.freezeDefs();
markerStyles.addCheck(checkMarkerDef);
registries.groups.register(MARKER_GROUPS.position, { label: "marker.group.position", order: 10 }, CORE_OWNER);
registries.groups.register(MARKER_GROUPS.effect, { label: "marker.group.effect", order: 20 }, CORE_OWNER);
// An entry the registry drops (a plugin stopped) leaves no stale template behind.
markerStyles.on("change", ({ id }) => templates.delete(id));

/**
 * A position marker's art as one SVG (an unknown style shows the pin, or the first position
 * style). On the table and in the picker it moves a little (markers.css); elsewhere, e.g. as a
 * list icon, it stays still.
 * @param {string} group @param {string} style
 */
export function markerArt(group, style) {
  // Kept by the id, which a change drops again.
  let id = group === "position" && markerStyleDef("position", style) ? /** @type {string} */ (style) : POSITION_FALLBACK;
  if (!markerStyleDef("position", id)) id = markerStyleIds("position")[0] ?? "";
  let template = templates.get(id);
  if (!template) {
    const art = markerStyleDef("position", id);
    template = document.createElementNS(SVG_NS, "svg");
    template.setAttribute("viewBox", "0 0 64 64");
    template.setAttribute("aria-hidden", "true");
    template.classList.add("table-marker__glyph", `table-marker__glyph--${art?.motion ?? "breathe"}`);
    for (const [className, d, transform] of art?.parts ?? []) {
      const part = document.createElementNS(SVG_NS, "path");
      part.setAttribute("d", d);
      part.setAttribute("class", className);
      if (transform) part.setAttribute("transform", transform);
      template.append(part);
    }
    if (art) templates.set(id, template);
  }
  const clone = template.cloneNode(true);
  // Each marker moves in its own phase, so a row of markers doesn't bob in step.
  clone.style?.setProperty?.("--marker-phase", `${(-Math.random() * 4).toFixed(2)}s`);
  return clone;
}

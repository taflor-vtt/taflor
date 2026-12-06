// @ts-check
import { cssId } from "../plugins/ids.js";
import { buildTree, markerStyleDef, markerStyleIds, markerStyleRegistry } from "./markerStyles.js";

/**
 * The art of an effect marker: an area effect that fills its parent box (`marker-effects.css`)
 * and scales with it. Each effect is a few layers of gradients or one small SVG; only their
 * `transform` and `opacity` animate (no per-frame JS, no animated filters). With reduced effects
 * the animations stop and every layer rests in a still pose that shows the whole effect.
 *
 * The marker's colour always comes from `--marker-color` on an ancestor (the marker object or a
 * picker swatch), never from the art itself: MarkerObject does not redraw on a colour change, it
 * only sets that variable. Fire, frost, poison, smoke, mist and clouds keep natural colours and
 * use it as a light accent only, and so do the whirlpool and the sea spray.
 *
 * The styles are defs of the `markerStyles` registry (`markerStyles.js`): their layers and their
 * drawing are data, the plugins' (the `markers` plugin's `styles.json` and `effects.css`,
 * sea-pack's `markers.js` and `sea-pack.css`).
 */

/** The style an unknown effect style shows. */
const EFFECT_FALLBACK = "markers:light";

/** @type {Map<string, HTMLElement>} */
const templates = new Map();

const markerStyles = markerStyleRegistry();
markerStyles.on("change", ({ id }) => templates.delete(id));

/**
 * A new element for an effect style that fills its parent box. Unknown styles show a light (or
 * the first effect style).
 * @param {string} style  an effect style of the `markerStyles` registry
 * @param {string} [_color]  the marker colour when the art is made; unused, the art tints itself
 *   through the inherited `--marker-color`
 * @returns {HTMLElement}
 */
export function effectArt(style, _color) {
  let id = markerStyleDef("effect", style) ? style : EFFECT_FALLBACK;
  if (!markerStyleDef("effect", id)) id = markerStyleIds("effect")[0] ?? "";
  let template = templates.get(id);
  if (!template) {
    template = build(id);
    if (markerStyleDef("effect", id)) templates.set(id, template);
  }
  return /** @type {HTMLElement} */ (template.cloneNode(true));
}

/** @param {string} style */
function build(style) {
  const def = markerStyleDef("effect", style);
  const root = document.createElement("div");
  root.className = `table-effect table-effect--${cssId(style)}`;
  root.dataset.effect = cssId(style);
  root.setAttribute("aria-hidden", "true");
  for (const [name, count] of def?.layers ?? []) {
    for (let index = 0; index < count; index++) {
      const layer = document.createElement("span");
      layer.className = `table-effect__${name}`;
      layer.style.setProperty("--i", String(index));
      layer.style.setProperty("--n", String(count));
      root.append(layer);
    }
  }
  if (def?.drawing) root.append(buildTree(def.drawing));
  return root;
}

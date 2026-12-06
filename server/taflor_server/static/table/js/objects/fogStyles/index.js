// @ts-check
import { registries } from "../../plugins/registry.js";

/**
 * The looks of unexplored fog of war (`data.fog.style`): the `fogStyles` registry, which the
 * bundled `fog-styles` plugin fills (`plugins/fog-styles/`, one module per style). The sea-pack
 * plugin brings the seafaring styles. A style is a still **base** the overlay paints into its canvas, which it then cuts the
 * explored area out of, plus optional moving **layers** above it, cut out the same way (a CSS
 * mask of that canvas). The base alone hides the map: the overlay paints it over black and puts
 * black behind it, so whatever a style does, unexplored fog stays opaque for players. Layers
 * only add to it, and stand still with reduced motion, "reduce effects" or the `fog-styles`
 * switch of the Performance tab, and while the camera moves.
 */

/**
 * Colours of the table's theme, read from the fog layer's CSS, each as "r, g, b".
 * @typedef {{fog: string, black: string}} FogColors  `fog`: `--table-fog-rgb`, `black`: `--table-black-rgb`
 */

/**
 * What a style paints its base with. The canvas covers the map with `scale` canvas px per world
 * px; `cell` is the map's grid cell in world px, so textures keep their size in cells.
 * @typedef {Object} FogPaint
 * @property {CanvasRenderingContext2D} ctx
 * @property {number} width  canvas px
 * @property {number} height
 * @property {number} scale
 * @property {number} cell
 * @property {FogColors} colors
 */

/**
 * A layer above the base: a generated tile repeated over the map, `cells` grid cells per repeat.
 * `drift` moves it by `direction` repeats (each -2..2) per loop of `seconds`, at `opacity`;
 * `twinkle` fades it between 25 % and 100 % once per loop, starting `phase` (0..1) into it;
 * `still` only adds detail sharper than the base. The moving ones change in steps of about
 * 1/12 s, so most frames change nothing.
 * @typedef {Object} FogLayer
 * @property {string} texture  the tile's cache key
 * @property {number} size  the tile's px per side
 * @property {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 * @property {number} cells
 * @property {"drift" | "twinkle" | "still"} motion
 * @property {number} [seconds]  one loop (not for `still`)
 * @property {[number, number]} [direction]
 * @property {number} [opacity]
 * @property {number} [phase]
 */

/**
 * A registered style (SPEC §7.6 `fogStyles`).
 * @typedef {Object} FogStyle
 * @property {string} [label]  a label key
 * @property {string} [id]
 * @property {(paint: FogPaint) => void} paint  the still base; opaque
 * @property {FogLayer[]} [layers]
 */

/** The `fogStyles` registry. */
export function fogStyles() {
  return /** @type {import("../../plugins/registry.js").Registry<FogStyle>} */ (registries.registry("fogStyles"));
}

/**
 * The fog when no style is registered under the id nor the default (`plain`, the plugin's): the
 * theme's panel colour darkened, so the fog hides the map with the plugin off too. The overlay
 * also paints it while a style's textures are not built yet (`fogOverlay.js`).
 * @type {FogStyle}
 */
export const PLAIN_FOG = {
  paint({ ctx, width, height, colors }) {
    ctx.fillStyle = `rgb(${colors.fog})`;
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = `rgba(${colors.black}, 0.38)`;
    ctx.fillRect(0, 0, width, height);
  },
};

/**
 * A style by id; an unknown one shows as the registry's default (R-2), else as the fallback.
 * @param {string} id
 * @returns {FogStyle}
 */
export function fogStyle(id) {
  return fogStyles().resolve(id)?.def ?? PLAIN_FOG;
}

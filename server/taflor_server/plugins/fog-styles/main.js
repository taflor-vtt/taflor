// @ts-check
/**
 * Bundled base plugin `fog-styles` (SPEC §7.16 row 4): the looks of a battlemap's unexplored fog
 * of war, which the core's overlay paints (`objects/fogOverlay.js`). Each style is a still base
 * plus optional moving layers (`objects/fogStyles/index.js` of the core: `FogStyle`). The ids are
 * `fog-styles:<name>`, as a map stores them in `data.fog.style`. The seafaring styles `seachart`
 * and `deepwater` are sea-pack's.
 */
import arcane from "./styles/arcane.js";
import clouds from "./styles/clouds.js";
import darkness from "./styles/darkness.js";
import fog from "./styles/fog.js";
import frost from "./styles/frost.js";
import ink from "./styles/ink.js";
import parchment from "./styles/parchment.js";
import plain from "./styles/plain.js";
import stars from "./styles/stars.js";
import staticStyle from "./styles/static.js";
import { tile } from "./textures.js";

/** In the picker's order; `plain` (`fog-styles:plain`) is the registry's default. */
const STYLES = { plain, fog, clouds, darkness, stars, parchment, ink, frost, arcane, static: staticStyle };

/**
 * A layer whose tile the core draws (its own cache, for CSS) as a copy of the plugin's tile under
 * the same key. A base paints some of its layers' tiles too (`fog-mist-1`), so each is
 * generated once, not once per cache.
 *
 * One key is one picture: a base and a layer that use the same key draw it with the same calls at
 * the same size (the plugin's test compares the pictures). A tile of another size under the key
 * isn't copied; the layer then draws its own.
 * @param {import("../../static/table/js/objects/fogStyles/index.js").FogLayer} layer
 */
export const sharedTile = (layer) => ({
  ...layer,
  draw: (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => {
    const canvas = tile(layer.texture, size, layer.draw);
    if (canvas.width === size) ctx.drawImage(canvas, 0, 0, size, size);
    else layer.draw(ctx, size);
  },
});

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    for (const [name, style] of Object.entries(STYLES)) {
      const layers = style.layers?.map(sharedTile);
      ctx.registry.fogStyles.register(name, { ...style, ...(layers ? { layers } : {}), label: `fog.style.${name}` });
    }
  },
};

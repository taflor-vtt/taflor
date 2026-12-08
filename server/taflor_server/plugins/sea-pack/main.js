// @ts-check
/**
 * The bundled plugin `sea-pack` (decision D18): the seafaring entries of many catalogues, moved
 * out of the core in one piece. It is bundled and on for every game, but it is no base plugin. Its
 * persisted ids are `sea-pack:<name>` (SPEC §7.11), like every plugin's, and migration 0002
 * renamed what was stored bare.
 *
 * Its entries keep the core's labels (`effect.seagulls`, ...) and the Performance switches of
 * their catalogues (`table-effect`, `image-frames`, `token-frames`, ...): it declares no switch
 * of its own, so a switch that is off stays off for the sea entries too.
 */
import { SEA_CURSORS } from "./cursors.js";
import { SEA_EFFECTS } from "./diceEffects.js";
import { SEA_SKINS } from "./diceSkins.js";
import { SEA } from "./effects.js";
import deepwater from "./fog/deepwater.js";
import seachart from "./fog/seachart.js";
import { tile } from "./fog/textures.js";
import { IMAGE_FRAMES_SEA } from "./imageFrames.js";
import { useLabels } from "./labels.js";
import { EFFECTS, POSITIONS } from "./markers.js";
import { ANCHOR, MOTIONS, STYLES } from "./paths.js";
import { SEA_PINGS } from "./pings.js";
import { SEA_BUILDERS } from "./tokenFrames.js";

/**
 * A layer whose tile the core draws (its own cache, for CSS) as a copy of the plugin's tile under
 * the same key. A base paints some of its layers' tiles too (`deepwater-swell-1`), so each is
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

/** The wake: a ship's wake behind the tokens a user moves (its look in `sea-pack.css`). */
export const WAKE = Object.freeze({ label: "trail.wake", spacing: 9, lifetime: 1800, scatter: 0 });

/** The dice pickers' group of the sea skins and effects, after the dice-skins plugin's seven. */
export const SEAFARING_GROUP = "sea-pack:dice-seafaring";

/** The path style picker's group of the sea styles, after the `paths` plugin's six. */
export const PATH_SEA_GROUP = "sea-pack:path-sea";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    useLabels(ctx.plugin.t);
    const registry = ctx.registry;
    for (const [name, def] of Object.entries(SEA)) registry.tableEffects.register(name, def);
    for (const { name, placement, animated, render } of IMAGE_FRAMES_SEA) {
      // An animated frame moves under the core's switch (R-4).
      const perf = animated ? { perfKey: "image-frames" } : {};
      registry.imageFrames.register(name, { label: `imageFrame.${name}`, placement, animated, ...perf, render });
    }
    for (const [name, style] of Object.entries({ seachart, deepwater })) {
      registry.fogStyles.register(name, { ...style, layers: style.layers?.map(sharedTile), label: `fog.style.${name}` });
    }
    for (const [name, build] of Object.entries(SEA_BUILDERS)) {
      registry.tokenFrames.register(name, { label: `frame.${name}`, animated: true, perfKey: "token-frames", build });
    }
    registry.notePapers.register("wanted", { label: "note.style.wanted", font: "sea-pack:pirate" });
    registry.notePapers.register("logbook", { label: "note.style.logbook", font: "papers:oldprint" });
    // Its face is the stylesheet's (sea-pack.css, `data-note-font`).
    registry.noteFonts.register("pirate", { label: "note.font.pirate" });
    for (const [name, markup] of Object.entries(SEA_PINGS)) registry.pingStyles.register(name, { label: `ping.style.${name}`, markup });
    for (const [name, shape] of Object.entries(SEA_CURSORS)) registry.cursorStyles.register(name, { label: `cursor.style.${name}`, ...shape });
    registry.trails.register("wake", { ...WAKE });
    registry.groups.register("path-sea", { label: "path.group.sea", order: 70 });
    Object.entries(STYLES).forEach(([name, def], index) => {
      registry.pathStyles.register(name, { ...def, group: PATH_SEA_GROUP, order: 350 + index * 10 });
    });
    for (const [name, def] of Object.entries(MOTIONS)) registry.pathMotions.register(name, { label: `path.motion.${name}`, ...def });
    registry.pathMarkers.register("anchor", ANCHOR);
    // The marker styles, in the core's marker groups after the markers plugin's (their order).
    const positions = Object.entries(POSITIONS).map(([name, art], index) => /** @type {const} */ ([name, { ...art, order: 110 + index * 10 }]));
    for (const [name, art] of positions) registry.markerStyles.register(name, { group: "marker-position", label: `marker.style.${name}`, ...art });
    for (const [name, def] of Object.entries(EFFECTS)) registry.markerStyles.register(name, { group: "marker-effect", label: `marker.style.${name}`, ...def });
    registry.groups.register("dice-seafaring", { label: "dice.family.seafaring", order: 7 });
    for (const [name, def] of Object.entries(SEA_SKINS)) {
      registry.diceSkins.register(name, { label: `dice.skin.${name}`, ...def });
    }
    for (const [name, play] of Object.entries(SEA_EFFECTS)) {
      registry.diceEffects.register(name, { label: `dice.effect.${name}`, group: SEAFARING_GROUP, play });
    }
  },
};

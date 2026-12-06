// @ts-check
// The Performance switches first: the animated seafaring frames name `image-frames` (R-4).
import { cssId } from "../plugins/ids.js";
import "../effectSettings.js";
import { registries } from "../plugins/registry.js";

/**
 * Image frames: a decoration the GM puts around an image or battlemap (`data.imageFrame`, set in
 * the inspector; the server checks the name against `protocol.image_frames()`). `ImageObject` owns
 * the frame layer, `<div class="table-image-frame if-<name>" data-placement="inner|outer">`,
 * the last child of the image's content, above the image, its effect and its grid. It never
 * takes pointer input and never changes the object's bounds: selection and handles stay on the
 * image.
 *
 * - "inner" frames lie over the image's edge (`inset: 0`), "outer" frames around it
 *   (`inset: calc(-1 * var(--if-t))`). In the layer's own coordinates both draw their band
 *   between the layer's edge and `thickness` inside it.
 * - The layer carries `--if-w` / `--if-h` (image size), `--if-t` (thickness) and `--if-lw` /
 *   `--if-lh` (layer size), all in world px.
 * - The frames are the `imageFrames` registry's (SPEC §7.6): the bundled `image-frames` plugin
 *   brings wood to tape, the sea-pack plugin the seafaring ones.
 *   A def's `render(layer, box, source)` fills the layer (`@taflor/api` `frames.image` has the
 *   contract and the drawing helpers); its colours are custom properties on `.if-<name>` in its
 *   CSS. An id nothing registered draws no frame (R-2) and stays stored.
 * - Motion is CSS on transform and opacity only; table.css pauses it where it is with reduced
 *   motion or the "reduce effects" switch (and while the camera moves), so a frame must look
 *   right at any point of its animation.
 */

/** @typedef {import("../api/imageFrames.js").FramePlacement} FramePlacement */
/** @typedef {import("../api/imageFrames.js").FrameBox} FrameBox */
/** @typedef {import("../api/imageFrames.js").FrameSource} FrameSource */
/** @typedef {import("../api/imageFrames.js").ImageFrameDef} ImageFrameDef */
/**
 * A registered frame: its def's fields, and its id as `name`.
 * @typedef {{name: string, placement: FramePlacement, animated: boolean, render: ImageFrameDef["render"]}} ImageFrame
 */

/** The image frames by id (R-1: the plugins' entries under their persisted ids). */
export const IMAGE_FRAMES = /** @type {import("../plugins/registry.js").Registry<ImageFrameDef>} */ (registries.registry("imageFrames"));

/**
 * Thickness: 7 % of the image's shorter side, at least 6 and at most 128 world px, so a token-
 * sized image gets a visible frame and a 5000 px battlemap a slim one. A tiny image (below
 * 24 px) keeps at least half of itself free: the frame takes at most a quarter of each side.
 */
const THICKNESS_RATIO = 0.07;
const MIN_THICKNESS = 6;
const MAX_THICKNESS = 128;

/**
 * @param {number} width  image size, world px
 * @param {number} height
 */
export function frameThickness(width, height) {
  const side = Math.max(0, Math.min(width, height));
  const thickness = Math.min(MAX_THICKNESS, Math.max(MIN_THICKNESS, Math.round(side * THICKNESS_RATIO)));
  return Math.max(1, Math.min(thickness, Math.floor(side / 4)));
}

/**
 * The frame name in an image's `data` that something registered, or null (none, R-2).
 * @param {Record<string, any> | null | undefined} data
 * @returns {string | null}
 */
export function readImageFrame(data) {
  const name = data && data.imageFrame;
  return typeof name === "string" && IMAGE_FRAMES.has(name) ? name : null;
}

/**
 * The frames to offer, in registration order (the core's first, then the plugins').
 * @returns {ImageFrame[]}
 */
export function imageFrameList() {
  return IMAGE_FRAMES.list().map(({ id, def }) => ({ name: id, placement: def.placement, animated: def.animated, render: def.render }));
}

/**
 * @param {string | null | undefined} name
 * @returns {ImageFrame | null}
 */
export function getImageFrame(name) {
  const def = name ? IMAGE_FRAMES.get(name) : undefined;
  return name && def ? { name, placement: def.placement, animated: def.animated, render: def.render } : null;
}

/** An empty frame layer; `drawImageFrame` fills it. */
export function createFrameLayer() {
  const layer = document.createElement("div");
  layer.className = "table-image-frame";
  layer.setAttribute("aria-hidden", "true");
  return layer;
}

/**
 * Draw frame `name` on `layer` for an image of width × height world px.
 * @param {HTMLElement} layer
 * @param {ImageFrame} frame
 * @param {number} width
 * @param {number} height
 * @param {FrameSource} [source]
 */
export function drawImageFrame(layer, frame, width, height, source = { url: null }) {
  const box = { width, height, thickness: frameThickness(width, height) };
  const { width: layerWidth, height: layerHeight } = layerSize(frame, box);
  layer.className = `table-image-frame if-${cssId(frame.name)}`;
  layer.dataset.placement = frame.placement;
  const style = layer.style;
  style.setProperty("--if-w", `${width}px`);
  style.setProperty("--if-h", `${height}px`);
  style.setProperty("--if-t", `${box.thickness}px`);
  style.setProperty("--if-lw", `${layerWidth}px`);
  style.setProperty("--if-lh", `${layerHeight}px`);
  frame.render(layer, box, source);
}

/**
 * The layer's size: the image's, or for an outer frame the image's and the frame on each side.
 * @param {{placement: FramePlacement}} frame
 * @param {FrameBox} box
 */
function layerSize(frame, box) {
  const grow = frame.placement === "outer" ? 2 * box.thickness : 0;
  return { width: box.width + grow, height: box.height + grow };
}

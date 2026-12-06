// @ts-check

/**
 * The tiles of the fog styles' moving layers (`fogOverlay.js`): a layer's `draw` is drawn into a
 * small canvas once per key and shown as a CSS background (`tileUrl`, a PNG object URL kept for
 * the page's life: there are only a few). The styles paint their own textures (the fog-styles
 * and sea-pack plugins).
 */

/** @type {Map<string, HTMLCanvasElement>} */
const tiles = new Map();
/** @type {Map<string, Promise<string>>} */
const urls = new Map();

/**
 * A tile canvas, drawn once per key.
 * @param {string} key
 * @param {number} size  px per side
 * @param {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 */
export function tile(key, size, draw) {
  let canvas = tiles.get(key);
  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    draw(/** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d")), size);
    tiles.set(key, canvas);
  }
  return canvas;
}

/**
 * The tile as an image URL for CSS.
 * @param {string} key
 * @param {number} size
 * @param {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 * @returns {Promise<string>}
 */
export function tileUrl(key, size, draw) {
  let url = urls.get(key);
  if (!url) {
    const canvas = tile(key, size, draw);
    url = new Promise((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(URL.createObjectURL(blob)) : reject(new Error("fog texture"))), "image/png"),
    );
    urls.set(key, url);
  }
  return url;
}

/** How long `afterFirstFrame` waits for the main thread to be idle, in ms. */
const IDLE_TIMEOUT = 500;

/**
 * Runs `callback` once the next frame is on screen and the main thread is idle (at most
 * `IDLE_TIMEOUT` ms later), so building textures doesn't hold up the table's first picture.
 * @param {() => void} callback
 */
export function afterFirstFrame(callback) {
  requestAnimationFrame(() => {
    if (typeof requestIdleCallback === "function") requestIdleCallback(() => callback(), { timeout: IDLE_TIMEOUT });
    else setTimeout(callback, 0);
  });
}

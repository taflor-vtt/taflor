// @ts-check
import { registries, RegistryError } from "./plugins/registry.js";

/**
 * The table cloth's patterns: the defs of the `clothPatterns` registry (SPEC §7.6), which the
 * bundled content plugin `cloth-patterns` fills from its `patterns.json` (`plugins/cloth-patterns/`,
 * sources and licences in its `LICENSE.md`). A tile is a seamless SVG, white with alpha, so it
 * takes any colour (`patternImage`); `tile` is its URL with the plugin's asset version (the loader
 * makes it with `ctx.plugin.assetUrl`). `size` is the tile in world px at scale 1; `detail` the
 * size of its features (a board, a hexagon, a motif), which decides when it fades out as the table
 * zooms out (see `ClothPattern.js`). The server takes the same keys
 * (`table_settings.pattern_keys()`), plus `image` (the uploaded cloth image, see `Cloth.js`).
 *
 * `noise`: the tile draws noise with filters of its own (feTurbulence), which Firefox draws slowly
 * at large sizes; up to this many device px on screen it stays an SVG there, above it shows as a
 * bitmap (see `bakePattern`, `ClothPattern.js`). The limit follows how fast the filters are: one
 * draw in Firefox at 512 px takes grain 20 ms, marble 38 ms and topo 50 ms (about 4× that in the
 * page, at every new size), at 256 px 7–12 ms.
 *
 * @typedef {{label: import("./i18n.js").LabelKey, tile: string, size: [number, number], detail: number, noise?: number}} ClothPattern
 */

/** The `clothPatterns` registry. */
export function clothPatterns() {
  return /** @type {import("./plugins/registry.js").Registry<ClothPattern>} */ (registries.registry("clothPatterns"));
}

// A content plugin's data file fills it (`DATA_DEF_REGISTRIES`): plain data, the tile an asset URL
// the cloth draws as an image (`patternImage`), which runs no script.
clothPatterns().freezeDefs();
clothPatterns().addCheck((def, id) => {
  const positive = (/** @type {unknown} */ value) => typeof value === "number" && Number.isFinite(value) && value > 0;
  const fields = new Set(["label", "tile", "size", "detail", "noise"]);
  const fine = typeof def?.label === "string" && typeof def.tile === "string" && Array.isArray(def.size) && def.size.length === 2
    && def.size.every(positive) && positive(def.detail) && (def.noise === undefined || positive(def.noise))
    && Object.keys(def).every((key) => fields.has(key));
  if (!fine) throw new RegistryError(`clothPatterns: ${id} needs a label, a tile, a size [w, h] and a detail, and may have a noise`);
});

/**
 * The registered patterns' keys, in registration order.
 * @returns {string[]}
 */
export function patternKeys() {
  return clothPatterns().ids();
}

/**
 * The def of a registered pattern, or null (the cloth image is none).
 * @param {string | null | undefined} key
 * @returns {ClothPattern | null}
 */
export function patternDef(key) {
  if (typeof key !== "string" || key === IMAGE_PATTERN) return null;
  return clothPatterns().get(key) ?? null;
}

/** The uploaded cloth image as a pattern, repeated at its own size. */
export const IMAGE_PATTERN = "image";

/**
 * @typedef {Object} PatternSettings
 * @property {boolean} enabled
 * @property {string} key  a key of the `clothPatterns` registry or `IMAGE_PATTERN`
 * @property {string | null} color  `#rrggbb`; null derives it from the background colour
 * @property {number} opacity  0…1
 * @property {number} scale  0.25…4
 */

/** @type {PatternSettings} */
export const PATTERN_DEFAULTS = { enabled: false, key: "cloth-patterns:linen", color: null, opacity: 0.3, scale: 1 };

/**
 * A table's pattern, complete (like the server's `table_settings.pattern`).
 * @param {Partial<PatternSettings> | null | undefined} pattern
 * @returns {PatternSettings}
 */
export function readPattern(pattern) {
  return { ...PATTERN_DEFAULTS, ...(pattern || {}) };
}

/** The page's skin's default pattern (`defaults.pattern`, SPEC §7.6), or null. @type {string | null} */
let skinPattern = null;

/**
 * Set the skin's default pattern (`TableSkin`'s `defaults.pattern`; null: none).
 * @param {string | null | undefined} key
 */
export function setSkinPattern(key) {
  skinPattern = typeof key === "string" && key ? key : null;
  // Every plugin's pattern goes by "<plugin>:<name>": a bare id the core doesn't have never
  // turns up later, so a skin author hears about it once.
  if (skinPattern && !skinPattern.includes(":") && !patternDef(skinPattern) && !warnedPatterns.has(skinPattern)) {
    warnedPatterns.add(skinPattern);
    console.warn(`skin: the default pattern ${JSON.stringify(skinPattern)} is no pattern; a plugin's goes by "<plugin>:<name>", such as "cloth-patterns:planks"`);
  }
}

/** The bare default patterns warned about already. @type {Set<string>} */
const warnedPatterns = new Set();

/**
 * The pattern a table shows: its own (`readPattern`), with the skin's default pattern where the
 * table never set one (`settings.unset`, which the server sends since 0.7.0): its key, and
 * switched on unless the table switched the pattern itself. A pattern chosen on purpose wins,
 * and so does a table without `unset` (an older server: every value counts as chosen). A skin
 * pattern no plugin registers is no default.
 * @param {{pattern?: Partial<PatternSettings> | null, unset?: unknown}} settings  `table.settings`
 * @param {string | null} [skin]  the skin's default pattern; the page's skin's without it
 * @returns {PatternSettings}
 */
export function tablePattern(settings, skin = skinPattern) {
  const pattern = readPattern(settings.pattern);
  const unset = Array.isArray(settings.unset) ? settings.unset : [];
  if (skin && unset.includes("pattern.key") && patternDef(skin)) {
    pattern.key = skin;
    if (unset.includes("pattern.enabled")) pattern.enabled = true;
  }
  return pattern;
}

/**
 * The tile's URL, or null for a key that isn't registered.
 * @param {string} key
 */
export function patternUrl(key) {
  return patternDef(key)?.tile ?? null;
}

/** The tiles' SVG source by key. @type {Map<string, Promise<string>>} */
const tiles = new Map();
/** `patternImage` results by key and colour. @type {Map<string, Promise<string>>} */
const images = new Map();
/**
 * `bakePattern` draws a tile in strips of at most this many pixels, each in a task of its own:
 * the slowest noise tile (topo) costs Firefox up to about 0.4 ms per 1000 px, so a strip takes up
 * to about 30 ms.
 */
const STRIP_PIXELS = 2048 * 32;

/**
 * The tile's SVG source.
 * @param {string} key
 */
function tileSource(key) {
  let tile = tiles.get(key);
  if (!tile) {
    const url = patternUrl(key);
    tile = url
      ? fetch(url).then((response) => {
          if (!response.ok) throw new Error(`pattern ${key}: ${response.status}`);
          return response.text();
        })
      : Promise.reject(new Error(`pattern ${key} is not registered`));
    tiles.set(key, tile);
    // A failed load may work next time.
    tile.catch(() => tiles.delete(key));
  }
  return tile;
}

/**
 * The pattern's tile in `color`, as a CSS image (`url("data:…")`): an SVG that draws the tile and
 * fills its shapes with the colour, keeping their alpha. This looks the same as a layer of the
 * colour masked by the tile, but a browser draws a repeated background image natively, where a
 * repeated mask made Firefox's (hardware) WebRender pan and zoom several times slower.
 * @param {string} key  a registered pattern
 * @param {string} color  `#rrggbb`
 * @returns {Promise<string>}
 */
export function patternImage(key, color) {
  const id = `${key} ${color}`;
  let image = images.get(id);
  if (!image) {
    image = tileSource(key).then((tile) => {
      const [width, height] = /** @type {ClothPattern} */ (patternDef(key)).size;
      // An SVG used as an image can't load other files, so the tile goes in as a data URL.
      const source = `data:image/svg+xml,${encodeURIComponent(tile)}`;
      const svg =
        `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
        `<filter id="c" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">` +
        `<feFlood flood-color="${color}"/><feComposite in2="SourceGraphic" operator="in"/></filter>` +
        `<image href="${source}" width="${width}" height="${height}" filter="url(#c)"/></svg>`;
      return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
    });
    images.set(id, image);
    // A failed load may work next time.
    image.catch(() => images.delete(id));
  }
  return image;
}

/**
 * A noise tile (see `noise`) in `color` as a bitmap of `size` px on its longer side, as an object URL
 * (the caller revokes it). Firefox draws an SVG image again on the main thread at every size it is
 * shown at, and a noise tile's filters make that slow (up to 0.9 s for a large tile, at every
 * camera settle and zoom step); a bitmap only has to be scaled. The tile is drawn in strips (each
 * an SVG of its own whose viewBox shows only that strip, so the filters work on the strip alone;
 * the pixels are the same as in one draw), one task each, then filled with the colour where it
 * has alpha and encoded. `cancelled` is asked between the strips.
 * @param {string} key  a registered pattern
 * @param {string} color  `#rrggbb`
 * @param {number} size
 * @param {() => boolean} cancelled
 * @returns {Promise<string | null>}  null when cancelled
 */
export async function bakePattern(key, color, size, cancelled) {
  const tile = await tileSource(key);
  const [tileWidth, tileHeight] = /** @type {ClothPattern} */ (patternDef(key)).size;
  const scale = size / Math.max(tileWidth, tileHeight);
  const width = Math.max(1, Math.round(tileWidth * scale));
  const height = Math.max(1, Math.round(tileHeight * scale));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("no canvas");
  const root = /<svg[^>]*>/.exec(tile)?.[0];
  if (!root) throw new Error(`pattern ${key}: no svg`);
  const rows = Math.max(1, Math.floor(STRIP_PIXELS / width));
  for (let top = 0; top < height; top += rows) {
    if (cancelled()) return null;
    const bottom = Math.min(height, top + rows);
    const viewTop = top / scale;
    const viewHeight = (bottom - top) / scale;
    const strip = tile.replace(
      root,
      `<svg xmlns="http://www.w3.org/2000/svg" width="${tileWidth}" height="${viewHeight}" viewBox="0 ${viewTop} ${tileWidth} ${viewHeight}" preserveAspectRatio="none">`,
    );
    const image = new Image();
    image.src = `data:image/svg+xml,${encodeURIComponent(strip)}`;
    await image.decode();
    if (cancelled()) return null;
    context.drawImage(image, 0, top, width, bottom - top);
    await new Promise((resolve) => setTimeout(resolve));
  }
  context.globalCompositeOperation = "source-in";
  context.fillStyle = color;
  context.fillRect(0, 0, width, height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve));
  if (!blob) throw new Error("no bitmap");
  return cancelled() ? null : URL.createObjectURL(blob);
}

/**
 * The pattern's colour when none is chosen: the background colour, lightened on a dark cloth
 * and darkened on a light one, so the pattern reads as part of the cloth.
 * @param {string | null | undefined} background  `#rrggbb`
 */
export function derivedPatternColor(background) {
  const match = /^#([0-9a-f]{6})$/i.exec(background || "");
  const value = match ? parseInt(match[1], 16) : 0x1b1d22;
  const rgb = [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  const luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
  const [target, amount] = luminance < 0.5 ? [255, 0.55] : [0, 0.45];
  return `#${rgb
    .map((channel) => Math.round(channel + (target - channel) * amount).toString(16).padStart(2, "0"))
    .join("")}`;
}

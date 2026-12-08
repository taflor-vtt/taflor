// @ts-check
import { shortName } from "./plugins/ids.js";
import { perBatch } from "./batch.js";
import { seededRandom } from "./math.js";
import { registries } from "./plugins/registry.js";

/**
 * Dice skins: how the dice look. Each roll is drawn in its roller's skin (`skin` of the
 * `dice.rolled` payload), a placed die in its own (`data.skin`). Face textures are drawn on
 * canvases, so no image files are needed.
 *
 * The skins are the `diceSkins` registry's (SPEC §7.6): the bundled plugin `dice-skins`
 * registers them with their families as groups (`dice-<family>`, labels `dice.family.*`). This
 * module is the core's part (decision D7b: the dice models stay core): it draws any registered
 * skin on the faces of the d6 and of the other dice, and falls back to the default, `light`, for
 * an unknown name (R-2). Without the plugin (safe mode) every die is drawn in the default's
 * plain look. The server accepts the same names (`dice.SKINS`, from the plugin's manifest).
 *
 * @typedef {Object} DiceSkin
 * @property {string} [label]  its label key, `dice.skin.<name>` by default
 * @property {string} face  face colour
 * @property {string} edge  colour towards the rounded edges
 * @property {string} pip
 * @property {string} [oneColor]  pip colour of the 1, defaults to `pip`
 * @property {number} roughness  0 (glossy) … 1 (matte)
 * @property {number} metalness
 * @property {number} [clearcoat]  a lacquer layer over the face (0…1), e.g. polished glass
 * @property {number} [clearcoatRoughness]
 * @property {"pips" | "numerals"} [glyph]  how the value is shown, pips by default
 * @property {(context: CanvasRenderingContext2D, size: number, random: () => number) => void} [paint]
 *   draws the face's material instead of the plain gradient; `random` is seeded per face
 * @property {(context: CanvasRenderingContext2D, size: number, text: string, color: string) => void} [numeral]
 *   draws a numeral face's value (centred on the face); a pips skin's is for the other dice than the d6
 * @property {(text: string) => {left: number, right: number, top: number, bottom: number}} [numeralBox]
 *   where `numeral` puts the ink of `text` on a face of size 1, for numerals that scanning their
 *   pixels would measure wrongly (the pixel skin's blocks with their shadow)
 * @property {boolean} [halo]  whether numerals on the other dice get a halo; by default those
 *   that stand out too little from the face
 * @property {(context: CanvasRenderingContext2D, x: number, y: number, radius: number, color: string,
 *   value: number) => void} [pipShape]  draws one pip of a pips face instead of the round, sunken one
 * @property {string} [group]  the skin picker's group (R-3), `dice-<family>`
 */

const NUMERAL_FONT = 'Georgia, "Times New Roman", "DejaVu Serif", serif';

export const DEFAULT_SKIN = "dice-skins:light";

/** Pip centres on a 3×3 grid (0…2) for each face value; 0 is a blank face. */
const PIPS = {
  0: [],
  1: [[1, 1]],
  2: [[0, 0], [2, 2]],
  3: [[0, 0], [1, 1], [2, 2]],
  4: [[0, 0], [2, 0], [0, 2], [2, 2]],
  5: [[0, 0], [2, 0], [1, 1], [0, 2], [2, 2]],
  6: [[0, 0], [2, 0], [0, 1], [2, 1], [0, 2], [2, 2]],
};

/** @type {Map<string, HTMLCanvasElement>} */
const faceCache = new Map();

/**
 * The skin of the default (`light`) as the core draws it when no plugin has registered it (safe
 * mode, a page without plugins): plain ivory with dark pips.
 * @type {DiceSkin}
 */
const FALLBACK_SKIN = Object.freeze({ face: "#f3ecdc", edge: "#d2c6aa", pip: "#262019", oneColor: "#8c1d18", roughness: 0.5, metalness: 0 });

/** The `diceSkins` registry (SPEC §7.6); its default for an unknown id is `light` (R-2). */
const SKINS = /** @type {import("./plugins/registry.js").Registry<DiceSkin>} */ (registries.registry("diceSkins"));

/** Names of the skins, in the order they were registered. */
export function diceSkinNames() {
  return SKINS.ids();
}

/**
 * The picker group of a skin (`dice-<family>`), or null for an unknown skin's default without
 * a group.
 * @param {string} name
 * @returns {string | null}
 */
export function diceSkinFamily(name) {
  const group = diceSkin(name).skin.group;
  return typeof group === "string" && registries.groups.has(group) ? group : null;
}

/**
 * The skin picker's groups in their order, each with its label key and its skins in their
 * order; skins without a known group come last, under the group `null`.
 * @returns {{group: string | null, label: string | null, names: string[]}[]}
 */
export function diceSkinGroups() {
  return SKINS.grouped(registries.groups).map(({ group, entries }) => ({
    group,
    label: diceSkinGroupLabel(group),
    names: entries.map((entry) => entry.id),
  }));
}

/**
 * The label key of a skin picker group, or null for none.
 * @param {string | null} group
 * @returns {string | null}
 */
export function diceSkinGroupLabel(group) {
  return group === null ? null : registries.groups.get(group)?.label ?? null;
}

/**
 * Call `handler` once after skins or groups were registered or dropped (a plugin activates or
 * stops after the pickers are built); several changes at a time give one call.
 * @param {() => void} handler
 * @returns {() => void}  stops listening
 */
export function onDiceSkinsChange(handler) {
  const changed = perBatch(handler);
  const offSkins = SKINS.on("change", changed);
  const offGroups = registries.groups.on("change", changed);
  return () => {
    offSkins();
    offGroups();
  };
}

/**
 * A skin's label key (`dice.skin.<name>` for the bundled ones).
 * @param {string} name
 */
export function diceSkinLabel(name) {
  return SKINS.get(name)?.label || `dice.skin.${shortName(name)}`;
}

/**
 * A skin's name as the pickers show it: its label in its owner's labels (`Registry.label`), else
 * the core's `dice.skin.<name>`, else the name.
 * @param {string} name
 */
export function diceSkinText(name) {
  return SKINS.label(name, `dice.skin.${shortName(name)}`);
}

/**
 * The text of a skin picker group (its label in its owner's labels), or null for none.
 * @param {string | null} group
 * @returns {string | null}
 */
export function diceSkinGroupText(group) {
  return group === null || !registries.groups.has(group) ? null : registries.groups.label(group);
}

/**
 * The skin of a name: the registry's entry, the default's for an unknown name (R-2), and
 * without any registered skin the default's plain look. Stored data keeps its name.
 * @param {string | null | undefined} name
 * @returns {{name: string, skin: DiceSkin}}
 */
export function diceSkin(name) {
  const entry = SKINS.resolve(name);
  return entry ? { name: entry.id, skin: entry.def } : { name: DEFAULT_SKIN, skin: FALLBACK_SKIN };
}

/**
 * The face texture of one value in a skin (cached; do not draw on it).
 * @param {string | null | undefined} name
 * @param {number} value  1…6, or 0 for a blank face
 * @param {number} [size]  px
 */
export function faceCanvas(name, value, size = 256) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${value}:${size}`;
  let canvas = faceCache.get(cacheKey);
  if (canvas) return canvas;
  canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  // Face: lighter in the middle, towards the edge colour at the rounded rim.
  if (skin.paint) {
    context.save();
    skin.paint(context, size, seededRandom(`${key}:${value}`));
    context.restore();
  }
  const gradient = context.createRadialGradient(size / 2, size / 2, size * 0.2, size / 2, size / 2, size * 0.75);
  gradient.addColorStop(0, skin.paint ? "rgba(0, 0, 0, 0)" : skin.face);
  gradient.addColorStop(0.7, skin.paint ? "rgba(0, 0, 0, 0)" : skin.face);
  gradient.addColorStop(1, skin.edge);
  context.fillStyle = gradient;
  context.fillRect(0, 0, size, size);
  const color = value === 1 && skin.oneColor ? skin.oneColor : skin.pip;
  if (skin.glyph === "numerals") {
    if (value >= 1) {
      context.save();
      (skin.numeral || plainNumeral)(context, size, String(Math.round(value)), color);
      context.restore();
      // A bar under the 6, so that it never reads as a 9 upside down.
      if (Math.round(value) === 6) {
        context.fillStyle = color;
        context.beginPath();
        context.roundRect(size * 0.4, size * 0.82, size * 0.2, size * 0.04, size * 0.02);
        context.fill();
      }
    }
    faceCache.set(cacheKey, canvas);
    return canvas;
  }
  // Pips: slightly sunken, with a soft shadow on the upper rim.
  const pips = PIPS[/** @type {0|1|2|3|4|5|6} */ (Math.min(6, Math.max(0, Math.round(value))))];
  const radius = size * (value === 1 ? 0.12 : 0.085);
  const step = size * 0.27;
  for (const [column, row] of pips) {
    const x = size / 2 + (column - 1) * step;
    const y = size / 2 + (row - 1) * step;
    if (skin.pipShape) {
      context.save();
      skin.pipShape(context, x, y, radius, color, value);
      context.restore();
      continue;
    }
    context.beginPath();
    context.arc(x, y - size * 0.008, radius * 1.08, 0, Math.PI * 2);
    context.fillStyle = "rgba(0, 0, 0, 0.25)";
    context.fill();
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
    context.fillStyle = color;
    context.fill();
  }
  faceCache.set(cacheKey, canvas);
  return canvas;
}

/**
 * One numeral on a face of another shape than the d6's square (see `polygonFaceCanvas`).
 * @typedef {Object} FaceGlyph
 * @property {number} value
 * @property {number} x  where the middle of the numeral's ink goes, cell px
 * @property {number} y
 * @property {number} size  drawn as the skin draws it on a square face of this many px
 * @property {number} angle  rad, clockwise; 0 is upright in the cell
 * @property {number} [stretch]  along the numeral's up direction (1 by default)
 *
 * @typedef {Object} FaceLayout
 * @property {number} size  of the square cell, px
 * @property {number[][]} outline  the face's sharp corners in order around it, cell px
 * @property {number[][]} flat  where its flat part ends and the rounded edge begins
 * @property {FaceGlyph[]} glyphs
 * @property {string} seed  of the material's pattern
 */

/** Height and gap of the bar under a 6 or a 9 on the other dice, of the numeral's size. */
const MARK_HEIGHT = 0.045;
const MARK_GAP = 0.04;

/** @type {Map<string, {left: number, right: number, top: number, bottom: number}>} */
const extentCache = new Map();

/**
 * The ink box of a numeral in the book font, as `numeral`s draw it on a square face of size 1,
 * the bar under a lone 6 or 9 included: dice of other shapes fit the widest one of a type into
 * their faces. The glow and outline of some skins reach a little beyond it.
 * @param {string} text
 */
export function numeralExtent(text) {
  let extent = extentCache.get(text);
  if (extent) return extent;
  const size = 200;
  const context = /** @type {CanvasRenderingContext2D} */ (document.createElement("canvas").getContext("2d"));
  setNumeralFont(context, size);
  const metrics = context.measureText(text);
  extent = {
    left: (size / 2 - metrics.actualBoundingBoxLeft) / size,
    right: (size / 2 + metrics.actualBoundingBoxRight) / size,
    top: (size * 0.53 - metrics.actualBoundingBoxAscent) / size,
    bottom: (size * 0.53 + metrics.actualBoundingBoxDescent) / size,
  };
  if (marked(text)) extent.bottom += MARK_GAP + MARK_HEIGHT;
  extentCache.set(text, extent);
  return extent;
}

/** Size of the canvas a skin's numeral is measured on, px. */
const INK_SIZE = 160;
/** A skin whose numerals are drawn smaller than this, of the book font, is scaled up to it. */
const SMALL_INK = 0.85;
/** Below this contrast ratio of numeral and face colour a numeral gets a halo. */
const LOW_CONTRAST = 2.5;

/** @type {Map<string, {left: number, right: number, top: number, bottom: number, scale: number}>} */
const glyphCache = new Map();

/**
 * Where a skin's numeral really puts its ink on a square face of size 1 (without the bar under a
 * 6 or 9), and how much to scale it so it is as big as the book font's (1 for most skins; the
 * clockwork's dial numerals are drawn smaller). A skin with `numeralBox` says it, the others'
 * numerals are drawn once and scanned (cached).
 * @param {string} name  a skin
 * @param {string} text
 */
function glyphBox(name, text) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${text}`;
  let box = glyphCache.get(cacheKey);
  if (box) return box;
  if (skin.numeralBox) {
    // The skin knows where its numerals' ink goes (the pixel skin's blocks).
    box = { ...skin.numeralBox(text), scale: 1 };
  } else {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = INK_SIZE;
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d", { willReadFrequently: true }));
    numeralOf(skin)(context, INK_SIZE, text, skin.pip);
    const pixels = context.getImageData(0, 0, INK_SIZE, INK_SIZE).data;
    let [left, top, right, bottom] = [INK_SIZE, INK_SIZE, -1, -1];
    for (let y = 0; y < INK_SIZE; y++) {
      for (let x = 0; x < INK_SIZE; x++) {
        // Half opaque and more: the numeral, not its glow.
        if (pixels[(y * INK_SIZE + x) * 4 + 3] < 128) continue;
        left = Math.min(left, x);
        right = Math.max(right, x + 1);
        top = Math.min(top, y);
        bottom = Math.max(bottom, y + 1);
      }
    }
    const font = numeralExtent(text);
    const fontBottom = font.bottom - (marked(text) ? MARK_GAP + MARK_HEIGHT : 0);
    if (right < 0) {
      box = { ...font, bottom: fontBottom, scale: 1 };
    } else {
      box = { left: left / INK_SIZE, right: right / INK_SIZE, top: top / INK_SIZE, bottom: bottom / INK_SIZE, scale: 1 };
      const inkHeight = box.bottom - box.top;
      const fontHeight = fontBottom - font.top;
      if (inkHeight < fontHeight * SMALL_INK) {
        box.scale = Math.min(1.5, fontHeight / inkHeight, (font.right - font.left) / (box.right - box.left));
      }
    }
  }
  glyphCache.set(cacheKey, box);
  return box;
}

/**
 * How a skin draws a numeral: its own way, the book font for numeral skins, sunk in like the
 * pips for pips skins.
 * @param {DiceSkin} skin
 */
function numeralOf(skin) {
  return skin.numeral || (skin.glyph === "numerals" ? plainNumeral : pipNumeral);
}

/**
 * Whether a skin's numerals stand out too little from its face (bloodmoon's dark silhouettes,
 * doubloon's struck gold): on the small faces of the other dice they get a halo. A skin's own
 * `halo` decides for it.
 * @param {DiceSkin} skin
 */
function needsHalo(skin) {
  if (typeof skin.halo === "boolean") return skin.halo;
  const a = luminance(skin.pip);
  const b = luminance(skin.face);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) < LOW_CONTRAST;
}

/**
 * Relative luminance of a #rrggbb colour (WCAG).
 * @param {string} hex
 */
function luminance(hex) {
  const value = Number.parseInt(hex.slice(1, 7), 16);
  const [r, g, b] = [16, 8, 0].map((shift) => {
    const channel = ((value >> shift) & 255) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** @param {string} text  a 6 or a 9 alone gets a bar, so it never reads as the other upside down */
function marked(text) {
  return text === "6" || text === "9";
}

/**
 * A face of a d4, d8, d10, d12 or d20 in a skin: the material over the whole cell, the face's
 * rim shaded towards the skin's edge colour, and its numerals in the skin's numeral style
 * (pips skins get plain numerals in their pip colour). Not cached: the dice models keep the
 * atlas they copy it into.
 * @param {string | null | undefined} name
 * @param {FaceLayout} layout
 */
export function polygonFaceCanvas(name, layout) {
  const { skin } = diceSkin(name);
  const { size, outline, flat, glyphs, seed } = layout;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  if (skin.paint) {
    // One of a few swatches of the material, turned and mirrored at random: painting every
    // face of every die anew took seconds for the elaborate skins.
    const random = seededRandom(seed);
    const swatch = materialSwatch(name, Math.floor(random() * SWATCHES));
    context.save();
    context.translate(size / 2, size / 2);
    context.rotate(Math.floor(random() * 4) * (Math.PI / 2));
    context.scale(random() < 0.5 ? -1 : 1, 1);
    context.drawImage(swatch, -size / 2, -size / 2, size, size);
    context.restore();
  } else {
    context.fillStyle = skin.face;
    context.fillRect(0, 0, size, size);
  }
  shadeRim(context, size, outline, flat, skin.edge);
  const halo = needsHalo(skin);
  for (const glyph of glyphs) {
    const text = String(glyph.value);
    const color = glyph.value === 1 && skin.oneColor ? skin.oneColor : skin.pip;
    const box = glyphBox(name || "", text);
    // The size the skin draws this numeral at, so its ink matches the book font's.
    const size = glyph.size * box.scale;
    const bottom = marked(text) ? box.bottom + (MARK_GAP + MARK_HEIGHT) / box.scale : box.bottom;
    context.save();
    context.translate(glyph.x, glyph.y);
    context.rotate(glyph.angle);
    context.scale(1, glyph.stretch || 1);
    // The middle of the ink (and bar) on the glyph's point; the numerals draw on a face of
    // `size` px, at their own scale, so their blurs and widths stay as on the d6.
    context.translate(-((box.left + box.right) / 2) * size, -((box.top + bottom) / 2) * size);
    if (halo) {
      // A soft rim in the opposite brightness, under the numeral.
      setNumeralFont(context, size);
      context.lineJoin = "round";
      context.lineWidth = size * 0.07;
      context.strokeStyle = luminance(color) > 0.3 ? "rgba(30, 18, 4, 0.75)" : "rgba(255, 226, 200, 0.7)";
      context.shadowColor = context.strokeStyle;
      context.shadowBlur = size * 0.04;
      context.strokeText(text, size / 2, size * 0.53);
      context.shadowColor = "transparent";
    }
    context.save();
    numeralOf(skin)(context, size, text, color);
    context.restore();
    if (marked(text)) {
      context.fillStyle = color;
      context.beginPath();
      const middle = (box.left + box.right) / 2;
      context.roundRect((middle - 0.1 / box.scale) * size, (box.bottom + MARK_GAP / box.scale) * size, (0.2 / box.scale) * size, (MARK_HEIGHT / box.scale) * size, (0.02 / box.scale) * size);
      if (halo) context.stroke();
      context.fill();
    }
    context.restore();
  }
  return canvas;
}

/** Material swatches per skin for the faces of the other dice, and their size in px. */
const SWATCHES = 3;
const SWATCH_SIZE = 256;

/** @type {Map<string, HTMLCanvasElement>} */
const swatchCache = new Map();

/**
 * A skin's material without a numeral (cached).
 * @param {string | null | undefined} name
 * @param {number} variant  0…SWATCHES - 1, each seeded on its own
 */
function materialSwatch(name, variant) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${variant}`;
  let canvas = swatchCache.get(cacheKey);
  if (canvas) return canvas;
  canvas = document.createElement("canvas");
  canvas.width = canvas.height = SWATCH_SIZE;
  // In memory, not on the GPU: the per-pixel painters read their canvas back.
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d", { willReadFrequently: true }));
  context.fillStyle = skin.face;
  context.fillRect(0, 0, SWATCH_SIZE, SWATCH_SIZE);
  skin.paint?.(context, SWATCH_SIZE, seededRandom(`${key}:swatch:${variant}`));
  swatchCache.set(cacheKey, canvas);
  return canvas;
}

/**
 * Towards each edge of the face the edge colour comes in, as on the d6 towards its rim; outside
 * the face (which only the filtering of far away dice reaches) it is the edge colour.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {number[][]} outline
 * @param {number[][]} flat
 * @param {string} edge
 */
function shadeRim(context, size, outline, flat, edge) {
  const centre = outline.reduce((sum, [x, y]) => [sum[0] + x / outline.length, sum[1] + y / outline.length], [0, 0]);
  const flatCentre = flat.reduce((sum, [x, y]) => [sum[0] + x / flat.length, sum[1] + y / flat.length], [0, 0]);
  context.save();
  context.beginPath();
  context.rect(0, 0, size, size);
  polygonPath(context, outline);
  context.fillStyle = edge;
  context.fill("evenodd");
  context.restore();
  outline.forEach((a, index) => {
    const b = outline[(index + 1) % outline.length];
    // Inward normal of the edge, and how far in the flat face starts.
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const normal = [(a[1] - b[1]) / length, (b[0] - a[0]) / length];
    if (normal[0] * (centre[0] - a[0]) + normal[1] * (centre[1] - a[1]) < 0) {
      normal[0] = -normal[0];
      normal[1] = -normal[1];
    }
    const flatA = flat[index];
    const inset = Math.max(1, normal[0] * (flatA[0] - a[0]) + normal[1] * (flatA[1] - a[1]));
    const reach = Math.min(inset * 1.6, Math.hypot(flatCentre[0] - a[0], flatCentre[1] - a[1]) * 0.5);
    const gradient = context.createLinearGradient(a[0], a[1], a[0] + normal[0] * reach, a[1] + normal[1] * reach);
    gradient.addColorStop(0, rgba(edge, 0.95));
    gradient.addColorStop(0.55, rgba(edge, 0.45));
    gradient.addColorStop(1, rgba(edge, 0));
    context.save();
    context.beginPath();
    context.moveTo(centre[0], centre[1]);
    context.lineTo(a[0], a[1]);
    context.lineTo(b[0], b[1]);
    context.closePath();
    context.clip();
    context.fillStyle = gradient;
    context.fillRect(0, 0, size, size);
    context.restore();
  });
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number[][]} points
 */
function polygonPath(context, points) {
  points.forEach(([x, y], index) => (index ? context.lineTo(x, y) : context.moveTo(x, y)));
  context.closePath();
}

/**
 * @param {string} hex  #rrggbb
 * @param {number} alpha
 */
function rgba(hex, alpha) {
  const value = Number.parseInt(hex.slice(1, 7), 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

/**
 * A pips skin's numeral: in the pip colour and sunk in like its pips, with a soft shadow on the
 * upper rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function pipNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(0, 0, 0, 0.25)";
  context.lineWidth = size * 0.02;
  context.strokeText(text, x, y - size * 0.008);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 */
function setNumeralFont(context, size) {
  context.font = `bold ${Math.round(size * 0.56)}px ${NUMERAL_FONT}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function plainNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  context.fillStyle = color;
  context.fillText(text, size / 2, size * 0.53);
}

// @ts-check
/**
 * sea-pack's dice skins (sea glass to jolly roger) with their painters, in the group
 * `sea-pack:dice-seafaring`.
 *
 * The few painters they share with the `dice-skins` plugin's skins are copies here, so neither
 * imports the other.
 */

/** @typedef {import("../../static/table/js/diceSkins.js").DiceSkin} DiceSkin */

/** Numerals in a book face, which every system has in some form. */
const NUMERAL_FONT = 'Georgia, "Times New Roman", "DejaVu Serif", serif';

/**
 * @param {string} hex  #rrggbb
 * @param {number} alpha
 */
function rgba(hex, alpha) {
  const value = Number.parseInt(hex.slice(1, 7), 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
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
 * Soft round blots of one colour, e.g. patina or mottling.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 * @param {{count: number, rgb: string, alpha: [number, number], radius: [number, number],
 *   edgeBias?: number}} options  `edgeBias` 0…1: how much blots prefer the rim
 */
function blots(context, size, random, { count, rgb, alpha, radius, edgeBias = 0 }) {
  for (let i = 0; i < count; i++) {
    let x = random() * size;
    let y = random() * size;
    if (random() < edgeBias) {
      // Pushed out towards the nearest side.
      const side = Math.floor(random() * 4);
      const along = random() * size;
      const depth = random() * size * 0.18;
      [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    }
    const r = size * (radius[0] + random() * (radius[1] - radius[0]));
    const blot = context.createRadialGradient(x, y, 0, x, y, r);
    blot.addColorStop(0, `rgba(${rgb}, ${alpha[0] + random() * (alpha[1] - alpha[0])})`);
    blot.addColorStop(1, `rgba(${rgb}, 0)`);
    context.fillStyle = blot;
    context.fillRect(0, 0, size, size);
  }
}

/**
 * Ink: a crisp dark numeral with a soft pressed edge.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function inkNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  context.shadowColor = "rgba(255, 255, 255, 0.7)";
  context.shadowOffsetY = size * 0.008;
  context.shadowBlur = size * 0.01;
  context.fillStyle = color;
  context.fillText(text, size / 2, size * 0.53);
}

/**
 * A numeral of light: a soft halo in the glow colour around a pale core.
 * @param {Record<string, string>} glows  glow colour per numeral colour
 * @returns {(context: CanvasRenderingContext2D, size: number, text: string, color: string) => void}
 */
function glowNumeral(glows) {
  return (context, size, text, color) => {
    setNumeralFont(context, size);
    const x = size / 2;
    const y = size * 0.53;
    const glow = glows[color] || color;
    context.shadowColor = glow;
    context.shadowBlur = size * 0.08;
    context.fillStyle = glow;
    context.fillText(text, x, y);
    context.shadowBlur = size * 0.03;
    context.fillStyle = color;
    context.fillText(text, x, y);
    // A dark rim keeps the glow readable on bright spots.
    context.shadowColor = "transparent";
    context.lineJoin = "round";
    context.strokeStyle = "rgba(0, 0, 0, 0.35)";
    context.lineWidth = Math.max(1, size * 0.006);
    context.strokeText(text, x, y);
  };
}

/**
 * A soft pale patch behind the numeral, so the material's pattern never crosses it.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} rgb
 * @param {number} alpha
 */
function numeralPatch(context, size, rgb, alpha) {
  const patch = context.createRadialGradient(size / 2, size * 0.53, size * 0.1, size / 2, size * 0.53, size * 0.34);
  patch.addColorStop(0, `rgba(${rgb}, ${alpha})`);
  patch.addColorStop(1, `rgba(${rgb}, 0)`);
  context.fillStyle = patch;
  context.fillRect(0, 0, size, size);
}

/**
 * A hex colour darkened (factor < 1) or lightened.
 * @param {string} hex  #rrggbb
 * @param {number} factor
 */
function shade(hex, factor) {
  const value = parseInt(hex.slice(1), 16);
  const channel = (/** @type {number} */ shift) => Math.min(255, Math.round(((value >> shift) & 255) * factor));
  return `rgb(${channel(16)}, ${channel(8)}, ${channel(0)})`;
}

/**
 * Tumbled sea glass: frosted aqua-green with light glowing through its thicker parts, pitted by
 * sand and marked with the small crescent chips the surf leaves.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSeaGlass(context, size, random) {
  const base = context.createRadialGradient(size * 0.42, size * 0.38, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#d2f1e6");
  base.addColorStop(0.55, "#9fd8c6");
  base.addColorStop(1, "#6bb3a0");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Thicker and thinner glass: soft clouds, light where the sun comes through.
  blots(context, size, random, { count: 7, rgb: "58, 140, 122", alpha: [0.12, 0.28], radius: [0.15, 0.32] });
  blots(context, size, random, { count: 5, rgb: "236, 255, 248", alpha: [0.18, 0.35], radius: [0.1, 0.24] });
  // The frosting: a fine pale grain all over.
  for (let i = 0; i < size * 3; i++) {
    context.fillStyle = `rgba(255, 255, 255, ${0.06 + random() * 0.16})`;
    context.fillRect(random() * size, random() * size, 1 + random() * 1.5, 1 + random() * 1.5);
  }
  // Crescent chips from the surf: short bright arcs with a shadow on their inner side.
  context.lineCap = "round";
  for (let i = 0; i < 16; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.008 + random() * 0.016);
    const turn = random() * Math.PI * 2;
    context.beginPath();
    context.arc(x, y, r, turn, turn + Math.PI * 0.9);
    context.strokeStyle = "rgba(255, 255, 255, 0.55)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
    context.beginPath();
    context.arc(x, y, r * 0.7, turn, turn + Math.PI * 0.9);
    context.strokeStyle = "rgba(40, 105, 92, 0.3)";
    context.stroke();
  }
  numeralPatch(context, size, "225, 248, 240", 0.45);
}

/**
 * Sandblasted: the numeral frosted into the glass, darker than the surface and with a pale lip
 * where the sand bit in.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function frostedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.fillStyle = "rgba(255, 255, 255, 0.75)";
  context.fillText(text, x + size * 0.008, y + size * 0.008);
  context.shadowColor = color;
  context.shadowBlur = size * 0.015;
  context.fillStyle = color;
  context.globalAlpha = 0.88;
  context.fillText(text, x, y);
}

/**
 * Driftwood: wood bleached silver by sun and salt, its soft grain washed out into grooves,
 * a knot, a few shipworm holes and a white crust of salt towards the ends.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintDriftwood(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#c9c2b2");
  base.addColorStop(0.5, "#b2aa98");
  base.addColorStop(1, "#9d9481");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "122, 108, 86", alpha: [0.1, 0.22], radius: [0.12, 0.3] });
  // The knot, somewhere off the middle: its rings, which the grain bends round.
  const knotX = size * (random() < 0.5 ? 0.15 + random() * 0.15 : 0.7 + random() * 0.15);
  const knotY = size * (0.15 + random() * 0.7);
  const tilt = (random() - 0.5) * 0.2;
  context.lineCap = "round";
  for (let y = -size * 0.1; y < size * 1.1; y += size * (0.022 + random() * 0.03)) {
    const deep = random() < 0.35;
    context.beginPath();
    for (let x = -4; x <= size + 4; x += 4) {
      // The grain swerves round the knot, the more the closer it runs.
      const dy = y - knotY;
      const near = Math.exp(-((x - knotX) ** 2) / (size * size * 0.012));
      const bend = Math.sign(dy || 1) * near * size * 0.07 * Math.exp(-(dy * dy) / (size * size * 0.02));
      const wave = Math.sin(x / size * 5 + y * 0.03) * size * 0.006;
      const point = y + x * tilt + wave + bend;
      if (x < 0) context.moveTo(x, point);
      else context.lineTo(x, point);
    }
    // A groove: a dark line with a bleached edge just below it.
    context.strokeStyle = deep ? "rgba(70, 60, 48, 0.42)" : "rgba(95, 84, 68, 0.22)";
    context.lineWidth = Math.max(1, size * (deep ? 0.008 : 0.004));
    context.stroke();
    context.save();
    context.translate(0, size * 0.006);
    context.strokeStyle = "rgba(238, 234, 222, 0.32)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
    context.restore();
  }
  for (let ring = 4; ring >= 1; ring--) {
    context.beginPath();
    context.ellipse(knotX, knotY, size * 0.018 * ring, size * 0.011 * ring, tilt, 0, Math.PI * 2);
    context.strokeStyle = `rgba(70, 58, 44, ${0.15 + ring * 0.06})`;
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  context.beginPath();
  context.ellipse(knotX, knotY, size * 0.014, size * 0.009, tilt, 0, Math.PI * 2);
  context.fillStyle = "rgba(60, 48, 36, 0.7)";
  context.fill();
  // Shipworm holes.
  for (let i = 0; i < 3; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.006 + random() * 0.006);
    context.beginPath();
    context.arc(x, y, r * 1.6, 0, Math.PI * 2);
    context.fillStyle = "rgba(235, 230, 216, 0.35)";
    context.fill();
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(40, 32, 24, 0.75)";
    context.fill();
  }
  // Salt crust towards the rim.
  blots(context, size, random, { count: 10, rgb: "248, 246, 238", alpha: [0.15, 0.35], radius: [0.03, 0.09], edgeBias: 0.9 });
}

/**
 * A pip bored into the wood: a dark hole, shaded on its upper lip and catching the light on its
 * lower one, with the colour of the pip showing deep inside.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function boredPip(context, x, y, radius, color) {
  context.beginPath();
  context.arc(x + radius * 0.08, y + radius * 0.1, radius * 1.1, 0, Math.PI * 2);
  context.fillStyle = "rgba(245, 240, 228, 0.45)";
  context.fill();
  const hole = context.createRadialGradient(x + radius * 0.15, y + radius * 0.2, 0, x, y, radius);
  hole.addColorStop(0, color);
  hole.addColorStop(0.55, shade(color, 0.6));
  hole.addColorStop(1, "#1a140e");
  context.beginPath();
  context.arc(x, y, radius, 0, Math.PI * 2);
  context.fillStyle = hole;
  context.fill();
  // The upper lip's shadow inside the hole.
  context.beginPath();
  context.arc(x, y, radius * 0.92, Math.PI * 1.05, Math.PI * 1.95);
  context.strokeStyle = "rgba(10, 6, 2, 0.55)";
  context.lineWidth = radius * 0.22;
  context.stroke();
}

/**
 * A doubloon: a struck gold coin filling the face, slightly off-centre as hand-struck coins
 * are, with a milled rim, a ring of beads and a worn cross in the field.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintDoubloon(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#d6ad4c");
  base.addColorStop(1, "#8a6119");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Outside the coin: punched, matte gold.
  context.fillStyle = "rgba(70, 44, 6, 0.28)";
  for (let i = 0; i < size * 1.5; i++) context.fillRect(random() * size, random() * size, 1.5, 1.5);
  const cx = size * (0.5 + (random() - 0.5) * 0.03);
  const cy = size * (0.5 + (random() - 0.5) * 0.03);
  const outer = size * 0.45;
  // The coin's shadow on the die, then the coin.
  context.beginPath();
  context.arc(cx + size * 0.01, cy + size * 0.012, outer, 0, Math.PI * 2);
  context.fillStyle = "rgba(60, 36, 4, 0.55)";
  context.fill();
  const field = context.createRadialGradient(cx - outer * 0.35, cy - outer * 0.4, 0, cx, cy, outer);
  field.addColorStop(0, "#f6d988");
  field.addColorStop(0.6, "#d9ac45");
  field.addColorStop(1, "#b0822a");
  context.beginPath();
  context.arc(cx, cy, outer, 0, Math.PI * 2);
  context.fillStyle = field;
  context.fill();
  // The milled rim: short ridges all round, lit above and shaded below.
  for (let i = 0; i < 90; i++) {
    const a = (i / 90) * Math.PI * 2;
    const lit = Math.sin(a + Math.PI * 0.75) * 0.5 + 0.5;
    context.beginPath();
    context.moveTo(cx + Math.cos(a) * outer * 0.9, cy + Math.sin(a) * outer * 0.9);
    context.lineTo(cx + Math.cos(a) * outer * 0.995, cy + Math.sin(a) * outer * 0.995);
    context.strokeStyle = i % 2 ? `rgba(255, 244, 200, ${0.25 + lit * 0.5})` : `rgba(90, 58, 8, ${0.6 - lit * 0.35})`;
    context.lineWidth = Math.max(1, size * 0.008);
    context.stroke();
  }
  context.beginPath();
  context.arc(cx, cy, outer * 0.89, 0, Math.PI * 2);
  context.strokeStyle = "rgba(90, 58, 8, 0.55)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.stroke();
  // Beads: raised dots, each lit at the upper left.
  for (let i = 0; i < 44; i++) {
    const a = (i / 44) * Math.PI * 2;
    const x = cx + Math.cos(a) * outer * 0.8;
    const y = cy + Math.sin(a) * outer * 0.8;
    const r = size * 0.011;
    context.beginPath();
    context.arc(x + r * 0.3, y + r * 0.35, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(90, 58, 8, 0.55)";
    context.fill();
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "#f2d07a";
    context.fill();
    context.beginPath();
    context.arc(x - r * 0.35, y - r * 0.35, r * 0.4, 0, Math.PI * 2);
    context.fillStyle = "rgba(255, 250, 225, 0.85)";
    context.fill();
  }
  // A cross potent in low relief, worn almost flat; the numeral stands over it.
  const arm = outer * 0.62;
  const bar = outer * 0.15;
  const crossPath = () => {
    context.beginPath();
    context.rect(cx - bar / 2, cy - arm, bar, arm * 2);
    context.rect(cx - arm, cy - bar / 2, arm * 2, bar);
    for (const [dx, dy] of [[0, -1], [0, 1], [-1, 0], [1, 0]]) {
      const ex = cx + dx * arm;
      const ey = cy + dy * arm;
      if (dx) context.rect(ex - bar / 2, ey - bar * 1.3, bar, bar * 2.6);
      else context.rect(ex - bar * 1.3, ey - bar / 2, bar * 2.6, bar);
    }
  };
  context.save();
  context.translate(size * 0.006, size * 0.006);
  crossPath();
  context.fillStyle = "rgba(90, 58, 8, 0.22)";
  context.fill();
  context.restore();
  crossPath();
  context.fillStyle = "rgba(255, 236, 170, 0.28)";
  context.fill();
  // Wear: fine scratches and a polished high spot.
  context.lineCap = "round";
  for (let i = 0; i < 14; i++) {
    const a = random() * Math.PI * 2;
    const r = random() * outer * 0.85;
    const x = cx + Math.cos(a) * r;
    const y = cy + Math.sin(a) * r;
    const turn = random() * Math.PI;
    const length = size * (0.03 + random() * 0.07);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(turn) * length, y + Math.sin(turn) * length);
    context.strokeStyle = random() < 0.5 ? "rgba(255, 248, 215, 0.4)" : "rgba(100, 66, 12, 0.3)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  numeralPatch(context, size, "176, 126, 38", 0.55);
}

/**
 * Struck: the numeral raised from the coin and polished bright against the matte field, with a
 * hard shadow under it.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function struckNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  const d = size * 0.012;
  context.lineJoin = "round";
  context.fillStyle = "rgba(60, 34, 2, 0.8)";
  context.fillText(text, x + d, y + d * 1.2);
  context.strokeStyle = "rgba(90, 56, 6, 0.9)";
  context.lineWidth = size * 0.018;
  context.strokeText(text, x, y);
  const polish = context.createLinearGradient(x - size * 0.2, y - size * 0.25, x + size * 0.2, y + size * 0.25);
  polish.addColorStop(0, "#ffffff");
  polish.addColorStop(0.35, color);
  polish.addColorStop(1, shade(color, 0.72));
  context.fillStyle = polish;
  context.fillText(text, x, y);
}

/**
 * Scrimshaw on polished whale ivory: a twisted rope engraved round the face, ink rubbed into its
 * cuts, faint ivory cross-grain and the scratches of use.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintWhalebone(context, size, random) {
  const base = context.createRadialGradient(size * 0.42, size * 0.38, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#fbf6e8");
  base.addColorStop(0.6, "#efe4c8");
  base.addColorStop(1, "#d6c39a");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 6, rgb: "196, 160, 100", alpha: [0.06, 0.16], radius: [0.1, 0.3], edgeBias: 0.7 });
  // Ivory's cross-grain: two faint families of arcs crossing each other.
  context.lineWidth = Math.max(1, size * 0.003);
  for (const [ox, oy] of [[-0.6, 0.5], [1.6, 0.5]]) {
    for (let r = size * 0.7; r < size * 2.3; r += size * 0.05) {
      context.beginPath();
      context.arc(size * ox, size * oy, r, 0, Math.PI * 2);
      context.strokeStyle = "rgba(170, 140, 90, 0.07)";
      context.stroke();
    }
  }
  // The rope: two thin rails and the slanted strands of its twist between them.
  const inset = size * 0.075;
  const band = size * 0.032;
  const corner = size * 0.08;
  context.strokeStyle = "rgba(34, 28, 22, 0.8)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (const offset of [-band / 2, band / 2]) {
    context.beginPath();
    context.roundRect(inset + offset, inset + offset, size - 2 * (inset + offset), size - 2 * (inset + offset), corner);
    context.stroke();
  }
  const side = size - 2 * inset;
  const step = size * 0.022;
  context.lineCap = "round";
  for (let along = 0; along < side * 4; along += step) {
    // A point on the rope's middle line and the direction it runs (clockwise round the square).
    const edge = Math.floor(along / side);
    const t = along - edge * side;
    const [x, y, dx, dy] = [
      [inset + t, inset, 1, 0],
      [size - inset, inset + t, 0, 1],
      [size - inset - t, size - inset, -1, 0],
      [inset, size - inset - t, 0, -1],
    ][edge];
    // Skip the rounded corners; the rails already turn there.
    if (t < corner * 0.6 || t > side - corner * 0.6) continue;
    const nx = -dy;
    const ny = dx;
    context.beginPath();
    context.moveTo(x - nx * band * 0.45 - dx * step * 0.45, y - ny * band * 0.45 - dy * step * 0.45);
    context.lineTo(x + nx * band * 0.45 + dx * step * 0.45, y + ny * band * 0.45 + dy * step * 0.45);
    context.strokeStyle = "rgba(34, 28, 22, 0.75)";
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  // Scratches, darkened by the ink.
  for (let i = 0; i < 5; i++) {
    const x = random() * size;
    const y = random() * size;
    const turn = random() * Math.PI;
    const length = size * (0.04 + random() * 0.1);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(turn) * length, y + Math.sin(turn) * length);
    context.strokeStyle = "rgba(60, 48, 34, 0.22)";
    context.lineWidth = Math.max(1, size * 0.002);
    context.stroke();
  }
}

/**
 * A pip as an engraved compass star: eight points, each half inked solid and half only cut, so
 * the star seems to turn its facets to the light.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function compassPip(context, x, y, radius, color) {
  const long = radius * 1.3;
  const short = radius * 0.72;
  const waist = radius * 0.2;
  context.lineJoin = "round";
  context.lineWidth = Math.max(1, radius * 0.07);
  context.strokeStyle = color;
  // The short points first, so that the long ones lie over them.
  for (const [reach, offset] of [[short, Math.PI / 4], [long, 0]]) {
    for (let i = 0; i < 4; i++) {
      const a = offset + (i * Math.PI) / 2 - Math.PI / 2;
      const tip = [x + Math.cos(a) * reach, y + Math.sin(a) * reach];
      for (const sideTurn of [-1, 1]) {
        const s = a + (sideTurn * Math.PI) / 4;
        context.beginPath();
        context.moveTo(x, y);
        context.lineTo(tip[0], tip[1]);
        context.lineTo(x + Math.cos(s) * waist, y + Math.sin(s) * waist);
        context.closePath();
        context.fillStyle = sideTurn < 0 ? color : "#fbf6e8";
        context.fill();
        context.stroke();
      }
    }
  }
  context.beginPath();
  context.arc(x, y, radius * 0.12, 0, Math.PI * 2);
  context.fillStyle = color;
  context.fill();
}

/**
 * Kraken ink: inky black water with clouds and filaments of violet ink, and a tentacle curling
 * in from a corner, its suckers catching a faint sheen.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintKrakenInk(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#1b1030");
  base.addColorStop(1, "#08050f");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 9, rgb: "74, 38, 120", alpha: [0.18, 0.4], radius: [0.12, 0.32] });
  blots(context, size, random, { count: 5, rgb: "28, 52, 104", alpha: [0.2, 0.35], radius: [0.12, 0.28] });
  // Filaments: the ink unfurling in the water.
  context.lineCap = "round";
  for (let i = 0; i < 9; i++) {
    let x = random() * size;
    let y = random() * size;
    let angle = random() * Math.PI * 2;
    const curl = (random() - 0.5) * 0.5;
    context.beginPath();
    context.moveTo(x, y);
    for (let step = 0; step < 24; step++) {
      angle += curl + (random() - 0.5) * 0.3;
      x += Math.cos(angle) * size * 0.018;
      y += Math.sin(angle) * size * 0.018;
      context.lineTo(x, y);
    }
    context.strokeStyle = `rgba(150, 112, 210, ${0.08 + random() * 0.12})`;
    context.lineWidth = Math.max(1, size * (0.004 + random() * 0.01));
    context.stroke();
  }
  // The tentacle, drawn for the lower left corner and turned to one of the four.
  context.save();
  context.translate(size / 2, size / 2);
  context.rotate(Math.floor(random() * 4) * (Math.PI / 2));
  context.translate(-size / 2, -size / 2);
  const centreX = size * 0.2;
  const centreY = size * 0.8;
  const turns = Math.PI * (1.9 + random() * 0.4);
  /** @type {{x: number, y: number, nx: number, ny: number, w: number}[]} */
  const spine = [];
  const steps = 60;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const a = Math.PI * 0.75 + t * turns;
    const r = size * (0.24 * Math.pow(1 - t, 1.1) + 0.012);
    const x = centreX + Math.cos(a) * r;
    const y = centreY + Math.sin(a) * r;
    // Towards the spiral's centre: the side the suckers are on.
    const inward = Math.hypot(centreX - x, centreY - y) || 1;
    spine.push({ x, y, nx: (centreX - x) / inward, ny: (centreY - y) / inward, w: size * (0.12 * Math.pow(1 - t, 0.9) + 0.008) });
  }
  context.beginPath();
  for (const p of spine) context.lineTo(p.x - p.nx * p.w * 0.5, p.y - p.ny * p.w * 0.5);
  for (const p of [...spine].reverse()) context.lineTo(p.x + p.nx * p.w * 0.5, p.y + p.ny * p.w * 0.5);
  context.closePath();
  const skin = context.createLinearGradient(0, size, size * 0.5, size * 0.5);
  skin.addColorStop(0, "#4b2670");
  skin.addColorStop(1, "#2a1645");
  context.fillStyle = skin;
  context.shadowColor = "rgba(0, 0, 0, 0.7)";
  context.shadowBlur = size * 0.03;
  context.fill();
  context.shadowColor = "transparent";
  // The sheen along its back.
  context.beginPath();
  for (const p of spine) context.lineTo(p.x - p.nx * p.w * 0.3, p.y - p.ny * p.w * 0.3);
  context.strokeStyle = "rgba(196, 160, 246, 0.5)";
  context.lineWidth = Math.max(1, size * 0.008);
  context.stroke();
  // Suckers along the inner side, shrinking towards the tip.
  for (let i = 3; i < steps - 4; i += 3) {
    const p = spine[i];
    const r = p.w * 0.24;
    const x = p.x + p.nx * p.w * 0.28;
    const y = p.y + p.ny * p.w * 0.28;
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "#7a55a6";
    context.fill();
    context.beginPath();
    context.arc(x, y, r * 0.5, 0, Math.PI * 2);
    context.fillStyle = "#170c26";
    context.fill();
    context.beginPath();
    context.arc(x - r * 0.25, y - r * 0.25, r * 0.85, Math.PI, Math.PI * 1.6);
    context.strokeStyle = "rgba(200, 170, 240, 0.45)";
    context.lineWidth = Math.max(1, r * 0.25);
    context.stroke();
  }
  context.restore();
}

/**
 * Brain coral: a maze of rounded ridges and grooves in warm coral, scattered polyps, and now
 * and then a small starfish clinging to a corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintCoralReef(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#f59a7c");
  base.addColorStop(0.7, "#e7735a");
  base.addColorStop(1, "#c0503c");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // The meanders: bands of a warped wave field, each a rounded crest between two grooves, packed
  // tight like the folds of brain coral.
  const image = context.getImageData(0, 0, size, size);
  const pixels = image.data;
  const phase = Array.from({ length: 6 }, () => random() * Math.PI * 2);
  const scale = 256 / size;
  for (let py = 0; py < size; py++) {
    for (let px = 0; px < size; px++) {
      const x = px * scale;
      const y = py * scale;
      // Parallel valleys running one way, bent into meanders by the waves on top.
      const along = x * Math.cos(phase[0]) + y * Math.sin(phase[0]);
      const field =
        along * 0.028 +
        1.6 * Math.sin(x * 0.03 + phase[1]) +
        1.6 * Math.sin(y * 0.034 + phase[2]) +
        0.9 * Math.sin((x + y) * 0.045 + phase[3]) +
        0.5 * Math.sin((x - y) * 0.06 + phase[4]);
      // 1 on a crest, 0 in a groove; the crest is broad and the groove narrow.
      const crest = Math.pow(0.5 + 0.5 * Math.cos(field * Math.PI * 2 + phase[5]), 0.45);
      const index = (py * size + px) * 4;
      const keep = pixels[index];
      // Shade the painted base: dark grooves, pale crests.
      const light = 0.62 + crest * 0.55;
      pixels[index] = Math.min(255, keep * light + crest * 18);
      pixels[index + 1] = Math.min(255, pixels[index + 1] * light + crest * 22);
      pixels[index + 2] = Math.min(255, pixels[index + 2] * light + crest * 20);
    }
  }
  context.putImageData(image, 0, 0);
  // Polyps.
  for (let i = 0; i < size * 0.35; i++) {
    context.beginPath();
    context.arc(random() * size, random() * size, size * (0.003 + random() * 0.004), 0, Math.PI * 2);
    context.fillStyle = random() < 0.5 ? "rgba(255, 236, 222, 0.7)" : "rgba(130, 40, 30, 0.4)";
    context.fill();
  }
  if (random() < 0.5) starfish(context, size, random);
  numeralPatch(context, size, "255, 205, 185", 0.6);
}

/**
 * A small purple starfish in a corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function starfish(context, size, random) {
  const corner = Math.floor(random() * 4);
  const x = size * (corner % 2 ? 0.88 : 0.12);
  const y = size * (corner < 2 ? 0.12 : 0.88);
  const outer = size * 0.085;
  const inner = outer * 0.42;
  const turn = random() * Math.PI * 2;
  context.beginPath();
  for (let i = 0; i <= 10; i++) {
    const a = turn + (i * Math.PI) / 5;
    const r = i % 2 ? inner : outer;
    const px = x + Math.cos(a) * r;
    const py = y + Math.sin(a) * r;
    if (i) context.lineTo(px, py);
    else context.moveTo(px, py);
  }
  context.closePath();
  const body = context.createRadialGradient(x, y, 0, x, y, outer);
  body.addColorStop(0, "#b062b8");
  body.addColorStop(1, "#5c2468");
  context.fillStyle = body;
  context.shadowColor = "rgba(90, 20, 20, 0.5)";
  context.shadowBlur = size * 0.012;
  context.shadowOffsetY = size * 0.006;
  context.fill();
  context.shadowColor = "transparent";
  context.fillStyle = "rgba(255, 225, 245, 0.7)";
  for (let i = 0; i < 5; i++) {
    const a = turn + (i * 2 * Math.PI) / 5;
    for (const along of [0.3, 0.55, 0.78]) {
      context.beginPath();
      context.arc(x + Math.cos(a) * outer * along, y + Math.sin(a) * outer * along, size * 0.004, 0, Math.PI * 2);
      context.fill();
    }
  }
}

/**
 * Deep-sea ink with a pale outline, so the numeral reads on the busy coral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function outlinedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(255, 238, 228, 0.85)";
  context.lineWidth = size * 0.03;
  context.strokeText(text, x, y);
  context.strokeStyle = "rgba(12, 28, 50, 0.9)";
  context.lineWidth = size * 0.012;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * A barnacled hull below the waterline: wet slate green, streaks of weed and small barnacles
 * crowding in from the edges.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintBarnacle(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.4, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#58706a");
  base.addColorStop(0.7, "#3c524e");
  base.addColorStop(1, "#1f2e2c");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "96, 140, 70", alpha: [0.15, 0.3], radius: [0.08, 0.22] });
  blots(context, size, random, { count: 5, rgb: "20, 30, 30", alpha: [0.2, 0.35], radius: [0.1, 0.25] });
  // Weed: fine strands swaying one way.
  context.lineCap = "round";
  const sway = random() * Math.PI * 2;
  for (let i = 0; i < 30; i++) {
    const x = random() * size;
    const y = random() * size;
    const length = size * (0.04 + random() * 0.08);
    context.beginPath();
    context.moveTo(x, y);
    context.quadraticCurveTo(
      x + Math.cos(sway + 0.6) * length * 0.6,
      y + Math.sin(sway + 0.6) * length * 0.6,
      x + Math.cos(sway) * length,
      y + Math.sin(sway) * length,
    );
    context.strokeStyle = `rgba(140, 190, 96, ${0.2 + random() * 0.3})`;
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  // Small barnacles towards the edges, away from the pips.
  for (let i = 0; i < 26; i++) {
    const side = Math.floor(random() * 4);
    const along = size * (0.04 + random() * 0.92);
    const depth = size * (0.03 + random() * 0.08);
    const [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    barnacle(context, x, y, size * (0.014 + random() * 0.022), "#d9d3c2", random() * Math.PI);
  }
}

/**
 * One acorn barnacle seen from above: a cone of six chalky plates round a dark, diamond-shaped
 * opening with its two little doors.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 * @param {number} turn
 */
function barnacle(context, x, y, radius, color, turn) {
  context.beginPath();
  context.arc(x + radius * 0.12, y + radius * 0.16, radius * 1.05, 0, Math.PI * 2);
  context.fillStyle = "rgba(8, 14, 14, 0.5)";
  context.fill();
  const cone = context.createRadialGradient(x - radius * 0.3, y - radius * 0.35, 0, x, y, radius);
  cone.addColorStop(0, "#ffffff");
  cone.addColorStop(0.45, color);
  cone.addColorStop(1, shade(color, 0.55));
  context.beginPath();
  context.arc(x, y, radius, 0, Math.PI * 2);
  context.fillStyle = cone;
  context.fill();
  // The plates' seams.
  context.strokeStyle = "rgba(60, 56, 48, 0.45)";
  context.lineWidth = Math.max(1, radius * 0.07);
  for (let i = 0; i < 6; i++) {
    const a = turn + (i * Math.PI) / 3;
    context.beginPath();
    context.moveTo(x + Math.cos(a) * radius * 0.42, y + Math.sin(a) * radius * 0.42);
    context.lineTo(x + Math.cos(a) * radius * 0.98, y + Math.sin(a) * radius * 0.98);
    context.stroke();
  }
  // The opening and its doors.
  const ox = Math.cos(turn) * radius * 0.42;
  const oy = Math.sin(turn) * radius * 0.42;
  const px = -Math.sin(turn) * radius * 0.2;
  const py = Math.cos(turn) * radius * 0.2;
  context.beginPath();
  context.moveTo(x - ox, y - oy);
  context.lineTo(x + px, y + py);
  context.lineTo(x + ox, y + oy);
  context.lineTo(x - px, y - py);
  context.closePath();
  context.fillStyle = "#1a2020";
  context.fill();
  context.beginPath();
  context.moveTo(x - ox * 0.7, y - oy * 0.7);
  context.lineTo(x + ox * 0.7, y + oy * 0.7);
  context.strokeStyle = "rgba(200, 196, 180, 0.6)";
  context.lineWidth = Math.max(1, radius * 0.06);
  context.stroke();
}

/**
 * A pip as a barnacle.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 * @param {number} value
 */
function barnaclePip(context, x, y, radius, color, value) {
  barnacle(context, x, y, radius * 1.15, color, (x * 7 + y * 3 + value) % Math.PI);
}

/**
 * An old sea chart: a coast with waterlined shores, rhumb lines fanning out from a compass rose,
 * depth soundings, a fold and the foxing of age.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSeaChart(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, size * 0.1, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#f2ead2");
  base.addColorStop(0.7, "#e5d7b0");
  base.addColorStop(1, "#c4a874");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // The coast, drawn round the lower right corner and turned to one of the four.
  const turnCorner = Math.floor(random() * 4) * (Math.PI / 2);
  context.save();
  context.translate(size / 2, size / 2);
  context.rotate(turnCorner);
  context.translate(-size / 2, -size / 2);
  /** @type {[number, number][]} */
  const coast = [];
  // Bays and headlands: a few waves of falling size, and a little jitter.
  const bays = [random(), random(), random()].map((value) => value * Math.PI * 2);
  for (let i = 0; i <= 72; i++) {
    const a = Math.PI + (i / 72) * (Math.PI / 2);
    const r = 0.42 + 0.05 * Math.sin(a * 6 + bays[0]) + 0.025 * Math.sin(a * 15 + bays[1]) + 0.012 * Math.sin(a * 33 + bays[2]);
    const jitter = (random() - 0.5) * 0.01;
    coast.push([size + Math.cos(a) * size * (r + jitter), size + Math.sin(a) * size * (r + jitter)]);
  }
  // Waterlines: the shore repeated outwards, fainter each time.
  for (let line = 5; line >= 1; line--) {
    const grow = 1 + line * 0.07;
    context.beginPath();
    for (const [x, y] of coast) context.lineTo(size + (x - size) * grow, size + (y - size) * grow);
    context.strokeStyle = `rgba(70, 100, 110, ${0.32 - line * 0.05})`;
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  context.beginPath();
  context.moveTo(size, size);
  for (const [x, y] of coast) context.lineTo(x, y);
  context.closePath();
  context.fillStyle = "rgba(214, 186, 128, 0.55)";
  context.fill();
  context.strokeStyle = "rgba(70, 48, 26, 0.75)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.stroke();
  // Hachures inland.
  context.strokeStyle = "rgba(110, 80, 40, 0.3)";
  context.lineWidth = Math.max(1, size * 0.003);
  for (let i = 0; i < 18; i++) {
    const [x, y] = coast[3 + Math.floor(random() * 66)];
    const inward = Math.atan2(size - y, size - x);
    context.beginPath();
    context.moveTo(x + Math.cos(inward) * size * 0.02, y + Math.sin(inward) * size * 0.02);
    context.lineTo(x + Math.cos(inward) * size * 0.05, y + Math.sin(inward) * size * 0.05);
    context.stroke();
  }
  context.restore();
  // The rose in the opposite corner, and its rhumb lines across the sea.
  const rose = [
    [size * 0.16, size * 0.16],
    [size * 0.84, size * 0.16],
    [size * 0.84, size * 0.84],
    [size * 0.16, size * 0.84],
  ][Math.round(turnCorner / (Math.PI / 2)) % 4];
  // Black for the eight winds, green for the half winds, red for the quarter winds.
  const winds = ["rgba(40, 32, 24, 0.35)", "rgba(150, 40, 30, 0.35)", "rgba(50, 110, 60, 0.35)", "rgba(150, 40, 30, 0.35)"];
  for (let i = 0; i < 32; i++) {
    const a = (i * Math.PI) / 16;
    context.beginPath();
    context.moveTo(rose[0], rose[1]);
    context.lineTo(rose[0] + Math.cos(a) * size * 1.5, rose[1] + Math.sin(a) * size * 1.5);
    context.strokeStyle = winds[i % 4];
    context.lineWidth = Math.max(1, size * (i % 4 ? 0.0025 : 0.004));
    context.stroke();
  }
  compassRose(context, rose[0], rose[1], size * 0.11);
  // Soundings, in fathoms.
  context.font = `italic ${Math.round(size * 0.04)}px ${NUMERAL_FONT}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillStyle = "rgba(60, 50, 40, 0.55)";
  for (let i = 0; i < 9; i++) context.fillText(String(3 + Math.floor(random() * 40)), random() * size, random() * size);
  // A fold across the chart.
  const fold = size * (0.3 + random() * 0.4);
  const across = random() < 0.5;
  for (const [offset, style] of [[0, "rgba(120, 90, 50, 0.25)"], [size * 0.006, "rgba(255, 250, 235, 0.45)"]]) {
    context.beginPath();
    if (across) {
      context.moveTo(0, fold + /** @type {number} */ (offset));
      context.lineTo(size, fold + /** @type {number} */ (offset));
    } else {
      context.moveTo(fold + /** @type {number} */ (offset), 0);
      context.lineTo(fold + /** @type {number} */ (offset), size);
    }
    context.strokeStyle = /** @type {string} */ (style);
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  blots(context, size, random, { count: 10, rgb: "150, 95, 40", alpha: [0.1, 0.25], radius: [0.02, 0.06] });
  numeralPatch(context, size, "244, 236, 214", 0.75);
}

/**
 * A small compass rose: a ring, eight points shaded half dark, half light, and a red north.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 */
function compassRose(context, x, y, radius) {
  context.beginPath();
  context.arc(x, y, radius * 0.78, 0, Math.PI * 2);
  context.fillStyle = "rgba(244, 236, 214, 0.9)";
  context.fill();
  context.strokeStyle = "rgba(60, 44, 28, 0.8)";
  context.lineWidth = Math.max(1, radius * 0.04);
  context.stroke();
  for (const [reach, offset] of [[0.62, Math.PI / 4], [1, 0]]) {
    for (let i = 0; i < 4; i++) {
      const a = offset + (i * Math.PI) / 2 - Math.PI / 2;
      for (const sideTurn of [-1, 1]) {
        const s = a + (sideTurn * Math.PI) / 4;
        context.beginPath();
        context.moveTo(x, y);
        context.lineTo(x + Math.cos(a) * radius * reach, y + Math.sin(a) * radius * reach);
        context.lineTo(x + Math.cos(s) * radius * 0.16, y + Math.sin(s) * radius * 0.16);
        context.closePath();
        const north = reach === 1 && i === 0;
        context.fillStyle = sideTurn < 0 ? (north ? "#9c2a1e" : "#3b2a1a") : "#f4ecd6";
        context.fill();
        context.strokeStyle = "rgba(60, 44, 28, 0.8)";
        context.lineWidth = Math.max(1, radius * 0.03);
        context.stroke();
      }
    }
  }
}

/**
 * The jolly roger's black flag: worn, sun-faded cloth with its weave, a stitched hem and,
 * on some faces, a shot hole.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintJollyRoger(context, size, random) {
  context.fillStyle = "#1b1a1d";
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "120, 112, 104", alpha: [0.06, 0.14], radius: [0.12, 0.3] });
  // The weave: fine threads both ways, each a little lighter or darker.
  const thread = Math.max(2, Math.round(size / 96));
  for (let i = 0; i < size; i += thread) {
    context.fillStyle = `rgba(255, 255, 255, ${0.02 + random() * 0.04})`;
    context.fillRect(0, i, size, 1);
    context.fillStyle = `rgba(0, 0, 0, ${0.12 + random() * 0.12})`;
    context.fillRect(i, 0, 1, size);
  }
  // The hem.
  context.setLineDash([size * 0.025, size * 0.018]);
  context.strokeStyle = "rgba(180, 172, 160, 0.35)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.strokeRect(size * 0.065, size * 0.065, size * 0.87, size * 0.87);
  context.setLineDash([]);
  // A shot hole between the pips, frayed round its edge.
  if (random() < 0.5) {
    const [x, y] = [[0.5, 0.1], [0.1, 0.5], [0.9, 0.5], [0.5, 0.9]][Math.floor(random() * 4)].map((v) => v * size);
    const r = size * 0.028;
    context.strokeStyle = "rgba(150, 142, 130, 0.5)";
    context.lineWidth = Math.max(1, size * 0.003);
    for (let i = 0; i < 14; i++) {
      const a = random() * Math.PI * 2;
      context.beginPath();
      context.moveTo(x + Math.cos(a) * r * 0.8, y + Math.sin(a) * r * 0.8);
      context.lineTo(x + Math.cos(a) * r * (1.3 + random() * 0.5), y + Math.sin(a) * r * (1.3 + random() * 0.5));
      context.stroke();
    }
    context.beginPath();
    for (let i = 0; i <= 10; i++) {
      const a = (i / 10) * Math.PI * 2;
      context.lineTo(x + Math.cos(a) * r * (0.8 + random() * 0.35), y + Math.sin(a) * r * (0.8 + random() * 0.35));
    }
    context.fillStyle = "#050505";
    context.fill();
  }
}

/**
 * A pip as a skull; the 1 is the full jolly roger, a skull over crossed bones.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} size  the pip radius; the skulls are drawn a little larger
 * @param {string} color
 * @param {number} value
 */
function skullPip(context, x, y, size, color, value) {
  const radius = size * (value === 1 ? 1 : 1.2);
  context.shadowColor = "rgba(0, 0, 0, 0.6)";
  context.shadowBlur = radius * 0.2;
  context.shadowOffsetY = radius * 0.08;
  context.fillStyle = color;
  if (value === 1) {
    // Crossed bones behind the skull, each with a knuckle at both ends.
    const reach = radius * 1.25;
    context.strokeStyle = color;
    context.lineCap = "round";
    context.lineWidth = radius * 0.22;
    for (const turn of [Math.PI / 4, -Math.PI / 4]) {
      const dx = Math.cos(turn) * reach;
      const dy = Math.sin(turn) * reach;
      context.beginPath();
      context.moveTo(x - dx, y + radius * 0.2 - dy);
      context.lineTo(x + dx, y + radius * 0.2 + dy);
      context.stroke();
      for (const end of [-1, 1]) {
        const ex = x + end * dx;
        const ey = y + radius * 0.2 + end * dy;
        const px = -Math.sin(turn) * radius * 0.13;
        const py = Math.cos(turn) * radius * 0.13;
        for (const knuckle of [-1, 1]) {
          context.beginPath();
          context.arc(ex + px * knuckle, ey + py * knuckle, radius * 0.16, 0, Math.PI * 2);
          context.fill();
        }
      }
    }
  }
  // Cranium and jaw.
  context.beginPath();
  context.arc(x, y - radius * 0.12, radius * 0.82, 0, Math.PI * 2);
  context.fill();
  context.beginPath();
  context.roundRect(x - radius * 0.48, y + radius * 0.3, radius * 0.96, radius * 0.55, radius * 0.18);
  context.fill();
  context.shadowColor = "transparent";
  // Eyes, nose and teeth cut out in the flag's black.
  context.fillStyle = "#151417";
  for (const side of [-1, 1]) {
    context.beginPath();
    context.ellipse(x + side * radius * 0.32, y - radius * 0.06, radius * 0.22, radius * 0.26, side * 0.25, 0, Math.PI * 2);
    context.fill();
  }
  context.beginPath();
  context.moveTo(x, y + radius * 0.2);
  context.lineTo(x - radius * 0.1, y + radius * 0.38);
  context.lineTo(x + radius * 0.1, y + radius * 0.38);
  context.closePath();
  context.fill();
  context.strokeStyle = "#151417";
  context.lineWidth = Math.max(1, radius * 0.07);
  for (const dx of [-0.24, 0, 0.24]) {
    context.beginPath();
    context.moveTo(x + dx * radius, y + radius * 0.52);
    context.lineTo(x + dx * radius, y + radius * 0.8);
    context.stroke();
  }
}

/** @type {Record<string, DiceSkin>} */
export const SEA_SKINS = {
  // Tumbled sea glass: frosted aqua-green, sand-pitted, numerals frosted into it.
  seaglass: {
    face: "#a9dccb",
    edge: "#5c9f8d",
    pip: "#1d4c43",
    oneColor: "#7c1f1a",
    roughness: 0.55,
    metalness: 0,
    glyph: "numerals",
    paint: paintSeaGlass,
    numeral: frostedNumeral,
    group: "sea-pack:dice-seafaring",
  },
  // Driftwood bleached silver by sun and salt, with grooved grain, a knot and bored pips.
  driftwood: {
    face: "#b2aa98",
    edge: "#6f6656",
    pip: "#3a2e22",
    oneColor: "#8e2a1c",
    roughness: 0.85,
    metalness: 0,
    paint: paintDriftwood,
    pipShape: boredPip,
    group: "sea-pack:dice-seafaring",
  },
  // A doubloon on every face: milled rim, beads and a worn cross, the numeral struck bright; the
  // 1 in base silver.
  doubloon: {
    face: "#d9ac45",
    edge: "#6e4c12",
    pip: "#ffe39a",
    oneColor: "#d4d6dc",
    roughness: 0.32,
    metalness: 0.7,
    glyph: "numerals",
    paint: paintDoubloon,
    numeral: struckNumeral,
    group: "sea-pack:dice-seafaring",
  },
  // Polished whale ivory with an engraved rope border and inked compass-star pips.
  whalebone: {
    face: "#f3ead3",
    edge: "#c9b386",
    pip: "#1f1a15",
    oneColor: "#8e1f17",
    roughness: 0.3,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.2,
    paint: paintWhalebone,
    pipShape: compassPip,
    group: "sea-pack:dice-seafaring",
  },
  // Kraken ink: inky water with violet clouds and a curling tentacle, numerals glowing like
  // deep-sea light.
  krakenink: {
    face: "#140b22",
    edge: "#040208",
    pip: "#c9fff0",
    oneColor: "#ffa3b8",
    roughness: 0.2,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintKrakenInk,
    numeral: glowNumeral({ "#c9fff0": "#2fe0b0", "#ffa3b8": "#ff4f7a" }),
    group: "sea-pack:dice-seafaring",
  },
  // Brain coral: a maze of warm ridges, polyps and the odd starfish; deep-sea blue numerals.
  coralreef: {
    face: "#ec7d62",
    edge: "#a3402f",
    pip: "#14304f",
    oneColor: "#fffaf2",
    roughness: 0.75,
    metalness: 0,
    glyph: "numerals",
    paint: paintCoralReef,
    numeral: outlinedNumeral,
    group: "sea-pack:dice-seafaring",
  },
  // A weedy hull below the waterline, crusted with barnacles; the pips are barnacles too.
  barnacle: {
    face: "#46605a",
    edge: "#141e1d",
    pip: "#e9e3d1",
    oneColor: "#e8957a",
    roughness: 0.7,
    metalness: 0,
    clearcoat: 0.35,
    clearcoatRoughness: 0.4,
    paint: paintBarnacle,
    pipShape: barnaclePip,
    group: "sea-pack:dice-seafaring",
  },
  // An old sea chart: waterlined coast, rhumb lines from a compass rose, soundings; sepia
  // numerals, the 1 in red.
  seachart: {
    face: "#ebe0c2",
    edge: "#a98b55",
    pip: "#3b2414",
    oneColor: "#9c2a1e",
    roughness: 0.85,
    metalness: 0,
    glyph: "numerals",
    paint: paintSeaChart,
    numeral: inkNumeral,
    group: "sea-pack:dice-seafaring",
  },
  // The jolly roger: worn black flag cloth with skull pips; the 1 is skull and crossbones in red,
  // the flag of no quarter.
  jollyroger: {
    face: "#1b1a1d",
    edge: "#050505",
    pip: "#eee6d1",
    oneColor: "#c8382c",
    roughness: 0.9,
    metalness: 0,
    paint: paintJollyRoger,
    pipShape: skullPip,
    group: "sea-pack:dice-seafaring",
  },
};

// @ts-check
import { frames } from "@taflor/api";
import { div, round2, svgElement } from "./util.js";

const { bandSides, frameIdPrefix } = frames.image;

/**
 * Image frames 1–5 of the bundled `image-frames` plugin (wood, gilded, iron, neon, polaroid); set 2
 * (6–15) is in `set2.js`, set 3 (16–20) in `set3.js`, set 4 (21–25) in `set4.js`. The core owns
 * the frame layer and the rendering contract (`objects/imageFrames.js`, `@taflor/api`
 * `frames.image`); the colours and motions are in `frames.css`, on `.if-<id>`.
 */

/** @typedef {import("@taflor/api").ImageFrameBox} FrameBox */
/** @typedef {import("@taflor/api").ImageFrameDef} ImageFrameDef */
/** @typedef {"top" | "right" | "bottom" | "left"} Side */
/**
 * A frame of this plugin: its def's fields, and its id as `name`.
 * @typedef {{name: string, placement: ImageFrameDef["placement"], animated: boolean, render: ImageFrameDef["render"]}} ImageFrame
 */

/**
 * An SVG covering the layer, in the layer's world px.
 * @param {number} width  layer size
 * @param {number} height
 * @param {string} [className]
 */
export function frameSvg(width, height, className = "") {
  return svgElement("svg", {
    class: `if-svg ${className}`.trim(),
    viewBox: `0 0 ${round2(width)} ${round2(height)}`,
    preserveAspectRatio: "none",
  });
}

const SIDES = /** @type {const} */ (["top", "right", "bottom", "left"]);

/** Gradient directions (objectBoundingBox) from a side's outer edge to its inner edge. */
const INWARD = {
  top: { x1: 0, y1: 0, x2: 0, y2: 1 },
  right: { x1: 1, y1: 0, x2: 0, y2: 0 },
  bottom: { x1: 0, y1: 1, x2: 0, y2: 0 },
  left: { x1: 0, y1: 0, x2: 1, y2: 0 },
};

/**
 * One linear gradient per side running from its outer to its inner edge (id `${id}-${side}`), so
 * a moulding profile follows the band around the corners.
 * @param {string} id
 * @param {[number, string, number?][]} stops  offset (0…1), colour, opacity
 */
function profileGradients(id, stops) {
  return SIDES.map((side) =>
    svgElement(
      "linearGradient",
      { id: `${id}-${side}`, ...INWARD[side] },
      stops.map(([offset, color, opacity = 1]) =>
        svgElement("stop", { offset, style: `stop-color: ${color}; stop-opacity: ${opacity}` }),
      ),
    ),
  );
}

/**
 * The band's four sides, each filled with its side's gradient (`profileGradients`) or `fill`.
 * @param {Record<Side, string>} sides  from bandSides
 * @param {(side: Side) => string} fill
 * @param {Record<string, string | number>} [attributes]
 */
function sidePolygons(sides, fill, attributes = {}) {
  return SIDES.map((side) => svgElement("polygon", { points: sides[side], fill: fill(side), ...attributes }));
}

/**
 * Four strips along the layer's edges, each `thickness` deep and turned so that its x runs
 * clockwise along its edge and its bottom faces the image. They clip what they hold (a sweeping
 * light, say) and carry their length as `--if-len`.
 * @param {number} width  layer size
 * @param {number} height
 * @param {number} thickness
 * @param {(side: Side) => HTMLElement | null} [content]
 */
function edgeStrips(width, height, thickness, content = () => null) {
  /** @type {Record<Side, [number, number, number, number]>} left, top, length, angle */
  const placement = {
    top: [0, 0, width, 0],
    right: [width, 0, height, 90],
    bottom: [width, height, width, 180],
    left: [0, height, height, 270],
  };
  return SIDES.map((side) => {
    const [left, top, length, angle] = placement[side];
    const strip = document.createElement("div");
    strip.className = `if-strip if-strip--${side}`;
    Object.assign(strip.style, {
      left: `${left}px`,
      top: `${top}px`,
      width: `${length}px`,
      height: `${thickness}px`,
      transform: angle ? `rotate(${angle}deg)` : "",
    });
    strip.style.setProperty("--if-len", `${length}px`);
    const child = content(side);
    if (child) strip.append(child);
    return strip;
  });
}

/**
 * The corner transforms that mirror a top-left ornament into all four corners.
 * @param {number} width  layer size
 * @param {number} height
 * @param {number} [scale]
 */
function cornerTransforms(width, height, scale = 1) {
  const s = round2(scale);
  return [
    `translate(0 0) scale(${s} ${s})`,
    `translate(${round2(width)} 0) scale(${-s} ${s})`,
    `translate(${round2(width)} ${round2(height)}) scale(${-s} ${-s})`,
    `translate(0 ${round2(height)}) scale(${s} ${-s})`,
  ];
}

/**
 * A rounded rectangle path inset by `inset` with corner radius `radius`, starting at the bottom
 * centre and leaving a gap of `gap` there (0: closed).
 * @param {number} width
 * @param {number} height
 * @param {number} inset
 * @param {number} radius
 * @param {number} [gap]
 */
function roundedPath(width, height, inset, radius, gap = 0) {
  const [x0, y0, x1, y1] = [inset, inset, width - inset, height - inset];
  const r = Math.min(radius, (x1 - x0) / 2, (y1 - y0) / 2);
  const cx = width / 2;
  const n = round2;
  const arc = (/** @type {number} */ x, /** @type {number} */ y) => `A${n(r)} ${n(r)} 0 0 1 ${n(x)} ${n(y)}`;
  const path = [
    `M${n(cx - gap / 2)} ${n(y1)}`,
    `H${n(x0 + r)}`,
    arc(x0, y1 - r),
    `V${n(y0 + r)}`,
    arc(x0 + r, y0),
    `H${n(x1 - r)}`,
    arc(x1, y0 + r),
    `V${n(y1 - r)}`,
    arc(x1 - r, y1),
    `H${n(cx + gap / 2)}`,
  ];
  if (!gap) path.push("Z");
  return path.join(" ");
}

// ---- Set 1 ---------------------------------------------------------------------------------

/**
 * A carved moulding: the band's profile as a gradient around the corners, light from the top
 * left, a dark line at the rim and a shadow cast onto the image.
 * @param {string} p  id prefix
 * @param {number} width  layer size
 * @param {number} height
 * @param {number} t  thickness
 * @param {[number, string, number?][]} profile
 */
function moulding(p, width, height, t, profile) {
  const band = bandSides(width, height, 0, t);
  const cast = bandSides(width, height, t, t * 1.35);
  return {
    defs: [
      ...profileGradients(`${p}profile`, profile),
      ...profileGradients(`${p}cast`, [
        [0, "#000", 0.5],
        [1, "#000", 0],
      ]),
    ],
    shapes: [
      ...sidePolygons(cast, (side) => `url(#${p}cast-${side})`),
      ...sidePolygons(band, (side) => `url(#${p}profile-${side})`),
      // Light from the top left.
      ...sidePolygons(band, (side) => (side === "top" || side === "left" ? "#fff" : "#000"), {
        class: "if-light",
      }),
    ],
    band,
  };
}

/** @type {ImageFrame} */
const WOOD = {
  name: "wood",
  placement: "inner",
  animated: false,
  render(layer, { width, height, thickness: t }) {
    const p = frameIdPrefix(layer);
    const { defs, shapes, band } = moulding(p, width, height, t, [
      [0, "var(--if-c)"],
      [0.06, "var(--if-a)"],
      [0.24, "var(--if-d)"],
      [0.42, "var(--if-b)"],
      [0.64, "var(--if-a)"],
      [0.8, "var(--if-c)"],
      [0.86, "var(--if-d)"],
      [1, "var(--if-a)"],
    ]);
    // Grain: wavy lines along each side, the side ones turned upright.
    const gw = t * 5;
    const gh = t * 0.45;
    const waves = [0.2, 0.55, 0.85].map((y, index) =>
      svgElement("path", {
        d: `M0 ${round2(gh * y)} C${round2(gw * 0.3)} ${round2(gh * (y - 0.08))} ${round2(gw * 0.6)} ${round2(gh * (y + 0.1))} ${round2(gw)} ${round2(gh * y)}`,
        fill: "none",
        class: "if-grain",
        "stroke-width": round2(t * (index === 1 ? 0.035 : 0.02)),
      }),
    );
    const grain = (/** @type {string} */ id, /** @type {string} */ turn) =>
      svgElement(
        "pattern",
        { id, patternUnits: "userSpaceOnUse", width: round2(gw), height: round2(gh), patternTransform: turn },
        waves.map((wave) => /** @type {Element} */ (wave.cloneNode(true))),
      );
    const svg = frameSvg(width, height);
    svg.append(
      svgElement("defs", {}, [...defs, grain(`${p}grain-x`, ""), grain(`${p}grain-y`, "rotate(90)")]),
      ...shapes,
      ...sidePolygons(band, (side) => `url(#${p}grain-${side === "top" || side === "bottom" ? "x" : "y"})`),
      svgElement("rect", {
        x: round2(t * 0.02),
        y: round2(t * 0.02),
        width: round2(width - t * 0.04),
        height: round2(height - t * 0.04),
        fill: "none",
        class: "if-rim",
        "stroke-width": round2(t * 0.04),
      }),
    );
    layer.replaceChildren(svg);
  },
};

/**
 * A gold corner ornament in a 100 × 100 box with the corner at 0,0 (the band ends near 38): a
 * shell reaching a little over the image, a rosette on it and a scroll along each edge.
 */
const FLOURISH = {
  shell: "M3 3 H48 C41 11 38 19 37 28 C28 29 19 33 12 40 C8 43 5 46 3 48 Z",
  scrolls: [
    "M44 6 C56 1 70 3 80 9 C88 14 86 25 78 25 C71 25 70 17 76 16",
    "M6 44 C1 56 3 70 9 80 C14 88 25 86 25 78 C25 71 17 70 16 76",
  ].join(" "),
};

/** @type {ImageFrame} */
const GILDED = {
  name: "gilded",
  placement: "inner",
  animated: true,
  render(layer, { width, height, thickness: t }) {
    const p = frameIdPrefix(layer);
    const { defs, shapes } = moulding(p, width, height, t, [
      [0, "var(--if-c)"],
      [0.08, "var(--if-a)"],
      [0.22, "var(--if-d)"],
      [0.36, "var(--if-b)"],
      [0.56, "var(--if-a)"],
      [0.7, "var(--if-c)"],
      [0.76, "var(--if-b)"],
      [0.92, "var(--if-a)"],
      [1, "var(--if-c)"],
    ]);
    const corner = t * 2.6;
    const svg = frameSvg(width, height);
    svg.append(
      svgElement("defs", {}, [
        ...defs,
        svgElement("radialGradient", { id: `${p}leaf`, cx: 0.3, cy: 0.3, r: 0.8 }, [
          svgElement("stop", { offset: 0, style: "stop-color: var(--if-d)" }),
          svgElement("stop", { offset: 0.45, style: "stop-color: var(--if-b)" }),
          svgElement("stop", { offset: 1, style: "stop-color: var(--if-a)" }),
        ]),
      ]),
      ...shapes,
      // A row of beads along the inner moulding.
      svgElement("rect", {
        x: round2(t * 0.83),
        y: round2(t * 0.83),
        width: round2(width - t * 1.66),
        height: round2(height - t * 1.66),
        fill: "none",
        class: "if-beads",
        "stroke-width": round2(t * 0.09),
        "stroke-dasharray": `0 ${round2(t * 0.2)}`,
      }),
      ...cornerTransforms(width, height, corner / 100).map((transform) =>
        svgElement("g", { transform, class: "if-flourish" }, [
          svgElement("path", { d: FLOURISH.scrolls, class: "if-flourish-edge", fill: "none", "stroke-width": 7 }),
          svgElement("path", { d: FLOURISH.scrolls, stroke: `url(#${p}leaf)`, fill: "none", "stroke-width": 4 }),
          svgElement("path", { d: FLOURISH.shell, fill: `url(#${p}leaf)`, class: "if-flourish-edge", "stroke-width": 1.6 }),
          svgElement("circle", { cx: 15, cy: 15, r: 6, class: "if-flourish-rose", "stroke-width": 1.6 }),
        ]),
      ),
      svgElement("rect", {
        x: 0,
        y: 0,
        width: round2(width),
        height: round2(height),
        fill: "none",
        class: "if-rim",
        "stroke-width": round2(t * 0.05),
      }),
    );
    // The glint sweeps the four sides one after the other (frames.css, `if-glint`).
    const strips = edgeStrips(width, height, t, () => {
      const glint = document.createElement("div");
      glint.className = "if-glint";
      return glint;
    });
    layer.replaceChildren(svg, ...strips);
  },
};

/**
 * An iron plate along the corner: an L, `length` long and `depth` wide, with three rivets.
 * @param {number} length
 * @param {number} depth
 */
function bracket(length, depth) {
  const [l, d] = [round2(length), round2(depth)];
  return {
    d: `M0 0 H${l} V${d} H${d} V${l} H0 Z`,
    rivets: [
      [depth / 2, depth / 2],
      [length - depth * 0.45, depth / 2],
      [depth / 2, length - depth * 0.45],
    ],
  };
}

/** @type {ImageFrame} */
const IRON = {
  name: "iron",
  placement: "inner",
  animated: false,
  render(layer, { width, height, thickness: t }) {
    const p = frameIdPrefix(layer);
    const band = bandSides(width, height, 0, t);
    const plate = bracket(t * 2.6, t * 1.14);
    const radius = t * 0.13;
    /** @param {number} x @param {number} y */
    const rivet = (x, y) => [
      svgElement("circle", { cx: round2(x + radius * 0.25), cy: round2(y + radius * 0.35), r: round2(radius), class: "if-rivet-shadow" }),
      svgElement("circle", { cx: round2(x), cy: round2(y), r: round2(radius), fill: `url(#${p}rivet)` }),
    ];
    // Rivets along each side between the corner plates, about three thicknesses apart.
    const along = [];
    for (const [length, place] of /** @type {[number, (s: number) => [number, number][]][]} */ ([
      [width, (s) => [[s, t / 2], [s, height - t / 2]]],
      [height, (s) => [[t / 2, s], [width - t / 2, s]]],
    ])) {
      const start = t * 2.6 + t;
      const span = length - 2 * start;
      if (span < 0) continue;
      const count = Math.max(1, Math.round(span / (t * 3)) + 1);
      for (let i = 0; i < count; i++) {
        const s = count === 1 ? length / 2 : start + (span * i) / (count - 1);
        for (const [x, y] of place(s)) along.push(...rivet(x, y));
      }
    }
    const corners = cornerTransforms(width, height).map((transform) =>
      svgElement("g", { transform }, [
        svgElement("path", { d: plate.d, fill: `url(#${p}plate)`, class: "if-plate", "stroke-width": round2(t * 0.05) }),
        ...plate.rivets.flatMap(([x, y]) => rivet(x, y)),
      ]),
    );
    const svg = frameSvg(width, height);
    svg.append(
      svgElement("defs", {}, [
        ...profileGradients(`${p}band`, [
          [0, "var(--if-c)"],
          [0.1, "var(--if-b)"],
          [0.3, "var(--if-a)"],
          [0.75, "var(--if-a)"],
          [0.9, "var(--if-c)"],
          [1, "var(--if-c)"],
        ]),
        ...profileGradients(`${p}cast`, [
          [0, "#000", 0.55],
          [1, "#000", 0],
        ]),
        svgElement("linearGradient", { id: `${p}plate`, x1: 0, y1: 0, x2: 1, y2: 1 }, [
          svgElement("stop", { offset: 0, style: "stop-color: var(--if-b)" }),
          svgElement("stop", { offset: 0.5, style: "stop-color: var(--if-a)" }),
          svgElement("stop", { offset: 1, style: "stop-color: var(--if-c)" }),
        ]),
        svgElement("radialGradient", { id: `${p}rivet`, cx: 0.35, cy: 0.35, r: 0.7 }, [
          svgElement("stop", { offset: 0, style: "stop-color: var(--if-d)" }),
          svgElement("stop", { offset: 0.5, style: "stop-color: var(--if-a)" }),
          svgElement("stop", { offset: 1, style: "stop-color: var(--if-c)" }),
        ]),
      ]),
      ...sidePolygons(bandSides(width, height, t, t * 1.3), (side) => `url(#${p}cast-${side})`),
      ...sidePolygons(band, (side) => `url(#${p}band-${side})`),
      ...sidePolygons(band, (side) => (side === "top" || side === "left" ? "#fff" : "#000"), { class: "if-light" }),
      ...along,
      ...corners,
    );
    layer.replaceChildren(svg);
  },
};

/**
 * Opacity across the neon halo, from the tube's line (0) to its outer reach (1): a soft falloff
 * in gradient stops instead of stacked strokes (bands) or a blur (costly on big layers).
 */
const HALO_FALLOFF = [
  [0, 0.5],
  [0.2, 0.36],
  [0.4, 0.2],
  [0.6, 0.09],
  [0.8, 0.025],
  [1, 0],
];

/**
 * The glow along a rounded rectangle (inset `inset`, corner radius `radius`) reaching `reach`
 * to both sides of it: gradient bands along the four straight sides, radial quarter rings at the
 * corners, so it fades smoothly all the way round.
 * @param {string} p  id prefix
 * @param {number} width  layer size
 * @param {number} height
 * @param {number} inset
 * @param {number} radius
 * @param {number} reach  at most `radius`
 */
function neonHalo(p, width, height, inset, radius, reach) {
  const [r, h] = [radius, Math.min(reach, radius)];
  const outer = r + h;
  /** @param {(d: number) => number} offset  stop offset for a distance from the line (0…1) */
  const stops = (offset) =>
    [...HALO_FALLOFF.slice(1).reverse().map(([d, opacity]) => [-d, opacity]), ...HALO_FALLOFF].map(([d, opacity]) =>
      svgElement("stop", { offset: round2(offset(d) * 1000) / 1000, style: `stop-color: var(--if-a); stop-opacity: ${opacity}` }),
    );
  // Straight sides: across the band, the line in the middle.
  const across = (/** @type {string} */ id, /** @type {boolean} */ vertical) =>
    svgElement("linearGradient", { id, x1: 0, y1: 0, x2: vertical ? 0 : 1, y2: vertical ? 1 : 0 }, stops((d) => (d + 1) / 2));
  // Corners: around the arc's centre at the top left of the layer, mirrored into the others.
  const centre = inset + r;
  const ring = svgElement(
    "radialGradient",
    { id: `${p}halo-c`, gradientUnits: "userSpaceOnUse", cx: round2(centre), cy: round2(centre), r: round2(outer) },
    stops((d) => (r + d * h) / outer),
  );
  const n = round2;
  const corner = [
    `M${n(centre - outer)} ${n(centre)}`,
    `A${n(outer)} ${n(outer)} 0 0 1 ${n(centre)} ${n(centre - outer)}`,
    `L${n(centre)} ${n(centre - r + h)}`,
    `A${n(r - h)} ${n(r - h)} 0 0 0 ${n(centre - r + h)} ${n(centre)}`,
    "Z",
  ].join(" ");
  const [x0, y0, x1, y1] = [inset + r, inset + r, width - inset - r, height - inset - r];
  const band = (/** @type {number} */ x, /** @type {number} */ y, /** @type {number} */ w, /** @type {number} */ hh, /** @type {string} */ fill) =>
    svgElement("rect", { x: n(x), y: n(y), width: n(Math.max(0, w)), height: n(Math.max(0, hh)), fill });
  return [
    svgElement("defs", {}, [across(`${p}halo-x`, true), across(`${p}halo-y`, false), ring]),
    band(x0, inset - h, x1 - x0, 2 * h, `url(#${p}halo-x)`),
    band(x0, height - inset - h, x1 - x0, 2 * h, `url(#${p}halo-x)`),
    band(inset - h, y0, 2 * h, y1 - y0, `url(#${p}halo-y)`),
    band(width - inset - h, y0, 2 * h, y1 - y0, `url(#${p}halo-y)`),
    ...cornerTransforms(width, height).map((transform) => svgElement("path", { d: corner, transform, fill: `url(#${p}halo-c)` })),
  ];
}

/** @type {ImageFrame} */
const NEON = {
  name: "neon",
  placement: "outer",
  animated: true,
  render(layer, { width, height, thickness: t }) {
    const p = frameIdPrefix(layer);
    const [lw, lh] = [width + 2 * t, height + 2 * t];
    const tube = roundedPath(lw, lh, t * 0.45, t * 0.6, t * 0.7);
    // Behind the tube: a backlight fading out from the image.
    const glow = frameSvg(lw, lh, "if-neon-backlight");
    glow.append(
      svgElement(
        "defs",
        {},
        profileGradients(`${p}back`, [
          [0, "var(--if-a)", 0],
          [1, "var(--if-a)", 0.45],
        ]),
      ),
      ...sidePolygons(bandSides(lw, lh, 0, t), (side) => `url(#${p}back-${side})`),
    );
    // The tube with its halo and two electrodes at the gap.
    const light = frameSvg(lw, lh, "if-neon-tube");
    const stroke = (/** @type {string} */ className, /** @type {number} */ widthFactor) =>
      svgElement("path", { d: tube, class: className, fill: "none", "stroke-width": round2(t * widthFactor) });
    const cap = (/** @type {number} */ direction) =>
      svgElement("rect", {
        x: round2(lw / 2 + direction * t * 0.35 - (direction < 0 ? t * 0.16 : 0)),
        y: round2(lh - t * 0.45 - t * 0.09),
        width: round2(t * 0.16),
        height: round2(t * 0.18),
        rx: round2(t * 0.04),
        class: "if-neon-cap",
      });
    light.append(
      ...neonHalo(p, lw, lh, t * 0.45, t * 0.6, t * 0.45),
      stroke("if-neon-glass", 0.22),
      stroke("if-neon-core", 0.07),
      cap(-1),
      cap(1),
    );
    layer.replaceChildren(glow, light);
  },
};

/** @type {ImageFrame} */
const POLAROID = {
  name: "polaroid",
  placement: "outer",
  animated: false,
  render(layer) {
    // Pure CSS: a paper border, wider at the bottom, and its shadow (frames.css).
    const paper = document.createElement("div");
    paper.className = "if-polaroid__paper";
    layer.replaceChildren(paper);
  },
};

/** Set 1, in picker order. */
export const IMAGE_FRAMES_SET1 = [WOOD, GILDED, IRON, NEON, POLAROID];

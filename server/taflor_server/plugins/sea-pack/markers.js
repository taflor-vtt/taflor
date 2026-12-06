// @ts-check
/**
 * sea-pack's marker styles (the `markers` plugin draws the marker kind; the core's
 * `markerStyles.js` and `effectArt.js` build these defs like its own): the anchor and the Jolly
 * Roger as position markers, the whirlpool and the sea spray as effects. Their orders put them
 * after the `markers` plugin's in each group; labels are the core's `marker.style.<name>`.
 */

/** @typedef {[string, Record<string, string>, any[]]} TreeNode  an element tree (`buildTree`) */

/** @param {string} className @param {string} aspect @returns {TreeNode} */
function svgRoot(className, aspect) {
  return ["svg", { viewBox: "0 0 100 100", preserveAspectRatio: aspect, "aria-hidden": "true", class: className }, []];
}

/** @param {string} className @returns {TreeNode} */
function group(className) {
  return ["g", { class: className }, []];
}

/** @param {string} d @param {string} className @returns {TreeNode} */
function path(d, className) {
  return ["path", { d, class: className }, []];
}

/**
 * One arm of a spiral: from `reach` out at angle `turn` (degrees) curling `sweep` degrees inward
 * to near the centre, as smooth line segments.
 * @param {number} cx @param {number} cy @param {number} reach @param {number} turn
 * @param {number} [sweep]
 */
function spiralArm(cx, cy, reach, turn, sweep = 200) {
  const steps = 12;
  let d = "";
  for (let step = 0; step <= steps; step++) {
    const along = step / steps;
    const radius = reach * (1 - along * 0.82);
    const angle = ((turn + along * sweep) * Math.PI) / 180;
    d += `${step ? "L" : "M"}${(cx + radius * Math.cos(angle)).toFixed(1)} ${(cy + radius * Math.sin(angle)).toFixed(1)}`;
  }
  return d;
}

/** @param {number} cx @param {number} cy @param {number} r */
const circ = (cx, cy, r) => ell(cx, cy, r, r);
/** @param {number} cx @param {number} cy @param {number} rx @param {number} ry */
const ell = (cx, cy, rx, ry) => `M${cx - rx} ${cy}a${rx} ${ry} 0 1 0 ${rx * 2} 0a${rx} ${ry} 0 1 0 ${-rx * 2} 0Z`;
/**
 * A ring with a hole: the inner circle runs the other way round, so it stays empty under the
 * default fill rule.
 * @param {number} cx @param {number} cy @param {number} r @param {number} hole
 */
const ring = (cx, cy, r, hole) =>
  `${circ(cx, cy, r)}M${cx - hole} ${cy}a${hole} ${hole} 0 1 1 ${hole * 2} 0a${hole} ${hole} 0 1 1 ${-hole * 2} 0Z`;
/** An anchor's outline: ring, shank, stock, curved arms with flukes. */
const ANCHOR =
  ring(32, 9.5, 5.6, 3) +
  "M29.6 14.5h4.8V51h-4.8Z" +
  "M17 18.6h30a2.3 2.3 0 0 1 0 4.6H17a2.3 2.3 0 0 1 0-4.6Z" +
  "M8.6 33.6 15 31l1.4 3.4c2.4 8.2 8 12.6 15.6 12.6s13.2-4.4 15.6-12.6L49 31l6.4 2.6-5.6 2.2C47 47 40.4 54 32 54s-15-7-17.8-18.2Z";
/** A skull and crossbones for the Jolly Roger, centred on (41, 21). */
const SKULL =
  "M41 12.4c4.6 0 7.4 3 7.4 6.8 0 2.4-1.2 4-2.6 4.8v2.4h-9.6V24c-1.4-.8-2.6-2.4-2.6-4.8 0-3.8 2.8-6.8 7.4-6.8Z" +
  "M31.6 27.2 33 25.8l16.8 7.6-1.4 1.4ZM50.4 27.2 49 25.8l-16.8 7.6 1.4 1.4Z";
/** The skull's eyes and nose, cut in ink. */
const SKULL_FACE = `${ell(38.6, 19.4, 1.7, 1.9)}${ell(43.4, 19.4, 1.7, 1.9)}M41 21.6l1 1.8h-2Z`;

/** The side of an extruded shape, a little lower and to the right of its face. */
const DEPTH = "translate(1.6 2.6)";

/**
 * The position markers, drawn like the `markers` plugin's as small pseudo-3D objects in a 64×64
 * box: a side or a darker facet in the shade of the marker colour, the face in the colour itself,
 * light facets and a shine on top, an outline that reads on light and dark maps. `--marker-color`
 * tints every part through the core's `mk-*` classes, so a colour change needs no redraw. The
 * ground shadow and the idle motion (`motion`) come from the core's stylesheet.
 */
export const POSITIONS = {
  anchor: {
    motion: "sway",
    parts: [
      ["mk-d mk-o", ANCHOR, DEPTH],
      ["mk-m", ANCHOR],
      ["mk-l mk-soft", "M29.6 14.5h1.8V51h-1.8ZM17 18.6h30v1.4H17ZM15 31l1.4 3.4c1.4 4.8 4 8.4 7.6 10.4l-1 1.4c-4.4-2.6-7.4-6.8-9.2-12.8Z"],
      ["mk-s mk-soft", ell(29.6, 7.4, 1.8, 1.2)],
    ],
  },
  jollyroger: {
    motion: "sway",
    parts: [
      ["mk-metal-d mk-o", "M22 8h3.6v48H22Z"],
      ["mk-metal", "M22 8h1.4v48H22Z"],
      ["mk-m mk-o", circ(23.8, 6.6, 3.2)],
      ["mk-l mk-soft", circ(22.8, 5.6, 1.2)],
      ["mk-dd mk-o", "M25.6 10.4c9-3 18 3 30 0l-2.6 13 2.6 12.6c-12 3-21-3-30 0Z", DEPTH],
      ["mk-ink", "M25.6 10.4c9-3 18 3 30 0l-2.6 13 2.6 12.6c-12 3-21-3-30 0Z"],
      ["mk-bone", SKULL],
      ["mk-ink", SKULL_FACE],
      ["mk-m mk-soft", "M25.6 34.4c9-3 18 3 30 0l.4 1.6c-12 3-21-3-30 0Z"],
    ],
  },
};

/**
 * The effect markers: area art that fills the marker's box (the core's `effectArt.js` builds it,
 * its look is `sea-pack.css`). The drawings are element trees, data like every marker def.
 */
export const EFFECTS = {
  whirlpool: {
    order: 120,
    layers: [["water", 1], ["eye", 1]],
    drawing: (() => {
      const svg = svgRoot("table-effect__drawing", "xMidYMid meet");
      // Streaks of foam curling into the eye, an outer and a faster inner set.
      for (const [className, arms, reach] of /** @type {[string, number, number][]} */ ([["table-effect__swirl", 5, 47], ["table-effect__swirl table-effect__swirl--inner", 4, 30]])) {
        const swirl = group(className);
        for (let arm = 0; arm < arms; arm++) {
          const turn = (arm * 360) / arms + (className.includes("inner") ? 20 : 0);
          swirl[2].push(path(spiralArm(50, 50, reach, turn, 260), "table-effect__foam-line"));
        }
        svg[2].push(swirl);
      }
      return svg;
    })(),
  },
  seaspray: {
    order: 130,
    layers: [["surge", 1], ["foam", 3], ["drop", 9], ["mist", 1]],
    drawing: (() => {
      // A wave curling over and breaking against a low rock: the wave's body, its lighter face, the
      // foam lip along the crest and whitewater at the foot; the burst of spray is the layers.
      const svg = svgRoot("table-effect__drawing", "xMidYMax meet");
      svg[2].push(
        path("M0 92C16 90 28 84 37 73C45 63 50 47 60 40C68 34 79 37 80 46C80 52 74 55 70 51C65 47 61 53 63 61C65 70 72 77 82 82L86 92Z", "table-effect__wave"),
        path("M30 84C40 76 46 64 51 52C54 46 57 42 61 40C55 50 54 62 58 72C61 78 66 82 72 85Z", "table-effect__wave-face"),
        path("M40 70C47 58 52 46 60 40C68 34 79 37 80 46C80 52 74 55 70 51", "table-effect__lip"),
        path("M70 94C70 87 74 82 81 80C88 78 95 81 97 87C98 90 98 92 98 94Z", "table-effect__rock"),
        path("M73 86C76 82 80 81 84 81", "table-effect__rock-edge"),
        path("M2 93c6-3 11 0 17-2s10-2 16 0 11 1 17-1 10-2 16 0 9 1 14-1 8-2 14 1", "table-effect__lace"),
      );
      // Lifted off the bottom edge, so the scene ends in water, not in a cut.
      for (const part of svg[2]) part[1].transform = "translate(0 -4)";
      return svg;
    })(),
  },
};

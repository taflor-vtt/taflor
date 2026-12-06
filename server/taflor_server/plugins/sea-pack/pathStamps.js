// @ts-check
/**
 * sea-pack's stamp artwork: what its path styles stamp along a path (a peg leg's prints, stars,
 * currents, kelp, net knots, ships) and its anchor marker draws. Inline SVG path data filled
 * with `currentColor`, so the path's colour applies; the styles hand each shape to
 * `paths.decor.placeStamps` (`shape`).
 *
 * Every shape lives in a 24×24 box centred on (12, 12) and points **up**: the top is the
 * direction of travel.
 */

/** @param {number} value */
function round2(value) {
  return Math.round(value * 100) / 100;
}


/** @param {number} cx  @param {number} cy  @param {number} r */
function circle(cx, cy, r) {
  return `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
}


/** @param {...[number, number, number]} circles */
function circles(...circles) {
  return circles.map(([cx, cy, r]) => circle(cx, cy, r)).join("");
}


/**
 * A closed polygon, turned by `degrees` around the box centre.
 * @param {[number, number][]} points
 * @param {number} [degrees]
 */
function polygon(points, degrees = 0) {
  const turn = (degrees * Math.PI) / 180;
  const cos = Math.cos(turn);
  const sin = Math.sin(turn);
  return (
    points
      .map(([x, y], index) => {
        const dx = x - 12;
        const dy = y - 12;
        return `${index ? "L" : "M"}${round2(12 + dx * cos - dy * sin)} ${round2(12 + dx * sin + dy * cos)}`;
      })
      .join("") + "z"
  );
}


/**
 * A star with `points` tips around the box centre, the first one up.
 * @param {number} outer
 * @param {number} inner
 * @param {number} points
 */
function star(outer, inner, points) {
  /** @type {[number, number][]} */
  const corners = [];
  for (let index = 0; index < points * 2; index++) {
    const angle = -Math.PI / 2 + (index * Math.PI) / points;
    const radius = index % 2 ? inner : outer;
    corners.push([12 + Math.cos(angle) * radius, 12 + Math.sin(angle) * radius]);
  }
  return polygon(corners);
}


/**
 * A closed band between two point lists, the left one in order, the right one back.
 * @param {[number, number][]} left
 * @param {[number, number][]} right
 */
function ribbon(left, right) {
  return [...left, ...right.slice().reverse()].map(([x, y], index) => `${index ? "L" : "M"}${round2(x)} ${round2(y)}`).join("") + "z";
}


/** A wavy arrow pointing up: a sea current. */
function currentArrow() {
  /** @type {[number, number][]} */
  const left = [];
  /** @type {[number, number][]} */
  const right = [];
  const sway = (/** @type {number} */ t) => 12 + Math.sin(t * Math.PI * 1.6) * 2.2;
  for (let step = 0; step <= 10; step++) {
    const t = step / 10;
    const y = 22 - t * 13;
    const half = 0.8 + t * 0.6;
    left.push([sway(t) - half, y]);
    right.push([sway(t) + half, y]);
  }
  const x = sway(1);
  return ribbon(left, right) + `M${round2(x - 5)} 9.8L${round2(x)} 2.2L${round2(x + 5)} 9.8L${round2(x)} 7.9z`;
}


/** A kelp frond growing up from the bottom: a ruffled blade on a stalk, two floats at its base. */
function kelpFrond() {
  /** @type {[number, number][]} */
  const left = [];
  /** @type {[number, number][]} */
  const right = [];
  for (let step = 0; step <= 16; step++) {
    const t = step / 16;
    const x = 12 + Math.sin(t * Math.PI * 1.2) * 1.8;
    const y = 23 - t * 21;
    // Narrow at the stalk and the tip, ruffled along the blade.
    const half = Math.max(0.35, 2.9 * Math.sin(Math.PI * Math.min(1, t * 1.1)) ** 0.6 * (1 + 0.16 * Math.sin(t * 19)));
    left.push([x - half, y]);
    right.push([x + half * 0.9, y]);
  }
  return ribbon(left, right) + circles([9.6, 19.8, 1.5], [14.3, 16.4, 1.3]);
}


/**
 * A square sail on mast `x` from `top` to `bottom`, `width` across, bellied to the right, with a
 * crease cut out of it so it reads as cloth.
 * @param {number} x @param {number} top @param {number} bottom @param {number} width
 */
function sail(x, top, bottom, width) {
  const half = width / 2;
  const mid = (top + bottom) / 2;
  return (
    `M${round2(x - half)} ${top}H${round2(x + half)}Q${round2(x + half + 1.7)} ${round2(mid)} ${round2(x + half)} ${bottom}` +
    `H${round2(x - half)}Q${round2(x - half + 1.1)} ${round2(mid)} ${round2(x - half)} ${top}z` +
    `M${round2(x - half * 0.15)} ${round2(top + 1)}Q${round2(x + half * 0.75)} ${round2(mid)} ${round2(x - half * 0.15)} ${round2(bottom - 1)}` +
    `Q${round2(x + half * 0.35)} ${round2(mid)} ${round2(x - half * 0.15)} ${round2(top + 1)}z`
  );
}


/** A galleon from the side, bow to the right. The parts only touch, so even-odd cuts only the creases. */
function galleon() {
  return (
    // Hull: a curved sheer, a raised stern castle on the left, the bow rising to the right.
    "M.8 14.6h4.6v1.2h15.4l2.4-1.6-.9 2.8c-.9 2.6-3 4-5.6 4.1H6.6C3.6 21 1.6 18.6.8 14.6z" +
    // Bowsprit.
    "M22 14.5l1.9-2.9.5.3-1.8 2.8z" +
    // Masts, between the sails.
    "M6.2 4.4h.6v1h-.6zM6.2 13.2h.6v1.4h-.6zM11.7 1.4h.6v1.2h-.6zM11.7 7.6h.6v.6h-.6zM11.7 13.6h.6v2.2h-.6zM16.9 3.4h.6v1.4h-.6zM16.9 8.8h.6v.6h-.6zM16.9 13.6h.6v2.2h-.6z" +
    // A lateen sail aft, two square sails each on main and fore mast.
    "M6.8 5.4 3 13.2h3.8z" +
    sail(12, 2.6, 7.6, 7.4) +
    sail(12, 8.2, 13.6, 8.4) +
    sail(17.2, 4.8, 8.8, 5.6) +
    sail(17.2, 9.4, 13.6, 6.6) +
    // A pennant at the main top.
    "M12.3 .2l3.8.8-3.8.8z"
  );
}


/**
 * The stamps by name.
 * @type {Record<string, {d: string, evenOdd?: boolean}>}
 */
export const STAMPS = {
  // A left shoe print: sole and a separate heel.
  shoe: {
    d:
      "M11.2 2.5c2.9 0 4.6 2.4 4.6 6.1 0 2.8-.9 4.6-1.4 6.1H8.6C8 13.3 7 11.3 7.3 8.3 7.7 5 9 2.5 11.2 2.5z" +
      "M8.4 16.6h5.7c.5 1.6.2 4.6-2.8 4.6s-3.4-3-2.9-4.6z",
  },
  // A chain link seen from above, and the next one seen edge-on.
  linkRing: {
    d:
      "M12 2.5c3.1 0 4.7 2 4.7 4.7v9.6c0 2.7-1.6 4.7-4.7 4.7s-4.7-2-4.7-4.7V7.2C7.3 4.5 8.9 2.5 12 2.5z" +
      "M12 5c-1.5 0-2.3 1-2.3 2.6v8.8c0 1.6.8 2.6 2.3 2.6s2.3-1 2.3-2.6V7.6C14.3 6 13.5 5 12 5z",
    evenOdd: true,
  },
  // A five-pointed star (the constellation).
  star: {
    d: star(10.5, 4.3, 5),
  },
  // A peg leg's print: a deep round dent with the rim it pushed up around it.
  peg: { d: circles([12, 12, 4.8], [12, 12, 3.9], [12, 12, 3]), evenOdd: true },
  // A drifting current: a wavy arrow.
  currentArrow: { d: currentArrow() },
  kelp: { d: kelpFrond() },
  // A galleon from the side, bow to the right, standing upright (drawn with angle 0): a curved
  // hull with a raised stern, three masts, sails bellied by the wind (a crease cut into each), a
  // bowsprit and a pennant.
  ship: { d: galleon(), evenOdd: true },
  // An upright anchor: ring, stock, shank and curved arms with flukes.
  anchor: {
    d:
      circles([12, 3.6, 2.4], [12, 3.6, 1.2]) +
      // Even-odd: the parts only touch, never overlap, or the overlap would show as a hole.
      "M11.1 6h1.8v12.4h-1.8zM7 6.9h4.1v1.6H7zM12.9 6.9H17v1.6h-4.1z" +
      "M3.4 13.3l2.5-1 .5 1.2c.9 3.1 3 4.9 5.6 4.9s4.7-1.8 5.6-4.9l.5-1.2 2.5 1-2.2.9C17.3 18.2 14.9 21 12 21s-5.3-2.8-6.4-6.8z",
    evenOdd: true,
  },
};

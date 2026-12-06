// @ts-check
import { pings } from "@taflor/api";

const { box, DOT: dot, RING: ring, spread, svg } = pings;

/**
 * sea-pack's ping styles: an anchor on its chain, a cannonball and a spyglass. Their motion is in
 * `sea-pack.css`; the parts they share with the core's pings (ground ring, drops, flash, ring and
 * dot) are the core's.
 */

/** Inline SVG shapes, centred on the spot (0 0). */
const SVG = {
  // An anchor on its chain: ring, shank, stock, curved arms with flukes; it lands on its crown.
  anchor:
    '<path fill="none" stroke-width="2.6" stroke-dasharray="4.5 2" d="M0-52V-112"/>' +
    '<circle cy="-47" r="4.6" fill="none" stroke-width="2.8"/>' +
    '<path stroke="none" d="M-2.3-42.6H2.3V-3H-2.3Z"/>' +
    '<path stroke="none" d="M-13.5-38.6H13.5A1.9 1.9 0 0 1 13.5-34.8H-13.5A1.9 1.9 0 0 1-13.5-38.6Z"/>' +
    '<path fill="none" stroke-width="4.2" stroke-linecap="round" d="M-17.5-18C-15.5-7.5-8.5-2 0-2C8.5-2 15.5-7.5 17.5-18"/>' +
    '<path stroke="none" d="M-17.5-27L-23.5-14.5L-12.5-15.8Z M17.5-27L23.5-14.5L12.5-15.8Z"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="1" stroke-linecap="round" d="M-1-40V-8M-11-37.6H-3"/>',
  // An iron cannonball with a glint, rimmed in the pinger's colour.
  cannonball: '<circle cy="-12" r="12.5" class="table-ping__iron"/><circle cx="-4.2" cy="-16.8" r="3.4" class="table-ping__north" stroke="none"/>',
  // A brass-banded spyglass reaching in from the upper left, its lens just above the spot.
  spyglass:
    '<g transform="translate(-7 -9) rotate(-135) scale(1.5)">' +
    '<path stroke="none" d="M0-5.6H14V5.6H0Z"/>' +
    '<path stroke="none" d="M13-4.4H28V4.4H13Z" opacity="0.85"/>' +
    '<path stroke="none" d="M27-3.4H41V3.4H27Z" opacity="0.7"/>' +
    '<g class="table-ping__north" stroke="none"><path d="M-0.6-6.2H2.4V6.2H-0.6Z"/><path d="M12.4-5H15V5H12.4Z"/><path d="M26.4-4H29V4H26.4Z"/><path d="M40-3.8H43.6V3.8H40Z"/></g>' +
    '<ellipse class="table-ping__lens" rx="1.6" ry="5.2" stroke-width="0.8"/>' +
    "</g>",
  glint: '<path stroke="none" fill="#ffffff" d="M0-14C1.2-4 4-1.2 14 0C4 1.2 1.2 4 0 14C-1.2 4-4 1.2-14 0C-4-1.2-1.2-4 0-14Z" transform="translate(-7 -9)"/>',
};

/** Each style's markup (`pingStyles` `markup()`). @type {Record<string, () => string>} */
export const SEA_PINGS = {
  anchor: () =>
    `${svg(SVG.anchor, "table-ping__circle table-ping__anchor")}<span class="table-ping__ground"></span>${spread(8, "table-ping__drop")}`,
  cannonball: () =>
    `<span class="table-ping__shadow"></span>${svg(SVG.cannonball, "table-ping__circle table-ping__ball")}` +
    `<span class="table-ping__flash"></span><span class="table-ping__ground"></span>${spread(10, "table-ping__drop")}`,
  spyglass: () =>
    `${box("table-ping__scope", svg(SVG.spyglass, "table-ping__circle"))}` +
    `${svg(SVG.glint, "table-ping__circle table-ping__glint")}${ring}${dot}`,
};

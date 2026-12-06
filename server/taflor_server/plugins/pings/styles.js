// @ts-check
import { pings } from "@taflor/api";

/**
 * The ping styles of the bundled `pings` plugin, beacon to feather: each style's markup, its
 * parts centred on the spot in the pinger's colour (`--ping-color`); `pings.css` moves them.
 */

const { box, DOT: dot, RING: ring, spread, svg } = pings;

/** Inline SVG shapes of the styles that need more than boxes, centred on the spot (0 0). */
const SVG = {
  heart: '<path d="M0 9C-9 3-13-2-13-6.5C-13-10.5-10-13-6.6-13C-3.8-13-1.6-11.3 0-8.8C1.6-11.3 3.8-13 6.6-13C10-13 13-10.5 13-6.5C13-2 9 3 0 9Z"/>',
  runes:
    '<circle r="30" fill="none" stroke-width="1.6"/><circle r="22" fill="none" stroke-width="1" stroke-dasharray="2 4"/>' +
    '<path fill="none" stroke-width="1.6" stroke-linejoin="round" d="M0-22L19 11H-19Z M0 22L-19-11H19Z"/>' +
    [0, 60, 120, 180, 240, 300]
      .map((angle) => `<path transform="rotate(${angle}) translate(0 -26)" fill="none" stroke-width="1.3" stroke-linecap="round" d="M-2-2.5V2.5M-2-2.5L2 0L-2 2.5"/>`)
      .join(""),
  lightning: '<path d="M4-70L-10-30H0L-8 0L10-38H0L8-70Z"/>',
  arrow: '<path d="M0 0L-9-14H-3.5V-40H3.5V-14H9Z"/>',
  flame:
    '<g transform="scale(1.5)"><path d="M0 6C-10 4-13-6-6-14C-6-8-3-7-2-9C-4-16 0-24 6-28C4-20 12-16 12-6C12 2 7 6 0 6Z"/>' +
    '<path class="table-ping__core" d="M0 5C-5 4-6-1-3-5C-2-2 0-2 1-4C1-8 3-11 5-12C4-8 7-5 7-1C7 3 4 5 0 5Z"/></g>',
  // An eight-pointed rose: each point in a lit and a shaded half, north lit brightest.
  compass:
    '<circle r="28" fill="none" stroke-width="1.6"/><circle r="21" fill="none" stroke-width="0.8" stroke-dasharray="1.5 3"/>' +
    [0, 90, 180, 270, 45, 135, 225, 315]
      .map((angle, index) => {
        const reach = index < 4 ? 31 : 17;
        const half = index < 4 ? 5.5 : 3.5;
        const lit = index === 0 ? ' class="table-ping__north"' : "";
        return (
          `<g transform="rotate(${angle})" stroke="none"><path${lit} d="M0-${reach}L${half}-${half}L0 0Z"/>` +
          `<path opacity="0.55" d="M0-${reach}L-${half}-${half}L0 0Z"/></g>`
        );
      })
      .join("") +
    '<circle r="3" class="table-ping__north" stroke="none"/>',
  // Three arms of a whirl around a dark heart, drawn as polylines.
  portalArms: [0, 120, 240]
    .map((turn) => {
      const points = Array.from({ length: 14 }, (_, step) => {
        const t = step / 13;
        const angle = ((turn + t * 200) * Math.PI) / 180;
        const radius = 30 - t * 20;
        return `${(Math.cos(angle) * radius).toFixed(1)} ${(Math.sin(angle) * radius).toFixed(1)}`;
      });
      return `<path fill="none" stroke-width="2.4" stroke-linecap="round" d="M${points.join("L")}"/>`;
    })
    .join(""),
  portalRim:
    '<circle r="31" fill="none" stroke-width="2"/><circle r="12" class="table-ping__void" stroke-width="1.5"/>',
  bell:
    '<circle cy="-47" r="2.6"/>' +
    '<path d="M-4-44C-12-42-13-30-13-22C-13-16-17-14-18-12H18C17-14 13-16 13-22C13-30 12-42 4-44Z"/>' +
    '<path class="table-ping__north" d="M-9-30C-9-36-7-39-4-40C-6-36-6-32-6-28Z"/>' +
    '<circle cy="-8" r="3.6"/>',
  // The eye's lid and lashes, and its iris apart: the iris looks around on a layer of its own.
  eye:
    '<path fill="none" stroke-width="2.6" stroke-linejoin="round" d="M-24-30C-14-44 14-44 24-30C14-16-14-16-24-30Z"/>' +
    [-16, -8, 0, 8, 16].map((x) => `<path fill="none" stroke-width="2" stroke-linecap="round" d="M${x}-${x === 0 ? 41 : 39}l${x * 0.12} -6"/>`).join(""),
  iris:
    '<g stroke="none"><circle cy="-30" r="8"/><circle cy="-30" r="3.6" class="table-ping__void"/>' +
    '<circle cx="2.4" cy="-32.6" r="1.6" class="table-ping__north"/></g>',
  feather:
    '<path stroke="none" d="M1 0C-9-8-11-27-3-46C9-33 10-12 1 0Z"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="1.4" stroke-linecap="round" d="M1 2L-3-46"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="0.9" d="M-1-14L-8-19M-2-24L-8-30M0-10L5-15M-1-21L5-27"/>',
};

/** Each style's markup (`pingStyles` `markup()`), in picker order. @type {Record<string, () => string>} */
export const STYLES = {
  beacon: () => `<span class="table-ping__pillar"></span><span class="table-ping__ground"></span>${dot}`,
  starburst: () => `<span class="table-ping__flash"></span>${spread(12, "table-ping__ray")}${dot}`,
  crosshair: () => `<span class="table-ping__sight"></span>${spread(4, "table-ping__tick")}${dot}`,
  heart: () => `${ring}${svg(SVG.heart)}${spread(3, "table-ping__float")}`,
  runes: () => `${svg(SVG.runes, "table-ping__circle")}${dot}`,
  splash: () => `<span class="table-ping__ground"></span>${spread(8, "table-ping__drop")}${dot}`,
  lightning: () => `<span class="table-ping__flash"></span>${svg(SVG.lightning)}${ring}`,
  arrow: () => `${svg(SVG.arrow)}<span class="table-ping__ground"></span>`,
  flame: () => `${box("table-ping__flame", svg(SVG.flame))}${spread(5, "table-ping__ember")}`,
  compass: () => `${ring}${svg(SVG.compass, "table-ping__circle")}`,
  portal: () =>
    `${svg(SVG.portalRim, "table-ping__circle table-ping__portal")}` +
    `${box("table-ping__portal", svg(SVG.portalArms, "table-ping__circle table-ping__whirl"))}${spread(6, "table-ping__mote")}`,
  bell: () =>
    `${svg(SVG.bell)}${spread(3, "table-ping__wave")}${spread(3, "table-ping__wave table-ping__wave--left")}<span class="table-ping__ground"></span>`,
  eye: () =>
    `${box("table-ping__eye", svg(SVG.eye, "table-ping__circle") + svg(SVG.iris, "table-ping__circle table-ping__iris"))}${dot}`,
  feather: () => `${svg(SVG.feather)}<span class="table-ping__ground"></span>${spread(4, "table-ping__puff")}`,
};

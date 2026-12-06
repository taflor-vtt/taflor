// @ts-check
/**
 * sea-pack's ghost cursor styles: a cutlass, a spyglass and a captain's hook.
 */

/** @type {Record<string, {svg: string, hotspot: [number, number]}>} */
export const SEA_CURSORS = {
  cutlass: {
    hotspot: [3, 3],
    // A curved blade with its fuller, a basket guard and knuckle bow in the user's colour.
    svg:
      '<path class="c-light c-dark-edge" d="M3 3C9.2 4.4 15.2 9.4 20.4 16.2L17.4 19.2C10.4 14.8 4.8 9.6 3 3Z"/>' +
      '<path class="c-ink-line" d="M5.6 5.6C10.2 8.2 14.4 11.8 18.2 16.8"/>' +
      '<path class="c-outline-wide" d="M20 24L26.4 30.4"/><path class="c-ink-line-wide" d="M20 24L26.4 30.4"/>' +
      '<path class="c-outline" d="M14.6 22.4L22.4 14.6M15.4 22C15.6 27.4 21.4 30.6 27.4 29.4"/>' +
      '<path class="c-stroke" d="M15.4 22C15.6 27.4 21.4 30.6 27.4 29.4"/>' +
      '<path class="c-stroke-wide" d="M14.6 22.4L22.4 14.6"/>' +
      '<circle class="c-fill c-edge" cx="27.6" cy="29.4" r="2"/>',
  },
  spyglass: {
    hotspot: [4, 4],
    // A brass-banded telescope, its lens on the pointer.
    svg:
      '<g transform="translate(4 4) rotate(45)">' +
      '<path class="c-fill c-edge" d="M19.6-2.6H30.4V2.6H19.6Z"/>' +
      '<path class="c-fill c-edge" d="M9.6-3.4H20.4V3.4H9.6Z"/>' +
      '<path class="c-fill c-edge" d="M0.4-4.2H10.4V4.2H0.4Z"/>' +
      '<path class="c-ink-line" d="M10.2-3.2V3.2M20.2-2.4V2.4M3-4V4"/>' +
      '<path class="c-light-line" d="M1.6-2.8H9M10.8-2.2H19M20.8-1.6H29.4"/>' +
      '<ellipse class="c-glass c-dark-edge" cx="0.4" rx="1.3" ry="4.2"/>' +
      "</g>" +
      '<circle class="c-light table-cursor__glint" cx="3.2" cy="5.6" r="1.1"/>',
  },
  hook: {
    hotspot: [12, 3],
    // A captain's steel hook out of a cuff in the user's colour.
    svg:
      '<path class="c-outline" d="M21 21L12.6 12.6C9.6 9.6 9.4 4.6 12.8 3.4C16 2.4 18.8 5 17.6 8.2"/>' +
      '<path class="c-steel" d="M21 21L12.6 12.6C9.6 9.6 9.4 4.6 12.8 3.4C16 2.4 18.8 5 17.6 8.2"/>' +
      '<path class="c-light c-dark-edge" d="M16.4 7.6L18.8 8.6L16.6 11.2Z"/>' +
      '<path class="c-light-line" d="M18.6 17.4L13.6 12.4"/>' +
      '<path class="c-fill c-edge" d="M19.2 23.6L23.6 19.2L30.2 25.8C31 26.6 31 27.8 30.2 28.6L28.6 30.2C27.8 31 26.6 31 25.8 30.2Z"/>' +
      '<path class="c-ink-line" d="M21.6 21.6L25.8 25.8M24 19.6L21.2 22.4"/>',
  },
};

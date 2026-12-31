// @ts-check
/**
 * The types of `ctx.ui.imageOverlay` (SPEC §7.9): a plugin's own element on images and maps,
 * above the picture and below its grid, fog and frame, with points that can be clicked. The core's
 * half is `ImageOverlays.js`.
 */

/**
 * A box in the object's own frame, before its rotation, in fractions of its size: (0, 0) is its
 * top left corner, (1, 1) its bottom right one.
 * @typedef {{x: number, y: number, width: number, height: number}} OverlayBox
 */

/**
 * A spot of the object that can be clicked and tapped.
 * @typedef {Object} OverlayPoint
 * @property {string} id  unique in the list; the same id in the next list is the same point
 * @property {number} x  its centre in fractions of the object, 0 to 1
 * @property {number} y
 * @property {number} [radius]  how near its centre a click hits, in CSS px on screen; default 12
 * @property {readonly OverlayBox[]} [boxes]  what a click hits instead of the radius: any of these
 *   boxes, at most 16. A box is cut at the object's edge. With an empty list nothing hits the point
 * @property {string} [label]  its tooltip
 */

/**
 * An image or map as a plugin sees it: a frozen copy of the object's data, without the explored
 * area of its fog.
 * @typedef {Object} OverlayObject
 * @property {string} id
 * @property {"image" | "map"} kind
 * @property {string} name
 * @property {string | null} url  its file
 * @property {number} x  its box in world px
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation  degrees, around its centre
 * @property {number} z
 * @property {"map" | "objects" | "tokens"} layer
 * @property {boolean} hidden
 * @property {boolean} locked
 * @property {Readonly<Record<string, any>>} data
 */

/**
 * What an overlay shows now.
 * @typedef {Object} OverlayView
 * @property {Readonly<OverlayObject>} object
 * @property {number} width  the object's size in world px
 * @property {number} height
 * @property {number} scale  CSS px on screen per world px
 * @property {number} pixelRatio  device px per CSS px
 * @property {Readonly<OverlayBox> | null} visible  the smallest box around the part in view; null
 *   when the object is out of view
 */

/**
 * An overlay's handle in `mount`.
 * @typedef {Object} OverlayHandle
 * @property {Readonly<OverlayObject>} object  the object as it is now
 * @property {AbortSignal} signal  aborted when the overlay ends
 * @property {(points: readonly OverlayPoint[]) => void} setPoints  replaces the whole list (at most
 *   2000 points); a TypeError names what is wrong with it
 */

/**
 * What `mount` may return.
 * @typedef {Object} OverlayHandlers
 * @property {(view: Readonly<OverlayView>) => void | Promise<void>} [update]  the view changed and
 *   came to rest; not awaited
 * @property {(point: Readonly<OverlayPoint>, info: {pointerType: string}) => void} [click]
 *   `pointerType`: "mouse", "touch" or "pen"
 * @property {(point: Readonly<OverlayPoint> | null) => void} [hover]  the mouse or pen is over another
 *   point, or over none
 * @property {() => void} [dispose]  the overlay ended
 */

/**
 * @typedef {Object} ImageOverlayDef
 * @property {string} id  a short name
 * @property {readonly ("image" | "map")[]} [kinds]  default both
 * @property {(object: Readonly<OverlayObject>) => boolean} [match]  which objects get the overlay;
 *   default all of these kinds
 * @property {(el: HTMLElement, overlay: OverlayHandle) => OverlayHandlers | void} mount  synchronous
 */

export {};

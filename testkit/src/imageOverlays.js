// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

/**
 * One image or map on a table with a plugin's overlays on it (`ctx.ui.imageOverlay`, SPEC §7.9),
 * without a browser. The core's own `ImageOverlays` runs them, over the kit's DOM: `match`,
 * `mount` and `update` are called as on the page, and a click goes through the same hit test. What
 * the page does in a later frame or after a pause happens here at once.
 */
import "./env.js";

import { Access } from "../../server/taflor_server/static/table/js/access.js";
import { ImageOverlays, OVERLAY_CLASS } from "../../server/taflor_server/static/table/js/ImageOverlays.js";
import { toWorld } from "../../server/taflor_server/static/table/js/objects/grid.js";
import { Mounts } from "../../server/taflor_server/static/table/js/plugins/mounts.js";
import { Element, installDom } from "./dom.js";
import { fakeCamera, fakeStore } from "./table.js";

/**
 * @param {Object} [options]
 * @param {Record<string, any>} [options.object]  the object's data; default a map of 1000 × 800
 *   world px at 0, 0 with the file "/map.webp"
 * @param {"gm" | "player" | "viewer"} [options.role]  default "gm"
 * @param {number} [options.scale]  CSS px per world px, default 1
 * @param {{width: number, height: number}} [options.viewport]  in CSS px, default 1000 × 800; its
 *   top left corner is the world's 0, 0 until `look`
 * @param {(x: number, y: number) => boolean} [options.explored]  whether a player sees a spot
 *   (fractions of the object) through the fog; default everywhere
 */
export function imageOverlayBench({ object = {}, role = "gm", scale = 1, viewport = { width: 1000, height: 800 }, explored = () => true } = {}) {
  installDom();
  const isGm = role === "gm";
  const me = { user_id: 1, is_gm: isGm };
  const access = new Access({ role, me });
  const row = (/** @type {Record<string, any>} */ data) => {
    const element = new Element("div");
    const content = new Element("div");
    content.append(new Element("img"));
    element.append(content);
    return {
      id: data.id, kind: data.kind, data, element, content,
      exploredAt: (/** @type {number} */ x, /** @type {number} */ y) => access.seesHidden || explored(x / one.data.width, y / one.data.height),
    };
  };
  /** @type {any} */
  const one = row({
    id: "map-1", kind: "map", name: "Map", url: "/map.webp", x: 0, y: 0, width: 1000, height: 800, rotation: 0, z: 0,
    layer: "map", hidden: false, locked: true, data: {}, ...object,
  });
  const store = fakeStore({ me, objects: [one] });
  const view = { x: 0, y: 0, scale };
  const camera = fakeCamera({
    settled: true,
    viewRect: () => ({ x: view.x, y: view.y, width: viewport.width / view.scale, height: viewport.height / view.scale }),
    screenToWorld: (/** @type {number} */ x, /** @type {number} */ y) => ({ x: view.x + x / view.scale, y: view.y + y / view.scale }),
  });
  camera.scale = scale;
  const mounts = new Mounts();
  const overlays = new ImageOverlays({ store, camera, access, registry: mounts.imageOverlays, afterClick: (fn) => fn() });
  const settle = () => {
    overlays.restNow();
    overlays.flush();
  };
  /** A pointer event at a spot of the object. */
  const pointer = (/** @type {number} */ x, /** @type {number} */ y, /** @type {Record<string, any>} */ fields = {}) => {
    const world = toWorld(one.data, x * one.data.width, y * one.data.height);
    return /** @type {any} */ ({
      clientX: (world.x - view.x) * view.scale, clientY: (world.y - view.y) * view.scale, button: 0, buttons: 0, isPrimary: true,
      pointerId: 1, pointerType: "mouse", timeStamp: 0, target: { closest: () => ({ dataset: { objectId: one.id } }) }, ...fields,
    });
  };
  return {
    /** For `mountPlugin(manifest, {dir, mounts})`. */
    mounts,
    /** The core's overlays, store and object themselves. */
    overlays,
    store,
    object: one,
    /** Show the overlays what changed since: call it after the plugin started. */
    settle,
    /** The overlays' elements, from the bottom up. @returns {any[]} */
    elements: () => one.content.children.filter((/** @type {any} */ child) => child.classList.contains(OVERLAY_CLASS)),
    /**
     * Move the camera and let it settle. `x`, `y`: the world point in the viewport's top left corner.
     * @param {{x?: number, y?: number, scale?: number}} to
     */
    look(to) {
      Object.assign(view, to);
      camera.scale = view.scale;
      camera.emit("settle", camera);
      settle();
    },
    /** Change the object as the server does, and let it come to rest. @param {Record<string, any>} patch */
    change(patch) {
      one.data = { ...one.data, ...patch };
      store.emit("changed", one);
      store.emit("moved", one);
      settle();
    },
    /** Delete the object. */
    remove() {
      store.objects.delete(one.id);
      store.emit("removed", one);
      settle();
    },
    /**
     * Click or tap a spot, in fractions of the object.
     * @param {number} x
     * @param {number} y
     * @param {{pointerType?: string}} [options]  "mouse" (the default), "touch" or "pen"
     * @returns {boolean}  whether a point was there
     */
    click(x, y, { pointerType = "mouse" } = {}) {
      const event = pointer(x, y, { pointerType });
      overlays.press(event, one);
      return overlays.release(event);
    },
    /** Hover a spot with the mouse; without one the mouse leaves. @param {number} [x] @param {number} [y] */
    hover(x, y) {
      if (x === undefined || y === undefined) overlays.leave();
      else overlays.move(pointer(x, y));
      overlays.hoverNow();
    },
    /** An event for `overlays.press`, `move` and `release`, for a test of its own. */
    pointer,
  };
}

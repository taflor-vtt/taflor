// @ts-check
import { kinds } from "@taflor/api";

import { MEASURE_KIND, measureOrigin, readMeasure } from "./measure.js";
import { MeasureObject } from "./MeasureObject.js";

const { distanceScale, formatDistance, formatNumber } = kinds.grid;

/** @typedef {any} ObjectStore  the table's `ObjectStore` */

/**
 * Keeps the size labels of the measure objects up to date: a line's or cone's length, a
 * circle's radius, a rectangle's sides, in the units of the battlemap under the measure's
 * origin. Without a gridded map there the label stays empty. Any change of a measure or of a
 * map can change a label, so they are all recomputed once per frame after changes.
 */
export class MeasureLabels {
  /** @param {ObjectStore} store */
  constructor(store) {
    this.store = store;
    this._frame = 0;
    const schedule = () => {
      if (!this._frame) this._frame = requestAnimationFrame(() => this.update());
    };
    /** @type {(() => void)[]} */
    this._off = ["added", "changed", "moved", "removed", "state"].map((event) => store.on(event, schedule));
  }

  /** Stop following the store (the plugin stops). */
  destroy() {
    for (const off of this._off.splice(0)) off();
    if (this._frame) cancelAnimationFrame(this._frame);
    this._frame = 0;
  }

  update() {
    this._frame = 0;
    const objects = this.store.all().map((/** @type {{data: Record<string, any>}} */ object) => object.data);
    for (const object of this.store.all()) {
      if (object.kind !== MEASURE_KIND || !(object instanceof MeasureObject)) continue;
      const box = object.serializeTransform();
      const { shape } = readMeasure(object.data.data);
      const scale = distanceScale(objects, measureOrigin(box, shape));
      if (!scale) {
        object.setLabel("");
        continue;
      }
      const length = (/** @type {number} */ px) => px * scale.perPixel;
      let text;
      if (shape === "circle") text = formatDistance(length(box.width / 2), scale.unit);
      else if (shape === "rect") text = `${formatNumber(length(box.width))} × ${formatDistance(length(box.height), scale.unit)}`;
      else text = formatDistance(length(box.width), scale.unit);
      object.setLabel(text);
    }
  }
}

// @ts-check
import { readDie } from "./DieObject.js";

/** A new die's box without a size of its own (`protocol.DIE_SIZE`). */
const DIE_SIZE = 64;

/**
 * How `OfflineSync` (dev harness, sandbox, demo) makes and changes a die like the server
 * (`operations.die_patch`, `protocol.die_data`, §7.7 `KindOffline`). `die.set` and `die.roll`
 * are core messages: `OfflineSync.die` answers them.
 * @type {import("../../static/table/js/objects/kind.js").KindOffline}
 */
export const offline = {
  /**
   * Like `die_patch`: complete data (the creator's dice skin unless asked; a new die shows its
   * highest value), the box centred on x/y, 64 px unless the request names a size, on the
   * objects layer.
   */
  create(props, me) {
    const width = Number(props.width ?? props.height) || DIE_SIZE;
    const height = Number(props.height) || width;
    const asked = props.data || {};
    const data = readDie({ skin: me.dice_skin, ...asked });
    return {
      ...props,
      layer: "objects",
      x: (Number(props.x) || 0) - width / 2,
      y: (Number(props.y) || 0) - height / 2,
      width,
      height,
      data: { ...data, value: Number.isInteger(asked.value) ? data.value : data.sides, ...(asked.ext === undefined ? {} : { ext: asked.ext }) },
    };
  },
  /** Like `die_data`: fewer sides keep the value when the die can show it, else the new highest. */
  update(object, patch) {
    if (patch.data && "sides" in patch.data) object.data = { ...object.data, ...readDie(object.data) };
  },
};

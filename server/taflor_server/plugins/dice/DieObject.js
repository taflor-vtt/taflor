// @ts-check
import { kinds, TableObject } from "@taflor/api";

import { t } from "./labels.js";

/** The kind's short name, which the plugin registers, and its id on the wire and in storage. */
export const DIE_NAME = "die";
export const DIE_KIND = "dice:die";

/** What a die shows (`readDie` of the core, which draws it in 3D too). */
export const readDie = kinds.dice.read;

/**
 * The label of a die: its name, else what it is and shows ("d20 showing 17").
 * @param {{name?: string, data?: Record<string, any>}} object
 */
export function dieLabel(object) {
  const { sides, value } = readDie(object.data);
  return object.name || t("die.label", { sides, value });
}

/**
 * A die lying on the table (`kind: "dice:die"`): an invisible box for hit-testing, selection, the
 * transformer and the context menu, named for screen readers by what it shows. `PropLayer`
 * draws its 3D die, following the box, and animates sets and rolls. Where it cannot (no WebGL,
 * three.js failed to load: `.is-without-3d` on the world) the box shows a flat die instead, its
 * type and value. A digit typed over it that waits for a second one shows at its corner
 * (`showPending`).
 */
export class DieObject extends TableObject {
  /** @type {HTMLElement | null} the waiting digit's badge */
  _pending = null;

  /**
   * Without a name, the inspector calls it by what it shows.
   * @param {{name?: string, data?: Record<string, any>}} data  the object's
   */
  static fallbackName(data) {
    return dieLabel(data);
  }

  renderContent() {
    const content = this.content;
    content.classList.add("table-die");
    const label = dieLabel(this.data);
    this.element.title = label;
    content.setAttribute("role", "img");
    content.setAttribute("aria-label", label);
    const { sides, value } = readDie(this.data.data);
    const flat = document.createElement("span");
    flat.className = "table-die__flat";
    flat.setAttribute("aria-hidden", "true");
    const shown = document.createElement("span");
    shown.className = "table-die__value";
    shown.textContent = String(value);
    const type = document.createElement("span");
    type.className = "table-die__type";
    type.textContent = t("die.type", { sides });
    flat.append(shown, type);
    content.replaceChildren(flat);
    if (this._pending) content.append(this._pending);
  }

  /**
   * The first digit typed over the die while it waits for a second one; null takes it away.
   * @param {string | null} digit
   */
  showPending(digit) {
    if (digit === null) {
      this._pending?.remove();
      this._pending = null;
      return;
    }
    if (!this._pending) {
      this._pending = document.createElement("span");
      this._pending.className = "table-die__pending";
      this._pending.setAttribute("aria-hidden", "true");
    }
    this._pending.textContent = `${digit}…`;
    this.content.append(this._pending);
  }
}

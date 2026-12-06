// @ts-check
import { DieDigits } from "./dieInput.js";
import { DIE_KIND, DieObject, readDie } from "./DieObject.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("./DiceActions.js").DiceActions} DiceActions */

/**
 * The dice keys, as in Tabletop Simulator: with the mouse over a die the user may set or roll,
 * R rolls it and digits set it (`DieDigits`: a first digit that could still become a two-digit
 * value waits 600 ms and shows at the die). The keys act on the die under the mouse, never on
 * the selection, and only on the table itself (not in a field, behind a modal, with Ctrl, ⌘ or
 * Alt).
 *
 * The die under the mouse is looked up at the mouse's last position whenever the mouse, the
 * camera or an object moves (once per frame at most, and only while the mouse is on the table),
 * so a die that slides under a resting mouse counts too. A die the keys would hit shows a soft
 * ring (`is-key-target`).
 */
export class DiceKeys {
  /**
   * @param {Table} table
   * @param {DiceActions} actions
   */
  constructor(table, actions) {
    this.table = table;
    this.actions = actions;
    /** The mouse on the table, in client px; null when it is elsewhere (or a finger). */
    /** @type {{x: number, y: number} | null} */
    this.pointer = null;
    /** @type {DieObject | null} the die the keys go to */
    this.target = null;
    /** The dice on the table: without any, nothing is looked up. @type {Set<string>} */
    this.dice = new Set();
    this._frame = 0;
    this.digits = new DieDigits({
      set: (id, value) => this._send(id, "set", value),
      show: (id, digit) => {
        const die = this.table.store.get(id);
        if (die instanceof DieObject) die.showPending(digit);
      },
    });

    /** What takes the listeners down again (`destroy`). @type {(() => void)[]} */
    this._offs = [];
    const listening = new AbortController();
    this._offs.push(() => listening.abort());
    const viewport = table.viewport;
    viewport.addEventListener("pointermove", (event) => {
      if (event.pointerType !== "mouse") return;
      this.pointer = { x: event.clientX, y: event.clientY };
      this.schedule();
    }, { signal: listening.signal });
    viewport.addEventListener("pointerleave", () => {
      this.pointer = null;
      this.schedule();
    }, { signal: listening.signal });
    this._offs.push(table.camera.on("change", () => this.schedule()));
    for (const event of /** @type {const} */ (["added", "changed"])) {
      this._offs.push(table.store.on(event, (object) => {
        if (object.kind === DIE_KIND) this.dice.add(object.id);
        else this.dice.delete(object.id);
        this.schedule();
      }));
    }
    for (const event of /** @type {const} */ (["moved", "state"])) this._offs.push(table.store.on(event, () => this.schedule()));
    this._offs.push(table.store.on("removed", (object) => {
      this.dice.delete(object.id);
      if (this.digits.pending?.id === object.id) this.digits.drop();
      this.schedule();
    }));
    // The dice already on the table (the kind may come after the state).
    for (const object of table.store.all()) if (object.kind === DIE_KIND) this.dice.add(object.id);
  }

  /** Stop listening; the ring and a waiting digit go. */
  destroy() {
    for (const off of this._offs.splice(0)) if (typeof off === "function") off();
    if (this._frame) cancelAnimationFrame(this._frame);
    this._frame = 0;
    this.digits.drop();
    this.target?.element.classList.remove("is-key-target");
    this.target = null;
    this.dice.clear();
  }

  /** Look for the die under the mouse on the next frame. */
  schedule() {
    if (this._frame || (!this.dice.size && !this.target)) return;
    this._frame = requestAnimationFrame(() => {
      this._frame = 0;
      this.update();
    });
  }

  /** The die under the mouse that the user may set or roll; its ring. */
  update() {
    const die = this._dieUnderPointer();
    const target = die && this.table.access.mayRollDie(die) && !this.table._modalOpen() ? die : null;
    if (target === this.target) return;
    this.target?.element.classList.remove("is-key-target");
    target?.element.classList.add("is-key-target");
    this.target = target;
    // Moving off the die (or onto another) sets a waiting digit.
    this.digits.leave(target?.id ?? null);
  }

  /**
   * A key on the table: R or a digit over a die the user may set or roll.
   * @param {KeyboardEvent} event
   * @returns {boolean} whether the key went to a die
   */
  key(event) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return false;
    const key = event.key;
    const digit = /^[0-9]$/.test(key);
    if (!digit && key !== "r" && key !== "R") return false;
    // Looked up now: the die may have moved under the mouse since the last frame.
    const die = this._dieUnderPointer();
    if (!die || !this.table.access.mayRollDie(die)) return false;
    event.preventDefault();
    if (event.repeat) return true;
    const { sides } = readDie(die.data.data);
    if (digit) this.digits.press(die.id, sides, key);
    else {
      // R wins over a waiting digit: the die only tumbles.
      this.digits.drop();
      this._send(die.id, "roll");
    }
    return true;
  }

  /** @returns {DieObject | null} */
  _dieUnderPointer() {
    if (!this.pointer || !this.dice.size) return null;
    const hit = document.elementFromPoint(this.pointer.x, this.pointer.y);
    const element = /** @type {HTMLElement | null} */ (hit?.closest?.("[data-object-id]") ?? null);
    if (!element || !this.table.viewport.contains(element)) return null;
    const object = this.table.store.get(element.dataset.objectId || "");
    return object instanceof DieObject ? object : null;
  }

  /**
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]
   */
  _send(id, action, value) {
    const die = this.table.store.get(id);
    // The die may have gone, or the user lost the right, while a digit waited.
    if (!die || !this.table.access.mayRollDie(die)) return;
    this.actions.sendOrSay([id], action, value);
  }
}

// @ts-check
import { DiePacer } from "./dieInput.js";
import { DIE_KIND } from "./DieObject.js";
import { t } from "./labels.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("@taflor/api").TableObject} TableObject */

/**
 * What the dice do on a table: set and roll them (`die.set`, `die.roll`, kept under the server's
 * limit by `DiePacer`), ask for a value ("Set value…") and change their skin and type. A set or
 * rolled die turns or tumbles when the server answers.
 */
export class DiceActions {
  /**
   * @param {Table} table
   * @param {{ask: (die: TableObject, returnTo: HTMLElement | null) => Promise<number | null>}} prompt
   *   "Set value…"'s dialog (`DieValuePrompt`)
   */
  constructor(table, prompt) {
    this.table = table;
    this.prompt = prompt;
    /** Sets and rolls, kept under the server's limit (dieInput.js). */
    this.pacer = new DiePacer({
      send: (id, action, value) => table.sync.die?.(id, action, value) ?? false,
      // What waited for a slot when the connection went is given up: one toast says so.
      onDropped: () => table.hud.notify(t("die.dropped"), "error"),
    });
  }

  /**
   * Set or roll the dice among `ids`. Paced: a roll of many dice goes out five at a time.
   * @param {Iterable<string>} ids
   * @param {"set" | "roll"} action
   * @param {number} [value]
   * @returns {boolean} false when nothing could be sent (offline)
   */
  send(ids, action, value) {
    const { store, sync } = this.table;
    if (store.access.readOnly || !sync.die) return false;
    let sent = true;
    for (const id of [...ids]) {
      if (store.get(id)?.kind === DIE_KIND) sent = this.pacer.request(id, action, value) && sent;
    }
    return sent;
  }

  /**
   * `send`, and a toast when it could not.
   * @param {Iterable<string>} ids
   * @param {"set" | "roll"} action
   * @param {number} [value]
   */
  sendOrSay(ids, action, value) {
    if (!this.send(ids, action, value)) this.table.hud.notify(t("die.offline"), "error");
  }

  /**
   * Roll dice (the context menu's "Roll", the inspector's).
   * @param {string[]} ids
   */
  roll(ids) {
    this.sendOrSay(ids, "roll");
  }

  /**
   * Ask for a die's value ("Set value…") and set it.
   * @param {TableObject} die
   */
  async askValue(die) {
    const table = this.table;
    // Back to the table afterwards: the menu that opened it is gone.
    const value = await this.prompt.ask(die, table.viewport);
    if (value === null || !table.store.get(die.id) || !table.access.mayRollDie(die)) return;
    this.sendOrSay([die.id], "set", value);
  }

  /**
   * Give the dice among the objects another skin.
   * @param {Iterable<string>} ids
   * @param {string} skin
   */
  setSkin(ids, skin) {
    this.table.actions.apply(ids, (object) => (object.kind === DIE_KIND && object.data.data?.skin !== skin ? { data: { skin } } : null));
  }

  /**
   * Make the dice among the objects another type (the GM's); a value the new type cannot show
   * becomes its highest, on the server.
   * @param {Iterable<string>} ids
   * @param {number} sides
   */
  setSides(ids, sides) {
    this.table.actions.apply(ids, (object) => (object.kind === DIE_KIND && object.data.data?.sides !== sides ? { data: { sides } } : null));
  }
}

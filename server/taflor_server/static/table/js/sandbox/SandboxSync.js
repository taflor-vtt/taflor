// @ts-check
import { rollExpression, rollFields } from "../diceSystems.js";
import { OfflineSync } from "../OfflineSync.js";
import { FOE_KINDS, rollActor, sourceIdOf } from "../objectSource.js";

/** @typedef {import("../types.js").DicePreferences} DicePreferences */
/** @typedef {import("../types.js").DiceRoll} DiceRoll */
/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ServerMessage} ServerMessage */

/**
 * The sandbox's own roll, from the page config: its header and `expression` (`4d6`), rolled by
 * the page's dice system (the config's `dice_system`). An older config's `dice` count stands for
 * `<dice>d6`; its `minimum` is a rule of a system, which the core doesn't apply (D13).
 * @typedef {{header: string, expression?: string, dice?: number, minimum?: number}} SandboxRoll
 */

/**
 * How the visitor's rolls look: the Dice settings, and the colour of a "player" tint (null: the
 * automatic one).
 * @typedef {DicePreferences & {player_color: string | null}} RollLook
 */

/**
 * The server of the "Try the table" sandbox: OfflineSync with the page's demo scene, so the table
 * works as it does offline and nothing leaves the browser. It also rolls the dice of the
 * sandbox bar, and every roll, initiative included, shows the visitor's dice settings.
 */
export class SandboxSync extends OfflineSync {
  /**
   * @param {ConstructorParameters<typeof OfflineSync>[0] & {roll: SandboxRoll,
   *   savedViews?: import("../types.js").SavedView[]}} options  `savedViews`: the views the
   *   scene comes with; the visitor's own are added to them, in memory
   */
  constructor({ roll, savedViews = [], ...options }) {
    super(options);
    // Not `roll`: that is OfflineSync's roll of the dice log's field.
    this.sandboxRoll = roll;
    this.savedViews = savedViews;
    /** The look of the visitor's rolls; the page sets it once the table has its settings. */
    /** @type {() => RollLook | null} */
    this.rollLook = () => null;
  }

  /**
   * Roll the sandbox's dice with the page's dice system (`diceSystem`, `diceSystems.js`). The
   * dice land on the token, if one is given, else in the middle of the table.
   * @param {ObjectData | null} token
   */
  rollDice(token) {
    const result = rollExpression(sandboxExpression(this.sandboxRoll), Math.random, {}, this.diceSystem);
    if (!result) return;
    this._reply({
      type: "dice.rolled",
      roll_id: crypto.randomUUID(),
      at: Date.now(),
      by_user_id: this.me.user_id,
      roller: null,
      actor: rollActor(token),
      foe_token_id: token && sourceIdOf(token, FOE_KINDS) !== null ? token.id : null,
      header: this.sandboxRoll.header,
      description: "",
      ...rollFields(result),
      skin: "",
      effects: {},
    });
  }

  /** A die the visitor places is in their dice skin, like the scene's own die. */
  _dieSkin() {
    return this.rollLook()?.skin || super._dieSkin();
  }

  /**
   * Every roll, the combat tracker's too, in the visitor's dice settings.
   * @param {ServerMessage} message
   */
  _reply(message) {
    const look = message.type === "dice.rolled" ? this.rollLook() : null;
    super._reply(look ? { ...message, ...look } : message);
  }
}

/**
 * The expression of the sandbox's roll.
 * @param {SandboxRoll} roll
 */
function sandboxExpression(roll) {
  if (typeof roll.expression === "string" && roll.expression.trim()) return roll.expression;
  return `${Number.isInteger(roll.dice) && /** @type {number} */ (roll.dice) > 0 ? roll.dice : 1}d6`;
}

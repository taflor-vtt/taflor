// @ts-check
import { Access } from "./access.js";
import { playersToken } from "./CombatTracker.js";
import { DEFAULT_DICE_SYSTEM, initiativeSpec, rollExpression, rollFields } from "./diceSystems.js";
import { ERROR, refusal } from "./errorCodes.js";
import { kindDef } from "./objects/registry.js";
import { FOE_KINDS, rollActor, sameSource, sourceIdOf, sourceOf, sourceRef } from "./objectSource.js";
import { GM_ONLY_KINDS } from "./types.js";

/** @typedef {import("./types.js").Combat} Combat */
/** @typedef {import("./types.js").CombatRequest} CombatRequest */
/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").TokenSource} TokenSource */
/** @typedef {import("./errorCodes.js").Refusal} Refusal */

/**
 * @typedef {Object} OfflineCombatant
 * @property {string} token_id
 * @property {number | null} initiative
 * @property {number} tiebreak
 */

/**
 * @typedef {Object} OfflineCombatState
 * @property {number} round
 * @property {boolean} started
 * @property {string | null} active
 * @property {OfflineCombatant[]} combatants  in join order
 */

/**
 * The combat seed of the dev harness: like a snapshot, without `rolled`.
 * @typedef {{round?: number, started?: boolean, active?: string | null,
 *   combatants: {token_id: string, initiative: number | null}[]}} CombatSeed
 */

/**
 * @typedef {{combat?: Combat | null, rolls?: DiceRoll[], manual?: Refusal, error?: Refusal}} CombatAnswer
 *   `combat`: the new snapshot when anything changed (null: the combat ended); `rolls`: the
 *   initiative rolls made; `manual`: some tokens have no way to roll and are entered by hand
 */

/**
 * The server's combat rules for OfflineSync (contract-combat.md): permissions, order, rounds and
 * the per-group snapshot. Initiative rolls as the browser's dice system says
 * (`diceSystems.initiativeSpec`); with `standard` a token is entered by hand unless its source's
 * record names an `InitiativeSpec`.
 */
export class OfflineCombat {
  /**
   * @param {{me: Me, objects: Map<string, ObjectData>, sources: TokenSource[], rollOnSite?: boolean,
   *   seed?: CombatSeed | null, diceSystem?: string}} options  `diceSystem`: the page's dice
   *   system (`diceSystems.rollExpression`)
   */
  constructor({ me, objects, sources, rollOnSite = true, seed = null, diceSystem = DEFAULT_DICE_SYSTEM }) {
    this.me = me;
    this.diceSystem = diceSystem;
    /** Who controls a token, as the live client has it (`Access.controls`). */
    this._access = new Access({ me });
    this.objects = objects;
    this.sources = sources;
    this.rollOnSite = rollOnSite;
    /** @type {OfflineCombatState | null} */
    this.state = seed
      ? {
          round: seed.round ?? 1,
          started: !!seed.started,
          active: seed.active ?? null,
          combatants: seed.combatants.map((entry) => ({ ...entry, tiebreak: Math.random() })),
        }
      : null;
  }

  /**
   * The snapshot as the local user's group receives it.
   * @returns {Combat | null}
   */
  snapshot() {
    const state = this.state;
    if (!state) return null;
    const visible = this._ordered().filter((entry) => this.me.is_gm || this._visible(entry.token_id));
    let active = state.active;
    if (active && !visible.some((entry) => entry.token_id === active)) active = "hidden";
    return {
      round: state.round,
      started: state.started,
      active,
      combatants: visible.map(({ token_id, initiative }) => ({ token_id, initiative, rolled: initiative !== null })),
    };
  }

  /**
   * Like `combat.py`, in its order of checks and with its error codes.
   * @param {CombatRequest} request
   * @returns {CombatAnswer}
   */
  handle(request) {
    const gm = this.me.is_gm;
    const state = this.state;
    switch (request.type) {
      case "combat.add": {
        const ids = this._tokens(request.token_ids);
        if (!Array.isArray(ids)) return { error: ids };
        const combat = state || (this.state = { round: 1, started: false, active: null, combatants: [] });
        for (const id of ids) {
          if (!combat.combatants.some((entry) => entry.token_id === id)) {
            combat.combatants.push({ token_id: id, initiative: null, tiebreak: Math.random() });
          }
        }
        return { combat: this.snapshot() };
      }
      case "combat.remove": {
        const ids = this._tokens(request.token_ids);
        if (!Array.isArray(ids)) return { error: ids };
        if (!state) return inactive();
        for (const id of ids) this.dropToken(id);
        return { combat: this.snapshot() };
      }
      case "combat.roll": {
        if (!state) return inactive();
        /** @type {string[]} */
        let ids;
        if ("who" in request && request.who === "npcs") {
          if (!gm) return denied();
          ids = state.combatants.filter((entry) => entry.initiative === null && !this._playersToken(entry.token_id)).map((entry) => entry.token_id);
        } else {
          if ("who" in request) return { error: refusal("who must be npcs") };
          const named = this._tokens(request.token_ids);
          if (!Array.isArray(named)) return { error: named };
          if (!named.every((id) => state.combatants.some((entry) => entry.token_id === id))) return notInCombat();
          // Who rolled already is skipped, like the server's.
          ids = named.filter((id) => this._entry(id).initiative === null);
        }
        if (!ids.length) return {};
        if (!this.rollOnSite) return { error: refusal("Roll your dice and enter the result", ERROR.combatManual) };
        // The rolls of one request share a card in the dice tray, as the server's.
        const batch = ids.length > 1 ? crypto.randomUUID() : null;
        /** @type {DiceRoll[]} */
        const rolls = [];
        for (const id of ids) {
          const roll = this._roll(id, batch);
          if (!roll) continue;
          rolls.push(roll);
          this._entry(id).initiative = /** @type {number} */ (roll.total);
        }
        // Like the server's: a token whose source has no way to roll is entered by hand.
        const manual = rolls.length < ids.length ? refusal("Roll your dice and enter the result", ERROR.combatManual) : undefined;
        if (!rolls.length) return { error: manual };
        this._autoBegin();
        return { combat: this.snapshot(), rolls, ...(manual ? { manual } : {}) };
      }
      case "combat.set_initiative": {
        const value = request.value;
        if (typeof value !== "number" || !Number.isInteger(value)) return { error: refusal("value must be a whole number") };
        if (value < -99 || value > 999) return { error: refusal("value is out of range") };
        const ids = this._tokens([request.token_id]);
        if (!Array.isArray(ids)) return { error: ids };
        if (!state) return inactive();
        const entry = state.combatants.find((candidate) => candidate.token_id === request.token_id);
        if (!entry) return notInCombat();
        entry.initiative = value;
        this._autoBegin();
        return { combat: this.snapshot() };
      }
      case "combat.begin":
        if (!gm) return denied();
        if (!state) return inactive();
        this._begin();
        return { combat: this.snapshot() };
      case "combat.next":
      case "combat.prev": {
        if (!state) return inactive();
        if (!state.started) return notStarted();
        const mine = state.active !== null && this._mayControl(state.active);
        if (!gm && !(request.type === "combat.next" && mine)) return denied();
        this._step(request.type === "combat.next" ? 1 : -1);
        return { combat: this.snapshot() };
      }
      case "combat.activate":
        if (!gm) return denied();
        if (!state) return inactive();
        if (!state.started) return notStarted();
        if (!state.combatants.some((entry) => entry.token_id === request.token_id)) return notInCombat();
        state.active = request.token_id;
        return { combat: this.snapshot() };
      case "combat.end":
        if (!gm) return denied();
        if (!state) return inactive();
        this.state = null;
        return { combat: null };
      default:
        return { error: refusal("unknown message type", ERROR.typeUnknown) };
    }
  }

  /**
   * A deleted token leaves the combat (CASCADE); the turn passes on if it was active.
   * @param {string} id
   * @returns {boolean} whether the combat changed
   */
  dropToken(id) {
    const state = this.state;
    const index = state ? state.combatants.findIndex((entry) => entry.token_id === id) : -1;
    if (!state || index < 0) return false;
    if (state.active === id) {
      const order = this._ordered();
      const next = order[order.findIndex((entry) => entry.token_id === id) + 1] || order[0];
      state.active = next && next.token_id !== id ? next.token_id : null;
    }
    state.combatants.splice(index, 1);
    return true;
  }

  _begin() {
    const state = /** @type {OfflineCombatState} */ (this.state);
    state.started = true;
    state.round = 1;
    state.active = this._ordered()[0]?.token_id ?? null;
  }

  _autoBegin() {
    const state = this.state;
    if (state && !state.started && state.combatants.length && state.combatants.every((entry) => entry.initiative !== null)) {
      this._begin();
    }
  }

  /** @param {1 | -1} step */
  _step(step) {
    const state = /** @type {OfflineCombatState} */ (this.state);
    const order = this._ordered();
    if (!order.length) return;
    const index = order.findIndex((entry) => entry.token_id === state.active);
    let next = index < 0 ? 0 : index + step;
    if (next >= order.length) {
      next = 0;
      state.round += 1;
    } else if (next < 0) {
      next = order.length - 1;
      state.round = Math.max(1, state.round - 1);
    }
    state.active = order[next].token_id;
  }

  /** By initiative and tiebreak once started (unrolled last), else in join order. */
  _ordered() {
    const state = this.state;
    if (!state) return [];
    if (!state.started) return [...state.combatants];
    return [...state.combatants].sort((a, b) => {
      if ((a.initiative === null) !== (b.initiative === null)) return a.initiative === null ? 1 : -1;
      return (b.initiative ?? 0) - (a.initiative ?? 0) || b.tiebreak - a.tiebreak;
    });
  }

  /** @param {string} id */
  _entry(id) {
    return /** @type {OfflineCombatant} */ (this.state?.combatants.find((entry) => entry.token_id === id));
  }

  /**
   * The ids when every one is a token the local user may act for (`combat.tokens_for`), else why
   * not: a token hidden from a player (`hiddenFromPlayers`) is as unknown as a missing one.
   * @param {unknown} ids
   * @returns {string[] | Refusal}
   */
  _tokens(ids) {
    if (!Array.isArray(ids) || !ids.length) return refusal("token_ids must be a list of token ids");
    for (const id of ids) {
      const object = this.objects.get(id);
      if (object?.kind !== "token" || (hiddenFromPlayers(object) && !this.me.is_gm)) return refusal("unknown object", ERROR.objectUnknown);
      if (!this._mayControl(id)) return refusal("not allowed to act for this token", ERROR.roleDenied);
    }
    return [...new Set(ids)];
  }

  /**
   * Whether the user acts for the token: the GM, else its controllers and the owners of its
   * source (`Access.controls`, SPEC §5.4), one hidden from the players the GM only.
   * @param {string} id
   */
  _mayControl(id) {
    const object = this.objects.get(id);
    if (!object) return false;
    if (this.me.is_gm) return true;
    return !hiddenFromPlayers(object) && this._access.controls(object);
  }

  /**
   * A token its player rolls for, which "Roll for all NPCs" leaves out: one with controllers or
   * an owned source (`playersToken`, as the server's `combat.is_pc_token`).
   * @param {string} id
   */
  _playersToken(id) {
    const token = this.objects.get(id);
    return !!token && playersToken(token);
  }

  /**
   * Whether players see the token (`combat.snapshot`).
   * @param {string} id
   */
  _visible(id) {
    const object = this.objects.get(id);
    return !!object && !hiddenFromPlayers(object);
  }

  /**
   * Whether any of `ids` is in the combat.
   * @param {string[]} ids
   */
  includes(ids) {
    const state = this.state;
    return !!state && ids.some((id) => state.combatants.some((entry) => entry.token_id === id));
  }

  /**
   * The source record of a token, or null.
   * @param {string} id
   * @returns {TokenSource | null}
   */
  _record(id) {
    const source = sourceOf(this.objects.get(id));
    if (!source) return null;
    return this.sources.find((candidate) => sameSource(sourceRef(candidate.provider, candidate.kind, candidate.id), source)) || null;
  }

  /**
   * Roll a token's initiative as the page's dice system says (`diceSystems.initiativeSpec`, by
   * default the `standard` plugin's); null when it has no way to roll, or no total.
   * @param {string} id
   * @param {string | null} batch
   * @returns {DiceRoll | null}
   */
  _roll(id, batch) {
    const object = /** @type {ObjectData} */ (this.objects.get(id));
    const spec = initiativeSpec(this._record(id), this.diceSystem);
    const result = spec ? rollExpression(spec.expression, Math.random, {}, this.diceSystem) : null;
    if (!result || typeof result.total !== "number") return null;
    // As the server shapes it for players: the roll of a token hidden from them names no token,
    // actor or system data (`dice.broadcast_roll`).
    const hidden = hiddenFromPlayers(object) && !this.me.is_gm;
    return {
      type: "dice.rolled",
      roll_id: crypto.randomUUID(),
      at: Date.now(),
      by_user_id: this.me.user_id,
      // The token's name, as the server's `roll_message(name=token.name)`, none for a hidden one.
      roller: hidden ? null : object.name,
      actor: hidden ? null : rollActor(object),
      foe_token_id: !hidden && sourceIdOf(object, FOE_KINDS) !== null ? object.id : null,
      header: "Initiative",
      description: object.name,
      ...rollFields(result),
      ...(hidden ? { ext: null } : {}),
      skin: "",
      effects: {},
      ...(hidden ? {} : { token_id: id }),
      ...(batch ? { batch } : {}),
      initiative: true,
    };
  }
}

/** @returns {CombatAnswer} */
function denied() {
  return { error: refusal("only the game master may do this", ERROR.roleDenied) };
}

/** @returns {CombatAnswer} */
function inactive() {
  return { error: refusal("no combat is running", ERROR.combatInactive) };
}

/** @returns {CombatAnswer} */
function notStarted() {
  return { error: refusal("the combat has not started yet", ERROR.combatInactive) };
}

/** @returns {CombatAnswer} */
function notInCombat() {
  return { error: refusal("this token is not in the combat") };
}

/**
 * Whether players neither see nor change the object (`TableObject.hidden_from_players`): hidden
 * by the GM, in unexplored fog or of a GM-only kind.
 * @param {ObjectData} object
 */
function hiddenFromPlayers(object) {
  return !!object.hidden || !!object.fogged || !!kindDef(object.kind).gmOnly || GM_ONLY_KINDS.includes(object.kind);
}

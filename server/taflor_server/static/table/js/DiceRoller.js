// @ts-check
import { canRoll, MAX_EXPRESSION, MAX_LABEL, namedRolls, recentRolls, rememberRoll, splitRoll } from "./diceRolls.js";
import { t } from "./i18n.js";

/**
 * @typedef {import("./diceRolls.js").DiceConfig} DiceConfig
 * @typedef {import("./diceRolls.js").TypedRoll} TypedRoll
 * @typedef {import("./types.js").SourceRef} SourceRef
 * @typedef {{expression: string, label: string, actor?: SourceRef, token?: string}} RollRequest
 * @typedef {{name: string, actor: SourceRef, token: string}} RollTarget  whom a roll is for
 */

/**
 * The roll field at the bottom of the dice log (SPEC §8.5, since 0.12.0): what the user types
 * ("2d6+1 Go aggro"), checked as the server reads rolls, the game's named rolls as buttons and
 * the user's last ten rolls. It rolls for the selected token the user may roll for, unless they
 * choose to roll as themselves. With `manualRolls: "all"` it is a line that says the game rolls
 * real dice. Every roll is public, as all rolls are.
 */
export class DiceRoller {
  /**
   * @param {{dice: DiceConfig, lang: string, roll: (request: RollRequest) => Promise<string | null>,
   *   target?: () => RollTarget | null, storage?: Storage | null}} options
   *   `roll`: sends a roll, resolves to null when it went through or to the refusal's words;
   *   `target`: the selected token's character, if the user may roll for it; `storage`: where the
   *   last rolls are kept (`localStorage` by default)
   */
  constructor({ dice, lang, roll, target = () => null, storage }) {
    this.dice = dice;
    this.send = roll;
    this.target = target;
    this.storage = storage;
    this.pending = false;
    this.element = document.createElement("div");
    this.element.className = "table-dice-roller";
    if (dice.manualRolls === "all") {
      const manual = document.createElement("p");
      manual.className = "table-dice-roller__manual";
      manual.textContent = t("diceRoller.manual");
      this.element.append(manual);
      /** @type {HTMLInputElement | null} */
      this.input = null;
      return;
    }

    // The game's named rolls, rolled at once with their names as labels.
    const named = namedRolls(dice, lang);
    this.named = document.createElement("div");
    this.named.className = "table-dice-roller__chips";
    this.named.setAttribute("role", "group");
    this.named.setAttribute("aria-label", t("diceRoller.named"));
    this.named.hidden = !named.length;
    for (const entry of named) {
      const chip = this._chip(entry.label, entry.expression);
      chip.classList.add("is-named");
      chip.addEventListener("click", () => void this._roll({ expression: entry.expression, label: entry.label }, false));
      this.named.append(chip);
    }

    // The last rolls: a click puts one in the field, a double click rolls it.
    /** @type {HTMLDivElement} */
    this.recent = document.createElement("div");
    this.recent.className = "table-dice-roller__chips";
    this.recent.setAttribute("role", "group");
    this.recent.setAttribute("aria-label", t("diceRoller.recent"));

    /** @type {HTMLLabelElement} */
    this.forLine = document.createElement("label");
    this.forLine.className = "table-dice-roller__for";
    /** @type {HTMLSpanElement} */
    this.forName = document.createElement("span");
    /** @type {HTMLInputElement} */
    this.asMe = document.createElement("input");
    this.asMe.type = "checkbox";
    const asMeText = document.createElement("span");
    asMeText.textContent = t("diceRoller.asMe");
    this.forLine.append(this.forName, this.asMe, asMeText);
    this.forLine.hidden = true;

    /** @type {HTMLFormElement} */
    this.form = document.createElement("form");
    this.form.className = "table-dice-roller__row";
    this.input = document.createElement("input");
    this.input.type = "text";
    this.input.className = "table-dice-roller__input";
    this.input.inputMode = "text";
    this.input.autocomplete = "off";
    this.input.spellcheck = false;
    this.input.enterKeyHint = "send";
    this.input.maxLength = MAX_EXPRESSION + MAX_LABEL + 1;
    this.input.placeholder = t("diceRoller.placeholder");
    this.input.setAttribute("aria-label", t("diceRoller.field"));
    /** @type {HTMLButtonElement} */
    this.button = document.createElement("button");
    this.button.type = "submit";
    this.button.className = "table-dice-roller__roll";
    this.button.textContent = t("diceRoller.roll");
    /** @type {HTMLButtonElement} */
    this.helpButton = document.createElement("button");
    this.helpButton.type = "button";
    this.helpButton.className = "table-dice-roller__help-button";
    this.helpButton.textContent = "?";
    this.helpButton.title = t("diceRoller.help");
    this.helpButton.setAttribute("aria-label", t("diceRoller.help"));
    this.helpButton.setAttribute("aria-expanded", "false");
    this.form.append(this.input, this.button, this.helpButton);

    /** @type {HTMLParagraphElement} */
    this.help = document.createElement("p");
    this.help.className = "table-dice-roller__help";
    this.help.id = `table-dice-roller-help-${Math.random().toString(36).slice(2)}`;
    this.help.textContent = helpText(dice, named[0]?.expression);
    this.help.hidden = true;
    this.helpButton.setAttribute("aria-controls", this.help.id);

    /** @type {HTMLParagraphElement} */
    this.hint = document.createElement("p");
    this.hint.className = "table-dice-roller__hint";
    this.hint.id = `table-dice-roller-hint-${Math.random().toString(36).slice(2)}`;
    this.hint.setAttribute("role", "status");
    this.input.setAttribute("aria-describedby", this.hint.id);

    this.element.append(this.named, this.recent, this.forLine, this.form, this.help, this.hint);
    this._renderRecent(recentRolls(dice.game, this.storage));
    this.refreshTarget();

    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      void this._submit();
    });
    this.input.addEventListener("input", () => this._check(false));
    this.helpButton.addEventListener("click", () => {
      this.help.hidden = !this.help.hidden;
      this.helpButton.setAttribute("aria-expanded", String(!this.help.hidden));
    });
  }

  /** Put the cursor in the field. */
  focus() {
    this.input?.focus({ preventScroll: true });
  }

  /** Show for whom the next roll is: the selected token's character, if the user may roll for it. */
  refreshTarget() {
    if (!this.input) return;
    const target = this.target();
    this.forLine.hidden = !target;
    this.forName.textContent = target ? t("diceRoller.for", { name: target.name }) : "";
  }

  /**
   * A chip button: its words, and the roll it stands for as its hint.
   * @param {string} text
   * @param {string} title
   */
  _chip(text, title) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "table-dice-roller__chip";
    chip.textContent = text;
    chip.title = title;
    return chip;
  }

  /** @param {TypedRoll[]} rolls */
  _renderRecent(rolls) {
    this.recent.hidden = !rolls.length;
    this.recent.replaceChildren(
      ...rolls.map((roll) => {
        const text = roll.label ? `${roll.expression} ${roll.label}` : roll.expression;
        const chip = this._chip(text, t("diceRoller.recentHint", { roll: text }));
        chip.addEventListener("click", () => {
          if (!this.input) return;
          this.input.value = text;
          this._check(false);
          this.focus();
        });
        chip.addEventListener("dblclick", () => void this._roll(roll, true));
        return chip;
      }),
    );
  }

  /**
   * Check the field: a roll the game can't read gets the hint and `aria-invalid`.
   * @param {boolean} sending  also an empty field counts
   * @returns {TypedRoll | null}  what to roll, or null
   */
  _check(sending) {
    if (!this.input) return null;
    const typed = splitRoll(this.input.value);
    const empty = !typed.expression;
    const ok = !empty && canRoll(typed.expression, this.dice);
    this.input.setAttribute("aria-invalid", String(!ok && !empty));
    this._say(ok || (empty && !sending) ? "" : t("diceRoller.invalid"));
    return ok ? typed : null;
  }

  /** @param {string} text */
  _say(text) {
    this.hint.textContent = text;
    this.hint.hidden = !text;
  }

  async _submit() {
    const typed = this._check(true);
    if (!typed) return;
    if (await this._roll(typed, true)) {
      if (this.input) this.input.value = "";
    }
  }

  /**
   * Send a roll: for the selected token's character unless "as myself" is ticked. One at a time,
   * so a held Enter sends one roll. A typed roll that went through joins the last rolls.
   * @param {TypedRoll} roll
   * @param {boolean} typed
   * @returns {Promise<boolean>}  whether it went through
   */
  async _roll(roll, typed) {
    if (this.pending) return false;
    this.pending = true;
    this.button.disabled = true;
    this._say("");
    const target = this.forLine.hidden || this.asMe.checked ? null : this.target();
    /** @type {RollRequest} */
    const request = { expression: roll.expression, label: roll.label };
    if (target) Object.assign(request, { actor: target.actor, token: target.token });
    let refusal;
    try {
      refusal = await this.send(request);
    } finally {
      this.pending = false;
      this.button.disabled = false;
    }
    if (refusal) {
      this._say(refusal);
      return false;
    }
    if (typed) this._renderRecent(rememberRoll(this.dice.game, roll, this.storage));
    return true;
  }
}

/**
 * The help under the field: how the server reads a roll here.
 * @param {DiceConfig} dice
 * @param {string} [example]  a named roll of the game
 */
function helpText(dice, example) {
  if (dice.notation === "spec") {
    const named = example ? ` ${t("diceRoller.helpNamed", { example })}` : "";
    return `${t("diceRoller.helpSpec")}${named} ${t("diceRoller.helpLabel")}`;
  }
  if (dice.notation === "standard") return `${t("diceRoller.helpStandard")} ${t("diceRoller.helpLabel")}`;
  return `${t("diceRoller.helpHost")} ${t("diceRoller.helpLabel")}`;
}

// @ts-check
import { kinds } from "@taflor/api";

import { DIE_KIND, readDie } from "./DieObject.js";
import { registryLabel, t, tOr } from "./labels.js";

/** @typedef {import("@taflor/api").TableObject} TableObject */
/** @typedef {import("../../static/table/js/access.js").Access} Access */
/** @typedef {import("./DiceActions.js").DiceActions} DiceActions */

const { button, field, input, setValue } = kinds.ui;
const DIE_SIDES = kinds.dice.sides;
/** A value typed into the field is sent once it rests this long, ms. */
const VALUE_PAUSE_MS = 450;

/**
 * The dice's part of the inspector: a die's type (the GM's), its value with "Roll" beside it,
 * and its skin, the skins grouped by their families as in the dice settings. A player who
 * selects dice gets it alone, its controls as far as they may use them.
 */
export class DiceFieldset {
  /**
   * @param {{actions: DiceActions, store: {get: (id: string) => TableObject | undefined, access: Access},
   *   selected: () => TableObject[], onSkinsChange: (handler: () => void) => () => void}} options
   *   `selected`: the inspector's objects; `onSkinsChange`: calls `handler` when the dice skins
   *   change, returns its off
   */
  constructor({ actions, store, selected, onSkinsChange }) {
    this.actions = actions;
    this.store = store;
    this.selected = selected;

    const group = document.createElement("fieldset");
    group.className = "table-panel__group table-inspector__dice";
    const legend = document.createElement("legend");
    legend.textContent = t("die.title");
    this.sidesSelect = select(DIE_SIDES.map((sides) => [String(sides), t("die.type", { sides })]));
    this.sidesField = field(t("die.sides"), this.sidesSelect);
    this.sidesSelect.addEventListener("change", () => {
      const sides = Number(this.sidesSelect.value);
      if (DIE_SIDES.includes(sides)) actions.setSides(this._dieIds(), sides);
    });
    this.valueInput = /** @type {HTMLInputElement} */ (input("number", { min: "1", max: "20", step: "1" }));
    this.valueField = field(t("die.value"), this.valueInput);
    // Sent once the value rests (a spinner or arrow keys step through several), at once on
    // Enter or when the field is left.
    let timer = 0;
    /** @type {TableObject | null} */
    let editing = null;
    const send = () => {
      window.clearTimeout(timer);
      const die = editing;
      editing = null;
      if (!die || !this.store.get(die.id)) return;
      const { sides, value } = readDie(die.data.data);
      const wanted = Math.round(Number(this.valueInput.value));
      if (!Number.isFinite(wanted) || wanted < 1 || wanted > sides) {
        if (this.selected().includes(die)) setValue(this.valueInput, String(value), true);
        return;
      }
      if (wanted !== value) actions.sendOrSay([die.id], "set", wanted);
    };
    for (const type of ["input", "change"]) {
      this.valueInput.addEventListener(type, () => {
        const objects = this.selected();
        const die = objects.length === 1 ? objects[0] : null;
        if (!die || die.kind !== DIE_KIND) return;
        editing = die;
        window.clearTimeout(timer);
        timer = window.setTimeout(send, VALUE_PAUSE_MS);
      });
    }
    this.valueInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") send();
    });
    this.valueInput.addEventListener("blur", send);
    this.rollButton = /** @type {HTMLButtonElement} */ (button(t("die.roll"), () => actions.sendOrSay(this._dieIds(), "roll"), "table-panel__button table-inspector__roll"));
    this.rollButton.title = t("die.keysHint");
    const row = document.createElement("div");
    row.className = "table-inspector__die-value";
    row.append(this.valueField, this.rollButton);
    this.skinSelect = document.createElement("select");
    fillSkinOptions(this.skinSelect);
    // The skins come with the plugins, which may activate after the table is built.
    this._offSkins = onSkinsChange(() => fillSkinOptions(this.skinSelect));
    const skinField = field(t("die.skin"), this.skinSelect, "is-wide");
    this.skinSelect.addEventListener("change", () => {
      if (kinds.dice.skinNames().includes(this.skinSelect.value)) actions.setSkin(this._dieIds(), this.skinSelect.value);
    });
    group.append(legend, this.sidesField, row, skinField);
    this.element = group;
  }

  /**
   * Show the selected dice: the shared type and skin, the value of a single one; what the user
   * may not change is disabled.
   * @param {TableObject[]} dice
   */
  show(dice) {
    const access = this.store.access;
    const read = dice.map((die) => readDie(die.data.data));
    const sides = new Set(read.map((die) => die.sides));
    const skins = new Set(read.map((die) => die.skin));
    this.sidesField.hidden = !access.mayManage;
    setValue(this.sidesSelect, sides.size === 1 ? String(read[0].sides) : "", true);
    const single = dice.length === 1;
    this.valueField.hidden = !single;
    if (single) {
      this.valueInput.max = String(read[0].sides);
      setValue(this.valueInput, String(read[0].value), true);
    }
    const mayRoll = dice.every((die) => access.mayRollDie(die));
    this.valueInput.disabled = !mayRoll;
    this.rollButton.disabled = !mayRoll;
    // A skin outside the list (an older client's) shows blank.
    this.skinSelect.value = skins.size === 1 ? read[0].skin : "";
    this.skinSelect.disabled = !dice.every((die) => access.mayChangeDieSkin(die));
  }

  destroy() {
    this._offSkins?.();
    this.element.remove();
  }

  _dieIds() {
    return this.selected().filter((object) => object.kind === DIE_KIND).map((object) => object.id);
  }
}

/**
 * A select with a hidden blank first option (shown while the selection differs).
 * @param {[string, string][]} options
 */
function select(options) {
  const element = document.createElement("select");
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = "–";
  blank.hidden = true;
  element.append(blank);
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    element.append(option);
  }
  return element;
}

/**
 * Fill a die skin select from the `diceSkins` registry, one option group per family; the shown
 * value stays.
 * @param {HTMLSelectElement} select
 */
function fillSkinOptions(select) {
  const value = select.value;
  select.replaceChildren();
  for (const { group, names } of kinds.dice.skinGroups()) {
    const optgroup = document.createElement("optgroup");
    optgroup.label = group ? registryLabel("groups", group) : tOr("dice.family.other", "Other");
    for (const name of names) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = registryLabel("diceSkins", name, kinds.dice.skinLabel(name));
      optgroup.append(option);
    }
    select.append(optgroup);
  }
  select.value = value;
}

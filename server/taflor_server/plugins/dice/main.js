// @ts-check
/**
 * The bundled plugin dice (SPEC §7.16, row 8 of the base plugins, D6): the dice placed on the
 * table. It brings the kind `dice:die`: its objects (`DieObject`, a flat stand-in where
 * the core's `PropDice` draws no 3D die), and through `attach` (D21) its table parts: the dice
 * bag ("Add" → "Dice"), the dice keys (R and digits over a die), "Set value…", the inspector's
 * dice part, the dice entries of the context menu and the pace of sets and rolls under the
 * server's limit. The 3D dice, their models and skins stay core (D7, D7b); the server keeps its
 * own rules for the kind (`protocol.die_data`, `die.set`, `die.roll`), which the manifest
 * declares too (D17).
 */
import { DiceActions } from "./DiceActions.js";
import { DiceBag } from "./DiceBag.js";
import { DiceFieldset } from "./DiceFieldset.js";
import { DiceKeys } from "./DiceKeys.js";
import { DIE_KIND, DIE_NAME, DieObject } from "./DieObject.js";
import { DieValuePrompt } from "./DieValuePrompt.js";
import { t, useLabels } from "./labels.js";
import { offline } from "./offline.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("@taflor/api").TableObject} TableObject */
/** @typedef {import("../../static/table/js/ContextMenu.js").MenuItem} MenuItem */

/** Who owns what `attach` registers on the table. */
const OWNER = "dice";

/**
 * Each table's dice parts while the kind is attached (tests and the dev harness reach them here).
 * @type {WeakMap<Table, {actions: DiceActions, bag: DiceBag, keys: DiceKeys, prompt: DieValuePrompt, fieldset: DiceFieldset}>}
 */
export const attached = new WeakMap();

/** The inspector parts that redraw their skin list when the dice skins change (`activate`). */
const skinWatchers = new Set();

/**
 * The kind's browser half (§7.7); the manifest brings the same layer, snap and sizes.
 * @type {import("../../static/table/js/objects/kind.js").KindDef}
 */
export const dieKind = {
  Class: DieObject,
  label: "die.title",
  layer: "objects",
  snap: "cell",
  carriedByMaps: false,
  minSize: 24,
  // Resized as a square: the die is drawn in its smaller side.
  square: true,
  // A toss rolls it on the way (`object.update` with `fling.roll`).
  rollsWhenTossed: true,
  // How the pages without a server make and change a die (`OfflineSync`).
  offline,
  attach: (table) => attach(table),
};

export default {
  /** @param {any} ctx */
  activate(ctx) {
    useLabels(ctx.plugin.t, ctx.registry);
    ctx.registry.objectKinds.register(DIE_NAME, dieKind);
    // The skins and their groups come with other plugins, which may start later. Through `ctx`
    // the listeners are the plugin's: guarded, and gone when it stops. One redraw per task.
    let queued = false;
    const changed = () => {
      if (queued) return;
      queued = true;
      queueMicrotask(() => {
        queued = false;
        for (const watcher of [...skinWatchers]) {
          try {
            watcher();
          } catch (error) {
            console.error("[plugin dice] the skin list failed", error);
          }
        }
      });
    };
    ctx.registry.diceSkins.on("change", changed);
    ctx.registry.groups.on("change", changed);
  },
};

/**
 * Build the dice's parts on `table`; what it returns takes them down.
 * @param {Table} table
 * @returns {() => void}
 */
export function attach(table) {
  /** @type {(() => void)[]} */
  const offs = [];
  try {
    return build(table, offs);
  } catch (error) {
    // Nothing half made stays behind.
    for (const off of offs.splice(0).reverse()) off();
    throw error;
  }
}

/**
 * @param {Table} table
 * @param {(() => void)[]} offs  what takes each part down, in the order they came
 * @returns {() => void}
 */
function build(table, offs) {
  const access = table.access;
  const prompt = new DieValuePrompt({ root: table.root });
  offs.push(() => prompt.destroy());
  const actions = new DiceActions(table, { ask: (die, returnTo) => prompt.open(die, returnTo) });
  /** Players who may and the GM put dice on the table from it ("Add" → "Dice"). */
  const bag = new DiceBag({
    root: table.root,
    viewport: table.viewport,
    anchor: table.hud.add,
    camera: table.camera,
    sync: table.sync,
    layer: table.propLayer,
    objects: () => table.store.all().map((object) => object.data),
    skin: () => table.dicePanel?.saved.skin || null,
    mayPlace: () => access.may(DIE_KIND, "create"),
    mayChooseSkin: () => access.may(DIE_KIND, "skin"),
    onPlaced: (id) => {
      if (table.store.get(id)) table.selection.set([id]);
    },
  });
  offs.push(() => bag.destroy(), () => actions.pacer.drop());
  const keys = new DiceKeys(table, actions);
  offs.push(() => keys.destroy());
  const fieldset = new DiceFieldset({
    actions,
    store: table.store,
    selected: () => table.inspector.objects,
    onSkinsChange: (handler) => {
      skinWatchers.add(handler);
      return () => skinWatchers.delete(handler);
    },
  });
  offs.push(() => fieldset.destroy());
  attached.set(table, { actions, bag, keys, prompt, fieldset });
  offs.push(() => attached.delete(table));

  // What waits for a slot is given up when the connection goes (one toast says so).
  const offStatus = table.sync.on?.("status", (/** @type {string} */ status) => {
    if (status !== "open") actions.pacer.drop();
  });
  if (typeof offStatus === "function") offs.push(offStatus);
  // A refusal that still comes (another tab of the user's) is sent once more when a slot frees;
  // only a second one shows.
  offs.push(table.addRefusalHandler(({ code, id }) => code === "die.throttled" && !!id && actions.pacer.refused(id)));

  const mounts = table.mounts;
  offs.push(mounts.addMenu.register(`${OWNER}:dice`, {
    label: t("add.dice"), icon: "dice", group: "pieces", when: () => access.may(DIE_KIND, "create"), run: () => bag.open(),
  }, OWNER));
  // While the bag or "Set value…" is open, the table's keys stay off.
  offs.push(mounts.modals.register(`${OWNER}:dice-bag`, { isOpen: () => bag.isOpen }, OWNER));
  offs.push(mounts.modals.register(`${OWNER}:die-value`, { isOpen: () => prompt.isOpen }, OWNER));
  // "Roll" and "Set value…" first among the object's entries; a player's combat entries follow.
  offs.push(mounts.contextMenu.register(`${OWNER}:dice`, {
    where: "object", group: "dice", order: 0, build: (/** @type {any} */ c) => diceItems(table, actions, c.selection),
  }, OWNER));
  // The inspector's dice part, for players too (their dice, as far as they may use them).
  offs.push(mounts.inspector.register(`${OWNER}:dice`, {
    kind: DIE_KIND, element: fieldset.element, players: true, show: (/** @type {TableObject[]} */ dice) => fieldset.show(dice),
  }, OWNER));
  // R and digits over a die, before the pan keys.
  offs.push(table.tools.register(`${OWNER}:dice`, diceTool(keys), OWNER));

  // The registrations go first, then the parts.
  return () => {
    for (const off of offs.splice(0).reverse()) off();
  };
}

/**
 * The dice keys in the tool chain: R and digits over a die (`DiceKeys`), right before the pan
 * keys, so on a layout where R or a digit lies on one (Colemak's R on S) the die still gets it.
 * The keys are reserved: no plugin binds them.
 * @param {{key: (event: KeyboardEvent) => boolean}} keys
 * @returns {import("../../static/table/js/tools.js").ToolDef}
 */
export function diceTool(keys) {
  return {
    slot: "modal",
    before: "pan",
    keyDown: (event) => keys.key(event),
    keys: ["r", ..."0123456789"].map((key) => ({ key })),
  };
}

/**
 * "Roll" for the dice among `objects` the user may roll (all of them at once), and "Set value…"
 * for a single one: the touch path to the dice keys (`DiceKeys`).
 * @param {Table} table
 * @param {DiceActions} actions
 * @param {TableObject[]} objects
 * @returns {MenuItem[]}
 */
export function diceItems(table, actions, objects) {
  const dice = objects.filter((object) => object.kind === DIE_KIND && table.access.mayRollDie(object));
  if (!dice.length) return [];
  const ids = dice.map((die) => die.id);
  /** @type {MenuItem[]} */
  const items = [
    {
      label: dice.length > 1 ? t("die.rollCount", { count: dice.length }) : t("die.roll"),
      separator: true,
      action: () => actions.roll(ids),
    },
  ];
  if (dice.length === 1) items.push({ label: t("die.setValue"), action: () => actions.askValue(dice[0]) });
  return items;
}

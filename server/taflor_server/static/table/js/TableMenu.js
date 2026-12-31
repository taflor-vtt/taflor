// @ts-check
import { MARKER_KIND } from "./objects/kindIds.js";
import { t } from "./i18n.js";
import { shownKind } from "./objects/kind.js";
import { kindDef } from "./objects/registry.js";
import { showCredits } from "./props/credits.js";
import { hasCredit, propLibrary } from "./props/library.js";
import { ARRANGE_GROUPS, minCount, rotatedBounds } from "./selectionGeometry.js";
import { LAYERS } from "./types.js";
import { SOURCE_KINDS, sourceKind, sourceOf } from "./objectSource.js";
import { hideSwitches, hideSwitchHint, hideSwitchLabel, hideSwitchTokens } from "./objects/tokenOverlays.js";
import { CORE_OWNER } from "./plugins/registry.js";
import { showcaseImageOf } from "./GmActions.js";

/** The "open" entry of a token's sheet, by its source's kind (foes otherwise). */
const OPEN_LABELS = /** @type {Record<string, import("./i18n.js").LabelKey>} */ ({
  [SOURCE_KINDS.character]: "character.open",
  npc: "character.open",
  [SOURCE_KINDS.pet]: "pet.open",
  [SOURCE_KINDS.vehicle]: "vehicle.open",
});

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./ContextMenu.js").MenuItem} MenuItem */


/** @typedef {import("./plugins/mounts.js").Mounts} Mounts */
/** @typedef {import("./plugins/mounts.js").MenuContext} MenuContext */

/**
 * The table's context menu: what a right click (or a long touch press) offers on an object, on
 * the selection it belongs to, or on the empty table. Its items are the contributions of the
 * `ui.contextMenu` mount point (SPEC §7.9) for where the menu opens, the core's (`register`) and
 * the plugins'; it builds them, and the Table opens them (`Table._openMenu`) and owns everything
 * they act on.
 *
 * The core's contributions keep the menus of before the mount point: who manages the table gets
 * the quick actions for the object, or for the selection it belongs to; a player the entries for
 * what they control; on a kind with a menu of its own (`ownMenu`: GM info) that alone.
 */
export class TableMenu {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
  }

  /**
   * Register the core's contributions (owner "core"), in their groups.
   * @param {Mounts} mounts
   */
  register(mounts) {
    /** @type {[string, string, string, number, (context: MenuContext) => MenuItem[]][]} */
    const core = [
      // The empty table's entries come first: the bundled markers' "Place a marker here" (order
      // -30) before them, the bundled gminfo's "Add GM info here" between them (order -15), other
      // plugins' after them (order 0).
      ["table", "table", "marker", -20, (c) => this.tableItems(c.client.clientX, c.client.clientY)],
      ["table-view", "table", "marker", -10, (c) => this.tableViewItems(c.client.clientX, c.client.clientY)],
      ["sheet", "object", "sheet", 0, (c) => this.sheetItems(c.target)],
      // A player's combat entries come right after the dice (the plugin dice's "Roll", order 0);
      // the GM's after the view's.
      ["combat-player", "object", "dice", 10, (c) => (c.access.mayManage ? [] : this.combatItems(c.selection))],
      ["visibility", "object", "visibility", 0, (c) => (c.access.mayManage ? this.visibilityItems(c.selection) : [])],
      ["arrange", "object", "arrange", 0, (c) => (c.access.mayManage ? this.arrangeItems(c.selection) : [])],
      ["library", "object", "library", 0, (c) => (c.access.mayManage ? this.keepItems(c.selection) : [])],
      ["replace-file", "object", "library", 10, (c) => (c.access.mayManage ? this.replaceItems(c.selection) : [])],
      ["view", "object", "view", 0, (c) => (c.access.mayManage ? this.viewItems(c.target, c.selection, c.at) : [])],
      ["combat", "object", "combat", 0, (c) => (c.access.mayManage ? this.combatItems(c.selection) : [])],
      ["light", "object", "light", 0, (c) => (c.access.mayManage ? this.lightItems(c.selection) : this.playerDeleteItems(c.selection))],
      // What the object's kind adds (`KindDef.menu`, §7.7), before the credits.
      ["kind", "object", "plugin", -1, (c) => this.kindItems(c)],
      ["credits", "object", "credits", 0, (c) => this.creditItems(c.target, c.client)],
      ["showcase", "object", "showcase", 0, (c) => (c.access.mayManage ? this.showcaseItems(c.selection) : [])],
      ["delete", "object", "delete", 0, (c) => (c.access.mayManage ? this.deleteItems(c.selection) : [])],
    ];
    for (const [id, where, group, order, build] of core) mounts.contextMenu.register(id, { where, group, order, build }, CORE_OWNER);
  }

  /**
   * The context menu of `object` or the empty table, without opening it: the items of every
   * contribution for where it opens, and whom to select first (`select` names the object to
   * select, or null). Null when there is none, as on a read-only table.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @returns {{items: MenuItem[], select: string[] | null} | null}
   */
  menuAt(object, clientX, clientY) {
    const table = this.table;
    const access = table.access;
    if (access.readOnly) return null;
    const client = { clientX, clientY };
    const at = table.camera.screenToWorld(clientX, clientY);
    if (!object) {
      const items = this._build(["table"], { target: null, selection: [], at, client, access });
      return items.length ? { items, select: null } : null;
    }
    const selected = table.selection.has(object.id);
    // A kind with a menu of its own (GM info) gives who manages the table that alone, for the
    // selected objects of its kind.
    const own = access.mayManage && object.kindDef?.ownMenu === true;
    const selection = selected ? table._selectedObjects().filter((o) => !own || o.kind === object.kind) : [object];
    // An unfit object takes no entries of its kind's plugin (`shownKind`, §7.7).
    const kind = shownKind(object);
    const wheres = own ? [kind] : ["object", ...(kind ? [kind] : []), ...(selection.length > 1 ? ["selection"] : [])];
    const items = this._build(wheres, { target: object, selection, at, client, access });
    if (!items.length) return null;
    return { items, select: this._select(object, selection, selected, own) };
  }

  /**
   * The items of the contributions for `wheres`, in their order; a contribution that fails gives
   * none (a plugin's goes through its guard). The menu starts without a line.
   * @param {string[]} wheres
   * @param {MenuContext} context
   */
  _build(wheres, context) {
    /** @type {MenuItem[]} */
    const items = [];
    for (const { def } of this.table.mounts.menuEntries(wheres)) {
      const built = def.build(context);
      if (Array.isArray(built)) items.push(...built);
    }
    if (items.length) items[0].separator = false;
    return items;
  }

  /**
   * Whom the menu selects first: the object, unless it is selected already (or, for GM info, part
   * of the converted selection); a player only a marker they may edit.
   * @param {TableObject} object
   * @param {TableObject[]} selection
   * @param {boolean} selected
   * @param {boolean} own
   */
  _select(object, selection, selected, own) {
    const access = this.table.access;
    if (own) return selection.length > 1 ? null : [object.id];
    if (access.mayManage) return selected ? null : [object.id];
    return object.kind === MARKER_KIND && access.mayEdit(object) && !selected ? [object.id] : null;
  }

  /**
   * The object's sheet ("Open character sheet" and the like); the plugin paths adds a path's
   * "Edit nodes" to this group.
   * @param {TableObject} object
   * @returns {MenuItem[]}
   */
  sheetItems(object) {
    const table = this.table;
    /** @type {MenuItem[]} */
    const items = [];
    if (table.canOpenCharacter(object)) {
      // The host's four keys keep their words; any other sheet is a sheet.
      const label = table.sheetTargetOf(object)?.alias ? OPEN_LABELS[sourceKind(object.data) || ""] || "foe.open" : "sheet.open";
      items.push({ label: t(label), action: () => table.openCharacter(object) });
    }
    // The GM's access dialog of a document's token, on tables with docs only (SPEC §5.5).
    const source = sourceOf(object.data);
    if (object.kind === "token" && source?.provider === "docs" && table.mayDocAccess()) {
      items.push({ label: t("docAccess.open"), action: () => void table.openDocAccess(String(source.id), object.data.name || "") });
    }
    return items;
  }

  /**
   * The entries of the clicked object's kind (`KindDef.menu(object, selection, at)`), a group of
   * their own; a kind's menu that fails gives none.
   * @param {MenuContext} context
   * @returns {MenuItem[]}
   */
  kindItems(context) {
    const menu = context.target?.kindDef?.menu;
    if (typeof menu !== "function") return [];
    try {
      const built = menu(context.target, context.selection, context.at, context.access);
      const items = Array.isArray(built) ? built.filter((item) => item && typeof item.label === "string" && typeof item.action === "function") : [];
      return items.map((item, index) => ({ ...item, separator: index === 0 || item.separator === true }));
    } catch (error) {
      console.error(`[menu] the menu of the kind ${context.target.kind} failed`, error);
      return [];
    }
  }

  /**
   * The GM's visibility entries: show or hide, lock or unlock, and what players see of
   * tokens.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  visibilityItems(objects) {
    const actions = this.table.actions;
    const ids = objects.map((o) => o.id);
    // GM-only objects (GM info) in the selection stay hidden and on their layer: those entries
    // leave them out.
    const visibleIds = objects.filter((o) => !kindDef(o.kind).gmOnly).map((o) => o.id);
    const allHidden = objects.filter((o) => !kindDef(o.kind).gmOnly).every((o) => o.data.hidden);
    const allLocked = objects.every((o) => o.data.locked);
    return [
      { label: t(allHidden ? "menu.show" : "menu.hide"), action: () => actions.setHidden(visibleIds, !allHidden), separator: true },
      { label: t(allLocked ? "menu.unlock" : "menu.lock"), action: () => actions.setLocked(ids, !allLocked) },
      ...this.playerViewItems(objects),
    ];
  }

  /**
   * The GM's stacking, layer and arrangement entries.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  arrangeItems(objects) {
    const actions = this.table.actions;
    const ids = objects.map((o) => o.id);
    const visible = objects.filter((o) => !kindDef(o.kind).gmOnly);
    const visibleIds = visible.map((o) => o.id);
    const layers = new Set(visible.map((o) => o.data.layer));
    /** @type {MenuItem[]} */
    const items = [
      { label: t("menu.front"), action: () => actions.bringToFront(ids), separator: true },
      { label: t("menu.back"), action: () => actions.sendToBack(ids) },
    ];
    // Kinds that always lie on their layer (measures) offer no other.
    const layerFixed = objects.some((o) => o.kindDef?.layerFixed);
    LAYERS.filter((layer) => !layerFixed && !(layers.size === 1 && layers.has(layer))).forEach((layer, index) =>
      items.push({
        label: t("menu.toLayer", { layer: t(`layer.${layer}`) }),
        action: () => actions.setLayer(visibleIds, layer),
        separator: index === 0,
      }),
    );
    const movable = actions.arrangementObjects(ids).length;
    for (const group of ARRANGE_GROUPS) {
      group.filter((action) => movable >= minCount(action)).forEach((action, index) => items.push({
        label: t(`arrange.${action}`), action: () => actions.arrange(ids, action), separator: index === 0,
      }));
    }
    return items;
  }

  /**
   * The GM's view entries: pull the players' views to the objects and, on a map or image, gather
   * the characters right there (the map then carries them). None on a master plot's table.
   * @param {TableObject} object
   * @param {TableObject[]} objects
   * @param {{x: number, y: number}} at
   * @returns {MenuItem[]}
   */
  viewItems(object, objects, at) {
    if (this.table.isMaster) return [];
    /** @type {MenuItem[]} */
    const items = [{ label: t("menu.pull"), action: () => this.table.pullPlayers(boundsCenter(objects)), separator: true }];
    if (object.data.layer === "map") items.push({ ...this.gatherItem(at), separator: false });
    return items;
  }

  /**
   * "Show image to everyone" for a single token made from a source with an image, or a single
   * image players see (the server checks that again, and the fog over a battlemap).
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  showcaseItems(objects) {
    if (objects.length !== 1 || this.table.isMaster) return [];
    const source = showcaseSourceOf(objects[0]);
    if (source) return [{ label: t("menu.showcase"), action: () => this.table.showcaseSource(source), separator: true }];
    if (!showcaseImageOf(objects[0])) return [];
    return [{ label: t("menu.showcase"), action: () => this.table.showcaseImage(objects[0]), separator: true }];
  }

  /**
   * The GM's "Delete" of the objects.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  deleteItems(objects) {
    const ids = objects.map((o) => o.id);
    return [{
      label: t("menu.delete"),
      danger: true,
      separator: true,
      action: () => {
        this.table.actions.delete(ids);
        this.table.selection.clear();
      },
    }];
  }

  /**
   * While players edit everything: the light switch and "Delete" for what they may delete.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  playerDeleteItems(objects) {
    const access = this.table.access;
    if (!access.editsAll || !objects.length || !objects.every((o) => access.mayCopyOrDelete(o))) return [];
    return [...this.lightItems(objects), ...this.deleteItems(objects)];
  }


  /**
   * The GM's switches for what players see of tokens, one per token overlay switch
   * (`hideSwitches`), each shown only where one of the tokens has its data. Checked while players
   * see it on all of them. A click hides it on all, or shows it again on all.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  playerViewItems(objects) {
    /** @type {MenuItem[]} */
    const items = [];
    for (const hideSwitch of hideSwitches()) {
      const having = hideSwitchTokens(hideSwitch, objects);
      if (!having.length) continue;
      const visible = having.every((o) => o.data.data?.[hideSwitch.key] !== true);
      items.push({
        label: hideSwitchLabel(hideSwitch),
        title: hideSwitchHint(),
        checked: visible,
        action: () => this.table.actions.setTokenHide(having.map((o) => o.id), hideSwitch.key, visible),
      });
    }
    return items;
  }

  /**
   * "Keep as …" for a single object a library keeps (the GM's touch path to the inspector's
   * buttons).
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  keepItems(objects) {
    if (objects.length !== 1) return [];
    return this.table.keepActions(objects[0]).map((action, index) => ({ label: action.label, action: action.run, separator: index === 0 }));
  }

  /**
   * "Replace file…": the GM gives one image or map a new version of its file, where the host takes it.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  replaceItems(objects) {
    if (objects.length !== 1 || !this.table.canReplaceFile(objects[0])) return [];
    // A group of its own where no library keeps the object ("Keep as …" comes first).
    const separator = !this.table.keepActions(objects[0]).length;
    return [{ label: t("menu.replaceFile"), action: () => this.table.replaceFile(objects[0]), separator }];
  }

  /**
   * The menu of the empty table at the clicked world point: the GM adds a note or a text label
   * there (the markers plugin's "Place a marker here" comes first; `tableViewItems` and the other
   * plugins' entries follow).
   * @param {number} clientX
   * @param {number} clientY
   * @returns {MenuItem[]}
   */
  tableItems(clientX, clientY) {
    if (!this.table.access.mayManage) return [];
    const at = this.table.camera.screenToWorld(clientX, clientY);
    return [
      { label: t("menu.addNote"), action: () => this.table.addNote(at) },
      { label: t("menu.addLabel"), action: () => this.table.addLabel(at) },
    ];
  }

  /**
   * The GM's last entries of the empty table's menu: gather the characters or pull the players'
   * views there (none on a master plot's table).
   * @param {number} clientX
   * @param {number} clientY
   * @returns {MenuItem[]}
   */
  tableViewItems(clientX, clientY) {
    if (!this.table.access.mayManage || this.table.isMaster) return [];
    const at = this.table.camera.screenToWorld(clientX, clientY);
    return [this.gatherItem(at), { label: t("menu.pull"), action: () => this.table.pullPlayers(at) }];
  }

  /**
   * The GM's "gather here" entry: the server places the characters and companions around `at`,
   * on a battlemap that snaps in its cells (`protocol.gather_boxes`).
   * @param {{x: number, y: number}} at
   * @returns {MenuItem}
   */
  gatherItem(at) {
    return {
      label: t("gather.here"),
      action: () => { if (!this.table.actions.gatherTokens(at)) this.table.hud.notify(t("status.offline"), "error"); },
      separator: true,
    };
  }

  /**
   * Context menu entries for the combat: add or remove the clicked tokens (the selection, when
   * the token is part of it) and roll or enter their initiative. Only tokens the user controls.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  combatItems(objects) {
    if (this.table.isMaster) return [];
    const access = this.table.access;
    const tokens = objects.filter((object) => object.kind === "token" && access.mayControl(object.data)).map((object) => object.id);
    if (!tokens.length) return [];
    const tracker = this.table.combat;
    const inCombat = tokens.filter((id) => tracker.combatant(id));
    const outside = tokens.filter((id) => !tracker.combatant(id));
    const unrolled = inCombat.filter((id) => tracker.combatant(id)?.rolled === false);
    /** @type {MenuItem[]} */
    const items = [];
    if (outside.length) items.push({ label: t("combat.add"), action: () => this.table.sync.combat({ type: "combat.add", token_ids: outside }) });
    if (unrolled.length) items.push({ label: t("combat.roll"), action: () => tracker.roll(unrolled) });
    if (inCombat.length === 1) items.push({ label: t("combat.enterInitiative"), action: () => tracker.openEntry(inCombat[0]) });
    if (inCombat.length) {
      items.push({ label: t("combat.remove"), action: () => this.table.sync.combat({ type: "combat.remove", token_ids: inCombat }) });
    }
    if (items.length) items[0].separator = true;
    return items;
  }

  /**
   * The GM's light switch for the lit props among `objects`: off while any is lit.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  lightItems(objects) {
    const lit = objects.filter((object) => object.kind === "prop" && propLibrary.get(object.data.data.prop)?.light);
    if (!lit.length) return [];
    const anyOn = lit.some((object) => object.data.data.light !== false);
    return [
      {
        label: t(anyOn ? "props.lightOff" : "props.lightOn"),
        separator: true,
        action: () => {
          for (const object of lit) {
            const patch = { data: { light: !anyOn } };
            this.table.store.patchLocal(object.id, patch);
            this.table.sync.update(object.id, patch);
          }
        },
      },
    ];
  }

  /**
   * "Credits" of a prop's model, for everyone.
   * @param {TableObject | null | undefined} object
   * @param {{clientX: number, clientY: number}} at  where the menu opened
   * @returns {MenuItem[]}
   */
  creditItems(object, at) {
    const def = object?.kind === "prop" ? propLibrary.get(object.data.data.prop) : undefined;
    if (!def || !hasCredit(def)) return [];
    return [{ label: t("props.credits"), separator: true, action: () => showCredits(this.table.root, def, at.clientX, at.clientY) }];
  }
}

/**
 * The centre of the objects' world bounding box.
 * @param {TableObject[]} objects
 */
function boundsCenter(objects) {
  const boxes = objects.map((object) => rotatedBounds(object.data));
  return {
    x: (Math.min(...boxes.map((box) => box.minX)) + Math.max(...boxes.map((box) => box.maxX))) / 2,
    y: (Math.min(...boxes.map((box) => box.minY)) + Math.max(...boxes.map((box) => box.maxY))) / 2,
  };
}

/**
 * The source a token was made from, for the showcase, or null: characters, NPCs, pets and foes
 * have a whole image to show (vehicles none).
 * @param {TableObject} object
 * @returns {import("./types.js").SourceRef | null}
 */
function showcaseSourceOf(object) {
  const source = object.kind === "token" ? sourceOf(object.data) : null;
  return source && source.kind !== SOURCE_KINDS.vehicle ? source : null;
}

// @ts-check
/**
 * Bundled base plugin `measure` (SPEC §7.16 row 8): the measure object kind, a line, circle, cone
 * or rectangle with its size in the battlemap's units (`measure.js`), its bar for shape, colour
 * and a cone's opening (`MeasureBar.js`), the size labels (`MeasureLabels.js`) and the "Add"
 * menu's entry, and the ruler tool (`ruler.js`, S4-E9a), which keeps a measured line as a
 * measure. The kind is `measure:measure` (`<plugin>:<name>`); the server keeps its cleaners for it
 * (`protocol.measure_data`, D17), which the manifest's `objectKinds.measure` repeats.
 *
 * Bar, labels and ruler need the table itself: they come with the kind's core-only
 * `attach(table)` hook (D21), which the table calls for bundled kinds only.
 */
import { kinds } from "@taflor/api";

import { MeasureBar } from "./MeasureBar.js";
import { MeasureLabels } from "./MeasureLabels.js";
import { MeasureObject } from "./MeasureObject.js";
import { boxForEnd, COLORS, LINE_HEIGHT, lineBox, MEASURE_KIND, MEASURE_NAME, MIN_EXTENT, newMeasureBox, readMeasure } from "./measure.js";
import { RulerTool, rulerTool } from "./ruler.js";
import { round2, setT, t } from "./text.js";

/** @typedef {import("./measure.js").Transform} Transform */
/** @typedef {{x: number, y: number}} Point */

/**
 * What `attach` made for the table the plugin runs on; null while no table is attached.
 * @type {{add: (at: Point) => void, ruler: RulerTool} | null}
 */
let attached = null;
/** The plugin's tool chain (`ctx.tools`), for `attach`'s detach. @type {any} */
let tools = null;

/** The table's side of the kind: the bar, the labels, the ruler, creating measures. @param {any} table */
function attachTo(table) {
  const labels = new MeasureLabels(table.store);
  const bar = new MeasureBar({
    overlay: table.overlay,
    camera: table.camera,
    store: table.store,
    selection: table.selection,
    canEdit: (object) => table.access.mayEdit(object),
    may: (what) => table.access.may(MEASURE_KIND, what),
    onPatch: (id, patch, final) => {
      table.store.patchLocal(id, patch);
      if (final) table.sync.update(id, patch);
    },
    onDelete: (id) => {
      table.sync.delete(id);
      table.selection.remove(id);
    },
  });
  // What the user may do changed (`Mounts.applyAccess`): the bar follows.
  const offAccess = table.mounts.on("access", () => bar.update());

  /**
   * Create a measure; it is selected once the server sends it back.
   * @param {Transform} box
   * @param {{shape: string, color: string, angle?: number}} data
   */
  const create = (box, data) => {
    if (!table.access.may(MEASURE_KIND, "create")) return;
    const off = table.store.on("added", (/** @type {any} */ object) => {
      if (object.kind !== MEASURE_KIND || object.data.x !== round2(box.x) || object.data.y !== round2(box.y)) return;
      off();
      table.selection.set([object.id]);
    });
    window.setTimeout(off, 5000);
    table.sync.create(MEASURE_KIND, {
      name: t("measure.title"),
      x: round2(box.x),
      y: round2(box.y),
      width: round2(box.width),
      height: round2(box.height),
      rotation: round2(box.rotation || 0),
      data,
    });
  };
  const ruler = new RulerTool({
    rulers: table.rulers,
    camera: table.camera,
    viewport: table.viewport,
    userId: () => table.store.me.user_id,
    send: (from, to) => table.sync.ruler(from, to),
    clear: () => table.sync.rulerClear(),
    // A measured distance kept: a line measure from `from` to `to`.
    keep: (from, to) => {
      const length = Math.max(MIN_EXTENT, Math.hypot(to.x - from.x, to.y - from.y));
      const rotation = (Math.atan2(to.y - from.y, to.x - from.x) * 180) / Math.PI;
      create(lineBox(from, length, LINE_HEIGHT, rotation), { shape: "line", color: COLORS[0] });
    },
  });
  // Before the table's own context menu: a right click while measuring only cancels.
  const onMenu = (/** @type {MouseEvent} */ event) => ruler.menu(event, table.touch?.touching === true);
  window.addEventListener("contextmenu", onMenu, true);
  attached = {
    ruler,
    /**
     * A new line measure starting at a world point, four cells of the battlemap there long (or
     * 4 × 64 px off the maps). Players may create measures too; the server makes them its
     * controller.
     */
    add(at) {
      const objects = table.store.all().map((/** @type {any} */ object) => object.data);
      const cell = kinds.grid.battlemapAt(objects, at.x, at.y)?.grid.size ?? 64;
      create(newMeasureBox("line", at, cell), { shape: "line", color: COLORS[0] });
    },
  };
  return () => {
    offAccess?.();
    if (tools?.isActive("ruler")) tools.deactivate("ruler");
    ruler.setActive(false);
    window.removeEventListener("contextmenu", onMenu, true);
    bar.destroy();
    labels.destroy();
    attached = null;
  };
}

/**
 * The kind's definition (SPEC §7.7, `KindDef`): the browser half. The manifest's
 * `objectKinds.measure` is the server half.
 */
const MEASURE = {
  Class: MeasureObject,
  label: "add.measure",
  minSize: 8,
  // Scaled by the grid's size and never rounded to cells (the server's `METRIC_KINDS`).
  carriedByMaps: { keepsSize: true },
  // It draws its own handles: the origin moves it, the end sets its extent.
  frame: false,
  guides: false,
  // Measures always lie on the objects layer (the server refuses another).
  layerFixed: true,
  /**
   * The end handle: the origin stays, the pointer sets the length and direction of a line or
   * cone, a circle's radius or a rectangle's far corner.
   * @param {any} object
   * @param {string} role  the handle's `data-handle`
   * @returns {((at: Point) => Transform) | null}
   */
  dragHandle(object, role) {
    if (role !== "measure-end") return null;
    const start = object.serializeTransform();
    const measure = readMeasure(object.data.data);
    return (at) => boxForEnd(start, measure, at);
  },
  // The offline table (dev harness, sandbox, demo) keeps it there as the server does.
  offline: {
    /** @param {Record<string, any>} props */
    create: (props) => ("layer" in props && props.layer !== "objects" ? { refused: { message: "measures lie on the objects layer", code: "payload.invalid" } } : { ...props, layer: "objects" }),
    /** @param {Record<string, any>} _object @param {Record<string, any>} patch */
    refuse: (_object, patch) => ("layer" in patch && patch.layer !== "objects" ? "measures lie on the objects layer" : null),
  },
  attach: attachTo,
};

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    setT(ctx.plugin.t);
    tools = ctx.tools;
    ctx.registry.objectKinds.register(MEASURE_NAME, MEASURE);
    ctx.tools.register(rulerTool(() => attached?.ruler ?? null, ctx.tools));
    ctx.ui.addMenu.contribute({
      id: "measure",
      label: "add.measure",
      icon: "measureLine",
      group: "mark",
      when: (access) => attached !== null && access.may(MEASURE_KIND, "create"),
      run: (at) => attached?.add(at),
    });
  },
};

// @ts-check
/**
 * Bundled base plugin `paths` (SPEC §7.16 rows 5 and 8): the path object kind `paths:path` and
 * the path styles, motions and end markers it draws, all `paths:<name>` (the sea's are sea-pack's).
 * The core keeps the fallbacks (motion `none` and `own`, marker `none`; an unknown style draws as
 * a plain line, `pathStyle`), the path data contract, its geometry and the drawing engine
 * (`pathData.js`, `pathGeometry.js`, read through `kinds.path`).
 *
 * Styles and motions sit in the core's groups (`path-<group>`, `path-motion-<group>`), in their
 * order of the picker; labels are the core's (`path.style.<id>`, ...), as for every base plugin.
 *
 * The kind (E8b, D21): its objects (`PathObject`), how their nodes follow the box, its double
 * click (edit mode, a node's type, a new node), its offline rules, and through `attach` its table
 * parts: the bar of a selected path (`PathBar`), "Edit nodes" in the context menu and the camera
 * scale the styles draw at.
 *
 * The pen tool (E9b, SPEC §7.16 row 9 names it `path-tool`): `PathTool` draws new paths and is a
 * path's edit mode, so it lives with the kind, and only a kind's `attach` reaches the table
 * (D21). `attach` builds it, puts it into the tool chain (`pathTool`, right before the pan keys),
 * adds "Path" to the Add menu and gives the transformer's node grips to its edit mode.
 */
import { kinds } from "@taflor/api";

import { t, useLabels } from "./labels.js";
import { MARKERS } from "./markers.js";
import { round2 } from "./math.js";
import { MOTIONS } from "./motions.js";
import { offline } from "./offline.js";
import { PathBar } from "./PathBar.js";
import { PATH_KIND, PATH_NAME, PathObject, setPathCameraScale } from "./PathObject.js";
import { PathTool } from "./PathTool.js";
import { STYLES } from "./styles.js";

/** @typedef {import("../../static/table/js/Table.js").Table} Table */
/** @typedef {import("@taflor/api").TableObject} TableObject */
/** @typedef {import("./PathBar.js").PathRegistries} PathRegistries */

/** Who owns what `attach` registers on the table. */
const OWNER = "paths";

/**
 * The registries as the plugin sees them (`ctx.registry`, from `activate`): the bar follows
 * their changes through it, so its listeners are the plugin's, guarded and gone when it stops.
 * @type {PathRegistries | null}
 */
let pluginRegistry = null;

/**
 * Each table's path bar and pen tool while the kind is attached (tests and the dev harness reach
 * them here).
 * @type {WeakMap<Table, {bar: PathBar, tool: PathTool}>}
 */
export const attached = new WeakMap();

/**
 * A path's nodes are box-local px: they scale with its box, and the box re-fits a reshaped
 * curve, which stays where it is.
 * @type {import("../../static/table/js/objects/kind.js").KindBoxData}
 */
const PATH_NODES = {
  keys: ["nodes"],
  prepare: (data) => kinds.path.cleanNodes(data.nodes),
  scale: (nodes, sx, sy) => ({ nodes: kinds.path.scaleNodes(nodes, sx, sy) }),
  round: (values) => ({ ...values, nodes: kinds.path.roundNodes(values.nodes) }),
  fit: (box, data) => {
    const fitted = kinds.path.fitBox(box, kinds.path.cleanNodes(data.nodes), data.closed === true);
    const { x, y, width, height } = fitted.box;
    return {
      box: { x: round2(x), y: round2(y), width: round2(width), height: round2(height) },
      data: { nodes: kinds.path.roundNodes(fitted.nodes) },
    };
  },
};

/**
 * The kind's browser half (§7.7); the manifest brings the same layer, snap, carry and size.
 * @type {import("../../static/table/js/objects/kind.js").KindDef}
 */
export const pathKind = {
  Class: PathObject,
  label: "path.title",
  layer: "objects",
  snap: "cell",
  // As flat as a line: the box follows the curve.
  minSize: 1,
  // Carried like a measure, but only when it lies wholly on the map.
  carriedByMaps: { keepsSize: true, wholeBox: true },
  boxData: PATH_NODES,
  // In edit mode the node grips replace the selection frame.
  frame: (object) => !(/** @type {PathObject} */ (object).editing),
  guides: false,
  doubleClick: (table, object, at) => pathDoubleClick(/** @type {Table} */ (table), object, at),
  // How the pages without a server check and complete a path's data (`OfflineSync`).
  offline,
  attach: (table) => attach(/** @type {Table} */ (table)),
};

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    useLabels(ctx.plugin.t, ctx.registry);
    pluginRegistry = /** @type {PathRegistries} */ (/** @type {unknown} */ (ctx.registry));
    ctx.registry.objectKinds.register(PATH_NAME, pathKind);
    Object.entries(STYLES).forEach(([id, def], index) => {
      ctx.registry.pathStyles.register(id, { ...def, group: `path-${def.group}`, order: (index + 1) * 10 });
    });
    // After the core's none (10) and own (20); before its sea motions (180 on).
    Object.entries(MOTIONS).forEach(([id, def], index) => {
      ctx.registry.pathMotions.register(id, { label: `path.motion.${id}`, ...def, group: `path-motion-${def.group}`, order: 30 + index * 10 });
    });
    // After the core's none (10); before its anchor (60).
    Object.entries(MARKERS).forEach(([id, def], index) => {
      ctx.registry.pathMarkers.register(id, { label: `path.marker.${id}`, ...def, order: 20 + index * 10 });
    });
  },
};

/**
 * A double click on a path: edit mode; in edit mode a node switches between smooth and corner,
 * and the curve gets a new node.
 * @param {Table} table
 * @param {TableObject} object
 * @param {{target: EventTarget | null, clientX: number, clientY: number}} at  a double click or tap
 * @returns {boolean} whether it was handled
 */
export function pathDoubleClick(table, object, at) {
  const tool = attached.get(table)?.tool;
  if (!tool || !table.access.mayEdit(object)) return false;
  if (tool.editing?.id !== object.id) {
    tool.edit(object.id);
    return true;
  }
  const target = /** @type {Element | null} */ (at.target);
  const grip = /** @type {HTMLElement | null} */ (target?.closest?.("[data-handle]") ?? null);
  if (grip?.dataset.handle === "path-node") {
    tool.selectNode(object.id, Number(grip.dataset.node));
    tool.toggleNodeType();
    return true;
  }
  if (!grip) tool.insertAt(at.clientX, at.clientY);
  return true;
}

/**
 * "Edit nodes" on a path the user may change: the touch path to edit mode.
 * @param {Table} table
 * @param {TableObject | null} object
 */
export function pathItems(table, object) {
  const tool = attached.get(table)?.tool;
  if (!tool || !object || object.kind !== PATH_KIND || !table.access.mayEdit(object)) return [];
  return [{ label: t("menu.editPath"), action: () => tool.edit(object.id) }];
}

/**
 * The pen tool in the table's tool chain (SPEC §7.8), where the core had it: in the modal slot
 * right before the pan keys. While drawing, presses add nodes (Space still pans) and a double
 * click or tap finishes; its keys (`PathTool.key`) finish, cancel and take nodes back, or leave
 * edit mode and delete a node; a paste of copied objects waits while it draws or edits; a
 * read-only table ends both.
 * @param {PathTool} tool
 * @param {{viewport: {classList: {contains: (name: string) => boolean}}}} table
 * @returns {import("../../static/table/js/tools.js").ToolDef}
 */
export function pathTool(tool, table) {
  return {
    slot: "modal",
    before: "pan",
    readOnlyCancel: true,
    cancel: () => {
      if (tool.drawing) tool.cancelDraw();
      if (tool.editing) tool.stopEditing();
    },
    pointerDown: (event) => tool.drawing && !table.viewport.classList.contains("is-space-held") && tool.handlePointerDown(event),
    keyDown: (event) => tool.key(event),
    // Enter finishes a drawing: a key of the pen's state, named for the conflict check.
    keys: [{ key: "Enter" }],
    doubleClick: () => {
      if (!tool.drawing) return false;
      tool.finishDraw();
      return true;
    },
    busy: () => tool.drawing || tool.editing !== null,
  };
}

/**
 * What the user may do changed: a drawing ends when they may no longer create paths, edit mode
 * when they may no longer change the path (a read-only table ends both, `readOnlyCancel`).
 * @param {Table} table
 * @param {PathTool} tool
 */
function followAccess(table, tool) {
  if (tool.drawing && !table.access.may(PATH_KIND, "create")) tool.cancelDraw();
  const editing = tool.editing ? table.store.get(tool.editing.id) : undefined;
  if (tool.editing && (!editing || !table.access.mayEdit(editing))) tool.stopEditing();
}

/**
 * Build the path parts on `table`; what it returns takes them down.
 * @param {Table} table
 * @returns {() => void}
 */
export function attach(table) {
  /** @type {(() => void)[]} */
  const offs = [];
  try {
    const registry = pluginRegistry;
    if (!registry) throw new Error("paths: attached before it was activated");
    const tool = new PathTool({
      world: table.world,
      viewport: table.viewport,
      camera: table.camera,
      store: table.store,
      selection: table.selection,
      sync: table.sync,
      canEdit: (object) => table.access.mayEdit(object),
      // A player's new path takes only the remembered look they may set (permissions.js).
      look: () => table.access.allowedLook(PATH_KIND, table.looks.get(PATH_KIND)),
      // Edit mode swaps the selection frame for the node grips.
      onChange: () => table.transformer.scheduleUpdate(),
    });
    offs.push(() => tool.destroy());
    // A pressed node grip (the transformer drags them) becomes the selected node.
    table.transformer.onPathNode = (id, index) => tool.selectNode(id, index);
    offs.push(() => {
      table.transformer.onPathNode = () => {};
    });
    offs.push(table.tools.register(`${OWNER}:path`, pathTool(tool, table), OWNER));
    offs.push(table.mounts.addMenu.register(`${OWNER}:path`, {
      label: t("add.path"),
      icon: "path",
      group: "mark",
      when: () => table.access.may(PATH_KIND, "create"),
      run: () => {
        if (!table.access.may(PATH_KIND, "create")) return;
        tool.startDraw();
        table.hud.notify(t("path.drawHint"));
      },
    }, OWNER));
    const bar = new PathBar({
      overlay: table.overlay,
      camera: table.camera,
      store: table.store,
      selection: table.selection,
      tool,
      registry,
      canEdit: (object) => table.access.mayEdit(object),
      canDelete: () => table.access.may(PATH_KIND, "create"),
      may: (what) => table.access.may(PATH_KIND, what),
      onPatch: (id, patch, final) => {
        table.store.patchLocal(id, patch);
        if (!final) return;
        table.sync.update(id, patch);
        table.looks.remember(PATH_KIND, patch.data);
      },
      onDelete: (id) => {
        table.sync.delete(id);
        table.selection.remove(id);
      },
    });
    offs.push(() => bar.destroy());
    attached.set(table, { bar, tool });
    offs.push(() => attached.delete(table));
    // What the bar shows follows the pen tool (edit mode, its node) and the user's rights.
    offs.push(tool.on("change", () => bar.update()));
    offs.push(table.mounts.on("access", () => {
      followAccess(table, tool);
      bar.update();
    }));
    // The styles that care draw for the settled camera scale (`ctx.scale`).
    setPathCameraScale(table.camera.scale);
    offs.push(table.camera.on("change", (camera) => setPathCameraScale(camera.scale)));
    // "Edit nodes" first among the object's entries, where the core's sheet entries go.
    offs.push(table.mounts.contextMenu.register(`${OWNER}:path`, {
      where: "object", group: "sheet", order: 0, build: (/** @type {any} */ c) => pathItems(table, c.target),
    }, OWNER));
  } catch (error) {
    // Nothing half made stays behind.
    for (const off of offs.splice(0).reverse()) if (typeof off === "function") off();
    throw error;
  }
  return () => {
    for (const off of offs.splice(0).reverse()) if (typeof off === "function") off();
  };
}

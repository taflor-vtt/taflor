// @ts-check
import { Emitter } from "../Emitter.js";
import { entryId } from "./ids.js";
import { CORE_OWNER, Registry, RegistryError, RESERVED_PLUGIN_IDS, SHORT_NAME_RE } from "./registry.js";

/**
 * The mount points of the table's chrome (SPEC §7.9), part I: the "Add" menu and its groups, the
 * HUD's buttons, the settings dialog's tabs, the Appearance tab's sections and the modal layers.
 * Each is a `Registry` keyed by id with an owner: the core registers its own entries with the same
 * calls as the plugins (owner "core"), and `dropOwner` takes back what a plugin contributed.
 *
 * The components read the registries and listen to their `change`: `AddMenu` (through the table),
 * `Hud`, `SettingsDialog` and `LooksPanel`. `applyAccess(access)` passes what `access` says to
 * all of them at once (`access` event), so the table names none of them; each entry's `gate` (or
 * `when`) decides whether it shows.
 *
 * What a plugin contributes is wrapped by `forPlugin`: ids are `<plugin>:<id>` like every entry a
 * plugin owns, bundled or not (N1; the registries refuse any other id of a plugin's, also through
 * the trusted table handle), every callback goes through the loader's guard, and core-only
 * fields (a ready-made `element`, `update`) are dropped: plugins get a slot, never markup.
 */

/** @typedef {import("../access.js").Access} Access */

/**
 * An entry of the "Add" menu (§7.9).
 * @typedef {Object} AddMenuDef
 * @property {string} label  a label key of the core; a plugin's is its text (its own label, `t`)
 * @property {string} [text]  a core entry's label as text, shown instead of `label`'s (a
 *   subtype's title, "New character")
 * @property {string} [icon]
 * @property {string} [group]  a registered group (`addGroups`); entries of no known group come last
 * @property {(access: Access) => boolean} [when]  shown only while true; a plugin's entry without
 *   one shows while the table is not read-only (`whileWritable`)
 * @property {(at: {x: number, y: number}) => void} run  `at`: the world point the view is centred on
 */

/**
 * A group of the "Add" menu: its heading and place.
 * @typedef {{label: string, order: number}} AddGroupDef
 */

/**
 * A HUD button (§7.9). The HUD orders them by `group` (`HUD_GROUPS`), then by registration.
 * @typedef {Object} HudButtonDef
 * @property {string} label
 * @property {string} [icon]
 * @property {string} [group]
 * @property {(access: Access) => boolean} [gate]  shown only while true; without one the HUD
 *   leaves the button's visibility to its owner (core buttons that show a state); a plugin's
 *   button without one shows while the table is not read-only (`whileWritable`)
 * @property {() => boolean} [toggle]  a toggle button: whether it is pressed
 * @property {() => void} [run]
 * @property {HTMLElement} [element]  core only: the ready-made button
 * @property {number} [order]  core only: its place in its group, before registration order
 *   (default 0; a bundled kind's button keeps its place among the core's, D21)
 * @property {(access: Access) => void} [update]  core only: more than visibility follows access
 */

/**
 * A tab of the settings dialog (§7.9); plugin tabs come after the core's.
 * @typedef {Object} SettingsTabDef
 * @property {string} label
 * @property {(access: Access) => boolean} [gate]
 * @property {(element: HTMLElement) => (void | (() => void))} [mount]  fills the tab's pane the
 *   first time it is shown; returns its teardown
 * @property {HTMLElement} [pane]  core only: the ready-made pane
 * @property {() => void} [show]  core only: the pane was selected
 */

/**
 * A section of the Appearance tab (§7.9, `LooksPanel`), after the token frames.
 * @typedef {Object} LooksSectionDef
 * @property {string} label
 * @property {(element: HTMLElement, prefs: Record<string, any>) => (void | ((prefs: Record<string, any>) => void))} [mount]
 *   fills the section's body once; may return what to do when the preferences are shown again
 * @property {HTMLElement} [element]  core only: the ready-made section
 * @property {(prefs: Record<string, any>) => void} [show]  core only
 */

/**
 * The context of a context menu (§7.9): what was clicked, what the menu acts on and where.
 * @typedef {Object} MenuContext
 * @property {any | null} target  the clicked object, null on the empty table
 * @property {any[]} selection  what the menu acts on: the selection the target belongs to, else
 *   the target alone (empty on the table)
 * @property {{x: number, y: number}} at  the world point clicked
 * @property {{clientX: number, clientY: number}} client  the screen point clicked
 * @property {Access} access
 */

/**
 * A contribution to the context menu (§7.9). `where` is "table", "object", "selection" (a menu
 * acting on two or more objects) or a kind id; the menu takes the contributions of every `where`
 * that applies, by `group` (`MENU_GROUPS`), then `order`, then registration.
 * @typedef {Object} ContextMenuDef
 * @property {string} where
 * @property {(context: MenuContext) => import("../ContextMenu.js").MenuItem[]} build
 * @property {string} group
 * @property {number} order
 */

/**
 * A fieldset of the inspector (§7.9). It shows while one of the selected objects is of its kind
 * ("*": any) and `when` says so; its objects are the selected ones of its kind.
 * @typedef {Object} InspectorDef
 * @property {string | string[]} kind  "*", a kind id (core: also several)
 * @property {string} [label]
 * @property {(objects: any[], access: Access) => boolean} [when]
 * @property {(element: HTMLElement, objects: any[], update: (patch: Record<string, any>, final?: boolean) => void) =>
 *   (void | ((objects: any[]) => void))} [mount]  a plugin's: fills its fieldset the first time it
 *   shows; what it returns gets the objects again whenever the inspector updates
 * @property {HTMLElement} [element]  core only: the ready-made part
 * @property {(objects: any[], access: Access) => void} [show]  core only: put the objects in it
 * @property {() => void} [hide]  core only: it went out of view
 * @property {boolean} [players]  core only: a player who selects only objects of its kinds
 *   gets the panel with this part (a die's), its controls as far as they may use them
 */

/**
 * A drawer: the side panel the pickers use (§7.9). One is open at a time.
 * @typedef {Object} DrawerDef
 * @property {string} label
 * @property {(access: Access) => boolean} [gate]  closes when this turns false
 * @property {(element: HTMLElement) => (void | (() => void))} [mount]  without `open`: fills the
 *   drawer's body when it opens; returns its teardown
 * @property {() => HTMLElement | null} [opener]  core only: the button that gets the focus back
 *   when the drawer is closed with its close button or with Escape in it
 * @property {() => void} [open]  core only: open the ready-made panel
 * @property {() => void} [close]  core only
 * @property {() => boolean} [isOpen]  core only
 */

/**
 * A modal layer: while one is open, the table's keys stay off (`Table._modalOpen`).
 * @typedef {{isOpen: () => boolean | Promise<unknown> | null | undefined}} ModalDef
 */

/**
 * What an overlay's `mount` returned, made safe for the core to call.
 * @typedef {Object} MountedOverlay
 * @property {(view: Readonly<import("../api/imageOverlays.js").OverlayView>) => void} [update]
 * @property {(point: Readonly<import("../api/imageOverlays.js").OverlayPoint>, info: {pointerType: string}) => void} [click]
 * @property {(point: Readonly<import("../api/imageOverlays.js").OverlayPoint> | null) => void} [hover]
 * @property {() => void} dispose
 */

/**
 * An overlay on images and maps (§7.9, `ImageOverlays`).
 * @typedef {Object} ImageOverlayEntry
 * @property {readonly string[]} kinds
 * @property {(object: Readonly<import("../api/imageOverlays.js").OverlayObject>) => boolean} match
 * @property {(element: HTMLElement, overlay: import("../api/imageOverlays.js").OverlayHandle) => MountedOverlay | null} mount
 *   null when it threw
 */

/** The kinds of object an overlay may lie on. */
export const OVERLAY_KINDS = Object.freeze(["image", "map"]);

/** The HUD's groups, in bar order. A plugin's button goes into "tools" unless it names another. */
export const HUD_GROUPS = Object.freeze(["create", "settings", "panels", "tools", "find"]);

/**
 * The context menu's groups, in menu order. A plugin's contribution goes into "plugin" (after
 * the core's actions, before the credits and Delete) unless it names another.
 */
export const MENU_GROUPS = Object.freeze([
  "sheet", "dice", "marker", "visibility", "arrange", "library", "view", "combat", "light", "plugin", "credits", "showcase", "delete",
]);

/** The default group of a plugin's context menu contribution. */
export const DEFAULT_MENU_GROUP = "plugin";

/** The `where` of a context menu contribution besides a kind id. */
export const MENU_WHERE = Object.freeze(["table", "object", "selection"]);

/** The default group of a plugin's HUD button. */
export const DEFAULT_HUD_GROUP = "tools";

/**
 * The gate of a plugin's HUD button or "Add" entry that names none: not on a read-only table (a
 * viewer, a locked or outdated one), so an ungated entry never brings the "Add" button back there.
 * @param {Access} access
 */
export const whileWritable = (access) => !access.readOnly;

/** @extends {Emitter<{access: Access, drawer: string}>} */
export class Mounts extends Emitter {
  constructor() {
    super();
    // Every entry a plugin mounts is `<plugin>:<name>`, whichever way it comes in (`forPlugin` or
    // the trusted table handle): a bare id is the core's.
    const owned = { ownedIds: true };
    /** @type {Registry<AddMenuDef>} */
    this.addMenu = new Registry("ui.addMenu", owned);
    /** @type {Registry<AddGroupDef>} */
    this.addGroups = new Registry("ui.addMenu.groups", owned);
    /** @type {Registry<HudButtonDef>} */
    this.hud = new Registry("ui.hud", owned);
    /** @type {Registry<SettingsTabDef>} */
    this.settingsTabs = new Registry("ui.settings", owned);
    /** @type {Registry<LooksSectionDef>} */
    this.looks = new Registry("ui.looks", owned);
    /** @type {Registry<ModalDef>} */
    this.modals = new Registry("ui.modals", owned);
    /** @type {Registry<ContextMenuDef>} */
    this.contextMenu = new Registry("ui.contextMenu", owned);
    /** @type {Registry<InspectorDef>} */
    this.inspector = new Registry("ui.inspector", owned);
    /** @type {Registry<DrawerDef>} */
    this.drawers = new Registry("ui.drawer", owned);
    /** @type {Registry<ImageOverlayEntry>} */
    this.imageOverlays = new Registry("ui.imageOverlay", owned);
    /** Numbers the ids of contributions that come without one (`ui.contextMenu`). */
    this._serial = 0;
    /** What removes each plugin drawer, by id (`ui.drawer.open`). @type {Map<string, () => void>} */
    this._drawerOffs = new Map();
    /** The last access passed on, for components that bind later. @type {Access | null} */
    this.access = null;
  }

  /** Every registry, for `dropOwner`. */
  get registries() {
    return [this.addMenu, this.addGroups, this.hud, this.settingsTabs, this.looks, this.modals, this.contextMenu, this.inspector, this.drawers, this.imageOverlays];
  }

  /**
   * Pass what `access` says to every mounted component (their `access` listeners).
   * @param {Access} access
   */
  applyAccess(access) {
    this.access = access;
    this.emit("access", access);
  }

  /**
   * Remove everything `owner` mounted.
   * @param {string} owner
   */
  dropOwner(owner) {
    let count = 0;
    for (const registry of this.registries) count += registry.dropOwner(owner);
    return count;
  }

  /**
   * Close and remove a plugin's drawer (its close button, its gate, `ui.drawer.open`'s return).
   * The core's are not its business (`Drawers`).
   * @param {string} id
   */
  closeDrawer(id) {
    this._drawerOffs.get(id)?.();
    this._drawerOffs.delete(id);
  }

  /** Whether a modal layer is open. */
  modalOpen() {
    return this.modals.list().some(({ def }) => {
      const open = def.isOpen();
      return open === true || open instanceof Promise;
    });
  }

  /**
   * The "Add" menu's entries in menu order: groups by `order` (then registration), each with its
   * entries in registration order; entries of no registered group last.
   * @returns {import("../plugins/registry.js").RegistryEntry<AddMenuDef>[]}
   */
  addEntries() {
    return this.addMenu.grouped(this.addGroups).flatMap(({ entries }) => entries);
  }

  /**
   * The HUD's buttons in bar order: by group (`HUD_GROUPS`), then `order`, then registration.
   * @returns {import("../plugins/registry.js").RegistryEntry<HudButtonDef>[]}
   */
  hudButtons() {
    const of = (/** @type {HudButtonDef} */ def) => {
      const index = HUD_GROUPS.indexOf(def.group ?? DEFAULT_HUD_GROUP);
      return index < 0 ? HUD_GROUPS.indexOf(DEFAULT_HUD_GROUP) : index;
    };
    return this.hud
      .list()
      .map((entry, index) => ({ entry, index }))
      .sort((a, b) => of(a.entry.def) - of(b.entry.def) || (a.entry.def.order ?? 0) - (b.entry.def.order ?? 0) || a.index - b.index)
      .map(({ entry }) => entry);
  }

  /**
   * The context menu's contributions for a menu: those of every `where` in `wheres`, by group,
   * then order, then registration.
   * @param {string[]} wheres
   * @returns {import("../plugins/registry.js").RegistryEntry<ContextMenuDef>[]}
   */
  menuEntries(wheres) {
    const rank = (/** @type {string} */ group) => {
      const index = MENU_GROUPS.indexOf(group);
      return index < 0 ? MENU_GROUPS.indexOf(DEFAULT_MENU_GROUP) : index;
    };
    return this.contextMenu
      .list()
      .map((entry, index) => ({ entry, index }))
      .filter(({ entry }) => wheres.includes(entry.def.where))
      .sort((a, b) => rank(a.entry.def.group) - rank(b.entry.def.group) || a.entry.def.order - b.entry.def.order || a.index - b.index)
      .map(({ entry }) => entry);
  }

  /**
   * The settings tabs in order: the core's first, then the plugins', each in registration order.
   * @returns {import("../plugins/registry.js").RegistryEntry<SettingsTabDef>[]}
   */
  settingsTabList() {
    const list = this.settingsTabs.list();
    return [...list.filter((entry) => entry.owner === CORE_OWNER), ...list.filter((entry) => entry.owner !== CORE_OWNER)];
  }

  /**
   * The mount points as one plugin sees them (`ctx.ui`, minus `notify`). Each call returns what
   * takes its entry back; the loader's `dropOwner` takes back the rest.
   * @param {{id: string}} plugin
   * @param {{guard?: <F extends Function>(where: string, fn: F) => F, t?: (key: string) => string,
   *   onError?: (error: unknown) => void, warn?: (message: string) => void}} [options]
   *   `guard`: the loader's guard; `t`: the plugin's labels (a label is one of its keys or text);
   *   `onError`: a teardown `mount` returned threw (the guard can't take it: it skips the calls of
   *   a stopped plugin, and a stopped plugin's tab must still be taken down); `warn`: a `mount`
   *   returned a promise (mounts are synchronous: its teardown would be lost)
   */
  forPlugin(plugin, { guard = (_where, fn) => fn, t = (key) => key, onError = (error) => console.error(error), warn = (message) => console.warn(message) } = {}) {
    if (RESERVED_PLUGIN_IDS.has(plugin.id)) throw new RegistryError(`the plugin id ${plugin.id} is reserved for the core`);
    const idOf = (/** @type {string} */ name, /** @type {string} */ point) => {
      if (typeof name !== "string" || !SHORT_NAME_RE.test(name)) {
        throw new RegistryError(`${plugin.id}: ${JSON.stringify(name)} is not a short name for ${point}`);
      }
      return entryId(plugin.id, name);
    };
    const label = (/** @type {unknown} */ value, /** @type {string} */ point) => {
      if (typeof value !== "string" || !value) throw new TypeError(`${plugin.id}: ${point} needs a label`);
      return String(t(value));
    };
    // A plugin's callbacks are checked to be functions, not their signatures: they reach the
    // registries typed as the defs say (`any`).
    /** @type {(fn: unknown, where: string) => any} */
    const optional = (fn, where) => (typeof fn === "function" ? guard(where, fn) : undefined);
    /** @type {(fn: unknown, where: string, point: string) => any} */
    const required = (fn, where, point) => {
      if (typeof fn !== "function") throw new TypeError(`${plugin.id}: ${point} needs ${where === "menu" ? "run" : "mount"}`);
      return guard(where, fn);
    };
    /**
     * What a plugin's `mount` returns, made safe for the core to call: a teardown in try/catch
     * (`onError`), a `show` through the guard.
     * @param {unknown} result
     * @param {"teardown" | "show"} kind
     * @returns {any}
     */
    const returned = (result, kind) => {
      if (result && typeof (/** @type {any} */ (result)).then === "function") {
        warn(`${plugin.id}: a mount must be synchronous; what its promise brings is not used (no teardown, no show)`);
        return undefined;
      }
      if (typeof result !== "function") return undefined;
      if (kind === "show") return guard("render", result);
      return () => {
        try {
          result();
        } catch (error) {
          onError(error);
        }
      };
    };
    return Object.freeze({
      addMenu: Object.freeze({
        /** @param {{id: string} & AddMenuDef} def */
        contribute: (def) =>
          this.addMenu.register(
            idOf(def?.id, "ui.addMenu"),
            {
              label: label(def.label, "ui.addMenu"),
              icon: typeof def.icon === "string" ? def.icon : undefined,
              group: typeof def.group === "string" ? def.group : undefined,
              when: optional(def.when, "menu") ?? whileWritable,
              run: required(def.run, "menu", "ui.addMenu"),
            },
            plugin.id,
          ),
      }),
      hud: Object.freeze({
        /** @param {{id: string} & HudButtonDef} def */
        button: (def) =>
          this.hud.register(
            idOf(def?.id, "ui.hud"),
            {
              label: label(def.label, "ui.hud"),
              icon: typeof def.icon === "string" ? def.icon : undefined,
              group: typeof def.group === "string" && HUD_GROUPS.includes(def.group) ? def.group : DEFAULT_HUD_GROUP,
              // A plugin's button always has a gate: the HUD decides its visibility.
              gate: optional(def.gate, "hook") ?? whileWritable,
              toggle: optional(def.toggle, "hook"),
              run: required(def.run, "menu", "ui.hud"),
            },
            plugin.id,
          ),
      }),
      settings: Object.freeze({
        /** @param {{id: string} & SettingsTabDef} def */
        tab: (def) => {
          const id = idOf(def?.id, "ui.settings");
          const mount = required(def.mount, "render", "ui.settings");
          return this.settingsTabs.register(
            id,
            { label: label(def.label, "ui.settings"), gate: optional(def.gate, "hook"), mount: (element) => returned(mount(element), "teardown") },
            plugin.id,
          );
        },
      }),
      looks: Object.freeze({
        /** @param {{id: string} & LooksSectionDef} def */
        section: (def) => {
          const id = idOf(def?.id, "ui.looks");
          const mount = required(def.mount, "render", "ui.looks");
          return this.looks.register(
            id,
            { label: label(def.label, "ui.looks"), mount: (element, prefs) => returned(mount(element, prefs), "show") },
            plugin.id,
          );
        },
      }),
      /**
       * A modal layer of the plugin (an overlay a HUD button opened): while `isOpen()` is true the
       * table's keys stay off; its own Escape closes it.
       * @param {{id: string, isOpen: () => boolean}} def
       */
      modal: (def) => {
        if (typeof def?.isOpen !== "function") throw new TypeError(`${plugin.id}: ui.modal needs isOpen`);
        const isOpen = guard("hook", def.isOpen);
        return this.modals.register(idOf(def.id, "ui.modal"), { isOpen: () => isOpen() === true }, plugin.id);
      },
      contextMenu: Object.freeze({
        /**
         * Items for the context menu where `where` applies (§7.9). The items' labels are the
         * plugin's; the first starts a group of its own (a line above it).
         * @param {string} where
         * @param {(target: any, selection: any[], at: {x: number, y: number}, access: Access) => any[]} build
         * @param {{group?: string, order?: number}} [options]
         */
        contribute: (where, build, { group, order } = {}) => {
          if (typeof where !== "string" || !where) throw new TypeError(`${plugin.id}: ui.contextMenu needs where`);
          const guarded = required(build, "menu", "ui.contextMenu");
          /** @param {MenuContext} context */
          const items = (context) => {
            const list = guarded(context.target, context.selection, context.at, context.access);
            if (!Array.isArray(list)) return [];
            return list
              .filter((item) => item && typeof item.label === "string" && item.label && typeof item.action === "function")
              .map((item, index) => ({
                label: String(t(item.label)),
                action: guard("menu", item.action),
                danger: item.danger === true || undefined,
                checked: typeof item.checked === "boolean" ? item.checked : undefined,
                separator: index === 0 || item.separator === true,
              }));
          };
          this._serial += 1;
          return this.contextMenu.register(
            `${plugin.id}:menu-${this._serial}`,
            {
              where,
              build: items,
              group: typeof group === "string" && MENU_GROUPS.includes(group) ? group : DEFAULT_MENU_GROUP,
              order: Number.isFinite(order) ? Number(order) : 0,
            },
            plugin.id,
          );
        },
      }),
      inspector: Object.freeze({
        /**
         * A fieldset of the inspector for the objects of a kind ("*": any) (§7.9). Without
         * `when` it shows while the user may edit all of them.
         * @param {string} kind
         * @param {{id: string, label: string, when?: (objects: any[], access: Access) => boolean,
         *   mount: (element: HTMLElement, objects: any[], update: (patch: Record<string, any>, final?: boolean) => void) => any}} def
         */
        fieldset: (kind, def) => {
          if (typeof kind !== "string" || !kind) throw new TypeError(`${plugin.id}: ui.inspector needs a kind or "*"`);
          const id = idOf(def?.id, "ui.inspector");
          const mount = required(def.mount, "render", "ui.inspector");
          return this.inspector.register(
            id,
            {
              kind,
              label: label(def.label, "ui.inspector"),
              when: optional(def.when, "hook") ?? ((objects, access) => objects.every((object) => access.mayEdit(object))),
              mount: (element, objects, update) => returned(mount(element, objects, update), "show"),
            },
            plugin.id,
          );
        },
      }),
      drawer: Object.freeze({
        /**
         * Open a drawer, the side panel of the pickers (§7.9), closing the one that is open.
         * Returns what closes it; it also closes when its gate turns false and with the plugin.
         * @param {{id: string, label: string, gate?: (access: Access) => boolean,
         *   mount: (element: HTMLElement) => (void | (() => void))}} def
         */
        open: (def) => {
          const id = idOf(def?.id, "ui.drawer");
          const mount = required(def.mount, "render", "ui.drawer");
          if (!this.drawers.has(id)) {
            const off = this.drawers.register(
              id,
              {
                label: label(def.label, "ui.drawer"),
                gate: optional(def.gate, "hook") ?? whileWritable,
                mount: (element) => returned(mount(element), "teardown"),
              },
              plugin.id,
            );
            this._drawerOffs.set(id, off);
          }
          this.emit("drawer", id);
          return () => this.closeDrawer(id);
        },
      }),
      /**
       * An element of the plugin's own on images and maps, above the picture and below its grid,
       * fog and frame (§7.9). `mount` runs once per object that `match` takes.
       * @param {import("../api/imageOverlays.js").ImageOverlayDef} def
       */
      imageOverlay: (def) => {
        const id = idOf(def?.id, "ui.imageOverlay");
        const { kinds = OVERLAY_KINDS, match, mount } = def;
        if (!Array.isArray(kinds) || !kinds.length || !kinds.every((kind) => OVERLAY_KINDS.includes(kind))) {
          throw new TypeError(`${plugin.id}: ui.imageOverlay lies on the kinds ${OVERLAY_KINDS.join(" and ")}`);
        }
        if (match !== undefined && typeof match !== "function") throw new TypeError(`${plugin.id}: ui.imageOverlay's match is a function`);
        if (typeof mount !== "function") throw new TypeError(`${plugin.id}: ui.imageOverlay needs mount`);
        const matches = optional(match, "render");
        // In an object, so that a `mount` that returns nothing is told from one that threw.
        const mounted = guard("render", (/** @type {HTMLElement} */ element, /** @type {any} */ overlay) => ({ result: /** @type {any} */ (mount(element, overlay)) }));
        return this.imageOverlays.register(
          id,
          {
            kinds: Object.freeze([...kinds]),
            match: (object) => !matches || !!matches(object),
            mount: (element, overlay) => {
              const done = mounted(element, overlay);
              if (!done) return null;
              if (typeof done.result?.then === "function") {
                warn(`${plugin.id}: a mount must be synchronous; what its promise brings is not used (no update, no teardown)`);
                Promise.resolve(done.result).catch(onError);
                return { dispose() {} };
              }
              const handlers = done.result ?? {};
              /** @param {"update" | "click" | "hover" | "dispose"} name */
              const own = (name) => (typeof handlers[name] === "function" ? (/** @type {any[]} */ ...args) => handlers[name](...args) : undefined);
              const update = own("update");
              return {
                // What an ended overlay still awaited (a fetch its signal aborted) is no error.
                update: optional(
                  update &&
                    ((/** @type {any} */ view) => {
                      const result = update(view);
                      if (typeof result?.then !== "function") return undefined;
                      return Promise.resolve(result).catch((error) => {
                        if (!overlay.signal.aborted) throw error;
                      });
                    }),
                  "render",
                ),
                click: optional(own("click"), "tool"),
                hover: optional(own("hover"), "tool"),
                dispose: returned(own("dispose"), "teardown") ?? (() => {}),
              };
            },
          },
          plugin.id,
        );
      },
    });
  }
}

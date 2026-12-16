// @ts-check
import { t } from "./i18n.js";
import { button } from "./ui.js";

/** @typedef {import("./plugins/mounts.js").Mounts} Mounts */
/** @typedef {import("./plugins/mounts.js").DrawerDef} DrawerDef */
/** @typedef {import("./access.js").Access} Access */

/**
 * The side drawer of the table (SPEC §7.9 `ui.drawer`): the panel the token and prop pickers
 * open in, at the left edge, one at a time. Its drawers are the entries of the `drawers` mount
 * point: the core's pickers (their own panels, opened and closed through their def) and the
 * plugins' (a panel made here, its body filled by `mount` when it opens), which the core's
 * "Characters" drawer is made like. Opening one closes the other; a drawer closes when its gate
 * turns false with the access, and a plugin's goes from the mount point when it closes, while the
 * core's stays for the next time.
 */
export class Drawers {
  /**
   * @param {{root: HTMLElement, mounts: Mounts, focusTable?: () => void}} options
   *   `focusTable`: give the table the focus back (a drawer closed with Escape)
   */
  constructor({ root, mounts, focusTable }) {
    this.root = root;
    this.mounts = mounts;
    this.focusTable = focusTable ?? null;
    /**
     * The open drawer with a panel made here: its id, panel and teardown.
     * @type {{id: string, element: HTMLElement, dispose: (() => void) | null} | null}
     */
    this.current = null;
    mounts.drawers.on("change", ({ type, id }) => {
      if (type === "removed" && this.current?.id === id) this._takeDown();
    });
    mounts.on("drawer", (id) => this.show(id));
    mounts.on("access", (access) => this.applyAccess(access));
  }

  /** The id of the open drawer, or null. */
  get openId() {
    if (this.current) return this.current.id;
    return this.mounts.drawers.list().find(({ def }) => def.isOpen?.())?.id ?? null;
  }

  /**
   * Open the drawer `id` (closing the open one), unless its gate says no.
   * @param {string} id
   */
  show(id) {
    const def = this.mounts.drawers.get(id);
    if (!def) return;
    const access = this.mounts.access;
    if (def.gate && access && def.gate(access) !== true) return;
    for (const other of this.mounts.drawers.list()) {
      if (other.id !== id) this._close(other.id, other.def);
    }
    if (def.open) def.open();
    else if (this.current?.id !== id) this._openPanel(id, def);
  }

  /**
   * Close the open drawer (Escape), and say whether there was one.
   * @returns {boolean}
   */
  closeOpen() {
    const id = this.openId;
    const def = id === null ? undefined : this.mounts.drawers.get(id);
    if (id === null || !def) return false;
    this._close(id, def);
    return true;
  }

  /** Close every drawer. */
  closeAll() {
    for (const { id, def } of this.mounts.drawers.list()) this._close(id, def);
  }

  /**
   * Close the drawers whose gate turns false.
   * @param {Access} access
   */
  applyAccess(access) {
    for (const { id, def } of this.mounts.drawers.list()) {
      let allowed = false;
      try {
        allowed = !def.gate || def.gate(access) === true;
      } catch (error) {
        console.error(`[drawer] the gate of ${id} failed`, error);
      }
      if (!allowed) this._close(id, def);
    }
  }

  /**
   * @param {string} id
   * @param {DrawerDef} def
   */
  _close(id, def) {
    if (def.close) {
      if (def.isOpen?.() !== false) def.close();
      return;
    }
    if (this.current?.id !== id) return;
    // A plugin's drawer leaves the mount point when it closes (`change` takes it down).
    this.mounts.closeDrawer(id);
    // The core's stays registered, so nothing has taken it down yet.
    if (this.current?.id === id) this._takeDown();
  }

  /**
   * A drawer without a panel of its own (a plugin's, "Characters"): the pickers' panel with its
   * title and close button, its body filled by `mount`.
   * @param {string} id
   * @param {DrawerDef} def
   */
  _openPanel(id, def) {
    this._takeDown();
    const element = document.createElement("aside");
    element.className = "table-panel table-token-picker table-drawer";
    element.dataset.mount = id;
    element.setAttribute("aria-label", def.label);
    element.addEventListener("keydown", (event) => this.escapeKey(event));
    const header = document.createElement("div");
    header.className = "table-token-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = def.label;
    header.append(title, button("×", () => this._closeByUser(id, def), "table-token-picker__icon-button", t("tokens.close")));
    const body = document.createElement("div");
    body.className = "table-drawer__body";
    element.append(header, body);
    this.root.append(element);
    this.root.classList.add("has-drawer");
    this.current = { id, element, dispose: null };
    const dispose = def.mount?.(body);
    if (this.current?.id === id) this.current.dispose = typeof dispose === "function" ? dispose : null;
  }

  /**
   * The drawer's close button: the focus goes back to what opened it, if the drawer says so.
   * @param {string} id
   * @param {DrawerDef} def
   */
  _closeByUser(id, def) {
    this._close(id, def);
    def.opener?.()?.focus();
  }

  /**
   * Escape with the focus in a drawer (its search field too) closes it, and what opened it gets
   * the focus back, or else the table.
   * @param {KeyboardEvent} event
   */
  escapeKey(event) {
    if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
    const id = this.openId;
    const opener = id === null ? null : this.mounts.drawers.get(id)?.opener?.();
    if (!this.closeOpen()) return;
    event.preventDefault();
    if (opener) opener.focus();
    else this.focusTable?.();
  }

  /** Take the panel made here off the table; its teardown runs (`Mounts.forPlugin` contains it). */
  _takeDown() {
    const current = this.current;
    if (!current) return;
    this.current = null;
    try {
      current.dispose?.();
    } catch (error) {
      console.error(`[drawer] the teardown of ${current.id} failed`, error);
    } finally {
      current.element.remove();
      this.root.classList.remove("has-drawer");
    }
  }
}

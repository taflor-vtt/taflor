// @ts-check
/**
 * The table's skin (SPEC §3.5, §7.6): the `skins` entry the page names (`ClientHost.theme.skin`,
 * the host's `page_config` `host.theme.skin`, `<plugin>:<name>`) restyles the table.
 *
 * - Its `tokens` go onto the table's root as inline custom properties, over the core's own
 *   (`.table-root` in table.css). Every part of the table renders inside the root, its dialogs,
 *   menus and popovers too, so they all take them. `skinDefs.js` checked each value against its
 *   token's grammar when the skin registered.
 * - Its `stylesheet` (an asset URL of its plugin, `ASSET_FIELDS`) is linked in the head.
 * - The root carries `data-skin` with its id in the CSS form (`cssId`), for the skin's own CSS.
 *
 * The skin follows the registry: one that registers after the table was made applies then, one
 * whose plugin stops is taken off again, and the table has the core's look. Either way `changed`
 * runs, for what reads the tokens when it draws a canvas (the fog's colours). An id no plugin
 * registers keeps the core's look, with one warning once the plugins have started (`settle`).
 *
 * `data-skin` is on the dice cards and the dice panel too, for the dice skins, so a skin's CSS
 * selects `.table-root[data-skin="<plugin>--<name>"]`.
 *
 * A page puts the skin on an element outside the root, such as the bar of a sandbox or a
 * preview, with a second `TableSkin` and `stylesheet: false`: the tokens and `data-skin` only,
 * since the table's own `TableSkin` links the stylesheet.
 *
 * `defaults` (a token frame, a cloth pattern) go where nobody chose: the frame on the tokens of
 * the members in `looks.frames_unset`, the pattern on a cloth whose `settings.unset` names its key
 * (`Table._applySkinDefaults`, `TokenLooks.setSkinFrame`, `tablePattern`). A choice made on
 * purpose wins, and a server without these marks (before 0.7.0) counts every value as chosen.
 */
import { cssId } from "./plugins/ids.js";

/**
 * @typedef {{label: string, stylesheet?: string, tokens?: Record<string, string>,
 *   defaults?: {frame?: string, pattern?: string}}} SkinDef
 */

export class TableSkin {
  /**
   * @param {HTMLElement} root  the table's root
   * @param {import("./plugins/registry.js").Registry<SkinDef>} skins  the `skins` registry
   * @param {string} id  the page's skin; empty: the core's look
   * @param {{console?: Pick<Console, "warn">, changed?: () => void, stylesheet?: boolean}} [options]
   *   `changed`: after the skin came or went once the table was made; `stylesheet` false: leave
   *   the skin's stylesheet to another `TableSkin`
   */
  constructor(root, skins, id, { console: out = console, changed = () => {}, stylesheet = true } = {}) {
    this.root = root;
    this._stylesheet = stylesheet;
    this.skins = skins;
    this.id = id;
    this._out = out;
    /** @type {string[]} the custom properties this skin set */
    this._tokens = [];
    /** @type {HTMLLinkElement | null} */
    this._link = null;
    /** @type {SkinDef | null} what is applied */
    this.applied = null;
    this._warned = false;
    this._off = id ? skins.on("change", (change) => {
      if (change?.id === id) this.apply();
    }) : () => {};
    this.apply();
    this._changed = changed;
  }

  /** Apply the skin as the registry has it now, or take it off. */
  apply() {
    const def = this.id ? this.skins.get(this.id) ?? null : null;
    if (def === this.applied) return;
    this._takeOff();
    if (def) this._put(def);
    this._changed?.();
  }

  /** @param {SkinDef} def */
  _put(def) {
    for (const [name, value] of Object.entries(def.tokens ?? {})) {
      this.root.style.setProperty(name, value);
      this._tokens.push(name);
    }
    if (def.stylesheet && this._stylesheet) {
      const document = this.root.ownerDocument;
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = def.stylesheet;
      link.dataset.skin = cssId(this.id);
      document.head.append(link);
      this._link = link;
    }
    this.root.dataset.skin = cssId(this.id);
    this.applied = def;
  }

  /** The plugins have started: an id that is still unknown is said once in the console. */
  settle() {
    if (!this.id || this.applied || this._warned) return;
    this._warned = true;
    this._out.warn(`[table] the skin ${this.id} is not registered: the table keeps its own look`);
  }

  /** Take the skin off and stop following the registry. */
  destroy() {
    this._off();
    this._takeOff();
  }

  _takeOff() {
    for (const name of this._tokens) this.root.style.removeProperty(name);
    this._tokens = [];
    this._link?.remove();
    this._link = null;
    delete this.root.dataset.skin;
    this.applied = null;
  }
}

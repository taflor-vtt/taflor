// @ts-check
import { shortName } from "./plugins/ids.js";
import { CURSOR_SIZE, CURSOR_STYLES, cursorElement, cursorStyleIds, inkFor, readCursorStyle } from "./cursorStyles.js";
import { setShareCursor, shareCursor } from "./GhostCursors.js";
import { t, tOr } from "./i18n.js";
import { element } from "./ui.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./LooksPanel.js").LooksPanel} LooksPanel */
/** @typedef {import("./cursorStyles.js").CursorStyle} CursorStyle */

/**
 * The cursor section of the "Appearance" settings: whether this device shares the pointer at all
 * (a local switch, like "reduce effects"), right above the style of the user's ghost cursor, as
 * radio tiles with a preview of each in the user's colour (saved on the server with the other
 * looks, so everyone sees it). Built with the looks panel's section and tiles.
 */
export class CursorSection {
  /**
   * @param {{looks: LooksPanel, userId: () => number | null, onShare?: (share: boolean) => void}} options
   *   `onShare`: the local switch changed
   */
  constructor({ looks, userId, onShare = () => {} }) {
    this.looks = looks;
    this.userId = userId;
    /** @type {Map<CursorStyle, HTMLInputElement>} */
    this.inputs = new Map();
    /** @type {HTMLElement[]} the preview cursors, recoloured with the user's colour */
    this.previews = [];

    const section = looks.section("cursor", t("cursor.title"), t("cursor.hint"));
    this.element = section.element;
    this.current = section.current;

    this.share = document.createElement("input");
    this.share.type = "checkbox";
    this.share.checked = shareCursor();
    this.share.addEventListener("change", () => {
      setShareCursor(this.share.checked);
      onShare(this.share.checked);
    });
    const shareField = element("label", "table-looks__switch");
    shareField.append(this.share, element("span", "", t("cursor.share")));
    // Another tab of the table may switch it.
    window.addEventListener("storage", () => (this.share.checked = shareCursor()));

    this.tiles = looks.tiles(t("cursor.style"));
    /** The preferences last shown (`show`), for a style whose plugin registers later. */
    /** @type {import("./types.js").TablePreferences | null} */
    this.shown = null;
    // The tiles come when the looks panel shows, as its own grids do. A style's plugin that
    // registers (or stops): its tile comes (or goes), and the stored style shows again.
    this._tiles = looks.lazyGrid(() => {
      this._fill();
      if (this.shown) this.show(this.shown);
    });
    CURSOR_STYLES.on("change", this._tiles.changed);
    section.body.append(shareField, this.tiles);
  }

  /** A tile for every registered style, in the registry's order. */
  _fill() {
    this.tiles.replaceChildren();
    this.inputs.clear();
    this.previews = [];
    const color = userColor(this.userId());
    for (const style of cursorStyleIds()) {
      const preview = cursorElement(style, color);
      // Centred in the tile, whatever the style's hotspot.
      const shape = /** @type {SVGElement | null} */ (preview.querySelector(".table-cursor__shape"));
      if (shape) shape.style.left = shape.style.top = `${-CURSOR_SIZE / 2}px`;
      this.previews.push(preview);
      const label = CURSOR_STYLES.get(style)?.label ?? `cursor.style.${shortName(style)}`;
      const { tile, input } = this.looks.tile("table-cursor-style", style, tOr(label, style), preview, () =>
        this.looks.save({ cursor_style: style }),
      );
      this.tiles.append(tile);
      this.inputs.set(style, input);
    }
  }

  /**
   * The stored preferences, from the looks panel: the chosen style, and the colour the previews show.
   * @param {import("./types.js").TablePreferences} prefs
   */
  show(prefs) {
    this.shown = prefs;
    this._tiles.flush();
    const style = readCursorStyle(prefs.cursor_style);
    for (const [name, input] of this.inputs) input.checked = name === style;
    this.current.textContent = tOr(CURSOR_STYLES.get(style)?.label ?? `cursor.style.${shortName(style)}`, style);
    this.share.checked = shareCursor();
    this.recolor();
  }

  /** Paint the previews in the user's current colour. */
  recolor() {
    const color = userColor(this.userId());
    for (const preview of this.previews) {
      preview.style.setProperty("--cursor-color", color);
      preview.style.setProperty("--cursor-ink", inkFor(color));
    }
  }
}

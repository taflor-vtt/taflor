// @ts-check
import { cssId } from "../plugins/ids.js";
import { t } from "../i18n.js";
import { round2 } from "../math.js";
import { isLabel, NOTE_SIZES, readNoteLook } from "./noteStyles.js";
import { TableObject } from "./TableObject.js";

/** A text label's box is never lower than this (world px), even for one small line. */
export const LABEL_MIN_HEIGHT = 12;

/**
 * A note. `data.text` holds the text, `data.color` an optional paper colour (sticky notes and
 * index cards), `data.style`, `data.font`, `data.size`, `data.align` and `data.ink` its look (see
 * noteStyles.js).
 * The text is Markdown: the note shows `html`, which the server renders and cleans. Without it
 * (offline, or while a change is on its way) the note shows the plain text.
 * Double click starts editing the plain text; the change is reported with a bubbling
 * `table-object-edit` event whose detail is the patch, so the table can send it.
 *
 * A paper grows until its whole text shows, and never shrinks (`textFit`).
 *
 * A text label (style `label`) has no paper: only its outlined text takes clicks, so a wide box
 * never covers the map around it, and its height follows the text (`textFit`). An empty one
 * shows a placeholder to whoever may write in it; editing that ends with no text reports
 * `table-label-empty`, and the table removes it.
 */
export class NoteObject extends TableObject {
  /** @param {import("../types.js").ObjectData} data */
  constructor(data) {
    super(data);
    this.editing = false;
    this.element.addEventListener("dblclick", (event) => {
      if (!this.viewer.canEditContent) return;
      event.stopPropagation();
      this.startEditing();
    });
  }

  renderContent() {
    if (this.editing) return;
    let text = this.content.querySelector(".table-note__text");
    if (!text) {
      this.content.classList.add("table-note");
      text = document.createElement("div");
      text.className = "table-note__text";
      this.content.append(text);
    }
    const html = this.data.html;
    if (html) text.innerHTML = html;
    else text.textContent = this.data.data.text || "";
    text.classList.toggle("is-markup", !!html);
    const look = readNoteLook(this.data.data);
    const label = isLabel(this.data.data);
    this.element.classList.toggle("is-label", label);
    this.content.classList.toggle("is-editable", this.viewer.canEditContent);
    this.content.dataset.noteStyle = cssId(look.style);
    this.content.dataset.noteFont = cssId(look.font);
    this.content.dataset.noteAlign = look.align;
    if (label) this.content.dataset.noteInk = cssId(look.ink);
    else delete this.content.dataset.noteInk;
    /** @type {HTMLElement} */ (text).dataset.placeholder = label ? t("note.labelPlaceholder") : "";
    this.content.style.setProperty("--note-size", `${NOTE_SIZES[look.size].px}px`);
    /** @type {HTMLElement} */ (text).style.textAlign = look.align === "left" ? "" : look.align;
    if (look.color) this.content.style.setProperty("--note-color", look.color);
    else this.content.style.removeProperty("--note-color");
  }

  /** @param {import("../types.js").ObjectPatch} patch */
  applyPatch(patch) {
    // The server's html belongs to the old text; its upsert brings the new one.
    if (patch.data && "text" in patch.data && !("html" in patch)) delete this.data.html;
    super.applyPatch(patch);
  }

  startEditing() {
    /** @type {HTMLElement | null} */
    const text = this.content.querySelector(".table-note__text");
    if (!text || this.editing) return;
    this.editing = true;
    this.element.classList.add("is-editing");
    text.classList.remove("is-markup");
    text.textContent = this.data.data.text || "";
    text.contentEditable = "plaintext-only";
    text.focus();
    const range = document.createRange();
    range.selectNodeContents(text);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);

    /** @param {KeyboardEvent} event */
    const onKey = (event) => {
      event.stopPropagation();
      if (event.key === "Escape") text.blur();
    };
    const finish = () => {
      text.removeEventListener("keydown", onKey);
      text.contentEditable = "false";
      this.editing = false;
      this.element.classList.remove("is-editing");
      const value = text.innerText.replace(/\n$/, "");
      if (isLabel(this.data.data) && !value.trim()) {
        this.renderContent();
        // A new label left without text shows nothing: the table removes it. One that had text
        // keeps it (the table has no undo; deleting is the Delete key's job).
        if (!(this.data.data.text || "").trim()) {
          this.element.dispatchEvent(new CustomEvent("table-label-empty", { bubbles: true, detail: { id: this.id } }));
        }
        return;
      }
      if (value !== (this.data.data.text || "")) this.emitEdit({ data: { text: value } });
      // Unchanged, or not taken yet: show the rendered text again.
      this.renderContent();
    };
    text.addEventListener("keydown", onKey);
    text.addEventListener("blur", finish, { once: true });
  }

  /**
   * The patch that fits the box to its text, which the table writes or shows (`Table._fitNote`).
   * A text label takes the height of its text and keeps the box's centre (the text stays where
   * it is, rotated or not). A paper lower than its text grows until the whole text shows and
   * keeps its top edge, where the text starts, also when it is turned. It never shrinks: a paper
   * higher than its text keeps its height.
   * Null when it fits (to 2 px, so browsers that measure a pixel apart leave it be); undefined
   * while editing or when the text is not laid out (off screen).
   * @returns {{x?: number, y: number, height: number} | null | undefined}
   */
  textFit() {
    /** @type {HTMLElement | null} */
    const text = this.content.querySelector(".table-note__text");
    if (this.editing || !text?.isConnected || !text.offsetHeight) return undefined;
    const { x, y, height } = this.data;
    if (!isLabel(this.data.data)) {
      // The text fills the paper and hides what does not fit: scrollHeight is all of it.
      const lacking = Math.ceil(text.scrollHeight - text.clientHeight);
      if (lacking < 2) return null;
      // The box turns around its centre: move the centre down the turned paper by half of what
      // it grows, and the top edge stays where it is.
      const angle = ((this.data.rotation || 0) * Math.PI) / 180;
      const half = lacking / 2;
      return {
        x: round2(x - half * Math.sin(angle)),
        y: round2(y - half * (1 - Math.cos(angle))),
        height: round2(height + lacking),
      };
    }
    const needed = Math.max(LABEL_MIN_HEIGHT, Math.ceil(text.offsetHeight));
    if (Math.abs(needed - height) < 2) return null;
    return { y: round2(y + (height - needed) / 2), height: needed };
  }
}

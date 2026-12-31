// @ts-check
import { t } from "./i18n.js";
import { fileKind, preview, TableDialog } from "./UploadDialog.js";

/**
 * The GM's "Replace file…" of an image or map: a new version of its file, picked, dropped onto the
 * dialog or pasted. Everything else of the object stays. A picture with another aspect ratio than
 * the old one changes the object's height (`operations.replace_file`), and the dialog says so
 * before anything is sent. A failed request leaves the dialog open with the reason.
 */

/** @typedef {{width: number, height: number}} Size */

/**
 * Whether two pictures have the same aspect ratio: the server's rule (`operations._box_for_image`),
 * so two exports of one picture in different sizes do.
 * @param {Size} before
 * @param {Size} after
 */
export function sameRatio(before, after) {
  const change = after.height / after.width / (before.height / before.width);
  return Math.abs(change - 1) <= 1 / Math.min(before.width, before.height, after.width, after.height);
}

/**
 * The size of the picture at `url` in px, or null when it doesn't load.
 * @param {string} url
 * @returns {Promise<Size | null>}
 */
function pictureSize(url) {
  return new Promise((resolve) => {
    const image = new Image();
    image.onload = () => resolve(image.naturalWidth && image.naturalHeight ? { width: image.naturalWidth, height: image.naturalHeight } : null);
    image.onerror = () => resolve(null);
    image.src = url;
  });
}

/**
 * The size of a file's picture, or null.
 * @param {File} file
 */
async function fileSize(file) {
  const url = URL.createObjectURL(file);
  try {
    return await pictureSize(url);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/**
 * What is replaced.
 * @typedef {Object} ReplaceTarget
 * @property {string} name  the object's name, may be empty
 * @property {string} url  its file now
 * @property {boolean} map  a battlemap, with grid and fog
 */

export class ReplaceDialog extends TableDialog {
  /**
   * @param {Object} options
   * @param {HTMLElement} options.root
   * @param {(file: File) => string | null} options.sizeProblem  why a file is too large, or null
   * @param {{file: (file: File) => Promise<Size | null>, url: (url: string) => Promise<Size | null>}} [options.sizes]
   *   how pictures are measured
   */
  constructor({ root, sizeProblem, sizes = { file: fileSize, url: pictureSize } }) {
    super(root, "table-keep-dialog");
    this.sizeProblem = sizeProblem;
    this.sizes = sizes;
    this.title.textContent = t("replace.title");
    this.hint = document.createElement("p");
    this.hint.className = "table-upload-dialog__note";
    // The browser's own file button would say "no file chosen" next to a dropped or pasted file.
    this.input = document.createElement("input");
    this.input.type = "file";
    this.input.accept = "image/*";
    this.input.hidden = true;
    this.chooseButton = document.createElement("button");
    this.chooseButton.type = "button";
    this.chooseButton.className = "table-file-dialog__button";
    this.chooseButton.textContent = t("replace.choose");
    this.chooseButton.addEventListener("click", () => this.input.click());
    this.picked = document.createElement("div");
    this.picked.className = "table-upload-dialog__row";
    this.thumb = document.createElement("div");
    this.thumb.className = "table-upload-dialog__thumb";
    this.fileName = document.createElement("span");
    this.fileName.className = "table-upload-dialog__file";
    this.picked.append(this.thumb, this.fileName);
    this.warning = document.createElement("p");
    this.warning.className = "table-upload-dialog__note";
    this.warning.setAttribute("role", "status");
    this.error = document.createElement("p");
    this.error.className = "table-upload-dialog__error";
    this.error.setAttribute("role", "alert");
    this.error.id = `${this.id}-error`;
    this.chooseButton.setAttribute("aria-describedby", this.error.id);
    this.body.append(this.hint, this.chooseButton, this.input, this.picked, this.warning, this.error);
    /** @type {File | null} */
    this.file = null;
    this.sending = false;
    /** Counts the picks and openings, so a measurement that ends late says nothing. */
    this._turn = 0;
    /** @type {string | null} */
    this._preview = null;
    /** @type {ReplaceTarget | null} */
    this._target = null;
    /** @type {((file: File) => Promise<unknown>) | null} */
    this._send = null;
    /** @type {((replaced: boolean) => void) | null} */
    this._resolve = null;
    this._onPaste = (/** @type {ClipboardEvent} */ event) => {
      const [file] = event.clipboardData?.files || [];
      if (!file) return;
      // Not an upload next to the open dialog (Uploader).
      event.preventDefault();
      event.stopImmediatePropagation();
      this.pick(file);
    };
    this.input.addEventListener("change", () => {
      const file = this.input.files?.[0];
      if (file) this.pick(file);
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.submit();
    });
  }

  /**
   * Ask for the new file and send it.
   * @param {ReplaceTarget} target
   * @param {(file: File) => Promise<unknown>} send
   * @returns {Promise<boolean>}  whether the file was replaced
   */
  open(target, send) {
    if (this.isOpen) return Promise.resolve(false);
    this._target = target;
    this._send = send;
    this.hint.textContent = t(target.map ? "replace.hintMap" : "replace.hint");
    this._reset();
    this.show();
    window.addEventListener("paste", this._onPaste, true);
    this.chooseButton.focus({ preventScroll: true });
    return new Promise((resolve) => {
      this._resolve = resolve;
    });
  }

  get acceptsDrop() {
    return !this.sending;
  }

  /** @param {File[]} files */
  acceptDrop(files) {
    this.pick(files[0]);
  }

  /**
   * Take `file` as the new version: preview it, and warn when its aspect ratio is another.
   * @param {File} file
   */
  async pick(file) {
    const target = this._target;
    if (this.sending || !target) return;
    this._reset();
    const turn = this._turn;
    const problem = fileKind(file) === "image" ? this.sizeProblem(file) : t("replace.notImage");
    if (problem) {
      this.error.textContent = problem;
      return;
    }
    this.file = file;
    this.fileName.textContent = file.name;
    this.picked.hidden = false;
    this._preview = preview(file, this.thumb);
    this.okButton.disabled = false;
    const [before, after] = await Promise.all([this.sizes.url(target.url), this.sizes.file(file)]);
    if (turn !== this._turn || !before || !after || sameRatio(before, after)) return;
    // Instead of the hint, which says that the size stays.
    this.hint.hidden = true;
    this.warning.textContent = t(target.map ? "replace.ratioMap" : "replace.ratio");
  }

  async submit() {
    if (!this.file || !this._send || this.sending) return;
    this._setSending(true);
    this.error.textContent = "";
    try {
      await this._send(this.file);
    } catch (error) {
      this._setSending(false);
      this.error.textContent = error instanceof Error && error.message ? error.message : t("replace.failed");
      return;
    }
    this._close(true);
  }

  /** Escape and "Cancel"; not while the file is on its way. */
  cancel() {
    if (!this.sending) this._close(false);
  }

  /** @param {boolean} sending */
  _setSending(sending) {
    this.sending = sending;
    this.chooseButton.disabled = this.cancelButton.disabled = this.okButton.disabled = sending;
    this.okButton.textContent = t(sending ? "replace.sending" : "replace.ok");
  }

  _reset() {
    this._turn += 1;
    this._setSending(false);
    this.file = null;
    this.input.value = "";
    this.okButton.disabled = true;
    this.picked.hidden = true;
    this.hint.hidden = false;
    this.thumb.replaceChildren();
    this.warning.textContent = this.error.textContent = "";
    if (this._preview) URL.revokeObjectURL(this._preview);
    this._preview = null;
  }

  /** @param {boolean} replaced */
  _close(replaced) {
    window.removeEventListener("paste", this._onPaste, true);
    this._reset();
    this.hide();
    const resolve = this._resolve;
    this._resolve = this._target = this._send = null;
    resolve?.(replaced);
  }
}

// @ts-check
import { t } from "../i18n.js";
import { TableDialog } from "../UploadDialog.js";

/**
 * The GM's access dialog of a document (SPEC §5.5, Q12): who owns it, the level of every player
 * without one of their own, and the players' own levels. It reads the access over HTTP
 * (`host.docs.access`, `protocol/v3/doc-access.json`) and sends one `doc.access` with what
 * changed. The server answers `doc.upserted`, or an error that the table shows as it shows
 * others, and the dialog stays open for another try. The table offers it only to the GM, only
 * on a table with the capability `docs`, from a document's sheet and from the menu of a token
 * whose source is a document, and loads this module with the first opening.
 */

/** The levels of the store (§5.5): 0 none, 1 limited, 2 observer, 3 owner. */
const LEVELS = /** @type {const} */ ([0, 1, 2, 3]);
/** The choice of a player without a level of their own. */
const AS_DEFAULT = "";

/** @param {number} level */
function levelLabel(level) {
  return t(/** @type {"docAccess.level0" | "docAccess.level1" | "docAccess.level2" | "docAccess.level3"} */ (`docAccess.level${level}`));
}

/**
 * A `<select>` with these options.
 * @param {string} id
 * @param {{value: string, text: string}[]} options
 * @param {string} value
 */
function select(id, options, value) {
  const element = document.createElement("select");
  element.id = id;
  for (const option of options) {
    const item = document.createElement("option");
    item.value = option.value;
    item.textContent = option.text;
    element.append(item);
  }
  element.value = value;
  return element;
}

/**
 * The message for what changed between `before` and the dialog's choices, or null when nothing
 * did. Users whose own level went back to the default get 0, which removes their row.
 * @param {import("../types.js").DocAccess} before
 * @param {{owner: number | null, defaultAccess: number, users: Map<number, number | null>}} after
 * @returns {Record<string, unknown> | null}
 */
export function accessChange(before, after) {
  /** @type {Record<string, unknown>} */
  const change = { type: "doc.access", id: before.id };
  if (after.owner !== before.owner) change.owner = after.owner;
  if (after.defaultAccess !== before.default_access) change.default_access = after.defaultAccess;
  const own = new Map(before.users.map((user) => [user.user_id, user.level]));
  /** @type {Record<string, number>} */
  const users = {};
  for (const [userId, level] of after.users) {
    const was = own.get(userId) ?? null;
    if (level !== was) users[String(userId)] = level ?? 0;
  }
  if (Object.keys(users).length) change.users = users;
  return Object.keys(change).length > 2 ? change : null;
}

export class DocAccessDialog extends TableDialog {
  /**
   * @param {{root: HTMLElement, docs: {access: (id: string) => Promise<import("../types.js").DocAccess>},
   *   request: (message: Record<string, unknown>) => Promise<Record<string, any>>,
   *   notify: (message: string) => void}} options  `request`: the socket's, answered with
   *   `doc.upserted` or `error`; `notify`: the table's way of showing a refusal
   */
  constructor({ root, docs, request, notify }) {
    super(root, "table-access-dialog");
    this.docs = docs;
    this.request = request;
    this.notify = notify;
    this.okButton.textContent = t("docAccess.save");
    /** @type {import("../types.js").DocAccess | null} */
    this.access = null;
    /** The selects of the access shown. @type {{owner: HTMLSelectElement, defaultAccess: HTMLSelectElement, users: HTMLSelectElement[]} | null} */
    this.fields = null;
    /** Counts the openings: an answer for an earlier one changes nothing. */
    this._opening = 0;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      void this.save();
    });
  }

  /**
   * Read the document's access and show it.
   * @param {string} id
   * @param {string} name
   */
  async open(id, name) {
    const opening = ++this._opening;
    this.access = null;
    this.fields = null;
    this.title.textContent = t("docAccess.title", { name });
    this.body.replaceChildren();
    let access;
    try {
      access = await this.docs.access(id);
    } catch (error) {
      if (opening !== this._opening) return;
      this.notify(error instanceof Error && error.message ? error.message : t("docAccess.loadFailed"));
      return;
    }
    if (opening !== this._opening) return;
    this.access = access;
    this._render(access);
    this.okButton.disabled = false;
    this.show();
    this.body.querySelector("select")?.focus({ preventScroll: true });
  }

  /** @param {import("../types.js").DocAccess} access */
  _render(access) {
    const members = Array.isArray(access.members) ? access.members : [];
    const owner = select(
      `${this.id}-owner`,
      [{ value: "", text: t("docAccess.noOwner") }, ...members.map((member) => ({ value: String(member.user_id), text: member.name }))],
      access.owner == null ? "" : String(access.owner),
    );
    const defaultAccess = select(
      `${this.id}-default`,
      LEVELS.map((level) => ({ value: String(level), text: levelLabel(level) })),
      String(access.default_access),
    );
    const hint = document.createElement("p");
    hint.className = "table-access-dialog__hint";
    hint.id = `${this.id}-default-hint`;
    hint.textContent = t("docAccess.defaultHint");
    defaultAccess.setAttribute("aria-describedby", hint.id);
    const fields = document.createElement("div");
    fields.className = "table-access-dialog__field";
    fields.append(label(owner, t("docAccess.owner")), owner, label(defaultAccess, t("docAccess.default")), defaultAccess);
    this.body.append(fields, hint);
    this.fields = { owner, defaultAccess, users: [] };

    const players = members.filter((member) => member.role !== "gm");
    if (players.length) {
      const users = document.createElement("fieldset");
      users.className = "table-access-dialog__users";
      const legend = document.createElement("legend");
      legend.textContent = t("docAccess.players");
      const rows = document.createElement("div");
      rows.className = "table-access-dialog__field";
      const own = new Map((access.users ?? []).map((user) => [user.user_id, user.level]));
      for (const member of players) {
        const level = own.get(member.user_id);
        const choice = select(
          `${this.id}-user-${member.user_id}`,
          [{ value: AS_DEFAULT, text: t("docAccess.asDefault") }, ...LEVELS.slice(1).map((value) => ({ value: String(value), text: levelLabel(value) }))],
          level == null ? AS_DEFAULT : String(level),
        );
        choice.dataset.userId = String(member.user_id);
        this.fields.users.push(choice);
        rows.append(label(choice, member.name), choice);
      }
      users.append(legend, rows);
      this.body.append(users);
    }
  }

  /** The choices as they stand. */
  _choices() {
    const fields = /** @type {NonNullable<DocAccessDialog["fields"]>} */ (this.fields);
    const owner = fields.owner.value;
    const defaultAccess = Number(fields.defaultAccess.value);
    /** @type {Map<number, number | null>} */
    const users = new Map();
    for (const choice of fields.users) {
      users.set(Number(choice.dataset.userId), choice.value === AS_DEFAULT ? null : Number(choice.value));
    }
    return { owner: owner ? Number(owner) : null, defaultAccess, users };
  }

  /** Send what changed as one `doc.access`; close when the server took it. */
  async save() {
    const access = this.access;
    if (!access || !this.fields) return;
    const change = accessChange(access, this._choices());
    if (!change) {
      this.cancel();
      return;
    }
    const opening = this._opening;
    this.okButton.disabled = true;
    let reply;
    try {
      reply = await this.request(change);
    } catch {
      reply = { type: "error", message: t("docAccess.noAnswer") };
    }
    if (opening !== this._opening) return;
    this.okButton.disabled = false;
    if (reply?.type === "doc.upserted") {
      this.cancel();
      return;
    }
    this.notify(typeof reply?.message === "string" && reply.message ? reply.message : t("docAccess.noAnswer"));
  }

  cancel() {
    this._opening += 1;
    this.access = null;
    this.fields = null;
    this.hide();
  }
}

/**
 * @param {HTMLElement} control
 * @param {string} text
 */
function label(control, text) {
  const element = document.createElement("label");
  element.htmlFor = control.id;
  element.textContent = text;
  return element;
}

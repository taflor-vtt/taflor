// @ts-check
import { logDice, rollRank, rollSummary } from "./diceResult.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").DiceLogEntry} DiceLogEntry */
/** @typedef {DiceLogEntry} LogEntry */
/**
 * A page of the roll log (SPEC §8.5, `protocol/v3/roll-log.json`): entries newest first, and the
 * cursor of the next older page (null on the last one).
 * @typedef {{records: LogEntry[], cursor: string | null}} RollLogPage
 * @typedef {{page: (cursor?: string) => Promise<RollLogPage>}} RollLogSource  the host's roll
 *   log: without a cursor the newest page
 */

/** Pages a reconnect loads at most to close the gap to the rolls it already shows. */
const GAP_PAGES = 5;
/** The fields of a live `dice.rolled` its log entry keeps (`dice.LOG_ENTRY_FIELDS`), and `pet`. */
const ENTRY_FIELDS = /** @type {const} */ (["roll_id", "at", "roller", "actor", "color_user_id", "by_user_id", "header",
  "description", "roll_string", "modifier", "total", "classes", "summary", "dice", "ext", "pet"]);

/**
 * A private, read-only view of the server-authorized campaign roll history. It starts closed;
 * the HUD bar's dice log button opens it (`onChange` tells the HUD what to show). History pages
 * and live rolls share their `roll_id`, so a roll shows once; rows are ordered by `at`, newest
 * first.
 */
export class DiceLog {
  /** @param {{root: HTMLElement, rolls: RollLogSource,
   *   onChange?: (state: {available: boolean, open: boolean, unread: number}) => void,
   *   onDismiss?: () => void, onEscape?: () => void,
   *   roller?: (() => {element: HTMLElement, focus: () => void, refreshTarget: () => void}) | null,
   *   playerName?: (userId: number) => string | undefined}} options
   *   `rolls`: the host's roll log (`host.rolls`). `onDismiss`: its close button closed it (focus
   *   goes back); `onEscape`: Escape inside it closed it (focus goes to the table). `roller`
   *   builds the roll field at its bottom (DiceRoller), the first time it opens. `playerName`
   *   names a player of the table by user id, for the rolls players make as themselves */
  constructor({ root, rolls, onChange, onDismiss, onEscape, roller = null, playerName = () => undefined }) {
    this.rolls = rolls;
    this.playerName = playerName;
    this.onChange = onChange || (() => {});
    this.onDismiss = onDismiss || (() => {});
    this.onEscape = onEscape || this.onDismiss;
    this.makeRoller = roller;
    /** The roll field, built when the log first opens (the page's start stays as it was). */
    /** @type {{element: HTMLElement, focus: () => void, refreshTarget: () => void} | null} */
    this.roller = null;
    /** @type {Map<string, LogEntry>} */
    this.entries = new Map();
    /** @type {Map<string, HTMLElement>} */
    this.rows = new Map();
    /** Where each entry sorts: its `at`; one without goes on top live and to the bottom in a page. */
    /** @type {Map<string, number>} */
    this.times = new Map();
    /** The entries' keys, newest first, in the order of the list's rows. */
    /** @type {string[]} */
    this.order = [];
    /** The cursor of the next older page; null when there is none. */
    /** @type {string | null} */
    this.nextCursor = null;
    this.loaded = false;
    this.enabled = false;
    this.open = false;
    /** Live rolls that arrived while the log was closed. */
    this.unread = 0;
    this.loadingLatest = false;
    this.loadingOlder = false;
    this.refreshPending = false;
    /** @type {"latest" | "older" | null} */
    this.errorAction = null;
    this.generation = 0;

    this.element = document.createElement("section");
    this.element.className = "table-dice-log";
    // The HUD button's `aria-controls`.
    this.element.id = `table-dice-log-${Math.random().toString(36).slice(2)}`;
    this.element.setAttribute("aria-label", t("diceLog.title"));
    this.element.hidden = true;
    const header = document.createElement("div");
    header.className = "table-dice-log__header";
    const title = document.createElement("span");
    title.className = "table-dice-log__title";
    title.textContent = t("diceLog.title");
    this.close = document.createElement("button");
    this.close.type = "button";
    this.close.className = "table-dice-log__close";
    this.close.title = t("diceLog.close");
    this.close.setAttribute("aria-label", t("diceLog.close"));
    this.close.append(icon("cross"));
    header.append(title, this.close);
    this.body = document.createElement("div");
    this.body.className = "table-dice-log__body";
    this.status = document.createElement("p");
    this.status.className = "table-dice-log__status";
    this.list = document.createElement("ol");
    this.list.className = "table-dice-log__list";
    this.older = document.createElement("button");
    this.older.type = "button";
    this.older.className = "table-dice-log__older";
    this.older.textContent = t("diceLog.older");
    this.older.hidden = true;
    this.retry = document.createElement("button");
    this.retry.type = "button";
    this.retry.className = "table-dice-log__older";
    this.retry.textContent = t("diceLog.retry");
    this.retry.hidden = true;
    this.body.append(this.status, this.list, this.older, this.retry);
    this.element.append(header, this.body);
    // Outside the panel, so new rolls are announced while it is closed too.
    this.announcement = document.createElement("p");
    this.announcement.className = "table-dice-log__announce";
    this.announcement.setAttribute("aria-live", "polite");
    root.append(this.element, this.announcement);
    this.close.addEventListener("click", () => {
      this.setOpen(false);
      this.onDismiss();
    });
    // Escape anywhere in the panel, the roll field included, closes it.
    this.element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation();
      this.setOpen(false);
      this.onEscape();
    });
    this.older.addEventListener("click", () => this.loadOlder());
    this.retry.addEventListener("click", () => {
      if (this.errorAction === "older") void this.loadOlder();
      else void this.loadLatest();
    });
  }

  /** @param {boolean} open */
  setOpen(open) {
    this.open = open;
    if (open) this.unread = 0;
    if (open && this.enabled && this.makeRoller && !this.roller) {
      this.roller = this.makeRoller();
      this.element.append(this.roller.element);
    }
    if (open) this.roller?.refreshTarget();
    this.element.hidden = !(this.enabled && open);
    this._changed();
  }

  /** Whether the log has a roll field (the host switched it on). */
  get hasRoller() {
    return !!this.makeRoller;
  }

  /** Open the log with the cursor in its roll field (the key `T`). Whether there is one to open. */
  openRoller() {
    if (!this.enabled || !this.makeRoller) return false;
    this.setOpen(true);
    this.roller?.focus();
    return true;
  }

  /** The selection changed: the roll field says anew for whom it rolls. */
  refreshTarget() {
    if (this.open) this.roller?.refreshTarget();
  }

  toggle() {
    this.setOpen(!this.open);
  }

  /** Called on each socket state (connect and reconnect), not on table changes: a reconnect
   * fills the gap without discarding older pages.
   * @param {boolean} enabled */
  setEnabled(enabled) {
    if (!enabled) {
      this.enabled = false;
      this.element.hidden = true;
      this.generation++;
      this._clear();
      this.nextCursor = null;
      this.loaded = false;
      this.errorAction = null;
      this.unread = 0;
      this.announcement.textContent = "";
      this._renderStatus();
      this._changed();
      return;
    }
    this.enabled = true;
    this.element.hidden = !this.open;
    this._changed();
    void this.loadLatest();
  }

  /**
   * A live roll: its log entry is the one the history serves (same `roll_id`), so it needs no
   * refetch and shows once.
   * @param {DiceRoll} roll
   */
  addLive(roll) {
    const key = this._key(roll.roll_id);
    if (!this.enabled || !key) return;
    const newRoll = !this.entries.has(key);
    /** @type {Record<string, any>} */
    const fields = {};
    for (const field of ENTRY_FIELDS) if (field in roll) fields[field] = /** @type {any} */ (roll)[field];
    this._merge([/** @type {LogEntry} */ (fields)], true);
    if (!newRoll) return;
    const entry = /** @type {LogEntry} */ (this.entries.get(key));
    this.announcement.textContent = `${this._roller(entry)}: ${this._label(entry)} ${roll.total ?? ""}`.trimEnd();
    if (!this.open) {
      this.unread++;
      this._changed();
    }
  }

  _changed() {
    this.onChange({ available: this.enabled, open: this.enabled && this.open, unread: this.unread });
  }

  /**
   * An entry's key: its `roll_id`, any text (v2 sends a hex id); "" for none.
   * @param {unknown} id
   */
  _key(id) {
    return (typeof id === "string" || typeof id === "number") && String(id) ? String(id) : "";
  }

  /**
   * Who rolled, as the row says it: the token or character rolled for (`roller`), else the player
   * who rolled as themselves, else "GM". A roll as oneself has no source and the roller's own
   * colour (`color_user_id` is `by_user_id`). A roll for a token hidden from this reader comes
   * without `roller` and colour, so it stays "GM" and doesn't name the player behind it. The GM's
   * own rolls aren't a player's: "GM" too.
   * @param {LogEntry | undefined} entry
   */
  _roller(entry) {
    if (entry?.roller) return entry.roller;
    const own = entry != null && entry.actor == null && entry.by_user_id != null && entry.color_user_id === entry.by_user_id;
    return (own && this.playerName(/** @type {number} */ (entry.by_user_id))) || t("diceLog.gm");
  }

  /** @param {LogEntry} entry */
  _label(entry) {
    return entry.header || entry.pet || t("diceLog.roll");
  }

  /**
   * Add or update rows; only the rows of these rolls are touched. An entry goes in by its `at`,
   * newest first: a live one above the rows of the same time, one of a history page below them.
   * @param {LogEntry[]} rolls
   * @param {boolean} [live]
   */
  _merge(rolls, live = false) {
    for (const roll of rolls) {
      const key = this._key(roll?.roll_id);
      if (!key) continue;
      const entry = { ...this.entries.get(key), ...roll };
      this.entries.set(key, entry);
      const row = this._row(entry);
      const old = this.rows.get(key);
      this.rows.set(key, row);
      if (old) {
        old.replaceWith(row);
        continue;
      }
      const time = Number.isFinite(entry.at) ? Number(entry.at) : live ? Infinity : -Infinity;
      this.times.set(key, time);
      const index = this._position(time, live);
      this.order.splice(index, 0, key);
      const next = this.rows.get(this.order[index + 1]);
      this.list.insertBefore(row, next || null);
    }
    this._renderStatus();
  }

  /**
   * Where an entry of `time` goes in the newest-first order (a binary search): above the rows of
   * the same time when `above`, else below them.
   * @param {number} time
   * @param {boolean} above
   */
  _position(time, above) {
    let low = 0;
    let high = this.order.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      const other = /** @type {number} */ (this.times.get(this.order[middle]));
      if (above ? other > time : other >= time) low = middle + 1;
      else high = middle;
    }
    return low;
  }

  _clear() {
    this.entries.clear();
    this.rows.clear();
    this.times.clear();
    this.order = [];
    this.list.replaceChildren();
  }

  /**
   * Remove the rows of `time` and older, keeping the newer (live) ones.
   * @param {number} time
   */
  _dropUpTo(time) {
    const index = this._position(time, true);
    for (const key of this.order.splice(index)) {
      this.rows.get(key)?.remove();
      this.rows.delete(key);
      this.entries.delete(key);
      this.times.delete(key);
    }
  }

  /**
   * The newest page. After a reconnect it pages back until it meets the rolls shown before
   * (at most `GAP_PAGES`); a longer gap drops those, so "older" continues without a hole.
   */
  async loadLatest() {
    if (!this.enabled) return;
    if (this.loadingLatest) {
      this.refreshPending = true;
      return;
    }
    this.loadingLatest = true;
    let generation = this.generation;
    // The newest roll shown before this load: the new pages have to reach its time (or the roll).
    const knownKey = this.loaded && this.order.length ? this.order[0] : null;
    const known = knownKey === null ? null : /** @type {number} */ (this.times.get(knownKey));
    const reaches = (/** @type {LogEntry[]} */ rolls) =>
      known === null || rolls.some((roll) => this._key(roll?.roll_id) === knownKey || (Number.isFinite(roll?.at) && roll.at <= known));
    this._renderStatus();
    try {
      let page = readPage(await this.rolls.page());
      const rolls = [...page.records];
      for (let pages = 1; !reaches(rolls) && page.cursor !== null && pages < GAP_PAGES; pages++) {
        if (generation !== this.generation || !this.enabled) return;
        page = readPage(await this.rolls.page(page.cursor));
        rolls.push(...page.records);
      }
      if (generation !== this.generation || !this.enabled) return;
      if (!reaches(rolls) && page.cursor !== null) {
        // A loadOlder still in flight pages below the dropped rows: its answer is stale.
        generation = ++this.generation;
        this._dropUpTo(/** @type {number} */ (known));
        this.nextCursor = page.cursor;
      } else if (!this.loaded || known === null) {
        // First load, or a log that was empty before: "older" starts below this page.
        this.nextCursor = page.cursor;
      }
      this._merge(rolls);
      this.loaded = true;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "latest";
    } finally {
      this.loadingLatest = false;
      if (generation === this.generation) this._renderStatus();
      if (this.refreshPending && this.enabled) {
        this.refreshPending = false;
        void this.loadLatest();
      }
    }
  }

  async loadOlder() {
    if (!this.enabled || !this.loaded || this.nextCursor === null || this.loadingOlder) return;
    this.loadingOlder = true;
    const generation = this.generation;
    const cursor = this.nextCursor;
    this._renderStatus();
    try {
      const page = readPage(await this.rolls.page(cursor));
      if (generation !== this.generation || !this.enabled) return;
      this._merge(page.records);
      this.nextCursor = page.cursor;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "older";
    } finally {
      this.loadingOlder = false;
      if (generation === this.generation) this._renderStatus();
    }
  }

  _renderStatus() {
    const empty = !this.order.length;
    this.status.textContent = this.errorAction ? t("diceLog.loadError")
      : empty ? (this.loadingLatest ? t("diceLog.loading") : t("diceLog.empty")) : "";
    this.status.hidden = !this.status.textContent;
    this.retry.hidden = !this.errorAction;
    this.older.hidden = this.nextCursor === null;
    this.older.disabled = this.loadingOlder;
    this.older.textContent = this.loadingOlder ? t("diceLog.loading") : t("diceLog.older");
  }

  /** @param {LogEntry} entry */
  _row(entry) {
    const row = document.createElement("li");
    row.className = "table-dice-log__row";
    if (entry.color_user_id != null) row.style.setProperty("--roll-color", userColor(entry.color_user_id));
    const head = document.createElement("div");
    head.className = "table-dice-log__head";
    const roller = document.createElement("strong");
    roller.textContent = this._roller(entry);
    const time = document.createElement("time");
    const date = new Date(entry.at);
    if (!Number.isNaN(date.getTime())) {
      time.dateTime = date.toISOString();
      time.textContent = date.toLocaleString(document.documentElement.lang || undefined, {
        day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
      });
    }
    head.append(roller, time);
    const label = document.createElement("div");
    label.className = "table-dice-log__label";
    label.textContent = this._label(entry);
    const detail = document.createElement("div");
    detail.className = "table-dice-log__detail";
    // One number per die, an exploded one summed as on the character page. Its throws are the
    // tooltip and, for screen readers, hidden text after the number; a d6's sum alone tells them.
    const dice = logDice(entry);
    if (entry.roll_string) detail.append(dice.length ? `${entry.roll_string} · ` : entry.roll_string);
    dice.forEach((die, index) => {
      const value = document.createElement("span");
      value.className = `table-dice-log__die is-${die.kind}`;
      value.textContent = die.text;
      if (die.chain) {
        value.title = die.chain;
        const throws = document.createElement("span");
        throws.className = "table-dice-log__throws";
        throws.textContent = ` (${die.chain})`;
        value.append(throws);
      }
      detail.append(...(index ? [", ", value] : [value]));
    });
    const total = document.createElement("strong");
    total.className = "table-dice-log__total";
    total.textContent = entry.total == null ? "" : String(entry.total);
    // How the roll counts, as on the tray's card: the system's classes.
    const rank = rollRank(entry);
    row.classList.add(`is-${rank}`);
    total.classList.add(`is-${rank}`);
    if (rank === "crit" || rank === "megacrit") {
      const tag = document.createElement("span");
      tag.className = "table-dice-log__tag";
      tag.textContent = t(`dice.${rank}`);
      head.append(tag);
    }
    row.append(head, label, detail, total);
    // The system's line about the roll (dice.summary), plain text under the total.
    const summary = rollSummary(entry);
    if (summary) {
      const line = document.createElement("div");
      line.className = "table-dice-log__summary";
      line.textContent = summary;
      row.append(line);
    }
    if (entry.description) {
      const description = document.createElement("small");
      description.textContent = entry.description;
      row.append(description);
    }
    return row;
  }
}

/**
 * A roll log page as sent (`{records, cursor}`); throws for anything else, which the log shows
 * as a load error.
 * @param {any} page
 * @returns {RollLogPage}
 */
function readPage(page) {
  if (!page || !Array.isArray(page.records)) throw new Error("not a roll log page");
  const cursor = typeof page.cursor === "string" && page.cursor ? page.cursor : null;
  return { records: page.records, cursor };
}

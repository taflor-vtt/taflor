// @ts-check
import { Emitter } from "../Emitter.js";
import { t } from "../i18n.js";
import { isSecret, shown, veilOf } from "./veil.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").SyncEvents} SyncEvents */
/** @typedef {import("../types.js").Sync} Sync */

/** A preview shows a master plot's table, which has no players (SPEC §6.4), when the page says nothing else. */
const MASTER_CAPABILITIES = Object.freeze(["core"]);

/**
 * The server of a table preview: the snapshot the page was rendered with, and nothing else. It
 * answers `connect` with the state once and takes no change: every mutating call does nothing
 * (the access object keeps the client from making them; a call that slips through is refused).
 * The one thing it asks the real server is a token's whole image, when its portrait opens.
 *
 * It decides what of the game master's content is on the table (`veil.js`). Without spoilers,
 * the default, the client gets a silhouette for every hidden or fogged object and a sealed pin
 * for GM info, so no part of it can show or read out what they are. `setSpoilers` swaps them for
 * the real objects and back.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class PreviewSync extends Emitter {
  /**
   * @param {{table: import("../types.js").TableInfo, me: import("../types.js").Me,
   *   objects: ObjectData[], props?: import("../types.js").PropDef[],
   *   looks?: import("../types.js").TableLooks, savedViews?: import("../types.js").SavedView[],
   *   portrait?: (tokenId: string) => Promise<string | null>, capabilities?: readonly string[]}} options
   *   the snapshot (`taflor_server.preview.preview_config`); `portrait`: reads a token's whole
   *   image from the server (`clientHost.portraitReader`); `capabilities`: the table's, without `players` as a master plot's table
   */
  constructor({ table, me, objects, props = [], looks = { gm: "classic", frames: {} }, savedViews = [], portrait = async () => null, capabilities = MASTER_CAPABILITIES }) {
    super();
    this.capabilities = [...capabilities];
    this.table = table;
    this.me = me;
    this.objects = objects;
    this.props = props;
    this.looks = looks;
    this.savedViews = savedViews;
    this.portrait = portrait;
    /** Whether the game master's content is on the table as it is. */
    this.spoilers = false;
    /** The token whose portrait was asked for last. @type {string | null} */
    this.portraitOf = null;
  }

  /** How many objects are the game master's alone: what the spoiler switch is about. */
  get secretCount() {
    return this.objects.filter(isSecret).length;
  }

  /**
   * Whether the portrait asked for last is a secret token's: an open portrait that has to close
   * when the spoilers go off.
   */
  get showsSecretPortrait() {
    const token = this.objects.find((object) => object.id === this.portraitOf);
    return !!token && isSecret(token);
  }

  connect() {
    this.emit("status", "offline");
    // Like a server: the answer comes after the caller is done.
    setTimeout(() => {
      this.emit("message", {
        type: "state",
        server_time: Date.now(),
        me: this.me,
        capabilities: [...this.capabilities],
        table: this.table,
        objects: shown(this.objects, this.spoilers),
        showcase: null,
        combat: null,
        props: Object.fromEntries(this.props.map((def) => [def.identifier, structuredClone(def)])),
        looks: structuredClone(this.looks),
        saved_views: structuredClone(this.savedViews),
      });
    }, 0);
  }

  /**
   * Put the game master's content on the table as it is, or as silhouettes again. The client
   * gets one upsert per secret object; nothing else on the table changes.
   * @param {boolean} spoilers
   */
  setSpoilers(spoilers) {
    if (spoilers === this.spoilers) return;
    this.spoilers = spoilers;
    for (const object of this.objects) {
      if (!isSecret(object)) continue;
      this.emit("message", { type: "object.upserted", object: spoilers ? structuredClone(object) : veilOf(object) });
    }
  }

  /**
   * The whole image of a token. Without spoilers a hidden token has none: its silhouette is no
   * token, and the client would not ask.
   * @param {string} tokenId
   * @returns {Promise<string | null>}
   */
  async fetchPortrait(tokenId) {
    const token = this.objects.find((object) => object.id === tokenId);
    if (!token || (isSecret(token) && !this.spoilers)) return null;
    this.portraitOf = tokenId;
    return this.portrait(tokenId);
  }

  // ---- Everything else: a preview changes nothing and has nothing more to read ----

  /** @returns {Promise<never>} */
  _refuse() {
    return Promise.reject(new Error(t("readOnly.refused")));
  }

  update() {}

  preview() {}

  async create() {
    return null;
  }

  delete() {}

  /** @returns {Promise<string[]>} */
  async duplicate() {
    return [];
  }

  /** @returns {Promise<string[]>} */
  async convert() {
    return [];
  }

  upload() {
    return this._refuse();
  }

  /** @returns {Promise<import("../types.js").TokenSource[]>} */
  async fetchSources() {
    return [];
  }

  /** @returns {Promise<import("../types.js").PropDef[]>} */
  async fetchProps() {
    return [];
  }

  ping() {}

  ruler() {}

  rulerClear() {}

  cursor() {}

  cursorLeave() {}

  pullView() {
    return false;
  }

  updateTable() {}

  setSavedViews() {}

  setCloth() {
    return this._refuse();
  }

  showcase() {}

  combat() {}

  fogReset() {}

  removeBattlemap() {}
}

// @ts-check
import { readDiceConfig } from "./diceRolls.js";
import { readHints } from "./hints.js";
import { fetchJson } from "./http.js";
import { t } from "./i18n.js";
import { isLibraryEntry, keptInfo, readLibraries } from "./library.js";

/**
 * The ClientHost (SPEC §3.5): what the page's host offers the table, built from the page config
 * (`#table-config`, `page-config/v1.json` in `@taflor/protocol`). Every provider is optional; a
 * missing one hides its feature.
 *
 * The page config carries URLs and initial values; this module turns them into providers with
 * methods (`tokens.list`, `library.browse`, `files.upload`, `prefs.save`, ...). It is the only
 * module that reads the host's URLs: the table, its panels and `SyncClient` (which keeps the
 * socket) never see one. An offline table (the sandbox, the demo, the dev harness, a preview) gets
 * a matching host from `offlineClientHost`, whose providers are its sync's.
 */

/** @typedef {import("./types.js").TableConfig} TableConfig */
/** @typedef {import("./types.js").ClientHost} ClientHost */
/** @typedef {import("./types.js").ClientIdentity} ClientIdentity */
/** @typedef {import("./types.js").PrefsProvider} PrefsProvider */
/** @typedef {import("./types.js").DicePrefsProvider} DicePrefsProvider */
/** @typedef {import("./types.js").TablePreferences} TablePreferences */
/** @typedef {import("./types.js").DicePreferences} DicePreferences */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").PluginLockEntry} PluginLockEntry */
/** @typedef {import("./types.js").ConfigMe["role"]} Role */

/**
 * @param {unknown} value
 * @returns {value is Record<string, any>}
 */
function isObject(value) {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/**
 * @param {unknown} value
 * @returns {string | null}
 */
function text(value) {
  return typeof value === "string" && value ? value : null;
}

/**
 * @param {unknown} value
 * @returns {any[]}
 */
function list(value) {
  return Array.isArray(value) ? value : [];
}

/** A plugin id or a short name, as `common/v1.json` has them. */
const NAME = /^[a-z0-9][a-z0-9-]{0,31}$/;

/**
 * `host.docs.creatable`: the subtypes the user may create, the malformed ones left out.
 * @param {unknown} value
 * @returns {import("./types.js").CreatableType[]}
 */
function creatableTypes(value) {
  return list(value).flatMap((item) => {
    if (!isObject(item)) return [];
    const { system, type, subtype, title } = item;
    if (![system, type, subtype].every((name) => typeof name === "string" && NAME.test(name))) return [];
    /** @type {Record<string, string>} */
    const titles = {};
    if (isObject(title)) for (const [lang, label] of Object.entries(title)) if (typeof label === "string" && label) titles[lang] = label;
    return [{ system: String(system), type: String(type), subtype: String(subtype), title: titles }];
  });
}

/**
 * The four keys of `host.sheets` (SPEC §7.14): the alias of the host's own sheets, for its
 * sources of any provider but `docs`, with the kinds each key opens and what it is opened for: a
 * character's sheet (player characters and NPCs, also under the picker's name "npc") by its
 * source, so every token of the character shows the same page, the panels of foes (also "plot_foe"
 * and "world_foe"), companions and vehicles by the token, each token with its own health. A host
 * that lists its sheets by provider and kind (`host.sheets.kinds`) needs none of them.
 */
export const SHEET_ALIAS = Object.freeze({
  character: Object.freeze({ kinds: Object.freeze(["character", "npc"]), by: /** @type {const} */ ("source") }),
  foe: Object.freeze({ kinds: Object.freeze(["foe", "plot_foe", "world_foe"]), by: /** @type {const} */ ("token") }),
  pet: Object.freeze({ kinds: Object.freeze(["pet"]), by: /** @type {const} */ ("token") }),
  vehicle: Object.freeze({ kinds: Object.freeze(["vehicle"]), by: /** @type {const} */ ("token") }),
});

/**
 * The host's sheets by provider and kind (`host.sheets.kinds`), the well-formed ones, none for
 * the provider `docs`.
 * @param {unknown} value
 * @returns {import("./types.js").HostSheetKind[]}
 */
function sheetKinds(value) {
  return list(value).flatMap((entry) => {
    if (!isObject(entry)) return [];
    const provider = text(entry.provider);
    const kind = text(entry.kind);
    const url = text(entry.url);
    // Documents open only in their plugin's sandboxed frame, never in a host's page.
    if (!provider || provider === "docs" || !kind || !url?.includes("{id}") || (entry.by !== "source" && entry.by !== "token")) return [];
    return [{ provider, kind, url, by: entry.by }];
  });
}

/** The roles a page config may name; anything else reads as a viewer's. */
const ROLES = new Set(["gm", "player", "viewer", "preview", "denied"]);

/**
 * Requests to the host's endpoints: JSON in and out, the CSRF token on every write, and nothing
 * written while the table is read-only for the user (a viewer, a locked table).
 * @param {string} csrfToken
 * @param {() => boolean} readOnly
 */
function requests(csrfToken, readOnly) {
  return {
    /** @param {string} url */
    get: (url) => fetchJson(url),
    /**
     * @param {string} url
     * @param {Record<string, unknown>} body  sent as JSON
     */
    postJson(url, body) {
      if (readOnly()) return Promise.reject(new Error(t("readOnly.refused")));
      return fetchJson(url, {
        method: "POST",
        body: JSON.stringify(body),
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      });
    },
    /**
     * @param {string} url
     * @param {FormData} body
     */
    postForm(url, body) {
      if (readOnly()) return Promise.reject(new Error(t("readOnly.refused")));
      return fetchJson(url, { method: "POST", body, headers: { "X-CSRFToken": csrfToken } });
    },
  };
}

/**
 * A preference endpoint (GET the stored ones, POST a partial change and get them all back). The
 * table's own preferences may be read while read-only: they are the user's, not the table's.
 * @param {{url: string, csrfToken: string, initial: any}} options
 * @returns {{initial: any, load: () => Promise<any>, save: (change: Record<string, unknown>) => Promise<any>}}
 */
export function prefsEndpoint({ url, csrfToken, initial }) {
  const http = requests(csrfToken, () => false);
  return { initial, load: () => http.get(url), save: (change) => http.postJson(url, change) };
}

/**
 * The whole image of a token the user sees (`{id}` in the URL is the token's id), or null.
 * @param {string | null} url
 * @returns {(tokenId: string) => Promise<string | null>}
 */
export function portraitReader(url) {
  return async (tokenId) => {
    if (!url) return null;
    const json = await fetchJson(url.replace("{id}", encodeURIComponent(tokenId)));
    return typeof json?.image_url === "string" ? json.image_url : null;
  };
}

/**
 * The ClientHost of a page config. A page without a table (a denied user's) has only `identity`:
 * no prefs to save, no files to upload.
 * @param {Partial<TableConfig>} config
 * @param {{readOnly?: () => boolean}} [options]  `readOnly`: whether the table is read-only for
 *   the user now (`SyncClient.readOnly`); the providers then write nothing
 * @returns {ClientHost}
 */
export function readClientHost(config, { readOnly = () => false } = {}) {
  /** @type {Record<string, any>} */
  const identity = isObject(config.identity) ? config.identity : {};
  /** @type {Record<string, any>} */
  const me = isObject(identity.me) ? identity.me : {};
  /** @type {Record<string, any>} */
  const host = isObject(config.host) ? config.host : {};
  const csrfToken = typeof config.csrf_token === "string" ? config.csrf_token : "";
  const http = requests(csrfToken, readOnly);
  const role = /** @type {Role} */ (ROLES.has(me.role) ? me.role : "viewer");
  /** @type {ClientHost} */
  const clientHost = {
    identity: {
      me: { userId: typeof me.userId === "number" ? me.userId : null, role, name: typeof me.name === "string" ? me.name : "", locked: me.locked === true },
      members: list(identity.members).filter((member) => isObject(member) && typeof member.userId === "number"),
      gmIds: list(identity.gmIds).filter((id) => typeof id === "number"),
      myActors: list(identity.myActors).filter((actor) => isObject(actor) && actor.id != null),
      loginUrl: text(identity.loginUrl),
      backUrl: text(identity.backUrl),
      backLabel: typeof identity.backLabel === "string" ? identity.backLabel : "",
    },
    prefs: null,
    files: null,
    theme: { skin: isObject(host.theme) && typeof host.theme.skin === "string" ? host.theme.skin : "" },
    i18n: { lang: isObject(host.i18n) ? text(host.i18n.lang) || "en" : "en" },
    capabilities: new Set(),
  };
  if (isObject(host.tokens) && text(host.tokens.sourcesUrl)) {
    const sourcesUrl = host.tokens.sourcesUrl;
    clientHost.tokens = {
      async list(where = {}) {
        const query = sourcesQuery(where);
        const json = await http.get(query ? `${sourcesUrl}?${query}` : sourcesUrl);
        return {
          kinds: Array.isArray(json?.kinds) ? json.kinds.filter(isSourceKind) : [],
          sources: Array.isArray(json?.sources) ? json.sources : [],
        };
      },
      portrait: portraitReader(text(host.tokens.portraitUrl)),
    };
  }
  if (isObject(host.library) && text(host.library.url) && list(host.library.providers).length) {
    const base = String(host.library.url);
    /**
     * A library's URL: its browse URL, or one of its actions (`add`, `keep`).
     * @param {string} library  the library's `id`
     * @param {string} [action]
     */
    const libraryUrl = (library, action) => {
      const url = base.replace("{provider}", encodeURIComponent(library));
      return action ? `${url}${action}/` : url;
    };
    clientHost.library = {
      providers: readLibraries(host.library.providers),
      async browse(library, { q = "", path = "" } = {}) {
        const answer = await http.get(`${libraryUrl(library)}?${new URLSearchParams({ q, path })}`);
        return Array.isArray(answer?.entries) ? answer.entries.filter(isLibraryEntry) : [];
      },
      async add(library, { entry, x, y, q = "", path = "", hidden = false, count }) {
        /** @type {Record<string, unknown>} */
        const body = { entry, x: Math.round(x), y: Math.round(y), q, path, hidden };
        // How many of an entry with a count the GM places; the entry's own count without it.
        if (Number.isInteger(count)) body.count = count;
        const answer = await http.postJson(libraryUrl(library, "add"), body);
        return Array.isArray(answer?.objects) ? answer.objects : [];
      },
      async keep(library, { object, kind, name }) {
        const answer = await http.postJson(libraryUrl(library, "keep"), { object, kind, name });
        // A host that answers without the object (`{}`, `null`) kept nothing the table shows.
        const shape = answer?.object;
        return {
          object: shape && typeof shape === "object" && !Array.isArray(shape) ? shape : null,
          kept: keptInfo(answer?.kept),
        };
      },
    };
  }
  if (isObject(host.sheets)) {
    /** @type {Record<string, any>} */
    const sheets = host.sheets;
    /** @type {Record<string, string | null>} */
    const pages = { character: text(sheets.character), foe: text(sheets.foe), pet: text(sheets.pet), vehicle: text(sheets.vehicle) };
    const kinds = sheetKinds(sheets.kinds);
    if (pages.character || kinds.length) {
      clientHost.sheets = {
        has: (kind) => !!pages[kind],
        page: (kind, id) => pages[kind]?.replace("{id}", String(id)) || null,
        origins: list(sheets.origins).filter((origin) => typeof origin === "string"),
        v1: sheets.v1 === true,
        kinds,
      };
    }
  }
  if (isObject(host.docs)) {
    const accessUrl = text(host.docs.accessUrl)?.includes("{id}") ? String(host.docs.accessUrl) : null;
    clientHost.docs = {
      creatable: creatableTypes(host.docs.creatable),
      // The "Characters" drawer (since 1.4.0): the host switches it on, for the game's system.
      ...(host.docs.characters === true && NAME.test(text(host.docs.system) ?? "") ? { characters: true, system: String(host.docs.system) } : {}),
      ...(accessUrl ? { access: (id) => http.get(accessUrl.replace("{id}", encodeURIComponent(id))) } : {}),
    };
  }
  if (isObject(host.rolls) && text(host.rolls.url)) {
    const url = String(host.rolls.url);
    clientHost.rolls = {
      page(cursor) {
        if (!cursor) return http.get(url);
        const next = new URL(url, globalThis.location?.href || "http://localhost/");
        next.searchParams.set("cursor", cursor);
        return http.get(next.toString());
      },
    };
  }
  const dice = readDiceConfig(host.dice);
  if (dice) clientHost.dice = dice;
  if (isObject(host.props) && text(host.props.url)) {
    const url = String(host.props.url);
    clientHost.props = {
      async list() {
        const json = await http.get(url);
        return Array.isArray(json?.props) ? json.props : [];
      },
    };
  }
  const manageUrl = isObject(host.manage) ? text(host.manage.url) : null;
  if (manageUrl) clientHost.manage = { url: manageUrl };
  if (isObject(host.hints)) clientHost.hints = readHints(host.hints);
  if (isObject(host.prefs) && text(host.prefs.url)) {
    const dice = isObject(host.prefs.dice) && text(host.prefs.dice.url) ? host.prefs.dice : null;
    clientHost.prefs = {
      ...prefsEndpoint({ url: host.prefs.url, csrfToken, initial: isObject(host.prefs.initial) ? host.prefs.initial : null }),
      dice: dice ? prefsEndpoint({ url: dice.url, csrfToken, initial: isObject(dice.initial) ? dice.initial : null }) : null,
    };
  }
  if (isObject(host.files) && text(host.files.uploadUrl)) {
    const uploadUrl = String(host.files.uploadUrl);
    const clothUrl = text(host.files.clothUrl);
    const replaceUrl = text(host.files.replaceUrl);
    const maxUploadMb = host.files.maxUploadMb;
    clientHost.files = {
      maxUploadMb: typeof maxUploadMb === "number" && maxUploadMb > 0 ? maxUploadMb : 50,
      async upload(file, x, y, { name = "", keep = null, hidden = false } = {}) {
        const body = new FormData();
        body.append("file", file);
        body.append("x", String(Math.round(x)));
        body.append("y", String(Math.round(y)));
        if (name.trim()) body.append("name", name.trim());
        if (hidden) body.append("hidden", "true");
        if (keep) {
          body.append("keep_library", keep.library);
          body.append("keep_as", keep.kind);
        }
        const answer = /** @type {ObjectData & {notice?: unknown, kept?: unknown}} */ (await http.postForm(uploadUrl, body));
        const { notice, kept, ...object } = answer;
        return {
          object,
          ...(typeof notice === "string" && notice ? { notice } : {}),
          ...(kept && typeof kept === "object" ? { kept } : {}),
        };
      },
      ...(replaceUrl
        ? {
            /** @param {string} id @param {File} file */
            replace(id, file) {
              const body = new FormData();
              body.append("file", file);
              return http.postForm(replaceUrl.replace("{id}", encodeURIComponent(id)), body);
            },
          }
        : {}),
      ...(clothUrl
        ? {
            /** @param {File | null} file */
            setCloth(file) {
              const body = new FormData();
              if (file) body.append("file", file);
              else body.append("clear", "1");
              return http.postForm(clothUrl, body);
            },
          }
        : {}),
    };
  }
  return clientHost;
}

/**
 * Put the table's capabilities (`state.capabilities`, SPEC §6.4) into the host's live set: the
 * table calls it with every state, so whoever holds `host.capabilities` sees the current ones.
 * @param {ClientHost} host
 * @param {unknown} capabilities
 */
export function takeCapabilities(host, capabilities) {
  host.capabilities.clear();
  for (const name of list(capabilities)) if (typeof name === "string") host.capabilities.add(name);
}

/**
 * The enabled plugin lock of a page config (SPEC §10.6), as `state.plugins` carries it.
 * @param {Partial<TableConfig>} config
 * @returns {PluginLockEntry[]}
 */
export function readPlugins(config) {
  return list(config.plugins).filter((entry) => isObject(entry) && typeof entry.id === "string");
}

/**
 * The parts of an offline sync the host is made of: what `OfflineSync` (and the sandbox's and the
 * preview's) answer instead of a server.
 * @typedef {Object} OfflineProviders
 * @property {{user_id: number | null, role?: string}} me
 * @property {() => Promise<import("./types.js").TokenSource[]>} [fetchSources]
 * @property {(tokenId: string) => Promise<string | null>} [fetchPortrait]
 * @property {() => Promise<import("./types.js").PropDef[]>} [fetchProps]
 * @property {(file: File, x: number, y: number, options?: import("./types.js").UploadOptions) => Promise<{object: ObjectData, notice?: string}>} [upload]
 * @property {(file: File | null) => Promise<import("./types.js").TableInfo>} [setCloth]
 */

/**
 * The ClientHost of a table without a server: its providers are the offline sync's, its
 * preferences apply to the page and are stored nowhere unless `prefs` names an endpoint (the dev
 * harness reads them from a static file). An offline table has no library and no sheets, and a
 * roll log and the dice log's roll field only where `rolls` and `dice` give them (the dev
 * harness: a log of this page's rolls).
 * @param {OfflineProviders} sync
 * @param {{members?: {userId: number, name: string}[], gmIds?: number[], role?: Role, locked?: boolean,
 *   loginUrl?: string | null, backUrl?: string | null, maxUploadMb?: number, skin?: string,
 *   prefs?: TablePreferences | null | {url: string, csrfToken: string, initial: TablePreferences | null},
 *   dicePrefs?: DicePreferences | null | {url: string, csrfToken: string, initial: DicePreferences | null},
 *   rolls?: import("./types.js").RollsProvider, dice?: Record<string, any>}} [options]
 *   `members`: the players to name (pings, markers); `role`: overrides the sync's (a denied page);
 *   `prefs` (and `dicePrefs`, which needs it): the initial values, or an endpoint; left out, the
 *   table has no Appearance (no Dice) settings; `skin`: a `skins` entry, `<plugin>:<name>`, as a
 *   table page's `host.theme.skin` (left out or empty: the core's look)
 * @returns {ClientHost}
 */
export function offlineClientHost(sync, options = {}) {
  const { members = [], gmIds = [], locked = false, loginUrl = null, backUrl = null, maxUploadMb } = options;
  const role = /** @type {Role} */ (options.role || sync.me.role || "player");
  /**
   * @param {any} prefs
   * @returns {any}
   */
  const preferences = (prefs) => (isObject(prefs) && "url" in prefs ? prefsEndpoint(/** @type {any} */ (prefs)) : { initial: prefs ?? null });
  /** @type {ClientHost} */
  const clientHost = {
    identity: {
      me: { userId: sync.me.user_id, role, name: "", locked },
      members: members.map((member) => ({ role: "player", ...member })),
      gmIds,
      myActors: [],
      loginUrl,
      backUrl,
      backLabel: "",
    },
    prefs:
      options.prefs === undefined
        ? null
        : { ...preferences(options.prefs), dice: options.dicePrefs === undefined ? null : preferences(options.dicePrefs) },
    files: null,
    theme: { skin: typeof options.skin === "string" ? options.skin : "" },
    ...(options.rolls ? { rolls: options.rolls } : {}),
    ...(options.dice ? { dice: /** @type {import("./diceRolls.js").DiceConfig} */ (readDiceConfig(options.dice)) } : {}),
    i18n: { lang: "en" },
    capabilities: new Set(),
  };
  const fetchSources = sync.fetchSources?.bind(sync);
  const fetchPortrait = sync.fetchPortrait?.bind(sync);
  if (fetchSources || fetchPortrait) {
    clientHost.tokens = {
      // No provider kinds offline: the picker falls back to its own groups.
      async list(where = {}) {
        const sources = fetchSources ? await fetchSources() : [];
        const query = (where.q || "").trim().toLowerCase();
        return { kinds: [], sources: query ? sources.filter((source) => source.name.toLowerCase().includes(query)) : sources };
      },
      portrait: fetchPortrait || (async () => null),
    };
  }
  const fetchProps = sync.fetchProps?.bind(sync);
  if (fetchProps) clientHost.props = { list: fetchProps };
  const upload = sync.upload?.bind(sync);
  if (upload) {
    clientHost.files = {
      maxUploadMb: typeof maxUploadMb === "number" && maxUploadMb > 0 ? maxUploadMb : 50,
      upload,
      ...(sync.setCloth ? { setCloth: sync.setCloth.bind(sync) } : {}),
    };
  }
  return clientHost;
}

/**
 * The query of the sources endpoint (`TableSourcesView`): `q`, `kind` and the kind's filters as
 * `filter.<id>`, each only when set.
 * @param {import("./types.js").SourcesQuery} where
 */
export function sourcesQuery({ q = "", kind = "", filters = {} }) {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  if (kind) params.set("kind", kind);
  for (const [id, value] of Object.entries(filters)) if (value) params.set(`filter.${id}`, value);
  return params.toString();
}

/**
 * Whether `value` is a kind of the sources endpoint, with its filters.
 * @param {unknown} value
 * @returns {value is import("./types.js").SourceKindInfo}
 */
function isSourceKind(value) {
  return (
    isObject(value) &&
    typeof value.provider === "string" &&
    typeof value.kind === "string" &&
    typeof value.label === "string" &&
    Array.isArray(value.filters)
  );
}

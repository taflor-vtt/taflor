// @ts-check
/**
 * The guard of the table page's entry module (`main.js`, the script `#table-entry`). A classic
 * script that runs before it, because a module that fails to load runs nothing of its own. When a
 * load of its module graph fails, the browser fires `error` at the script instead of `load`: a
 * network change aborts every load in flight (Chromium's `net::ERR_NETWORK_CHANGED`, when the
 * Wi-Fi or a VPN changes), or the server went away for a moment. The page would stay blank but
 * for its way back.
 *
 * The page then reloads once, after a moment. A note in the tab's sessionStorage (`STORAGE_KEY`,
 * with the page's path and the time) keeps it from reloading again: when the reload fails too,
 * the page shows a notice with "Reload now" instead (`entry.failed`, `version.reload` of the
 * page's labels, `labels.py`). A load that works removes the note. Without sessionStorage the
 * page can't tell its reloads apart, so it shows the notice at once.
 */
(() => {
  /** Where the tab notes that it reloaded for a failed entry. */
  const STORAGE_KEY = "table.entryReload";
  /** An older note is from an earlier failure: the page may reload on its own once more. */
  const NOTE_MAX_AGE_MS = 60 * 1000;
  /** A network change settles within a moment: the reload waits for it. */
  const RELOAD_DELAY_MS = 1000;
  const ENTRY_ID = "table-entry";
  /** The texts when the page config can't be read (`i18n.js` has the same English). */
  const ENGLISH = {
    "entry.failed": "The table didn't load completely. Check your connection and reload the page.",
    "version.reload": "Reload now",
  };

  /** @returns {Storage | null} */
  function sessionStore() {
    try {
      return window.sessionStorage;
    } catch {
      return null;
    }
  }

  /**
   * The note of a reload for this page that is recent enough to count.
   * @param {Storage} storage
   */
  function recentNote(storage) {
    try {
      const note = JSON.parse(storage.getItem(STORAGE_KEY) || "null");
      return Boolean(note && note.path === window.location.pathname && Date.now() - note.at < NOTE_MAX_AGE_MS);
    } catch {
      return false;
    }
  }

  /** @param {"entry.failed" | "version.reload"} key */
  function label(key) {
    try {
      const config = JSON.parse(document.getElementById("table-config")?.textContent || "{}");
      const text = config && config.labels && config.labels[key];
      if (typeof text === "string" && text) return text;
    } catch { /* the English text */ }
    return ENGLISH[key];
  }

  function showNotice() {
    if (document.getElementById("table-entry-failed")) return;
    const notice = document.createElement("div");
    notice.id = "table-entry-failed";
    notice.className = "table-version";
    const card = document.createElement("div");
    card.className = "table-panel table-version__card";
    card.setAttribute("role", "alert");
    const message = document.createElement("p");
    message.className = "table-version__text";
    message.textContent = label("entry.failed");
    const reload = document.createElement("button");
    reload.type = "button";
    reload.className = "table-panel__button table-version__reload";
    reload.textContent = label("version.reload");
    reload.addEventListener("click", () => window.location.reload());
    card.append(message, reload);
    notice.append(card);
    // The table's colours and its dark page hang on `.table-root`, which `Table` would have set.
    const root = document.getElementById("table-root");
    root?.classList.add("table-root");
    (root || document.body).append(notice);
  }

  function failed() {
    const storage = sessionStore();
    if (storage && !recentNote(storage)) {
      try {
        storage.setItem(STORAGE_KEY, JSON.stringify({ path: window.location.pathname, at: Date.now() }));
        window.setTimeout(() => window.location.reload(), RELOAD_DELAY_MS);
        return;
      } catch { /* storage full or switched off: no reload without a note */ }
    }
    showNotice();
  }

  function loaded() {
    try {
      sessionStore()?.removeItem(STORAGE_KEY);
    } catch { /* nothing to remove */ }
  }

  // `load` and `error` of a script don't bubble: the document hears them while they go down.
  document.addEventListener("error", (event) => {
    if (event.target instanceof Element && event.target.id === ENTRY_ID) failed();
  }, true);
  document.addEventListener("load", (event) => {
    if (event.target instanceof Element && event.target.id === ENTRY_ID) loaded();
  }, true);
})();

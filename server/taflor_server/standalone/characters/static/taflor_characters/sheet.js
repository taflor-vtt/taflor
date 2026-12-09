// The character sheet in the table's panel: when the table says the character's health changed
// elsewhere, panel_embed.js sends the event named in `data-panel-refresh`, and the sheet loads
// itself again. Text typed into the condition or the roll field and not yet sent is kept: no
// reload then.
(() => {
  const card = document.querySelector("[data-panel-refresh]");
  const name = card instanceof HTMLElement ? card.dataset.panelRefresh : "";
  if (!name) return;
  let timer = 0;
  document.addEventListener(name, () => {
    const drafts = document.querySelectorAll("[data-sheet-draft]");
    for (const field of drafts) {
      if (field instanceof HTMLInputElement && field.value !== field.defaultValue) return;
    }
    // Several tokens of the character change at once: one reload. A GET, never the last POST.
    window.clearTimeout(timer);
    timer = window.setTimeout(() => window.location.replace(window.location.pathname), 150);
  });
})();

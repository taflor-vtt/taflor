// The characters page: the GM's filter over the NPC cards, by name. Without the script the
// field stays hidden and every card shows.
(() => {
  const box = document.querySelector("[data-characters-filter]");
  const list = document.getElementById("npc-list");
  if (!(box instanceof HTMLElement) || !list) return;
  const field = box.querySelector("input");
  const none = document.querySelector("[data-characters-none]");
  if (!(field instanceof HTMLInputElement)) return;
  box.hidden = false;
  field.addEventListener("input", () => {
    const query = field.value.trim().toLocaleLowerCase();
    let shown = 0;
    for (const card of list.querySelectorAll("[data-character-name]")) {
      if (!(card instanceof HTMLElement)) continue;
      const match = !query || (card.dataset.characterName || "").includes(query);
      card.hidden = !match;
      if (match) shown += 1;
    }
    if (none instanceof HTMLElement) none.hidden = shown > 0;
  });
})();

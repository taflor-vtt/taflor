// @ts-check
/**
 * A button with `data-copy="<id>"` copies the value of the field `<id>` to the clipboard and says
 * so with its `data-copied` text. Hidden without this script, since the field alone works too.
 */
for (const button of document.querySelectorAll("[data-copy]")) {
  if (!(button instanceof HTMLButtonElement) || !navigator.clipboard) continue;
  const field = document.getElementById(button.dataset.copy || "");
  if (!(field instanceof HTMLInputElement)) continue;
  const label = button.textContent;
  button.hidden = false;
  button.addEventListener("click", async () => {
    field.select();
    try {
      await navigator.clipboard.writeText(field.value);
    } catch {
      return;
    }
    button.textContent = button.dataset.copied || label;
    window.setTimeout(() => {
      button.textContent = label;
    }, 2000);
  });
}

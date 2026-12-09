// @ts-check
/**
 * The design system's behaviour (taflor_ui/ui.css): dialogs, toasts and in-page tabs. Every
 * page works without it. It is a module of its own with no inline handlers, so the strict
 * policy of the management UI (manage/csp.py) holds.
 *
 * - Dialogs: a button with `data-ui-open="<id>"` opens the `<dialog id="<id>">` as a modal.
 *   `data-ui-close` inside it closes it, and so do Escape and a click on the backdrop. A
 *   `<form method="dialog">` closes it the browser's way.
 * - Toasts: `data-ui-dismiss` removes its toast. A success toast leaves by itself after
 *   `TOAST_SECONDS`, unless the pointer or the focus is on it.
 * - Tabs: `[data-ui-tabs]` holds a `[role=tablist]` of buttons whose `aria-controls` name the
 *   panels. Arrow keys, Home and End move between them.
 * - Filters: an `<input data-ui-filter="<id>">` hides the items of the list `<id>` whose
 *   `data-ui-filter-text` doesn't contain what is typed, and shows the element
 *   `[data-ui-filter-empty="<id>"]` when none is left. Its form still filters on the server
 *   (Enter, or without this module).
 * - Copy: a button with `data-ui-copy="<id>"` copies the value of the field `<id>` and says so
 *   with its `data-ui-copied` text for a moment. It starts `hidden` and shows only where the
 *   clipboard can be used, since the field alone works too.
 */

const TOAST_SECONDS = 8;

/** @param {Element} dialog */
function closeDialog(dialog) {
  if (dialog instanceof HTMLDialogElement && dialog.open) dialog.close();
}

document.addEventListener("click", (event) => {
  const target = event.target instanceof Element ? event.target : null;
  if (!target) return;

  const opener = target.closest("[data-ui-open]");
  if (opener) {
    const dialog = document.getElementById(opener.getAttribute("data-ui-open") || "");
    if (dialog instanceof HTMLDialogElement) {
      event.preventDefault();
      dialog.showModal();
    }
    return;
  }

  const closer = target.closest("[data-ui-close]");
  if (closer) {
    const dialog = closer.closest("dialog");
    if (dialog) {
      event.preventDefault();
      closeDialog(dialog);
    }
    return;
  }

  // A click on the backdrop lands on the dialog itself, outside its box.
  if (target instanceof HTMLDialogElement && target.open) {
    const box = target.getBoundingClientRect();
    if (
      event instanceof MouseEvent &&
      (event.clientX < box.left ||
        event.clientX > box.right ||
        event.clientY < box.top ||
        event.clientY > box.bottom)
    ) {
      closeDialog(target);
    }
    return;
  }

  const dismiss = target.closest("[data-ui-dismiss]");
  if (dismiss) {
    const toast = dismiss.closest(".ui-toast");
    if (toast) leave(toast);
  }
});

/** @param {Element} toast */
function leave(toast) {
  toast.classList.add("is-leaving");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.setTimeout(() => toast.remove(), reduced ? 0 : 240);
}

for (const toast of document.querySelectorAll(".ui-toast--success")) {
  let held = false;
  const hold = () => {
    held = true;
  };
  toast.addEventListener("pointerenter", hold);
  toast.addEventListener("focusin", hold);
  window.setTimeout(() => {
    if (!held) leave(toast);
  }, TOAST_SECONDS * 1000);
}

for (const tabs of document.querySelectorAll("[data-ui-tabs]")) {
  const list = tabs.querySelector('[role="tablist"]');
  if (!list) continue;
  const buttons = /** @type {HTMLElement[]} */ ([...list.querySelectorAll('[role="tab"]')]);
  /** @param {HTMLElement} chosen @param {boolean} focus */
  const select = (chosen, focus) => {
    for (const button of buttons) {
      const on = button === chosen;
      button.setAttribute("aria-selected", String(on));
      button.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(button.getAttribute("aria-controls") || "");
      if (panel) panel.hidden = !on;
    }
    if (focus) chosen.focus();
  };
  const first = buttons.find((b) => b.getAttribute("aria-selected") === "true") || buttons[0];
  if (first) select(first, false);
  list.addEventListener("click", (event) => {
    const button = event.target instanceof Element ? event.target.closest('[role="tab"]') : null;
    if (button instanceof HTMLElement) select(button, false);
  });
  list.addEventListener("keydown", (event) => {
    if (!(event instanceof KeyboardEvent)) return;
    const at = buttons.indexOf(/** @type {HTMLElement} */ (document.activeElement));
    if (at < 0) return;
    const next = {
      ArrowRight: (at + 1) % buttons.length,
      ArrowLeft: (at - 1 + buttons.length) % buttons.length,
      Home: 0,
      End: buttons.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    select(buttons[next], true);
  });
}

for (const input of document.querySelectorAll("input[data-ui-filter]")) {
  if (!(input instanceof HTMLInputElement)) continue;
  const id = input.dataset.uiFilter || "";
  const list = document.getElementById(id);
  if (!list) continue;
  const empty = document.querySelector(`[data-ui-filter-empty="${CSS.escape(id)}"]`);
  const apply = () => {
    const needle = input.value.trim().toLowerCase();
    let shown = 0;
    for (const item of list.querySelectorAll("[data-ui-filter-text]")) {
      if (!(item instanceof HTMLElement)) continue;
      const hit = !needle || (item.dataset.uiFilterText || "").includes(needle);
      item.hidden = !hit;
      if (hit) shown += 1;
    }
    if (empty instanceof HTMLElement) empty.hidden = shown > 0;
  };
  input.addEventListener("input", apply);
}

for (const button of document.querySelectorAll("button[data-ui-copy]")) {
  if (!(button instanceof HTMLButtonElement) || !navigator.clipboard) continue;
  const field = document.getElementById(button.dataset.uiCopy || "");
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
    button.textContent = button.dataset.uiCopied || label;
    window.setTimeout(() => {
      button.textContent = label;
    }, 2000);
  });
}

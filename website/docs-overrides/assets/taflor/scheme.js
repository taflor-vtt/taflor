// Light or dark for the docs: the reader's choice, else the system's (prefers-color-scheme).
// Loaded in the head (main.html), so it blocks rendering: it sets the scheme on <body> as soon as
// the parser creates it, before the first paint, and drives the button partials/palette.html
// puts in the header. The choice is stored only when the reader switches, under
// "taflor-scheme", the key the product page uses too (website/src/assets/scheme.js), so the
// site and the docs agree. It replaces Material's palette toggle, which stores the palette on
// every visit.
(() => {
  const KEY = "taflor-scheme";
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  let chosen = null;
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") chosen = saved;
  } catch {
    // Storage blocked: the system's scheme applies.
  }
  const current = () => chosen || (system.matches ? "dark" : "light");
  let button = null;

  function apply() {
    document.body?.setAttribute("data-md-color-scheme", current() === "dark" ? "slate" : "default");
    button?.setAttribute("aria-pressed", String(current() === "dark"));
  }

  // The body does not exist yet in the head. A mutation observer's callback runs before the
  // browser paints, so the body gets its scheme before anything shows.
  const waiting = new MutationObserver(() => {
    if (!document.body) return;
    waiting.disconnect();
    apply();
  });
  waiting.observe(root, { childList: true });

  system.addEventListener("change", apply);
  document.addEventListener("DOMContentLoaded", () => {
    waiting.disconnect();
    button = document.querySelector(".taflor-scheme-toggle");
    apply();
    if (!button) return;
    button.hidden = false;
    button.addEventListener("click", () => {
      chosen = current() === "dark" ? "light" : "dark";
      try {
        localStorage.setItem(KEY, chosen);
      } catch {
        // Storage blocked: the choice holds for this page only.
      }
      apply();
    });
  });
})();

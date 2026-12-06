// Light or dark: the visitor's choice, else the system's (prefers-color-scheme). Loaded in the
// head, before the page is painted. The choice is stored only when the visitor switches, under
// "taflor-scheme", the key the docs use too (docs-overrides/assets/taflor/scheme.js), so the
// site and the docs agree.
(() => {
  const KEY = "taflor-scheme";
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") root.dataset.scheme = saved;
  } catch {
    // Storage blocked: the system's scheme applies.
  }
  const current = () => root.dataset.scheme || (system.matches ? "dark" : "light");

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector(".scheme-toggle");
    if (!button) return;
    const show = () => button.setAttribute("aria-pressed", String(current() === "dark"));
    show();
    button.hidden = false;
    button.addEventListener("click", () => {
      const scheme = current() === "dark" ? "light" : "dark";
      root.dataset.scheme = scheme;
      try {
        localStorage.setItem(KEY, scheme);
      } catch {
        // Storage blocked: the choice holds for this page only.
      }
      show();
    });
    system.addEventListener("change", show);
  });
})();

// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * A token's overlays drawn as the page draws them (SPEC §7.6, registries.md "Token overlays"), on
 * the testkit's DOM. The defs come from the page's registries (`pageRegistries`), the core's own
 * overlays included, so mount the plugin on those: `mountPlugin(manifest, {dir, registries:
 * pageRegistries})`.
 */
import { installDom, Element } from "./dom.js";
import { TokenOverlays } from "./client.js";

/**
 * Draw the overlays of a token's object data, as its content element would show them. Pass the
 * result of an earlier call as `into` to draw the token again (a changed `data`, `meta`, switch),
 * as the page does with the same elements.
 * @param {Record<string, any>} object  the token's object data: `data`, `meta`, `name`, ...
 * @param {{into?: TokenOverlays}} [options]
 * @returns {{overlays: TokenOverlays, element: (id: string) => any, shown: (slot: string) => any[]}}
 *   `element(id)` an overlay's element by its id (`<plugin>:<name>`), shown or hidden, or null when
 *   the token never showed it; `shown(slot)` the shown elements of a slot (`above`, `right`,
 *   `left`), nearest the token first
 */
export function drawOverlays(object, { into } = {}) {
  installDom();
  const overlays = into ?? new TokenOverlays(/** @type {any} */ (new Element("div")));
  overlays.render(object);
  return {
    overlays,
    element: (id) => overlays.elements.get(id) ?? null,
    shown: (slot) => (overlays.slots.get(slot)?.hidden ? [] : (overlays.slots.get(slot)?.children ?? []).filter((/** @type {any} */ element) => !element.hidden)),
  };
}

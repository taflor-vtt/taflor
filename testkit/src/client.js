// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * The table client modules the kit builds on, in one place. Until the client is its own package
 * (`@taflor/client`), the kit reaches it in the repository.
 */
import "./env.js";

export { readClientHost } from "../../server/taflor_server/static/table/js/clientHost.js";
export { OFFLINE_CAPABILITIES, OfflineSync } from "../../server/taflor_server/static/table/js/OfflineSync.js";
import {
  CORE_OWNER,
  Registries,
  registries as pageRegistries,
} from "../../server/taflor_server/static/table/js/plugins/registry.js";
// They fill the page's registries with the core's entries (`coreRegistries`): its Performance
// switches, object kinds, effect groups, the classic token frame, the ripple and the arrow.
import "../../server/taflor_server/static/table/js/effectSettings.js";
import "../../server/taflor_server/static/table/js/cursorStyles.js";
import "../../server/taflor_server/static/table/js/objects/imageFrames.js";
import "../../server/taflor_server/static/table/js/objects/registry.js";
import "../../server/taflor_server/static/table/js/objects/tokenFrames.js";
import "../../server/taflor_server/static/table/js/Ping.js";
import "../../server/taflor_server/static/table/js/TableEffects.js";
import "../../server/taflor_server/static/table/js/userTrails.js";

export {
  CORE_OWNER,
  declaredNames,
  persistedId,
  Registries,
  REGISTRY_NAMES,
} from "../../server/taflor_server/static/table/js/plugins/registry.js";

// The page's registries, where the core's token overlays and `TokenOverlays` look for defs: a
// plugin mounted on them (`mountPlugin(manifest, {registries: pageRegistries})`) draws on tokens.
export { pageRegistries };
export {
  hideSwitchLabel,
  hideSwitches,
  overlayLabel,
  TokenOverlays,
} from "../../server/taflor_server/static/table/js/objects/tokenOverlays.js";

export { FrameScheduler, FRAME_BUDGET_MS } from "../../server/taflor_server/static/table/js/plugins/frame.js";
export { Access } from "../../server/taflor_server/static/table/js/access.js";
export { ErrorReporter, PluginLoader } from "../../server/taflor_server/static/table/js/plugins/loader.js";
export { MessageError, pluginMessages } from "../../server/taflor_server/static/table/js/plugins/messages.js";
export { pluginObjects } from "../../server/taflor_server/static/table/js/plugins/objects.js";
export { pluginTable } from "../../server/taflor_server/static/table/js/plugins/tableExt.js";
export { Emitter } from "../../server/taflor_server/static/table/js/Emitter.js";

/** The core's `@taflor/api` module, which a plugin imports by that name. */
export const API_URL = new URL("../../server/taflor_server/static/table/js/api/index.js", import.meta.url).href;

/**
 * Fresh registries holding what the core registers on a page: its Performance switches
 * (`effectSettings.js`), its object kinds (`objects/registry.js`) and the rest, so a plugin's
 * defs find the core's perf keys and its entries meet the core's (R-5), without sharing the
 * page's registries between tests.
 * @returns {import("../../server/taflor_server/static/table/js/plugins/registry.js").Registries}
 */
export function coreRegistries() {
  const fresh = new Registries();
  const names = ["performance", "groups", ...[...pageRegistries.byName.keys()].filter((name) => name !== "performance" && name !== "groups")];
  for (const name of names) {
    for (const entry of pageRegistries.registry(name).list()) {
      if (entry.owner === CORE_OWNER) fresh.registry(name).register(entry.id, entry.def, CORE_OWNER);
    }
  }
  return fresh;
}

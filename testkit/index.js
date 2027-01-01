// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * `@taflor/testkit` (SPEC §7.15, §13.3): what a table plugin's tests need, without a browser.
 * Every bundled plugin's tests use it; third-party plugins get the same checks.
 */
import "./src/env.js";

export { coreRegistries, Registries } from "./src/client.js";
export { mountPlugin } from "./src/mount.js";
export { fakeCanvas, runEffect } from "./src/canvas.js";
export { fakeHost } from "./src/host.js";
export { memorySync } from "./src/sync.js";
export { assertValidManifest, declaredMessages, MANIFEST_FILE, manifestProblems, readManifest } from "./src/manifest.js";
export { assertOwnNamespace, assertRegisteredAsDeclared, declaredIds, ownedIds } from "./src/assertions.js";
export { perfProbe } from "./src/perf.js";
export { playerData } from "./src/playerData.js";
export { Element, installDom, Text } from "./src/dom.js";
export { drawOverlays } from "./src/overlays.js";
export { imageOverlayBench } from "./src/imageOverlays.js";
export { hideSwitchLabel, hideSwitches, overlayLabel, pageRegistries } from "./src/client.js";
export { fakeCamera, fakeStore, fakeTable, inert, TABLE_FIELDS } from "./src/table.js";
export { fakeSheetTable } from "./src/sheetTable.js";
export { connectSheet, SheetError } from "./src/taflor-sheet.js";

// @ts-check

/**
 * The codes an `error` carries (SPEC §6.3, `protocol/v3/error.json`). Clients match on the code,
 * never on the text, and `OfflineSync` answers with the code the server sends for the same
 * refusal. A test keeps this list equal to the schema's.
 */
export const ERROR = Object.freeze({
  jsonInvalid: "json.invalid",
  typeUnknown: "type.unknown",
  roleViewer: "role.viewer",
  roleDenied: "role.denied",
  /** An HTTP write without a valid CSRF token: reload the page for a new one (§6.9). */
  csrfFailed: "csrf.failed",
  kindUnavailable: "kind.unavailable",
  /** A missing object and one hidden from the sender alike. */
  objectUnknown: "object.unknown",
  objectLocked: "object.locked",
  dieThrottled: "die.throttled",
  flingThrottled: "fling.throttled",
  combatManual: "combat.manual",
  rollManual: "roll.manual",
  combatInactive: "combat.inactive",
  docInvalid: "doc.invalid",
  docConflict: "doc.conflict",
  docForbidden: "doc.forbidden",
  capabilityMissing: "capability.missing",
  messageUnregistered: "message.unregistered",
  pluginDisabled: "plugin.disabled",
  payloadInvalid: "payload.invalid",
  payloadTooLarge: "payload.too_large",
  rateLimited: "rate.limited",
  internalError: "internal.error",
  /** A library keeps the object already (HTTP 409, with what it kept, §6.9). */
  keepAlready: "keep.already",
});

/**
 * A refusal as `OfflineSync` answers it: the text and its code.
 * @typedef {{message: string, code: string}} Refusal
 */

/**
 * @param {string} message
 * @param {string} [code]  `payload.invalid` unless given, as on the server
 * @returns {Refusal}
 */
export function refusal(message, code = ERROR.payloadInvalid) {
  return { message, code };
}

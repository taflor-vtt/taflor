// @ts-check
import { ERROR } from "./errorCodes.js";
import { t } from "./i18n.js";

/**
 * JSON requests of the table client. The table's endpoints always answer JSON; anything else is
 * an error, never a result. In particular, an expired session gets the login page (a redirect),
 * and a write whose CSRF token is no longer valid gets the host's CSRF refusal (SPEC §6.9:
 * `csrf.failed`, or an HTML 403 without a code), which must not read as success.
 */

/**
 * The page can't go on as it is: the session expired (log in again), or its CSRF token is no
 * longer valid (`reload`: reload the page for a new one, SPEC §6.9).
 */
export class SessionExpiredError extends Error {
  /** @param {boolean} [reload]  the CSRF token failed: reloading is what helps */
  constructor(reload = false) {
    super(t(reload ? "session.reload" : "session.expired"));
    this.name = "SessionExpiredError";
    this.reload = reload;
  }
}

/** A refusal of the server: its `error` text as the message, with `code` and the whole answer. */
export class HttpError extends Error {
  /**
   * @param {string} message
   * @param {number} status
   * @param {Record<string, any>} body
   */
  constructor(message, status, body) {
    super(message);
    this.name = "HttpError";
    this.status = status;
    /** The server's reason (`code`, SPEC §6.3), e.g. `object.unknown` for a table or object that is gone. */
    this.code = typeof body.code === "string" ? body.code : null;
    this.body = body;
  }
}

/**
 * Fetch a JSON endpoint of the table. Redirects are not followed.
 * @param {string} url
 * @param {RequestInit} [init]
 * @returns {Promise<any>}  the parsed JSON body of a 2xx answer
 * @throws {SessionExpiredError | HttpError | Error}  an HttpError with the server's `error` text
 *   and `code` when it sends one; a translated "could not be reached" when the network fails (the
 *   TypeError as its `cause`); an abort's own error or reason, and anything else, as thrown
 */
export async function fetchJson(url, init = {}) {
  let response;
  try {
    response = await fetch(url, {
      credentials: "same-origin",
      redirect: "manual",
      ...init,
      headers: { Accept: "application/json", ...init.headers },
    });
  } catch (error) {
    // No answer at all (offline, server down): fetch rejects with a TypeError whose text ("Failed
    // to fetch", "NetworkError when attempting to fetch resource.") means nothing to a player, so it
    // becomes ours, with the original as its cause. An abort (an AbortError, or the reason given to
    // abort()) and any other error stay as they are, so a programming error is not hidden.
    if (error instanceof TypeError && !init.signal?.aborted) {
      throw new Error(t("request.failed"), { cause: error });
    }
    throw error;
  }
  if (response.type === "opaqueredirect" || response.redirected) throw new SessionExpiredError();
  const isJson = (response.headers.get("Content-Type") || "").includes("json");
  const body = isJson ? await response.json().catch(() => null) : null;
  if (!isJson || body === null) {
    // A host's CSRF page (403 without a code, §6.9), or a login page instead of an answer of ours.
    if (response.status === 403) throw new SessionExpiredError(true);
    if (response.ok || response.status === 401) throw new SessionExpiredError();
    throw new Error(`${response.status} ${response.statusText}`);
  }
  if (response.status === 403 && body.code === ERROR.csrfFailed) throw new SessionExpiredError(true);
  if (!response.ok) throw new HttpError(body.error || body.message || `${response.status} ${response.statusText}`, response.status, body);
  return body;
}

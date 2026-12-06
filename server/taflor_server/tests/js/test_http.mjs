// fetchJson (http.js): which failures of fetch() become the translated "could not be reached"
// and which stay as they are.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, removeEventListener() {} });
const { fetchJson, HttpError, SessionExpiredError } = await import("../../static/table/js/http.js");
const { t } = await import("../../static/table/js/i18n.js");

/** Let the next fetch() reject with `error`. */
function failWith(error) {
  globalThis.fetch = async () => {
    throw error;
  };
}

test("a network failure (fetch's TypeError) reads as the server not being reached", async () => {
  const failure = new TypeError("Failed to fetch");
  failWith(failure);
  await assert.rejects(fetchJson("/t/1/"), (error) => {
    assert.equal(error.message, t("request.failed"));
    assert.equal(error.cause, failure);
    return true;
  });
});

test("an abort stays an abort, also with a reason of its own", async () => {
  const abort = new DOMException("The operation was aborted.", "AbortError");
  failWith(abort);
  await assert.rejects(fetchJson("/t/1/"), (error) => error === abort);

  // abort(reason) rejects fetch with the reason, a TypeError too if the caller chose one.
  const controller = new AbortController();
  const reason = new TypeError("superseded");
  controller.abort(reason);
  failWith(reason);
  await assert.rejects(fetchJson("/t/1/", { signal: controller.signal }), (error) => error === reason);
});

test("any other error is not hidden behind the network text", async () => {
  const bug = new RangeError("bad header");
  failWith(bug);
  await assert.rejects(fetchJson("/t/1/"), (error) => error === bug);
});

test("a JSON answer is the result", async () => {
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    type: "basic",
    redirected: false,
    headers: { get: () => "application/json" },
    json: async () => ({ status: "ok" }),
  });
  assert.deepEqual(await fetchJson("/t/1/"), { status: "ok" });
});

/** Let the next fetch() answer with a status, a content type and a body (JSON when an object). */
function answerWith(status, type, body) {
  globalThis.fetch = async () => ({
    ok: status >= 200 && status < 300,
    status,
    statusText: "",
    type: "basic",
    redirected: false,
    headers: { get: () => type },
    json: async () => body,
  });
}

test("a CSRF refusal asks for a reload: csrf.failed, and a host's HTML 403 without a code", async () => {
  answerWith(403, "application/json", { error: "This page is out of date.", code: "csrf.failed" });
  await assert.rejects(fetchJson("/t/1/upload/", { method: "POST" }), (error) => {
    assert.ok(error instanceof SessionExpiredError);
    assert.equal(error.reload, true);
    assert.equal(error.message, t("session.reload"));
    return true;
  });
  answerWith(403, "text/html; charset=utf-8", null);
  await assert.rejects(fetchJson("/t/1/upload/", { method: "POST" }), (error) => error instanceof SessionExpiredError && error.reload);
});

test("a JSON 403 of another code stays the server's refusal; a login page asks to log in", async () => {
  answerWith(403, "application/json", { error: "Only the GM may do this.", code: "role.denied" });
  await assert.rejects(fetchJson("/t/1/"), (error) => {
    assert.ok(error instanceof HttpError);
    assert.equal(error.code, "role.denied");
    assert.equal(error.message, "Only the GM may do this.");
    return true;
  });
  answerWith(200, "text/html", null);
  await assert.rejects(fetchJson("/t/1/"), (error) => {
    assert.ok(error instanceof SessionExpiredError);
    assert.equal(error.reload, false);
    assert.equal(error.message, t("session.expired"));
    return true;
  });
});

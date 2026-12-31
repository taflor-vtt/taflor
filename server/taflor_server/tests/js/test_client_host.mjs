// The ClientHost (clientHost.js, SPEC §3.5): from the page config on the protocol package's
// fixtures (page-config/v1.json: a GM's page with every provider, a viewer's with the core's only,
// a denied user's), its providers' requests, the read-only refusal, and the offline host of the
// sandbox, the preview and the dev harness.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const { offlineClientHost, readClientHost, readPlugins, takeCapabilities } = await import("../../static/table/js/clientHost.js");

const fixtures = JSON.parse(readFileSync(new URL("../../../../protocol/tests/fixtures/page-config.json", import.meta.url), "utf8"));
const [gmPage, viewerPage, deniedPage] = fixtures[0].valid;

/**
 * Answer each fetch with the next JSON body and record what was asked.
 * @param {import("node:test").TestContext} context
 * @param {unknown[]} answers
 */
function serve(context, answers) {
  /** @type {{url: string, method: string, headers: any, body: any}[]} */
  const requests = [];
  context.mock.method(globalThis, "fetch", async (url, init = {}) => {
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body instanceof FormData ? Object.fromEntries(init.body.entries()) : null;
    requests.push({ url: String(url), method: init.method || "GET", headers: init.headers, body });
    const json = answers.shift();
    return { ok: true, status: 200, type: "basic", redirected: false, headers: { get: () => "application/json" }, json: async () => json };
  });
  return requests;
}

test("the GM's page: who they are and every provider, as methods", () => {
  const host = readClientHost(gmPage);
  assert.deepEqual(host.identity, {
    me: { userId: 3, role: "gm", name: "Mara", locked: true },
    members: gmPage.identity.members,
    gmIds: [3],
    myActors: gmPage.identity.myActors,
    loginUrl: null,
    backUrl: "/campaigns/5/",
    backLabel: "Harbour campaign",
  });
  assert.deepEqual(Object.keys(host.tokens).sort(), ["list", "portrait"]);
  assert.deepEqual(host.library?.providers.map((library) => library.id), ["adventure", "world"]);
  assert.deepEqual(Object.keys(host.library).sort(), ["add", "browse", "keep", "providers"]);
  assert.equal(host.sheets?.page("character", 7), "/sheets/character/7/");
  assert.equal(host.sheets?.page("foe", "t-1"), "/sheets/foe/t-1/");
  assert.deepEqual([host.sheets?.has("pet"), host.sheets?.page("pet", "t-1")], [false, null]);
  assert.deepEqual(host.sheets?.origins, ["https://sheets.example.org"]);
  assert.equal(typeof host.rolls?.page, "function");
  assert.equal(typeof host.props?.list, "function");
  assert.deepEqual([host.prefs?.initial, host.prefs?.dice?.initial], [gmPage.host.prefs.initial, gmPage.host.prefs.dice.initial]);
  assert.equal(host.files?.maxUploadMb, 50);
  assert.equal(typeof host.files?.setCloth, "function");
  assert.deepEqual(host.theme, { skin: "harbour-skin:harbour" });
  assert.deepEqual(host.i18n, { lang: "de" });
  assert.deepEqual(host.manage, { url: "/manage/games/g/harbour/" });
  assert.ok(host.capabilities instanceof Set);
  assert.deepEqual(readPlugins(gmPage).map((entry) => entry.id), ["papers", "dice-fx"]);
  // The URLs stay in the host: none of its providers hands one out.
  assert.doesNotMatch(JSON.stringify(host), /"\/(table|api|sheets)\//);
});

test("a missing provider is missing from the host", () => {
  const host = readClientHost(viewerPage);
  for (const provider of ["tokens", "library", "sheets", "rolls", "manage"]) assert.equal(provider in host, false, provider);
  assert.equal(typeof host.props?.list, "function");
  assert.equal(host.identity.me.role, "viewer");
  assert.equal(host.identity.loginUrl, "/accounts/login/?next=%2Ftable%2F12%2F");
  assert.equal(host.identity.backUrl, null);
});

test("library.keep: the kept object, or null when the host answers without one, and what it kept", async (context) => {
  serve(context, [{ object: { id: "o9" }, kept: { name: "Letter", url: "/plots/4/" } }, {}, { object: null }, { object: "o9" }, { object: [] }]);
  // The link is read against the page's address (keptInfo).
  const before = globalThis.window;
  globalThis.window = /** @type {any} */ ({ location: { href: "https://table.example.org/table/12/" } });
  context.after(() => {
    globalThis.window = before;
  });
  const host = readClientHost(gmPage);
  const keep = () => host.library?.keep("adventure", { object: "o9", kind: "handout", name: "A" });
  assert.deepEqual(await keep(), { object: { id: "o9" }, kept: { name: "Letter", url: "https://table.example.org/plots/4/" } });
  for (let i = 0; i < 4; i++) assert.deepEqual(await keep(), { object: null, kept: { name: "", url: null } });
});

test("a denied user's page: who they are and where they log in, nothing to save or upload", () => {
  const host = readClientHost(deniedPage);
  assert.equal(host.identity.me.role, "denied");
  assert.equal(host.identity.loginUrl, "/accounts/login/?next=%2Ftable%2F12%2F");
  assert.equal(host.prefs, null);
  assert.equal(host.files, null);
  assert.deepEqual(readPlugins(deniedPage), []);
});

/** A kind of the sources endpoint, with a filter. */
const KIND = { provider: "p", kind: "world_foe", label: "World foes", group: "foes", filters: [{ id: "tier", label: "Tier", choices: [["1", "1"]] }] };

test("the providers ask the host's URLs; writes carry the CSRF token", async (context) => {
  const requests = serve(context, [
    { kinds: [KIND, { provider: "p" }], sources: [{ id: 1 }] },
    { kinds: [], sources: [] },
    { image_url: "/m/whole.png" },
    { props: [{ identifier: "crate" }] },
    { records: [], cursor: "c2" },
    { records: [], cursor: null },
    { token_frame: "round" },
    { token_frame: "plain" },
    { skin: "light" },
    { id: "o1", notice: "kept" },
    { id: 12 },
    { id: "a b" },
  ]);
  const host = readClientHost(gmPage);
  // The kinds come along, a malformed one left out; the search, kind and filters go to the server.
  assert.deepEqual(await host.tokens?.list(), { kinds: [KIND], sources: [{ id: 1 }] });
  await host.tokens?.list({ q: " wolf ", kind: "world_foe", filters: { tier: "2", role: "" } });
  assert.equal(await host.tokens?.portrait("a b"), "/m/whole.png");
  assert.deepEqual(await host.props?.list(), [{ identifier: "crate" }]);
  await host.rolls?.page();
  await host.rolls?.page("c2");
  assert.deepEqual(await host.prefs?.save?.({ token_frame: "round" }), { token_frame: "round" });
  assert.deepEqual(await host.prefs?.load?.(), { token_frame: "plain" });
  assert.deepEqual(await host.prefs?.dice?.save?.({ skin: "light" }), { skin: "light" });
  assert.deepEqual(await host.files?.upload(/** @type {any} */ (new Blob(["x"])), 1.6, 2.2, { name: "Map" }), { object: { id: "o1" }, notice: "kept" });
  assert.deepEqual(await host.files?.setCloth?.(null), { id: 12 });
  assert.deepEqual(await host.files?.replace?.("a b", /** @type {any} */ (new Blob(["x"]))), { id: "a b" });
  assert.deepEqual(requests.map((request) => `${request.method} ${request.url}`), [
    "GET /table/12/sources/",
    "GET /table/12/sources/?q=wolf&kind=world_foe&filter.tier=2",
    "GET /table/12/objects/a%20b/portrait/",
    "GET /table/12/props/",
    "GET /table/12/dice-log/",
    "GET http://localhost/table/12/dice-log/?cursor=c2",
    "POST /table/prefs/",
    "GET /table/prefs/",
    "POST /table/dice-prefs/",
    "POST /table/12/upload/",
    "POST /table/12/cloth/",
    "POST /table/12/objects/a%20b/file/",
  ]);
  assert.deepEqual(requests[6].headers, { Accept: "application/json", "Content-Type": "application/json", "X-CSRFToken": "abc123" });
  assert.equal(requests[9].headers["X-CSRFToken"], "abc123");
  assert.deepEqual([requests[9].body.x, requests[9].body.y, requests[9].body.name], ["2", "2", "Map"]);
  assert.deepEqual(requests[10].body, { clear: "1" });
});

test("a read-only table refuses the table's writes before they go out; the user's preferences still save", async (context) => {
  const requests = serve(context, [{ token_frame: "round" }]);
  const host = readClientHost(gmPage, { readOnly: () => true });
  await assert.rejects(host.files?.upload(/** @type {any} */ (new Blob(["x"])), 0, 0), /read-only/);
  await assert.rejects(host.files?.setCloth?.(null), /read-only/);
  await assert.rejects(host.files?.replace?.("o", /** @type {any} */ (new Blob(["x"]))), /read-only/);
  await assert.rejects(host.library?.add("adventure", { entry: "a", x: 0, y: 0 }), /read-only/);
  await assert.rejects(host.library?.keep("adventure", { object: "o", kind: "handout", name: "A" }), /read-only/);
  assert.equal(requests.length, 0);
  await host.prefs?.save?.({ token_frame: "round" });
  assert.equal(requests.length, 1);
});

test("the table's capabilities feed the host's live set", () => {
  const host = readClientHost(gmPage);
  const held = host.capabilities;
  takeCapabilities(host, ["players", "fog", 3]);
  assert.deepEqual([...held], ["players", "fog"]);
  takeCapabilities(host, ["fog"]);
  assert.deepEqual([...held], ["fog"]);
  takeCapabilities(host, undefined);
  assert.equal(held.size, 0);
});

test("broken parts are dropped, not trusted", () => {
  const host = readClientHost({
    identity: /** @type {any} */ ({ me: { role: "player", userId: "3" }, members: [null, { userId: 4, name: "J", role: "player" }], gmIds: ["1", 2] }),
    host: /** @type {any} */ ({ tokens: { sourcesUrl: "" }, library: { url: "/l/{provider}/", providers: [] }, sheets: { foe: "/f/{id}/" }, files: { uploadUrl: "/u/", maxUploadMb: -1 } }),
  });
  assert.equal(host.identity.me.userId, null);
  assert.deepEqual(host.identity.members, [{ userId: 4, name: "J", role: "player" }]);
  assert.deepEqual(host.identity.gmIds, [2]);
  assert.equal(host.tokens, undefined);
  assert.equal(host.library, undefined);
  // No character sheet: no sheets at all.
  assert.equal(host.sheets, undefined);
  assert.equal(host.files?.maxUploadMb, 50);
  assert.equal(host.files?.setCloth, undefined);
  assert.equal(readClientHost({ identity: /** @type {any} */ ({ me: { role: "admin" } }) }).identity.me.role, "viewer");
});

test("the sheet protocol's parts: host.sheets.v1 and kinds, the GM's docs access", async (context) => {
  const kinds = [
    { provider: "phasesix", kind: "actor", url: "/table/actor/{id}/", by: "source" },
    { provider: "phasesix", kind: "mount", url: "/table/mount/{id}/", by: "token" },
    { provider: "docs", kind: "actor", url: "/evil/{id}/", by: "source" },
    { provider: "phasesix", kind: "x", url: "/no-id/", by: "source" },
    { provider: "phasesix", kind: "y", url: "/y/{id}/", by: "anything" },
  ];
  const host = readClientHost({
    ...gmPage,
    host: { ...gmPage.host, sheets: { ...gmPage.host.sheets, v1: true, kinds }, docs: { accessUrl: "/api/v2/tables/7/docs/{id}/access/" } },
  });
  assert.equal(host.sheets?.v1, true);
  assert.deepEqual(host.sheets?.kinds, kinds.slice(0, 2));
  assert.equal(host.sheets?.has("character"), true);
  // Without the flag the sheets are PhaseSix's as before; kinds alone are sheets too.
  assert.equal(readClientHost(gmPage).sheets?.v1, false);
  const onlyKinds = readClientHost({ ...gmPage, host: { ...gmPage.host, sheets: { kinds: kinds.slice(0, 1) } } });
  assert.equal(onlyKinds.sheets?.has("character"), false);
  assert.deepEqual(onlyKinds.sheets?.kinds, kinds.slice(0, 1));
  // The access is read from the URL with the document's id.
  const requests = serve(context, [{ id: "d-1", owner: null, default_access: 1, users: [], members: [] }]);
  assert.equal((await host.docs?.access("d-1"))?.default_access, 1);
  assert.deepEqual(requests.map((request) => [request.method, request.url]), [["GET", "/api/v2/tables/7/docs/d-1/access/"]]);
  // A route without {id} is no access route.
  assert.deepEqual(readClientHost({ ...gmPage, host: { ...gmPage.host, docs: { accessUrl: "/no-id/" } } }).docs, { creatable: [] });
  assert.equal(readClientHost(gmPage).docs, undefined);
});

test("host.docs.characters: the drawer only with the switch and the game's system", () => {
  const docs = (extra) => readClientHost({ ...gmPage, host: { ...gmPage.host, docs: { creatable: [], ...extra } } }).docs;
  assert.deepEqual(docs({ characters: true, system: "pbta-system" }), { creatable: [], characters: true, system: "pbta-system" });
  assert.deepEqual(docs({ characters: true }), { creatable: [] });
  assert.deepEqual(docs({ characters: true, system: "Not A Plugin" }), { creatable: [] });
  assert.deepEqual(docs({ characters: "yes", system: "pbta-system" }), { creatable: [] });
});

test("host.docs.creatable: the subtypes the user may create, malformed ones left out", () => {
  const creatable = [
    { system: "pbta", type: "actor", subtype: "character", title: { en: "Character", de: "", fr: 3 } },
    { system: "pbta", type: "item", subtype: "move" },
    { system: "Bad System", type: "actor", subtype: "npc" },
    { system: "pbta", type: "actor" },
    "pbta/actor/pet",
  ];
  const host = readClientHost({ ...gmPage, host: { ...gmPage.host, docs: { creatable } } });
  assert.deepEqual(host.docs?.creatable, [
    { system: "pbta", type: "actor", subtype: "character", title: { en: "Character" } },
    { system: "pbta", type: "item", subtype: "move", title: {} },
  ]);
  assert.equal(host.docs?.access, undefined);
});

test("an offline host: the sync's providers, preferences for the page only", async () => {
  const uploads = [];
  const sync = {
    me: { user_id: 1 },
    fetchSources: async () => [{ id: "s", name: "Sigrun" }, { id: "t", name: "Tor" }],
    fetchProps: async () => [{ identifier: "crate" }],
    upload: async (file, x, y) => (uploads.push([x, y]), { object: { id: "o" } }),
  };
  const host = offlineClientHost(sync, {
    members: [{ userId: 2, name: "Mara" }],
    maxUploadMb: 20,
    prefs: { token_frame: "classic" },
    dicePrefs: { skin: "light" },
  });
  assert.deepEqual(host.identity.me, { userId: 1, role: "player", name: "", locked: false });
  assert.deepEqual(host.identity.members, [{ role: "player", userId: 2, name: "Mara" }]);
  // Offline there are no provider kinds, and the search narrows the sync's sources here.
  assert.deepEqual(await host.tokens?.list(), { kinds: [], sources: [{ id: "s", name: "Sigrun" }, { id: "t", name: "Tor" }] });
  assert.deepEqual(await host.tokens?.list({ q: "SIG" }), { kinds: [], sources: [{ id: "s", name: "Sigrun" }] });
  assert.equal(await host.tokens?.portrait("x"), null);
  assert.deepEqual(await host.props?.list(), [{ identifier: "crate" }]);
  assert.equal(host.files?.maxUploadMb, 20);
  assert.equal(host.files?.setCloth, undefined);
  assert.equal(host.files?.replace, undefined);
  await host.files?.upload(/** @type {any} */ ({}), 3, 4);
  assert.deepEqual(uploads, [[3, 4]]);
  // Stored nowhere: no load, no save.
  assert.deepEqual(host.prefs, { initial: { token_frame: "classic" }, dice: { initial: { skin: "light" } } });
  for (const provider of ["library", "rolls", "sheets"]) assert.equal(provider in host, false, provider);
  // Without preferences, no Appearance settings; a role from the page wins over the sync's.
  const denied = offlineClientHost({ me: { user_id: null } }, { role: "denied", loginUrl: "#login" });
  assert.deepEqual([denied.prefs, denied.files, denied.tokens, denied.identity.me.role, denied.identity.loginUrl], [null, null, undefined, "denied", "#login"]);
});

test("an offline host may read its preferences from an endpoint (the dev harness)", async (context) => {
  const requests = serve(context, [{ token_frame: "round" }]);
  const host = offlineClientHost({ me: { user_id: 1 } }, { prefs: { url: "dev-media/table-prefs.json", csrfToken: "", initial: null } });
  assert.deepEqual(await host.prefs?.load?.(), { token_frame: "round" });
  assert.equal(host.prefs?.dice, null);
  assert.deepEqual(requests.map((request) => request.url), ["dev-media/table-prefs.json"]);
});

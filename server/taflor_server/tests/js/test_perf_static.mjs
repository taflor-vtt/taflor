// static.mjs (tools/perf, the front server of `ab.mjs --static prod|prod-h2`): files from disk with
// nginx's headers, everything else proxied to the app, websockets too; over HTTP/1.1 and, with
// --tls, over HTTP/2 only (extended CONNECT for websockets). Against a small app of its own.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import http2 from "node:http2";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath } from "node:url";

const STATIC = fileURLToPath(new URL("../../tools/perf/static.mjs", import.meta.url));
const work = mkdtempSync(path.join(tmpdir(), "taflor-static-test-"));
const children = [];
after(() => {
  for (const child of children) child.kill("SIGKILL");
  rmSync(work, { recursive: true, force: true });
});

mkdirSync(path.join(work, "static", "table", "js"), { recursive: true });
mkdirSync(path.join(work, "media"));
writeFileSync(path.join(work, "static", "table", "js", "a.js"), "export const x = 1;\n");
writeFileSync(path.join(work, "static", "other.css"), "body {}\n");
writeFileSync(path.join(work, "media", "v.mp4"), "0123456789");
writeFileSync(path.join(work, "secret.txt"), "not served\n");

let openssl = true;
try {
  execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1", "-subj", "/CN=taflor-gate",
    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", path.join(work, "key.pem"), "-out", path.join(work, "cert.pem")], { stdio: "ignore" });
} catch {
  openssl = false;
}

const freePort = () =>
  new Promise((resolve) => {
    const probe = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });

/** The app: echoes requests as JSON; a websocket upgrade gets 101 and then echoes bytes. */
function startApp(port) {
  const app = http.createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => (body += chunk));
    request.on("end", () => {
      response.writeHead(201, { "X-App": "yes", "Set-Cookie": ["a=1", "b=2"], Connection: "keep-alive" });
      response.end(JSON.stringify({ method: request.method, url: request.url, headers: request.headers, body }));
    });
  });
  app.on("upgrade", (request, socket) => {
    app.upgraded = request.headers;
    const protocol = request.headers["sec-websocket-protocol"];
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n${protocol ? `Sec-WebSocket-Protocol: ${protocol}\r\n` : ""}\r\n`);
    socket.on("data", (data) => socket.write(`echo:${data}`));
  });
  return new Promise((resolve) => app.listen(port, "127.0.0.1", () => resolve(app)));
}

/** Starts static.mjs; resolves once it listens. */
async function startFront(port, appPort, tls) {
  const front = spawn("node", [STATIC, "--listen", `127.0.0.1:${port}`, "--app", `127.0.0.1:${appPort}`,
    "--static", `/static/=${path.join(work, "static")}`, "--media", `/media/=${path.join(work, "media")}`,
    ...(tls ? ["--tls", `${path.join(work, "cert.pem")},${path.join(work, "key.pem")}`] : [])], { stdio: ["ignore", "ignore", "pipe"] });
  children.push(front);
  await new Promise((resolve, reject) => {
    front.stderr.on("data", (chunk) => String(chunk).includes("static:") && resolve());
    front.on("exit", (code) => reject(new Error(`static.mjs exited with ${code}`)));
  });
  return front;
}

describe("over HTTP/1.1", () => {
  let base;
  let app;
  let appPort;
  before(async () => {
    const port = await freePort();
    appPort = await freePort();
    await startFront(port, appPort, false);
    base = `http://127.0.0.1:${port}`;
  });

  test("until the app is up, the connection closes without an answer", async () => {
    await assert.rejects(fetch(`${base}/page/`));
    app = await startApp(appPort);
  });

  test("files: types, cache headers, 304, ranges, 404, 405", async () => {
    let response = await fetch(`${base}/static/table/js/a.js?v=abc`);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "text/javascript");
    assert.equal(response.headers.get("cache-control"), "public, max-age=31536000, immutable");
    assert.equal(response.headers.get("x-content-type-options"), "nosniff");
    assert.equal(await response.text(), "export const x = 1;\n");
    const etag = response.headers.get("etag");
    assert.equal((await fetch(`${base}/static/table/js/a.js`)).headers.get("cache-control"), "no-cache");
    assert.equal((await fetch(`${base}/static/other.css`)).headers.get("cache-control"), null);
    assert.equal((await fetch(`${base}/static/table/js/a.js`, { headers: { "if-none-match": etag } })).status, 304);
    response = await fetch(`${base}/media/v.mp4`, { headers: { range: "bytes=2-4" } });
    assert.equal(response.status, 206);
    assert.equal(await response.text(), "234");
    assert.equal((await fetch(`${base}/media/v.mp4`, { headers: { range: "bytes=-3" } }).then((r) => r.text())), "789");
    assert.equal((await fetch(`${base}/media/v.mp4`, { headers: { range: "bytes=20-" } })).status, 416);
    assert.equal((await fetch(`${base}/static/none.js`)).status, 404);
    assert.equal((await fetch(`${base}/static/..%2fsecret.txt`)).status, 404);
    assert.equal((await fetch(`${base}/static/other.css`, { method: "POST", body: "x" })).status, 405);
  });

  test("the rest goes to the app as it came", async () => {
    const response = await fetch(`${base}/api/x?q=1`, { method: "POST", body: "hello", headers: { cookie: "sessionid=k" } });
    assert.equal(response.status, 201);
    assert.equal(response.headers.get("x-app"), "yes");
    assert.deepEqual(response.headers.getSetCookie(), ["a=1", "b=2"]);
    const seen = await response.json();
    assert.equal(seen.method, "POST");
    assert.equal(seen.url, "/api/x?q=1");
    assert.equal(seen.body, "hello");
    assert.equal(seen.headers.cookie, "sessionid=k");
    assert.equal(seen.headers["x-forwarded-proto"], undefined);
  });

  test("a websocket upgrade passes through", async () => {
    const socket = net.connect(Number(new URL(base).port), "127.0.0.1");
    socket.write("GET /ws/table/1/ HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n");
    const head = await new Promise((resolve) => socket.once("data", resolve));
    assert.match(String(head), /^HTTP\/1\.1 101/);
    socket.write("ping");
    assert.equal(String(await new Promise((resolve) => socket.once("data", resolve))), "echo:ping");
    socket.destroy();
    app.close();
    app.closeAllConnections();
  });
});

describe("over HTTP/2 with --tls", { skip: openssl ? false : "no openssl" }, () => {
  let origin;
  let app;
  let appPort;
  let session;
  const ca = () => readFileSync(path.join(work, "cert.pem"));
  /** One request on the session: headers, body. */
  const request = (headers, body) =>
    new Promise((resolve) => {
      const stream = session.request(headers);
      let data = "";
      let answer = null;
      stream.on("response", (value) => (answer = value));
      stream.on("data", (chunk) => (data += chunk));
      stream.on("end", () => resolve({ headers: answer, body: data }));
      stream.on("error", (error) => resolve({ error: error.code }));
      stream.end(body);
    });
  before(async () => {
    const port = await freePort();
    appPort = await freePort();
    await startFront(port, appPort, true);
    origin = `https://127.0.0.1:${port}`;
    session = http2.connect(origin, { ca: ca() });
    session.on("error", () => {});
  });
  after(() => session?.close());

  test("HTTP/2 by ALPN, extended CONNECT advertised, no HTTP/1.1, no trust without the certificate", async () => {
    const answer = await request({ ":path": "/page/" });
    assert.equal(answer.error, "ERR_HTTP2_STREAM_ERROR", "the app isn't up: the stream is refused");
    assert.equal(session.alpnProtocol, "h2");
    assert.equal(session.remoteSettings.enableConnectProtocol, true);
    // A client without HTTP/2 gets node's own refusal (HTTP/1.0 403), never a file.
    const { default: https } = await import("node:https");
    const old = await new Promise((resolve, reject) => https.get(`${origin}/static/other.css`, { ca: ca() }, resolve).on("error", reject));
    old.resume();
    assert.equal(old.statusCode, 403);
    assert.equal(old.httpVersion, "1.0");
    await assert.rejects(new Promise((resolve, reject) => http2.connect(origin).on("connect", resolve).on("error", reject)));
    app = await startApp(appPort);
  });

  test("files with the same headers as over HTTP/1.1", async () => {
    let answer = await request({ ":path": "/static/table/js/a.js?v=abc" });
    assert.equal(answer.headers[":status"], 200);
    assert.equal(answer.headers["content-type"], "text/javascript");
    assert.equal(answer.headers["cache-control"], "public, max-age=31536000, immutable");
    assert.equal(answer.body, "export const x = 1;\n");
    answer = await request({ ":path": "/static/table/js/a.js", "if-none-match": answer.headers.etag });
    assert.equal(answer.headers[":status"], 304);
    answer = await request({ ":path": "/media/v.mp4", range: "bytes=2-4" });
    assert.equal(answer.headers[":status"], 206);
    assert.equal(answer.body, "234");
    assert.equal((await request({ ":path": "/static/..%2fsecret.txt" })).headers[":status"], 404);
    assert.equal((await request({ ":path": "/static/other.css", ":method": "POST" }, "x")).headers[":status"], 405);
  });

  test("the app gets Host and nginx's forwarded headers, no pseudo-headers; hop-by-hop answers are dropped", async () => {
    const answer = await request({ ":path": "/api/x?q=1", ":method": "POST", cookie: "sessionid=k" }, "hello");
    assert.equal(answer.headers[":status"], 201);
    assert.equal(answer.headers.connection, undefined);
    assert.deepEqual(answer.headers["set-cookie"], ["a=1", "b=2"]);
    const seen = JSON.parse(answer.body);
    const authority = new URL(origin).host;
    assert.equal(seen.method, "POST");
    assert.equal(seen.url, "/api/x?q=1");
    assert.equal(seen.body, "hello");
    assert.equal(seen.headers.host, authority);
    assert.equal(seen.headers["x-forwarded-proto"], "https");
    assert.equal(seen.headers["x-forwarded-host"], authority);
    assert.equal(seen.headers["x-forwarded-for"], "127.0.0.1");
    assert.equal(seen.headers.cookie, "sessionid=k");
    assert.ok(!Object.keys(seen.headers).some((name) => name.startsWith(":")));
  });

  test("a websocket by extended CONNECT becomes an upgrade to the app", async () => {
    const stream = session.request({ ":method": "CONNECT", ":protocol": "websocket", ":path": "/ws/table/1/", ":scheme": "https",
      ":authority": new URL(origin).host, "sec-websocket-version": "13", "sec-websocket-protocol": "taflor", cookie: "sessionid=k" });
    const answer = await new Promise((resolve) => stream.once("response", resolve));
    assert.equal(answer[":status"], 200);
    assert.equal(answer["sec-websocket-protocol"], "taflor");
    assert.equal(app.upgraded.upgrade, "websocket");
    assert.equal(app.upgraded["sec-websocket-version"], "13");
    assert.ok(app.upgraded["sec-websocket-key"]);
    assert.equal(app.upgraded["x-forwarded-proto"], "https");
    assert.equal(app.upgraded.cookie, "sessionid=k");
    stream.write("ping");
    assert.equal(String(await new Promise((resolve) => stream.once("data", resolve))), "echo:ping");
    stream.close();
    app.close();
    app.closeAllConnections();
  });
});

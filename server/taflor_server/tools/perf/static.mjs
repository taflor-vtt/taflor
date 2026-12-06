// The front server of an A/B side in `ab.mjs --static prod`: what a production host's web server
// (nginx, for one) does in front of the app. It serves the collected
// static files and the media from disk and proxies everything else, websockets included, to
// the app server (daphne).
//
//   node static.mjs --listen 127.0.0.1:8124 --app 127.0.0.1:8125 \
//     --static /static/=<STATIC_ROOT> --media /media/=<MEDIA_ROOT> [--tls <cert.pem>,<key.pem>]
//
// Files are answered as nginx answers them: Content-Type by extension, Content-Length,
// Last-Modified and an ETag (mtime and size), 304 on If-None-Match / If-Modified-Since, single
// byte ranges (audio and video seek with them), HEAD, `X-Content-Type-Options: nosniff`, 404 for
// what isn't there (no fallback to the app). Cache-Control: a versioned URL (`?v=`) is
// `public, max-age=31536000, immutable`; the rest of /static/table/ is `no-cache` (revalidate,
// as PhaseSix sends it); other files get none. The load phase of the tools runs with the browser
// cache off either way.
//
// Without --tls: HTTP/1.1 without TLS (ab.mjs --static prod), requests passed on as they came.
// With --tls (ab.mjs --static prod-h2): HTTP/2 over TLS only (allowHTTP1 off, as a browser picks h2
// by ALPN anyway), with the certificate given (ab.mjs makes a self-signed one per run). The app
// gets what nginx sends behind TLS: Host from :authority and X-Forwarded-Proto/-Host/-For (the
// app trusts them with TABLE_BEHIND_PROXY). Websockets run over HTTP/2 too, by extended CONNECT
// (RFC 8441, SETTINGS_ENABLE_CONNECT_PROTOCOL): each such stream becomes an HTTP/1.1 upgrade to
// the app, with a key of its own, and the frames pass through unchanged. No separate listener.
//
// Until the app answers, a request's connection is closed without a response, so a client
// waiting for the server to come up sees "not up yet" rather than an error page.
import { randomBytes } from "node:crypto";
import { createReadStream, readFileSync, statSync } from "node:fs";
import http from "node:http";
import http2 from "node:http2";
import net from "node:net";
import path from "node:path";

const args = process.argv.slice(2);
const option = (name) => {
  const index = args.indexOf(`--${name}`);
  if (index < 0) throw new Error(`static.mjs: --${name} is required`);
  return args[index + 1];
};
const hostPort = (value) => {
  const at = value.lastIndexOf(":");
  return { host: value.slice(0, at), port: Number(value.slice(at + 1)) };
};
const mount = (value) => {
  const at = value.indexOf("=");
  return { prefix: value.slice(0, at), root: path.resolve(value.slice(at + 1)) };
};
const TLS = args.includes("--tls") ? option("tls").split(",") : null;
const LISTEN = hostPort(option("listen"));
const APP = hostPort(option("app"));
const MOUNTS = [mount(option("static")), mount(option("media"))];

const TYPES = {
  ".css": "text/css",
  ".gif": "image/gif",
  ".glb": "model/gltf-binary",
  ".gltf": "model/gltf+json",
  ".html": "text/html",
  ".ico": "image/x-icon",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".js": "text/javascript",
  ".json": "application/json",
  ".map": "application/json",
  ".mjs": "text/javascript",
  ".mp3": "audio/mpeg",
  ".mp4": "video/mp4",
  ".ogg": "audio/ogg",
  ".otf": "font/otf",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".ttf": "font/ttf",
  ".txt": "text/plain",
  ".wasm": "application/wasm",
  ".wav": "audio/wav",
  ".webm": "video/webm",
  ".webp": "image/webp",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};
// nginx's charset for text types is off by default; Django sends utf-8 for these. Either way the
// browser decodes modules as UTF-8.
const typeOf = (file) => TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream";

/** The file a URL path names below a mount, or null (outside every mount, or escaping it). */
function fileFor(pathname) {
  for (const { prefix, root } of MOUNTS) {
    if (!pathname.startsWith(prefix)) continue;
    let relative;
    try {
      relative = decodeURIComponent(pathname.slice(prefix.length));
    } catch {
      return { root, file: null };
    }
    const file = path.resolve(root, relative);
    return { root, file: file === root || !file.startsWith(root + path.sep) ? null : file };
  }
  return null;
}

function serveFile(request, response, url, file) {
  let stat;
  try {
    stat = file && statSync(file);
  } catch {
    stat = null;
  }
  if (!stat || !stat.isFile()) {
    response.writeHead(404, { "Content-Type": "text/plain", "X-Content-Type-Options": "nosniff" });
    response.end("not found\n");
    return;
  }
  const etag = `"${Math.floor(stat.mtimeMs / 1000).toString(16)}-${stat.size.toString(16)}"`;
  const modified = new Date(Math.floor(stat.mtimeMs / 1000) * 1000).toUTCString();
  const headers = {
    "Content-Type": typeOf(file),
    "Last-Modified": modified,
    ETag: etag,
    "Accept-Ranges": "bytes",
    "X-Content-Type-Options": "nosniff",
  };
  if (url.searchParams.has("v")) headers["Cache-Control"] = "public, max-age=31536000, immutable";
  else if (url.pathname.startsWith("/static/table/")) headers["Cache-Control"] = "no-cache";

  const match = request.headers["if-none-match"];
  const since = request.headers["if-modified-since"];
  if (match ? match.split(",").map((tag) => tag.trim()).includes(etag) : since && Date.parse(since) >= Date.parse(modified)) {
    response.writeHead(304, headers);
    response.end();
    return;
  }
  let start = 0;
  let end = stat.size - 1;
  let status = 200;
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range ?? "");
  if (range && (range[1] || range[2])) {
    if (range[1]) {
      start = Number(range[1]);
      if (range[2]) end = Math.min(Number(range[2]), end);
    } else {
      start = Math.max(0, stat.size - Number(range[2]));
    }
    if (start > end || start >= stat.size) {
      response.writeHead(416, { ...headers, "Content-Range": `bytes */${stat.size}` });
      response.end();
      return;
    }
    status = 206;
    headers["Content-Range"] = `bytes ${start}-${end}/${stat.size}`;
  }
  headers["Content-Length"] = String(stat.size ? end - start + 1 : 0);
  response.writeHead(status, headers);
  if (request.method === "HEAD" || !stat.size) {
    response.end();
    return;
  }
  const stream = createReadStream(file, { start, end });
  stream.on("error", () => response.destroy());
  stream.pipe(response);
}

const agent = new http.Agent({ keepAlive: true, maxSockets: 64 });

/** Headers that belong to one HTTP/1.1 connection, which HTTP/2 forbids. */
const HOP_BY_HOP = new Set(["connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te", "http2-settings"]);

/** The headers for the app: over HTTP/2 the request's without pseudo-headers, plus nginx's forwarded ones. */
function appHeaders(request) {
  if (!TLS) return request.headers;
  const headers = {};
  for (const [name, value] of Object.entries(request.headers)) {
    if (!name.startsWith(":") && !HOP_BY_HOP.has(name)) headers[name] = value;
  }
  headers.host = request.headers[":authority"];
  headers["x-forwarded-proto"] = "https";
  headers["x-forwarded-host"] = headers.host;
  headers["x-forwarded-for"] = request.socket?.remoteAddress ?? "";
  return headers;
}

/** Ends a request without an answer: the connection over HTTP/1.1, the stream over HTTP/2. */
function refuse(request, response) {
  if (TLS) request.stream?.close(http2.constants.NGHTTP2_REFUSED_STREAM);
  else if (!response.headersSent) response.socket?.destroy();
  else response.destroy();
}

function proxy(request, response) {
  const upstream = http.request(
    { host: APP.host, port: APP.port, method: request.method, path: request.url, headers: appHeaders(request), agent },
    (answer) => {
      if (TLS) {
        const headers = {};
        for (const [name, value] of Object.entries(answer.headers)) if (!HOP_BY_HOP.has(name)) headers[name] = value;
        response.writeHead(answer.statusCode ?? 502, headers);
      } else {
        response.writeHead(answer.statusCode ?? 502, answer.rawHeaders);
      }
      answer.pipe(response);
    },
  );
  upstream.on("error", () => {
    // The app isn't up (yet) or went away: no answer, so a waiting client tries again.
    if (!response.headersSent) refuse(request, response);
    else response.destroy();
  });
  request.pipe(upstream);
}

/**
 * A websocket over HTTP/2 (extended CONNECT, `:protocol: websocket`): an HTTP/1.1 upgrade to the
 * app with the stream's headers; on the app's 101 the stream gets 200 (with the subprotocol and
 * extensions the app chose) and the bytes pass through both ways.
 */
function websocketOverH2(stream, headers) {
  if (headers[":protocol"] !== "websocket") {
    stream.respond({ ":status": 501 });
    stream.end();
    return;
  }
  const forwarded = appHeaders({ headers, socket: stream.session?.socket });
  const lines = [`GET ${headers[":path"]} HTTP/1.1`, "Upgrade: websocket", "Connection: Upgrade", `Sec-WebSocket-Key: ${randomBytes(16).toString("base64")}`];
  for (const [name, value] of Object.entries(forwarded)) {
    if (name === "sec-websocket-key") continue;
    for (const one of [value].flat()) lines.push(`${name}: ${one}`);
  }
  const upstream = net.connect(APP.port, APP.host, () => upstream.write(`${lines.join("\r\n")}\r\n\r\n`));
  let head = Buffer.alloc(0);
  const onHead = (chunk) => {
    head = Buffer.concat([head, chunk]);
    const end = head.indexOf("\r\n\r\n");
    if (end < 0) return;
    upstream.off("data", onHead);
    const [status, ...fields] = head.subarray(0, end).toString("latin1").split("\r\n");
    if (Number(status.split(" ")[1]) !== 101) {
      stream.respond({ ":status": Number(status.split(" ")[1]) || 502 });
      stream.end();
      upstream.destroy();
      return;
    }
    const answer = { ":status": 200 };
    for (const field of fields) {
      const at = field.indexOf(":");
      const name = field.slice(0, at).trim().toLowerCase();
      if (name === "sec-websocket-protocol" || name === "sec-websocket-extensions") answer[name] = field.slice(at + 1).trim();
    }
    stream.respond(answer);
    const rest = head.subarray(end + 4);
    if (rest.length) stream.write(rest);
    upstream.pipe(stream);
    stream.pipe(upstream);
  };
  upstream.on("data", onHead);
  const close = () => {
    upstream.destroy();
    if (!stream.destroyed) stream.close();
  };
  upstream.on("error", () => (stream.headersSent ? close() : stream.close(http2.constants.NGHTTP2_REFUSED_STREAM)));
  upstream.on("close", close);
  stream.on("error", close);
  stream.on("close", close);
}

const handle = (request, response) => {
  const url = new URL(request.url ?? "/", "http://front");
  const target = fileFor(url.pathname);
  if (!target) return proxy(request, response);
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.writeHead(405, { Allow: "GET, HEAD" });
    response.end();
    return;
  }
  serveFile(request, response, url, target.file);
};

const server = TLS
  ? http2.createSecureServer({ cert: readFileSync(TLS[0]), key: readFileSync(TLS[1]), allowHTTP1: false, settings: { enableConnectProtocol: true } }, handle)
  : http.createServer(handle);
// Over HTTP/2 a CONNECT comes as "connect" (without a listener node answers it 405 itself).
if (TLS) server.on("connect", (request) => websocketOverH2(request.stream, request.headers));

// Websockets over HTTP/1.1: the request line and headers as they came, then both directions piped
// through.
server.on("upgrade", (request, socket, head) => {
  const upstream = net.connect(APP.port, APP.host, () => {
    const lines = [`${request.method} ${request.url} HTTP/${request.httpVersion}`];
    for (let i = 0; i < request.rawHeaders.length; i += 2) lines.push(`${request.rawHeaders[i]}: ${request.rawHeaders[i + 1]}`);
    upstream.write(`${lines.join("\r\n")}\r\n\r\n`);
    if (head?.length) upstream.write(head);
    upstream.pipe(socket);
    socket.pipe(upstream);
  });
  const close = () => {
    upstream.destroy();
    socket.destroy();
  };
  upstream.on("error", close);
  socket.on("error", close);
  upstream.on("close", close);
  socket.on("close", close);
});

if (!TLS) server.keepAliveTimeout = 75_000;
server.listen(LISTEN.port, LISTEN.host, () => console.error(`static: ${TLS ? "https (h2)" : "http"} ${LISTEN.host}:${LISTEN.port} → app ${APP.host}:${APP.port}`));
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(signal, () => process.exit(0));

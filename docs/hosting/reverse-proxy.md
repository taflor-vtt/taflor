---
id: reverse-proxy
summary: Running Taflor behind Caddy or nginx with TLS, the trusted proxies, HSTS, and running without TLS.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Reverse proxy and TLS { #reverse-proxy }

Taflor serves plain HTTP on `127.0.0.1:8000`. A reverse proxy in front of it terminates TLS and
passes every request on, the table's WebSocket included.

## What Taflor needs to know { #settings }

Three settings in `.env` describe the proxy ([Settings](settings-reference.md#https)):

- `TABLE_BEHIND_PROXY=true` makes Taflor trust the proxy's `X-Forwarded-Proto` and
  `X-Forwarded-Host`. Without it, logins fail the CSRF check and the table's socket uses `ws://`.
  Set it only behind such a proxy, because a client could send those headers itself.
- `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` name the public address, the second with its scheme
  (`https://table.example.org`).
- `TABLE_TRUSTED_PROXIES` names the address the proxy's requests come from, as Taflor sees it.
  Then Taflor counts its limits per browser, not per proxy, for example the failed logins.

With the published port of `compose.yaml`, the proxy's address inside the container is usually the
gateway of the Compose network, not `127.0.0.1`:

```sh
docker network inspect taflor_default --format '{{(index .IPAM.Config 0).Gateway}}'
```

Name only the proxy, never a network that clients share. When the setting is empty, Taflor can't
tell the browsers apart, so its limits per address can't protect the logins.

Since 1.9 Taflor sends its static files and the text files of plugins (up to 5 MB) compressed with
gzip, so the proxy has nothing to do for them. Taflor leaves its pages and the answers of its API
uncompressed on purpose, since the size of a compressed answer can tell something about a secret in
it. Leave compression off for them in the proxy too.

## Caddy { #caddy }

Caddy gets its certificate by itself:

```text
table.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

## nginx { #nginx }

nginx needs the upgrade headers for the WebSocket, and a body size above the largest upload.
The largest is a game archive on the import page, up to 2,000 MB by default
(`import.max_archive_mb`, [Settings](settings-reference.md#instance-settings)). A file on the
table (`TABLE_MAX_UPLOAD_MB`, [Files](settings-reference.md#files)) or a plugin archive may be up to
50 MB by default. When you raise one of these limits, `client_max_body_size` has to stay above the
largest of them:

```nginx
server {
    listen 443 ssl;
    server_name table.example.org;
    # ssl_certificate and ssl_certificate_key as usual
    client_max_body_size 2100m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 1h;
    }
}
```

A smaller limit, such as `60m`, is fine when you import large games on the server with
`taflor game import` instead of the page ([Import a game](backup.md#import)). Leave some room above
`TABLE_MAX_UPLOAD_MB`, since the request is a little larger than the file: `150m` for a limit of 140.
`proxy_read_timeout` keeps idle table connections open. Caddy sets no limit for either.

## HSTS { #hsts }

Once HTTPS works, `SECURE_HSTS_SECONDS` tells browsers to use nothing else for the instance. Start
with a small value such as `3600`, since a browser keeps it. `SECURE_SSL_REDIRECT=true` sends plain
HTTP requests to HTTPS, where the proxy doesn't do that itself.

## Without TLS { #without-tls }

On a LAN, or for a first try on `localhost`, the instance can run over plain HTTP. Set
`TABLE_SECURE_COOKIES=false`, leave `TABLE_BEHIND_PROXY` out and open `http://localhost:8000/`.
Without that setting the browser keeps no login cookie, because Taflor marks it as HTTPS only. Use
this only where nobody else can listen in: passwords and the session go over the network
unencrypted. [In a local network](lan.md) has the whole recipe for players on other devices.

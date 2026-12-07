---
id: standalone
summary: The standalone image and compose.yaml. Every environment variable, the entrypoint's commands, the volume, the health check and the instance settings with their TAFLOR_ variables.
kind: reference
since: 0.8.0
applies_to: pre-release
---

# Standalone image { #standalone }

The standalone Taflor is the image `lorebase.eu/sven/taflor` (amd64 only), started with the
`compose.yaml` of the repository's root. [Self-hosting](../how-to/operations.md) shows how to run
it. This page lists what you can set. Every variable goes into the `.env` next to `compose.yaml`.

## compose.yaml { #compose }

| variable | what | default |
|---|---|---|
| `POSTGRES_PASSWORD` | the database password, for PostgreSQL and for Taflor. Required | none |
| `TAFLOR_VERSION` | the image tag: a release such as `0.8.0`, or `latest` | `latest` |
| `TAFLOR_BIND`, `TAFLOR_PORT` | the address and port Compose publishes Taflor's port 8000 on | `127.0.0.1`, `8000` |

Compose sets `DATABASE_HOST`, `DATABASE_NAME`, `DATABASE_USER` and `DATABASE_PASSWORD` for the
`db` service itself. The two volumes are `data` (Taflor's `/data`) and `db` (PostgreSQL's
`/var/lib/postgresql`).

## Taflor's settings { #settings }

Taflor reads its settings from the environment (`taflor_server/standalone/settings.py`). A flag
takes `true` or `false` (also `1`, `yes`, `on` and their opposites), a list is comma-separated.

### Required { #required }

| variable | what |
|---|---|
| `SECRET_KEY` | Django's secret key, a long random string. Changing it ends every session. Required unless `DEBUG` |
| `ALLOWED_HOSTS` | the names the instance is reached by (`table.example.org`). `compose.yaml` passes `localhost,127.0.0.1` when it is not set |

### HTTPS and the proxy { #https }

| variable | what | default |
|---|---|---|
| `TABLE_BEHIND_PROXY` | trust `X-Forwarded-Proto` and `X-Forwarded-Host` from a proxy that terminates TLS. Only behind such a proxy | false |
| `CSRF_TRUSTED_ORIGINS` | the public origins with scheme (`https://table.example.org`), for the login forms | none |
| `TABLE_SECURE_COOKIES` | session and CSRF cookies over HTTPS only. Off only for plain HTTP on purpose (a LAN) | true, false with `DEBUG` |
| `TABLE_TRUSTED_PROXIES` | the proxies whose `X-Forwarded-For` names the client: addresses or networks (`172.18.0.1`, `10.0.0.0/8`). Name only proxies, never a network clients sit in. A bad entry stops the start | none: the client is the connection's address |
| `SECURE_SSL_REDIRECT` | send plain HTTP requests to HTTPS | false |
| `SECURE_HSTS_SECONDS` | how long browsers use only HTTPS for the instance. Start small, since a browser keeps it | `0` |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | extend HSTS to every subdomain, and allow the preload list. Both bind more than this instance | false |

### Processes { #processes }

| variable | what | default |
|---|---|---|
| `TAFLOR_WORKERS` | hypercorn's worker processes. More than one needs `REDIS_URL`, else the start stops with a message | `1` |
| `REDIS_URL` | Redis for the channel layer and the cache (`redis://redis:6379/0`), the multi-process model (SPEC §2.2) | none: in memory, one process |

### The table page { #table-page }

| variable | what | default |
|---|---|---|
| `TABLE_CSP` | the table page's Content Security Policy: `report-only`, `enforce` or `false` | `report-only` |
| `TABLE_STATIC_ORIGIN`, `TABLE_MEDIA_ORIGIN` | another origin the static files or the uploads come from, for the policy | the origin of an absolute `STATIC_URL` or `MEDIA_URL` |
| `TABLE_FRAMES_ORIGIN` | where plugin frames come from | `/plugin-frames/` on the table's own host |
| `TAFLOR_PLUGIN_BUNDLES` | the bundled plugins' pre-built bundles: `auto` (unless `DEBUG`), `on` or `off` | `auto` |

### Files { #files }

| variable | what | default |
|---|---|---|
| `STATIC_URL`, `MEDIA_URL` | where the static files and the uploads are served | `static/`, `/media/` |
| `MEDIA_ROOT` | where uploads are stored. Leave it unset: everything in it is served, so it must never be `/data` itself, which holds private files | `/data/media` |
| `POLY_PIZZA_API_KEY`, `SKETCHFAB_API_TOKEN` | keys for importing 3D props from these sites in the admin. Without a key the site isn't offered | none |

The image sets `TABLE_DATA_DIR=/data` and `STATIC_ROOT=/var/lib/taflor/static`. The static files
belong to the image's version, so they live in the image, not in the volume. Don't change these
two.

### Development { #development }

| variable | what | default |
|---|---|---|
| `DEBUG` | Django's debug mode. Never on a reachable instance | false |
| `TABLE_HOST` | the dotted path of the `TableHost` (see [Host interface](host.md)) | `taflor_server.host.DefaultHost` |

## The image { #image }

- Python 3.14 on Debian slim, with Taflor, its locked dependencies and the `redis` extra, and
  without development tools. The bundled plugins' bundles and the static files are built in.
- It runs as the user `taflor` (uid and gid 10001), so a host directory mounted at `/data` has to
  belong to 10001.
- `/data` is the volume: the uploads in `media/`, the backups of `taflor backup` in `backups/`,
  and the setup token in `setup-token` until the wizard has finished. Only `media/` is served.
- Port 8000, served by hypercorn. The uploads and the static files are served by the same process.
- The image's `HEALTHCHECK` asks `/healthz` every 30 seconds.

### Entrypoint { #entrypoint }

| command | what it does |
|---|---|
| `serve` (the default) | `taflor serve --migrate` on port 8000: checks the process model, applies the migrations, prints the setup token while setup is open, then serves with `TAFLOR_WORKERS` processes |
| `migrate`, `createadmin`, `setup`, `doctor`, `backup`, `manage` | runs that command of `taflor` ([Commands](../how-to/operations.md#commands)) |
| anything else | runs as given, for example `sh` |

In a running container, call `taflor` directly: `docker compose exec taflor taflor doctor`.

### /healthz { #healthz }

`GET /healthz` answers 200 with `{"status": "ok", "checks": {name: state}}` while the instance
works, 503 with `"status": "fail"` otherwise. Each state is `ok`, `warn` or `fail`.

| check | fails when |
|---|---|
| `database` | PostgreSQL doesn't answer |
| `data_dir` | `/data` is not a writable directory, or `MEDIA_ROOT` would serve it |
| `disk` | less than 256 MiB are free on the data volume. Under 2 GiB it warns |
| `redis` | `REDIS_URL` is set and Redis doesn't answer |

The answer names no paths or errors. Those go to the log. Like every request, it needs a `Host` from
`ALLOWED_HOSTS`.

## Instance settings { #instance-settings }

What the setup wizard and the admin pages store about the instance (its name, its address, the
sign-in methods) is kept in the database, as instance settings with dotted keys (`instance.name`).
An environment variable overrides each of them and locks it in the interface (SPEC §2.1):
`TAFLOR_` and the key in capitals, with `_` for each dot. So `TAFLOR_INSTANCE_NAME=Nordlicht` sets
`instance.name`. Only the keys below read the environment, each by its type: text is taken as
it stands (`TAFLOR_INSTANCE_NAME=2026` is the name "2026"), a list is JSON (`["password"]`) or
separated by commas (`password,game-account`). A value that doesn't fit its type is ignored with
a warning in the log. Other `TAFLOR_` variables, such as `TAFLOR_WORKERS` or
`TAFLOR_PLUGIN_BUNDLES`, are settings of the process and no instance settings.

| key | type | set by | what it is |
|---|---|---|---|
| `instance.name` | text | wizard | the instance's name |
| `instance.public_url` | text | wizard | the address players open, such as `https://table.example.org`, without a trailing `/`. Invite links from the wizard use it |
| `instance.language` | text | wizard | the default language, `en` or `de` |
| `instance.time_zone` | text | wizard | an IANA time zone, such as `Europe/Berlin` |
| `auth.methods` | list | wizard | the sign-in methods: `password`, and `game-account` while game accounts are on. Default: both |
| `games.creators` | text | admin pages | who may create games: `users` (every instance account, the default) or `admins` |

The setup wizard keeps its own state in two more keys, which no environment variable sets:
`setup.completed_at` (when the wizard finished, empty while setup is open) and
`setup.token_digest` (the SHA-256 digest of the setup token, deleted when setup finishes).

`instance.language` and `instance.time_zone` are stored, but no page uses them yet: the pages
follow the browser's language, and times are UTC.

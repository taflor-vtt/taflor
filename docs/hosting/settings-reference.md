---
id: standalone
summary: The standalone image and compose.yaml. Every environment variable, the entrypoint's commands, the volume, the health check, mail, the operator file taflor.toml with its presets, the instance settings with their TAFLOR_ variables and the management pages.
kind: reference
since: 0.8.0
applies_to: pre-release
---

# Standalone image { #standalone }

The standalone Taflor is the image `lorebase.eu/sven/taflor` (amd64 only), started with the
`compose.yaml` in the repository's root. [Installing with Docker](docker.md) shows how to run it.
This page lists what you can set. Every variable goes into the `.env` next to `compose.yaml`.

## compose.yaml { #compose }

| variable | what | default |
|---|---|---|
| `POSTGRES_PASSWORD` | the database password, for PostgreSQL and for Taflor. Required | none |
| `TAFLOR_VERSION` | the image tag: a release such as `1.13.0`, or `latest` | `latest` |
| `TAFLOR_BIND`, `TAFLOR_PORT` | the address and port Compose publishes Taflor's port 8000 on | `127.0.0.1`, `8000` |

Compose sets `DATABASE_HOST`, `DATABASE_NAME`, `DATABASE_USER` and `DATABASE_PASSWORD` for the
`db` service itself. The two volumes are `data` (Taflor's `/data`) and `db` (PostgreSQL's
`/var/lib/postgresql`).

## Taflor's settings { #settings }

Taflor reads its settings from the environment (`taflor_server/standalone/settings.py`). A flag
takes `true` or `false` (also `1`, `yes`, `on` and their opposites). A list is comma-separated.

### Hosts and the secret key { #required }

| variable | what | default |
|---|---|---|
| `ALLOWED_HOSTS` | the names the instance is reached by (`table.example.org`). Taflor answers 400 to any other name. Required: `compose.yaml` passes `localhost,127.0.0.1` when it is not set | none |
| `SECRET_KEY` | Django's secret key, a long random string. Changing it ends every session | generated into `secret-key` in the data directory on the first start ([The secret key](unattended.md#secret-key)), a fixed development key with `DEBUG` |

### Secrets from files { #secret-files }

`SECRET_KEY`, `DATABASE_PASSWORD`, `REDIS_URL`, `EMAIL_URL`, `POLY_PIZZA_API_KEY`,
`SKETCHFAB_API_TOKEN`, `TAFLOR_ADMIN_PASSWORD`, the variable of every [instance
setting](#instance-settings) and the client secrets of OIDC providers can each come from a file:
the same name with `_FILE` at the end names it (`SECRET_KEY_FILE=/run/secrets/taflor_secret_key`).
A line break at the end of the file is dropped. The start stops when both the variable and its
`_FILE` are set, or when the file can't be read ([Secrets from files](unattended.md#secret-files)).

### Unattended setup { #unattended }

| variable | what | default |
|---|---|---|
| `TAFLOR_ADMIN_USERNAME` | on a new instance, the first start creates this instance admin and completes setup, without the wizard ([Unattended setup](unattended.md)) | none: the wizard |
| `TAFLOR_ADMIN_PASSWORD` | its password, which has to pass the password rules. Needed unless an instance admin of that name exists | none |
| `TAFLOR_ADMIN_EMAIL` | its e-mail address | none |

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
| `TABLE_CSP` | the table page's Content Security Policy: `enforce`, `report-only` or `false` | `enforce` |
| `TABLE_STATIC_ORIGIN`, `TABLE_MEDIA_ORIGIN` | another origin the static files or the uploads come from, for the policy | the origin of an absolute `STATIC_URL` or `MEDIA_URL` |
| `TABLE_FRAMES_ORIGIN` | where plugin frames come from | `/plugin-frames/` on the table's own host |
| `TAFLOR_PLUGIN_BUNDLES` | the bundled plugins' pre-built bundles: `auto` (unless `DEBUG`), `on` or `off` | `auto` |

### Files { #files }

| variable | what | default |
|---|---|---|
| `STATIC_URL`, `MEDIA_URL` | where the static files and the uploads are served | `static/`, `/media/` |
| `MEDIA_ROOT` | where uploads are stored. Leave it unset: everything in it is served, so it must never be `/data` itself, which holds private files | `/data/media` |
| `TABLE_MAX_UPLOAD_MB` | the largest file on a table in MB (MiB), a whole number of 1 or more. Anything else stops the start. See [Large files](#large-files). Since 1.10 | `50` |
| `POLY_PIZZA_API_KEY`, `SKETCHFAB_API_TOKEN` | keys for importing 3D objects from these sites on the management screens. Without a key the site isn't offered | none |
| `TAFLOR_CONFIG` | the path of the operator file ([taflor.toml](#taflor-toml)) | `/data/taflor.toml` |

The image sets `TABLE_DATA_DIR=/data` and `STATIC_ROOT=/var/lib/taflor/static`. The static files
belong to the image's version, so they live in the image, not in the volume. Don't change these
two. An installation without Docker has to set `TABLE_DATA_DIR` and refuses to start without it,
except with `DEBUG` ([Installing without Docker](without-docker.md#install)).

#### Large files { #large-files }

`TABLE_MAX_UPLOAD_MB=140` lets the game masters upload maps of 130 MB, for example. Check these
points when you raise the limit:

- The reverse proxy has to take requests of that size
  ([nginx](reverse-proxy.md#nginx)).
- While an upload runs, Taflor needs about twice the file's size as free space in the temporary
  folder (`/tmp`, or the folder `TMPDIR` names). If that folder is in memory (tmpfs), the space counts
  as memory.
- An image that is stored unchanged needs no memory for the file, neither at the upload and the import
  of a game nor at downloads, copies on the table and the game export. An image that Taflor has to
  turn or scale down ([Stored images](../extending/reference/host.md#stored-images)) is decoded, and
  so is a game's cover. For a moment a WebP of 130 MB with 45 megapixels takes about 850 MB that way.
  Taflor also reads a WebP whole, which takes about twice the file's size, if its structure is damaged or
  unusual.
- Games with several such maps soon pass the 512 MiB up to which the page exports a game. Larger ones
  are exported on the command line ([Export a game](backup.md#export)).
- An instance that imports such a game needs a limit at least as high, else it refuses the archive.

### Mail { #mail }

| variable | what | default |
|---|---|---|
| `EMAIL_URL` | the mail server for the password reset of instance accounts and `taflor doctor --send-test-mail`. Taflor sends no other mail: invites stay links, and game accounts have no reset | none: no mail, no reset |

`EMAIL_URL` takes three forms:

- `smtp://user:password@host:port?from=taflor@example.org`: SMTP with STARTTLS, port 587 unless
  the URL names one. `starttls=false` turns STARTTLS off, for a relay on the same machine (port 25
  then).
- `smtps://user:password@host:port?from=taflor@example.org`: SMTP over TLS, port 465 unless the URL
  names one.
- `console://`: the mails go to the log, for a test.

User and password are optional. Write `@`, `:` and `/` in them percent-encoded (`%40`, `%3A`,
`%2F`). The sender is `from`, or the user when that is an address. A URL Taflor can't use stops the
start, and the message never repeats the URL, since it may hold the password.

The reset needs `instance.public_url` as well ([Instance settings](#instance-settings)): the link
in the mail points there, never to the host a request named. Without `EMAIL_URL` or without the
public address the login page offers no reset, and the reset pages answer 404. The reset page
answers the same for every address and sends the mail after the answer. It takes at most 3
requests an hour for an address from one client, 10 for an address from all clients, and 10 from
one client.

### Development { #development }

| variable | what | default |
|---|---|---|
| `DEBUG` | Django's debug mode. Never on a reachable instance | false |
| `TABLE_HOST` | the dotted path of the `TableHost` (see [Host interface](../extending/reference/host.md)) | `taflor_server.standalone.characters.host.CharactersHost` |

## The image { #image }

- Python 3.14 on Debian slim, with Taflor, its locked dependencies and the `redis` extra, and
  without development tools. The bundled plugins' bundles and the static files are built in.
- It runs as the user `taflor` (uid and gid 10001), so a host directory mounted at `/data` has to
  belong to 10001.
- `/data` is the volume: the uploads in `media/`, the backups of `taflor backup` in `backups/`,
  the server extensions in `extensions/` ([Server extensions](extensions.md#files)), the
  generated secret key in `secret-key` when `SECRET_KEY` is not set, and the setup token in
  `setup-token` until the wizard has finished. Only `media/` is served.
- `uv` and `git`, which `taflor extension` uses to install server extensions.
- Port 8000, served by hypercorn. The same process serves the uploads and the static files.
- The image's `HEALTHCHECK` asks `/healthz` every 30 seconds.

### Entrypoint { #entrypoint }

| command | what it does |
|---|---|
| `serve` (the default) | `taflor extension sync` ([Server extensions](extensions.md#upgrade)), then `taflor serve --migrate` on port 8000: checks the process model, applies the migrations, follows the [unattended setup](unattended.md) on a new instance, prints the setup token while setup is open, then serves with `TAFLOR_WORKERS` processes |
| `migrate`, `createadmin`, `setup`, `doctor`, `backup`, `plugin`, `extension`, `safe-mode`, `game`, `manage` | runs that command of `taflor` ([The taflor command](commands.md)) |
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

The setup wizard and the admin pages store what they know about the instance (its name, its
address, the sign-in methods) in the database, as instance settings with dotted keys
(`instance.name`). The operator can set each of them in two places the pages never write
(SPEC §2.1): an environment variable and the operator file [taflor.toml](#taflor-toml). Taflor
reads a key from the first of these that sets it:

1. the environment variable
2. `taflor.toml`, then the preset it names
3. the database (the setup wizard, the admin pages)
4. the default

A key that the environment or the file sets is locked: the wizard shows it as set by the operator
and offers no change.

The variable is `TAFLOR_` and the key in capitals, with `_` for each dot. So
`TAFLOR_INSTANCE_NAME=Nordlicht` sets `instance.name`. Only the keys below read the environment,
each by its type: text is taken as it stands (`TAFLOR_INSTANCE_NAME=2026` is the name "2026"), a
list is JSON (`["password"]`) or separated by commas (`password,game-account`), a number is
digits, a flag `true` or `false`. A value that doesn't fit its type is ignored with a warning in
the log. Each variable can also name a file with the value, with `_FILE` at the end
([Secrets from files](#secret-files)). Other `TAFLOR_` variables, such as `TAFLOR_WORKERS`,
`TAFLOR_PLUGIN_BUNDLES`, `TAFLOR_CONFIG` or `TAFLOR_ADMIN_USERNAME`, are settings of the process,
not instance settings.

| key | type | set by | what it is |
|---|---|---|---|
| `instance.name` | text | wizard | the instance's name |
| `instance.public_url` | text | wizard | the address players open, such as `https://table.example.org`, without a trailing `/`. Invite links from the wizard use it |
| `instance.language` | text | wizard | the default language, `en` or `de` |
| `instance.time_zone` | text | wizard | an IANA time zone, such as `Europe/Berlin` |
| `auth.methods` | list | wizard, *Users* screen | the sign-in methods: `password`, `game-account` while game accounts are on, `oidc:<name>` for each [OIDC provider](oidc-login.md) offered, and `<extension>:<name>` for a server extension's login. Default: `password` and `game-account` |
| `games.creators` | text | admin pages | who may create games: `users` (every instance account, the default) or `admins` |

The install policy of plugins (SPEC §10.10) has keys of its own. The *Security* screen sets most of
them, and the environment and `taflor.toml` lock them as usual:

| key | type | what it is | default |
|---|---|---|---|
| `plugins.sources` | list | where plugins may come from: `bundled`, `folder`, `zip`, `github`, `manifest_url`, `catalog` | all of them |
| `plugins.catalogs` | list | the catalogue URLs. Since 1.2.0 the official registry is in the list by default ([The registry](plugins.md#registry)) | `https://taflor.org/registry/index.json` |
| `plugins.allow_tiers` | list | the trust tiers allowed: `content`, `skin`, `iframe`, `module` | all of them |
| `plugins.gm_may_install` | list | what a GM may install into their own game: `content`, `skin` | `content` |
| `plugins.max_archive_mb` | number | the largest plugin archive in MB | `50` |
| `plugins.game_quota_mb` | number | how many MB a game's own installs (the content packs and skins its GM installed) may take together on disk. Since 0.9.0 | `100` |
| `plugins.preinstalled`, `plugins.required`, `plugins.locked` | list | the plugins to install at the start (`id@range`), to enable in every game and to hold at their version ([Plugins](plugins.md#locked)) | none |
| `plugins.plugin_csp` | text | whether plugins may add origins to the table page's policy: `allow` or `deny` | `allow` |
| `plugins.frames_origin` | text | where plugin frames come from | the table's own host |
| `plugins.github_token` | text | a token for GitHub's API, against its rate limit | none |
| `security.safe_mode` | flag | tables load only the bundled plugins, and from the next start the server extensions of `taflor extension install` stay out. `TABLE_SAFE_MODE` sets it too | false |
| `extensions.ui_install` | flag | whether the management screen may install and remove server extensions. The `hosted` preset turns it off | true |
| `extensions.git_hosts` | list | the hosts the management screen installs git sources of server extensions from. Names (`github.com`) and suffixes (`.example.org`). Empty allows pip sources only | `github.com`, `gitlab.com`, `codeberg.org` |

The game import (SPEC §11.4) has limits of its own, because games with maps outgrow the plugin
limits. Only the environment and `taflor.toml` set them:

| key | type | what it is | default |
|---|---|---|---|
| `import.max_archive_mb` | number | the largest game archive in MB. An upload stops once it passes this | `2000` |
| `import.max_uncompressed_mb` | number | what an archive's entries may unpack to together, in MB | `4000` |
| `import.max_entries` | number | how many entries an archive may have | `20000` |

Each server process reads an installed plugin version's files once: at install, and when it starts
(`taflor serve`, in a thread of its own). Installed files never change, so it doesn't read them
again. After `taflor plugin remove`, the other processes keep what they read until they restart.
That only matters if the same `id@version` came back with other bytes, and Taflor refuses such a
reinstall. A table of a game that loads installed plugins costs two database queries more when it
opens (the install policy and the game's plugin records) than one that loads only the bundled
plugins. A game that loads only bundled plugins but has switched some of them off costs one, for
the install policy.

The setup wizard keeps its own state in two more keys, which no environment variable sets:
`setup.completed_at` (when the wizard finished, empty while setup is open) and
`setup.token_digest` (the SHA-256 digest of the setup token, deleted when setup finishes).

The pages follow the language cookie, then the browser's language. `instance.language` applies when
neither names a language Taflor has. `instance.time_zone` is the zone the pages show times in, in
the format of the page's language. The database and the logs keep UTC. Each process reads both
settings at most once a minute, so a change in the database takes up to a minute (the wizard's own
change applies at once in its process).

## The operator file taflor.toml { #taflor-toml }

`taflor.toml` in the data directory (`/data/taflor.toml`, or the path in `TAFLOR_CONFIG`) sets
instance settings in TOML, one table per section of their keys:

```toml
[setup]
preset = "hosted"

[instance]
name = "Nordlicht"
public_url = "https://table.example.org"

[plugins]
max_archive_mb = 20
```

Taflor reads the file once, at the start. A change needs a restart, as a change to the
environment does. A file that isn't valid TOML, an unknown section or key, and a value of the
wrong type stop the start with the file and the line, such as
`/data/taflor.toml, line 7: instance.name must be text in quotes, e.g. "2026".`
`taflor doctor` names the file and the keys it sets.

`[setup] preset` names a preset that Taflor ships, a `taflor.toml` fragment for one kind of
instance (SPEC §2.5). The file's own keys override it, and everything it sets is locked like the
file. There is one preset so far:

| preset | for | sets |
|---|---|---|
| `hosted` | an instance a hosting service runs for others | `plugins.sources = ["bundled", "catalog"]`, `plugins.allow_tiers = ["content", "skin", "iframe"]` (no plugin with its own JavaScript), `plugins.plugin_csp = "deny"`, `extensions.ui_install = false` |

`[setup] preset` and `[setup] mode` come only from the file, never from the environment or the
database.

`[extensions] enabled` lists the server extensions that load, and `[extensions.sources]` says
where to install them from ([Server extensions](extensions.md#taflor-toml)). Both come only from
the file.

`[auth.oidc.<name>]` sets an OIDC provider ([OIDC login](oidc-login.md)). The *Users* screen then
shows it and changes none of its fields. Providers only the screen sets are stored as the instance
setting `auth.oidc`, which no environment variable sets.

| key | what | default |
|---|---|---|
| `label` | the button's text after "Log in with" | the name |
| `issuer` | the provider's issuer, an https URL. Required | none |
| `client_id` | the instance's client ID at the provider. Required | none |
| `client_secret` | the client secret, for a provider that gives one. `TAFLOR_AUTH_OIDC_<NAME>_CLIENT_SECRET` (the name in capitals, `_` for `-`) overrides it, and it is the only other place a secret may come from | none: a public client with PKCE |
| `scopes` | the scopes to ask for, `openid` among them | `["openid", "profile", "email"]` |
| `create_accounts` | whether a first login without an invite makes an account | `false` |

## Management screens { #manage }

The management screens live under `/manage/` (SPEC §11). They load neither the table client nor a
plugin, and they send a strict Content Security Policy of their own, as the setup wizard does:
scripts and styles only from the instance, no frames. An instance admin is a superuser or has the
permission `table.manage_instance`. [Management screens](management-screens.md) describes each
screen.

The audit log keeps a row for 365 days. `taflor serve` deletes older rows at every start, so a
standalone instance needs no scheduler. `taflor manage taflor_audit_prune --days N` does it by
hand with another number of days.

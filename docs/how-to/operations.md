---
id: self-hosting
summary: Running a standalone Taflor instance with Docker Compose. The .env, a reverse proxy with TABLE_BEHIND_PROXY, mail for the password reset, taflor.toml, health, backup and restore, and upgrading to a new release.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Self-hosting { #self-hosting }

The standalone Taflor runs as two containers: Taflor itself, from the image
`lorebase.eu/sven/taflor`, and PostgreSQL 18. The `compose.yaml` in the repository's root starts
both, with a volume each. The image is built for amd64 only. All settings come from an `.env`
file next to `compose.yaml`, and [Standalone image](../reference/standalone.md) lists them.

You need a Linux machine with Docker Engine and Docker Compose 2.24 or later, a domain name that
points to it, and a reverse proxy that terminates TLS. For a first try on your own computer the
proxy can wait ([Without TLS](#without-tls)).

## Start the instance { #start }

1. Put `compose.yaml` into an empty directory, `/srv/taflor` say. You can take it from the
   repository or from the release you want to run.
2. Write an `.env` next to it. `SECRET_KEY` and `POSTGRES_PASSWORD` are required, and both
   should be long random strings:

    ```sh
    SECRET_KEY=<the output of: openssl rand -base64 48>
    POSTGRES_PASSWORD=<another one>
    ALLOWED_HOSTS=table.example.org
    CSRF_TRUSTED_ORIGINS=https://table.example.org
    TABLE_BEHIND_PROXY=true
    TAFLOR_VERSION=0.8.0
    ```

    `ALLOWED_HOSTS` lists the names the instance is reached by, and `CSRF_TRUSTED_ORIGINS` the
    same names with their scheme. `TAFLOR_VERSION` pins the release. Without it Compose pulls
    `latest`, which moves with every release. Keep the file readable for root only
    (`chmod 600 .env`): it holds the instance's secrets.

3. Start it:

    ```sh
    docker compose up -d
    docker compose logs -f taflor
    ```

    On every start Taflor applies the database migrations, then serves on port 8000 of the
    container. Compose publishes that port on `127.0.0.1:8000`, for a reverse proxy on the same
    machine. `TAFLOR_BIND` and `TAFLOR_PORT` in `.env` change the address and the port.

4. Check its health:

    ```sh
    curl -H "Host: table.example.org" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/healthz
    ```

    The answer is `{"status": "ok", "checks": {...}}` with the state of the database, the data
    directory, the disk and Redis (when used). A failing check answers 503 and writes the reason
    to the log. Docker asks the same address every 30 seconds, so `docker compose ps` shows the
    container as healthy or unhealthy.

### The first account { #first-account }

Until its setup is done, every page of a new instance leads to the setup wizard at `/setup/`.
Only `/healthz`, the static files and the uploads answer as usual, and the API answers 503.

1. Open the instance's address. The wizard asks for the setup token, which Taflor printed to its
   log on the first start and wrote to `/data/setup-token`:

    ```sh
    docker compose exec taflor cat /data/setup-token
    ```

    After ten wrong tokens from one address the wizard answers every further wrong token with
    an error for 15 minutes. The right token always works.

2. The wizard runs the checks of `taflor doctor` (database, migrations, data directory, disk,
   Redis) with a hint for each problem. A failing check holds the wizard until it is fixed.
3. Create the administrator account. Its password has to pass the same rules as every
   password of the instance. If an administrator exists already (from `taflor createadmin`, or
   because the wizard was reopened), you sign in with that account instead.
4. Name the instance and enter its public address, its default language and its time zone.
   The address has to be one of `ALLOWED_HOSTS`.
5. Choose the sign-in methods. The password login is always on, game accounts can be switched
   off.
6. The base plugins are listed. Every table has all of them, and you can't switch them off yet.
7. Create the first game and its first table, or skip that step. You lead the game.
8. Create an invite link to that game, as on the game's page. The page shows the link once, so
   copy it then.
9. Finish. The wizard locks itself, the setup token and `/data/setup-token` are deleted, and
   `/setup/` answers 404.

The wizard stores its values as instance settings in the database
([Instance settings](../reference/standalone.md#instance-settings)). A setting that is set in
`.env` shows as locked in the wizard and keeps the value from `.env`.

To run the wizard again, for example to change the instance's address:

```sh
docker compose exec taflor taflor setup reset
```

It prints a new token. A running instance shows the wizard again within 30 seconds. Wizard
sessions that were started with the old token end. The reopened wizard asks you to sign in with
an existing administrator account. If nobody knows its password any more, create another one
with `docker compose exec taflor taflor createadmin`.

### Without TLS { #without-tls }

On a LAN, or for a first try on `localhost`, the instance can run over plain HTTP. Set
`TABLE_SECURE_COOKIES=false`, leave `TABLE_BEHIND_PROXY` out and open `http://localhost:8000/`.
Without it the browser keeps no login cookie, since Taflor marks it as HTTPS only. Use this only
where nobody else can listen in: passwords and the session go over the network unencrypted.

## Put a reverse proxy in front { #reverse-proxy }

The proxy terminates TLS and passes every request to `127.0.0.1:8000`, the table's WebSocket
included. Taflor needs to know three things about it:

- `TABLE_BEHIND_PROXY=true` makes Taflor trust the proxy's `X-Forwarded-Proto` and
  `X-Forwarded-Host`. Without it, logins fail the CSRF check and the table's socket uses `ws://`.
  Set it only behind such a proxy, because a client could send those headers itself.
- `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` name the public address, as in the `.env` above.
- `TABLE_TRUSTED_PROXIES` names the address the proxy's requests come from, as Taflor sees it
  inside its container. Then Taflor counts per-client limits per browser, not per proxy. With
  the published port of `compose.yaml` that is usually the gateway of the Compose network
  (`docker network inspect taflor_default`), not `127.0.0.1`. Name only the proxy, never a network
  that clients share. Left empty, Taflor can't tell the browsers apart, so its limits per address
  can't protect the logins. Set it.

With Caddy, which gets its certificate by itself:

```text
table.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

With nginx, the WebSocket needs its upgrade headers:

```nginx
server {
    listen 443 ssl;
    server_name table.example.org;
    # ssl_certificate and ssl_certificate_key as usual
    client_max_body_size 60m;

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

`client_max_body_size` has to allow the largest upload, 50 MiB by default. Caddy sets no limit.
Once HTTPS works, `SECURE_HSTS_SECONDS` can tell browsers to use nothing else
([Standalone image](../reference/standalone.md#https)).

## Outgoing connections { #outgoing }

Plugin installs from GitHub, manifest URLs and catalogues, and the 3D prop import, connect
straight to the host they fetch from. Taflor resolves the name once, checks that every address
is public and connects to exactly that address, so a DNS answer can't redirect it to the
server's own network. `HTTPS_PROXY` and the other proxy variables are ignored, because a
proxy would resolve the name again. Where outgoing traffic has to pass a proxy, install
plugins from a zip upload or a folder instead.

## Send mail for the password reset { #mail }

Without mail, an account of the instance that lost its password needs an administrator
(`taflor manage changepassword <user>`). With a mail server, the login page offers a reset link
instead. Game accounts keep getting a new password from their GM either way.

1. Add the mail server to `.env`, with the sender address:

    ```sh
    EMAIL_URL=smtps://taflor%40example.org:password@mail.example.org?from=taflor@example.org
    ```

    `smtp://` uses STARTTLS on port 587. [Mail](../reference/standalone.md#mail) lists the
    forms.
2. Make sure the instance knows its public address: the setup wizard stores it, or
   `TAFLOR_INSTANCE_PUBLIC_URL` sets it. The link in the mail points there.
3. Restart with `docker compose up -d`, then send a test mail:

    ```sh
    docker compose exec taflor taflor doctor --send-test-mail you@example.org
    ```

    It says whether the mail server took the mail, or what it refused and how to fix it.

## Set instance settings in a file { #taflor-toml }

The setup wizard stores the instance's name, address and sign-in methods. To set them yourself,
and to lock them in the wizard, put them into `/data/taflor.toml`, the operator file:

```toml
[instance]
name = "Nordlicht"
public_url = "https://table.example.org"
```

An instance that you run for others starts from the `hosted` preset, which allows only bundled
plugins and plugins from a catalogue, and no plugin with its own JavaScript:

```toml
[setup]
preset = "hosted"
```

Restart Taflor after a change. A mistake in the file stops the start and names the line, and
`taflor doctor` shows which keys the file sets. [The operator file](../reference/standalone.md#taflor-toml)
lists every key.

## Back up and restore { #backup }

An instance's data is in two places: the database, and the uploads in the `data` volume
(`/data/media` in the container). Back up both together, and keep a copy of `.env` somewhere safe:
without its `SECRET_KEY`, every session ends, and without `POSTGRES_PASSWORD` the database volume
can't be reached.

`taflor backup` writes both into one archive, from the directory with `compose.yaml`:

```sh
docker compose exec taflor taflor backup
```

It prints the archive's name, `/data/backups/taflor-<time>.tar`, readable only by Taflor's user.
The archive holds the database (`database.pgdump`, `pg_dump`'s custom format) and the uploads
(`media/`, empty while nobody has uploaded anything), not the earlier backups. The dump is
consistent while the instance runs. Uploads that arrive during the backup may be missing from it,
so take backups at a quiet time.

The archive lies in the `data` volume, on the same disk as the instance. Copy it off the machine,
with the name `taflor backup` printed:

```sh
docker compose cp taflor:/data/backups/taflor-20261207-004208.tar .
```

Without `--keep`, `taflor backup` deletes no old archives, and once they fill the disk the
instance turns unhealthy. With `--keep 7` it keeps the seven newest after writing the new one and
deletes the older ones. It only deletes files named `taflor-<time>.tar` in that folder:

```sh
docker compose exec taflor taflor backup --keep 7
```

To restore, into the same release or a newer one, put the archive next to `compose.yaml`.
First check that it's complete, because the restore drops the database before it reads the
archive. This lists both parts and fails on a damaged or truncated archive:

```sh
tar -tf taflor-20261207-004208.tar database.pgdump media >/dev/null && echo OK
```

Only when it prints `OK`, run:

```sh
docker compose stop taflor
docker compose up -d --wait db
docker compose exec -T db dropdb --username taflor taflor
docker compose exec -T db createdb --username taflor taflor
tar -xOf taflor-20261207-004208.tar database.pgdump | docker compose exec -T db pg_restore --username taflor --dbname taflor --no-owner
docker compose run --rm --no-deps -T taflor sh -c 'rm -rf /data/media && tar -xf - -C /data media' < taflor-20261207-004208.tar
docker compose up -d
```

The dump goes into an empty database, so nothing of the old one is left behind. `up -d --wait db`
starts PostgreSQL first, which also covers a new machine where nothing runs yet. The `run` line
replaces the uploads with the archive's. When Taflor starts, it migrates forward from the backup's
state. Restore into a release older than the backup only from a backup taken with that release:
a newer release's migrations may have changed the database. In a script, give the `exec` lines
`</dev/null`, because `docker compose exec` reads the script's input otherwise.

## Export a game { #game-export }

A backup holds the whole instance. To move a single game to another instance, or keep a copy of
it, export it as `<key>.taflor.zip`: its tables with their objects, fog and combat, its
documents and the files they use. The game's GMs and the administrators find "Export this game"
on the game's page under Manage, and the CLI does the same:

```sh
docker compose exec taflor taflor game export nordlicht --output /data/backups
docker compose cp taflor:/data/backups/nordlicht.taflor.zip .
```

The archive holds no users: no accounts, memberships, invites, saved views or rolls, and no
owner of a token or a document. The plugins are named with their version, not included, so the
other instance needs them installed. `--output` takes a folder or a file name, and an existing
file is only replaced with `--force`.

The page writes the archive into the `data` volume before the download starts, and one export
of a game runs at a time. A game whose archive would be larger than 512 MiB is exported with
the CLI only, and the page says so.

## Import a game { #game-import }

An archive from "Export a game" becomes a new game on this instance. The administrators, and the
GMs who may create games (`games.creators`), find "Import a game" on Manage → Games. The CLI does
the same and names the account that leads the new game:

```sh
docker compose cp nordlicht.taflor.zip taflor:/data/backups/
docker compose exec taflor taflor game import /data/backups/nordlicht.taflor.zip --gm anna
```

An import never replaces a game. The new game gets the archive's key, or the key with `-2` when
that is taken (`--key` sets another), and its importer leads it and owns its documents. Invite
the players again and give them their tokens and documents. A token that was linked to a
character of the old instance keeps its values without the link.

The archive's plugins are pinned at their version where this instance has it installed, and at
another installed version where it hasn't. Plugins it lacks are listed afterwards, and their
objects keep their data and show as placeholders until you install them. An archive with
documents of a game system the instance hasn't installed, or only in a version that doesn't
take them, is refused, naming `id@version`: install it first. Documents of an older version of
the system are migrated. When that is more than a page may do, the page names the CLI command,
which has no such limit.

Taflor checks the whole archive before it writes anything: its size, its entries, every record
and every file, which it checks as an upload. A refused archive leaves nothing behind. The page
takes archives up to 2,000 MB, and `taflor.toml`'s `[import]` changes the limits
([the standalone reference](../reference/standalone.md)).

## Upgrade { #upgrade }

1. Read the [changelog](../changelog.md) between your release and the new one. An entry that an
   operator has to act on says so.
2. Back up and copy the archive off the machine ([Back up and restore](#backup)).
3. Set the new release in `.env` (`TAFLOR_VERSION=0.8.1`), then:

    ```sh
    docker compose pull
    docker compose up -d
    ```

    Taflor applies the new migrations when it starts, and `/healthz` turns healthy once it
    serves. Open tables reload by themselves when the protocol changed.

To go back to the older release, restore the backup you took before the upgrade, with the older
`TAFLOR_VERSION`. Its database knows nothing of the new migrations.

`docker compose build` builds the image from a checkout of the repository instead, for a version
that has no image yet.

## More than one process { #workers }

One process serves a table group comfortably, and it is the default. `TAFLOR_WORKERS` starts more,
but only with `REDIS_URL`: without Redis, the table's messages and the presence cache stay inside
one process, and players on different processes wouldn't see each other. Taflor refuses to start
like that. `compose.yaml` brings no Redis, so add a service for it yourself.

## Commands { #commands }

The image's command line tool is `taflor`. Inside the container it runs as
`docker compose exec taflor taflor <command>`, and `--help` describes each command:

| command | what it does |
|---|---|
| `serve` | serves the instance. The image runs it on start, after the migrations |
| `migrate` | applies the database migrations |
| `createadmin <name>` | creates an administrator account and asks for its password |
| `setup reset` | reopens the setup wizard with a new token ([The first account](#first-account)) |
| `setup status` | says whether setup is open or when it was completed |
| `doctor` | checks the database, the migrations, the data directory, the disk and Redis, and says how to fix what fails. It names the operator file and the mail server, and `--send-test-mail <address>` sends a test mail |
| `backup` | writes a backup archive. `--keep N` then deletes all but the N newest ([Back up and restore](#backup)) |
| `game export <key>` | writes the game as `<key>.taflor.zip` ([Export a game](#game-export)) |
| `game import <file> --gm <user>` | makes a new game of an archive, led by `<user>` ([Import a game](#game-import)) |
| `manage <command>` | runs any Django management command, such as `manage changepassword <user>` |
| `manage taflor_audit_prune --days N` | deletes the audit log's rows older than N days. `serve` runs it with 365 days at every start |

To set a new password for an account of the instance:

```sh
docker compose exec taflor taflor manage changepassword <user>
```

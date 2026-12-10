---
id: docker
summary: "Installing a standalone instance with Docker Compose: compose.yaml, the .env file, the first start and the health check, on a server or on your own computer."
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Installing with Docker { #docker }

The standalone Taflor runs as two containers: Taflor itself, from the image
`lorebase.eu/sven/taflor`, and PostgreSQL 18. The `compose.yaml` in the repository's root starts
both, with a volume each. All settings come from an `.env` file next to `compose.yaml`
([Settings](settings-reference.md)). Check the [requirements](requirements.md) first.

## Install on a server { #server }

1. Make an empty directory, such as `/srv/taflor`, and put `compose.yaml` into it. Take it from the
   release you want to run:

    ```sh
    mkdir -p /srv/taflor && cd /srv/taflor
    curl -fsSLO https://lorebase.eu/taflor/taflor/raw/tag/1.1.0/compose.yaml
    ```

2. Write an `.env` next to it. `POSTGRES_PASSWORD` is required and should be a long random
   string. `SECRET_KEY` is optional: without it Taflor generates a key into the data volume on
   the first start ([The secret key](unattended.md#secret-key)).

    ```sh
    POSTGRES_PASSWORD=<the output of: openssl rand -hex 24>
    SECRET_KEY=<optional, the output of: openssl rand -base64 48>
    ALLOWED_HOSTS=table.example.org
    CSRF_TRUSTED_ORIGINS=https://table.example.org
    TABLE_BEHIND_PROXY=true
    TAFLOR_VERSION=1.1.0
    ```

    `ALLOWED_HOSTS` lists the names the instance is reached by, and `CSRF_TRUSTED_ORIGINS` the same
    names with their scheme. To have the first start create the administrator, so nobody has to
    run the setup wizard, add the variables of the [unattended setup](unattended.md). `TAFLOR_VERSION` pins the release. Without it Compose pulls `latest`,
    which moves with every release. Keep the file readable for root only (`chmod 600 .env`),
    because it holds the instance's secrets.

3. Start it:

    ```sh
    docker compose up -d
    docker compose logs -f taflor
    ```

    On every start Taflor applies the database migrations, then serves on port 8000 of the
    container. Compose publishes that port on `127.0.0.1:8000`, for a reverse proxy on the same
    machine. `TAFLOR_BIND` and `TAFLOR_PORT` in `.env` change the address and the port.

4. Check its health ([below](#health)).

5. Put the reverse proxy in front ([Reverse proxy and TLS](reverse-proxy.md)), then open the
   instance's address and run the setup wizard ([The first start](first-start.md)).

## Try it on your own computer { #local }

For a first look, Taflor runs on `localhost` without a domain and without TLS:

```sh
mkdir taflor && cd taflor
curl -fsSLO https://lorebase.eu/taflor/taflor/raw/tag/1.1.0/compose.yaml
cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
ALLOWED_HOSTS=localhost
TABLE_SECURE_COOKIES=false
TAFLOR_VERSION=1.1.0
EOF
chmod 600 .env
docker compose up -d --wait
```

`TABLE_SECURE_COOKIES=false` lets the browser keep its login over plain HTTP, which is fine on your
own computer and nowhere else. Open `http://localhost:8000/` and follow [The first
start](first-start.md). `ALLOWED_HOSTS=localhost` lets in only that name: `http://127.0.0.1:8000/`
answers 400 unless you add `127.0.0.1` to the list. To try the table with players, open the
invite link in a private window or another browser, so each player has a login of their own.
For players on their own devices in your network, read [In a local network](lan.md).

`docker compose down` stops the instance and keeps its data in the two volumes. `docker compose up
-d` starts it again where you left off. `docker compose down -v` deletes the data as well.

## The health check { #health }

```sh
curl -H "Host: table.example.org" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/healthz
```

The answer is `{"status": "ok", "checks": {...}}` with the state of the database, the data
directory, the disk and Redis (when used). A failing check answers 503 and writes the reason to
the log. Docker asks the same address every 30 seconds, so `docker compose ps` shows the container
as healthy or unhealthy. [Settings](settings-reference.md#healthz) lists the checks.

## Volumes { #volumes }

| volume | holds |
|---|---|
| `data` | Taflor's `/data`: the uploads in `media/`, the backups in `backups/`, the operator file `taflor.toml`, the generated secret key in `secret-key` and, until the wizard is done, the setup token |
| `db` | PostgreSQL's data |

The image runs as the user `taflor` (uid and gid 10001). To mount a host directory at `/data`
instead of the volume, give it to 10001.

## Building the image yourself { #build }

`docker compose build` builds the image from a checkout of the repository, for a version that has
no image yet.

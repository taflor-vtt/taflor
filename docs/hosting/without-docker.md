---
id: without-docker
summary: Installing a standalone instance from the Python package taflor-server, with PostgreSQL, systemd and a reverse proxy.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Installing without Docker { #without-docker }

The standalone Taflor is also the Python package `taflor-server` on PyPI. It brings the command
`taflor`, the same one the image runs. This page installs it on a Linux server with PostgreSQL and
systemd. You need Python 3.14 and a PostgreSQL server ([Requirements](requirements.md)). Not every
distribution packages Python 3.14 yet. Where yours doesn't, take it from its backports or install
it with `uv python install 3.14`.

## Install { #install }

1. Create a database and a user for Taflor:

    ```sh
    sudo -u postgres createuser --pwprompt taflor
    sudo -u postgres createdb --owner taflor taflor
    ```

2. Create a system user and a virtual environment, and install the package. You only need the
   `redis` extra for more than one process ([More processes](scaling.md)):

    ```sh
    sudo useradd --system --home-dir /var/lib/taflor --create-home taflor
    sudo -u taflor python3.14 -m venv /var/lib/taflor/venv
    sudo -u taflor /var/lib/taflor/venv/bin/pip install "taflor-server==1.12.0"
    ```

3. Create `/etc/taflor/taflor.env`, readable only by root and the taflor user, and write the
   settings into it:

    ```sh
    sudo install -d -m 750 -o root -g taflor /etc/taflor
    sudo install -m 640 -o root -g taflor /dev/null /etc/taflor/taflor.env
    ```

    ```sh
    SECRET_KEY=<the output of: openssl rand -base64 48>
    ALLOWED_HOSTS=table.example.org
    CSRF_TRUSTED_ORIGINS=https://table.example.org
    TABLE_BEHIND_PROXY=true
    DATABASE_NAME=taflor
    DATABASE_USER=taflor
    DATABASE_PASSWORD=<the database password>
    DATABASE_HOST=localhost
    TABLE_DATA_DIR=/var/lib/taflor/data
    ```

    `TABLE_DATA_DIR` is the data directory: the uploads, the backups, the operator file and the
    setup token go there, and the static files below it unless `STATIC_ROOT` names another place.
    An installed Taflor doesn't start without it, since the only default would be inside the
    virtual environment, which a new one loses. `taflor serve` and `taflor doctor` create the
    directory if its parent lets the taflor user do so, as `/var/lib/taflor` does here. With
    `DEBUG=true`, for a quick try on your own computer, it defaults to `~/.local/share/taflor`.
    You may leave out `SECRET_KEY`: Taflor then generates one into `secret-key` in the data
    directory ([The secret key](unattended.md#secret-key)).
    An installation from 0.11 or earlier without the variable has its data inside the virtual
    environment: [move it](upgrading.md#from-0-11) before you upgrade.
    [Settings](settings-reference.md) lists the other variables.

4. Collect the static files, which the server process serves itself:

    ```sh
    sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor manage collectstatic --noinput'
    ```

    Run this again after every upgrade.

## Run it with systemd { #systemd }

`/etc/systemd/system/taflor.service`:

```ini
[Unit]
Description=Taflor
After=network.target postgresql.service
Wants=postgresql.service

[Service]
User=taflor
EnvironmentFile=/etc/taflor/taflor.env
ExecStart=/var/lib/taflor/venv/bin/taflor serve --migrate --bind 127.0.0.1:8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now taflor
journalctl -u taflor -f
```

`--migrate` applies the database migrations before it serves, as the image does. The first start
prints the setup token to the log and writes it to `setup-token` in the data directory.

Then put a reverse proxy in front ([Reverse proxy and TLS](reverse-proxy.md)) and run the setup
wizard ([The first start](first-start.md)).

## Differences from the image { #differences }

- Commands run as `taflor <command>` with the settings in the environment, for example
  `sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor doctor'`,
  where the Docker pages write `docker compose exec taflor taflor <command>`
  ([The taflor command](commands.md)).
- `taflor doctor` works before the first start too. When its check of the data directory fails,
  its fix names the directory to create for the taflor user, where in the image it names the
  volume.
- `taflor backup` calls `pg_dump`. Install the client tools of your PostgreSQL version.
- An upgrade is `pip install "taflor-server==<version>"`, `collectstatic` and a restart
  ([Upgrading](upgrading.md)).

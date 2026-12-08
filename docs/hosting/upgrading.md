---
id: upgrading-standalone
summary: Upgrading a standalone instance to a new release, and going back to the old one.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Upgrading { #upgrading }

A new release of Taflor is a new image tag and a new version of the package `taflor-server`. The
database migrations run when Taflor starts, so an upgrade is: read, back up, switch, start.

## With Docker { #docker }

1. Read the [changelog](../changelog.md) between your release and the new one. An entry that an
   operator has to act on says so.
2. Back up and copy the archive off the machine ([Backup and restore](backup.md)).
3. Set the new release in `.env` (`TAFLOR_VERSION=0.11.1`), then:

    ```sh
    docker compose pull
    docker compose up -d
    ```

    Taflor applies the new migrations when it starts, and `/healthz` turns healthy once it serves.
    Open tables reload by themselves when the new release needs it.

Take the new release's `compose.yaml` as well when the changelog says it changed.

## Without Docker { #without-docker }

1. Read the changelog and back up, as above.
2. Install the new version and collect its static files:

    ```sh
    sudo -u taflor /var/lib/taflor/venv/bin/pip install "taflor-server==0.11.1"
    sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor manage collectstatic --noinput'
    sudo systemctl restart taflor
    ```

`taflor serve --migrate` applies the migrations at the start ([Installing without
Docker](without-docker.md)).

## Going back { #back }

To go back to the older release, restore the backup you took before the upgrade, with the older
`TAFLOR_VERSION` ([Restore](backup.md#restore)). The older release can't read a database that the
newer one has migrated.

## Plugins after an upgrade { #plugins }

Bundled plugins update with Taflor. Installed plugins stay at their version. Each plugin names the
range of the plugin API it works with, and the update check of a plugin's page under *Plugins*
offers the versions that fit the new release ([Plugins](plugins.md)).

---
id: upgrading-standalone
summary: Upgrading a standalone instance to a new release, what changes from 0.12 to 1.0, from 1.0 to 1.1 and from 1.4 to 1.5, and going back to the old one.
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
3. Set the new release in `.env` (`TAFLOR_VERSION=1.13.0`), then:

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
    sudo -u taflor /var/lib/taflor/venv/bin/pip install "taflor-server==1.13.0"
    sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor manage collectstatic --noinput'
    sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor extension sync'
    sudo systemctl restart taflor
    ```

`taflor serve --migrate` applies the migrations at the start ([Installing without
Docker](without-docker.md)). `taflor extension sync` installs the server extensions again for the
new version, and does nothing when there are none ([Server extensions](extensions.md#upgrade)).
The image runs it at every start.

### From 0.11 or earlier { #from-0-11 }

Until 0.11, an installation without `TABLE_DATA_DIR` kept its data in `.data` inside the virtual
environment's `site-packages`: the uploads, the backups, `taflor.toml`, the static files and the
setup token. From 0.12 it doesn't start like that, and its error names the folder. If your
`taflor.env` already sets `TABLE_DATA_DIR`, nothing changes for you. Otherwise move the folder
before step 2, while the old version is still installed, since a new virtual environment would
lose it:

```sh
sudo systemctl stop taflor
OLD=$(sudo -u taflor /var/lib/taflor/venv/bin/python -c 'import pathlib, taflor_server; print(pathlib.Path(taflor_server.__file__).parent.parent / ".data")')
sudo mv -T "$OLD" /var/lib/taflor/data
```

`-T` moves the folder itself to `/var/lib/taflor/data`. If that folder already exists and isn't
empty, `mv` stops instead of putting the old folder inside it.

Then add `TABLE_DATA_DIR=/var/lib/taflor/data` to `/etc/taflor/taflor.env` and go on with step 2,
which collects the static files into the new place. If you set `TAFLOR_CONFIG` or `MEDIA_ROOT` to
a path inside the old folder, change them too.

## From 1.4 to 1.5 { #from-1-4 }

1.5 reads the official registry without a signature and no longer installs server extensions from
it. Check `taflor.toml` before you switch, because one point there stops the start:

- `[extensions.sources]` may no longer name a `registry:` source. Taflor 1.5 doesn't start while
  it does. Name the extension's `pip:`, `git+https:` or `path:` source instead. The example
  extension `clocks` installs from a checkout of the tag `taflor-clocks@1.0.0` of
  [taflor/plugins](https://lorebase.eu/taflor/plugins) with
  `path:/srv/taflor-plugins/extensions/clocks` ([Server extensions](extensions.md#install)).
- An extension you installed from `registry:` on the screen *Server extensions* or with
  `taflor extension install` keeps running from the wheel its lock holds. To update it, install
  it again from one of the other sources.
- The registry's index isn't signed any more, and Taflor reads it over https like any other
  catalogue. Leave `TABLE_REGISTRY_KEYS` out. Set it only if you want the signed mode back, for a
  registry that signs its index. Taflor then refuses an unsigned one.
- The migration `table.0018` runs at the first start. A plugin that 1.2 to 1.4 switched off as
  malware stays off: the migration takes it out of the games it was switched off in, as
  *Disable everywhere* does. Once no catalogue blocks it any more, a game master switches it on
  again. From 1.5 on, a block switches nothing off by itself. It refuses new installs and new
  games and shows a warning ([Installing plugins](plugins.md#registry)).

## From 1.0 to 1.1 { #from-1-0 }

1.1 brings the new start page *Your games*, the game page as the game's dashboard, the management
screen *3D objects* and the unattended setup. The upgrade is the one above. Nothing in
`compose.yaml`, `.env`, `taflor.toml` or `taflor.env` has to change. The new `compose.yaml` only
changes its comments.

- Three new migrations run at the first start, which takes a moment:
    - `table.0015` adds a cover and the time it was last played to every game. The existing games
      get the eight default covers in turn, in the order they were made, and a game master changes
      them later ([Games](../using/games.md#cover)).
    - `table.0016` adds a candle and a table lamp to *3D objects*, switched on, so the tables offer
      them under *Objects*. It skips one where a 3D object builds that mesh already. Switch them off
      or delete them on the *3D objects* screen if you don't want them.
    - `taflor_standalone.0006` writes the names of game accounts in older audit rows as people
      see them, `Anna (Nordlicht)` instead of the internal `ga+…` name. A row whose game is gone
      names it by number, `Cleo (game 12)`.
- `SECRET_KEY` is optional from 1.1 on, but keep yours. Without it, Taflor generates a new key into
  `secret-key` in the data directory, and everyone has to log in again
  ([The secret key](unattended.md#secret-key)). `SECRET_KEY`, `DATABASE_PASSWORD`, `REDIS_URL`,
  `EMAIL_URL` and the other secrets can now come from a file, named by the same variable with
  `_FILE` at the end ([Secrets from files](unattended.md#secret-files)).
- New and optional: `TAFLOR_ADMIN_USERNAME`, `TAFLOR_ADMIN_PASSWORD` (or
  `TAFLOR_ADMIN_PASSWORD_FILE`) and `TAFLOR_ADMIN_EMAIL` set up a new instance without the
  wizard ([Unattended setup](unattended.md)). On an instance that is set up already they change
  nothing.
- A game archive imports into the release that made it or a newer one. 1.1 imports the archives
  of 1.0, and 1.0 refuses those of 1.1, which can carry a cover. Its error names the fields
  `cover` and `cover_art` ([Import a game](backup.md#import)).
- The image and the package `taflor-server` now contain the pictures of the new design: the hall
  at the top of every page, the default covers and the picture of empty states. They are
  AI-generated with FLUX 3 Image Klein and come under the FLUX Kommunity License v1.0, which the
  package's licence expression names (`LICENSES/LicenseRef-FLUX-Kommunity-1.0.txt`, and the list
  of assets in `docs/assets.md`). Since 1.6 they come under CC0 1.0, and that file is gone.

Nothing in 1.1 breaks an instance that runs 1.0.

## From 0.12 to 1.0 { #from-0-12 }

1.0 brings server extensions and logins at OpenID Connect providers. The upgrade is the one above.
Nothing in `compose.yaml`, `.env`, `taflor.toml` or `taflor.env` has to change, and an instance
that uses neither feature runs as before.

- Two new migrations create empty tables: `table.0014` for the records of the server extensions
  and `taflor_standalone.0004` for the logins at OIDC providers. They take a moment at the first
  start.
- The image now contains `uv` and `git`, which `taflor extension` uses to install server
  extensions. Before every start it runs `taflor extension sync`, which does nothing while no
  extension is installed. Without Docker, `taflor extension` needs `uv` in the `PATH` of the
  `taflor` user, and `git` for git sources. You only need them once you install an extension.
- `taflor serve` now runs hypercorn as a process of its own, so an instance admin can restart the
  server from the management screens ([Restarting](extensions.md#restart)). The command and the
  systemd unit stay the same.
- New settings, all optional: `[extensions]` in `taflor.toml` names server extensions and where
  they come from, and `extensions.ui_install` and `extensions.git_hosts` limit what the
  management screen installs ([Server extensions](extensions.md#taflor-toml)).
  `[auth.oidc.<name>]` sets an OIDC provider, and `auth.methods` offers it as `oidc:<name>`
  ([OIDC login](oidc-login.md)). The preset `hosted` now also sets `extensions.ui_install = false`.
- From the next start on, safe mode also keeps out the server extensions installed with
  `taflor extension install`. An extension that fails while the server loads it stops every
  start, and the container then restarts again and again. `taflor safe-mode on` still works in
  that state, with `docker compose run --rm taflor safe-mode on`
  ([Safe mode](extensions.md#safe-mode)).

Nothing in 1.0 breaks an instance that runs 0.12.

## Going back { #back }

To go back to the older release, restore the backup you took before the upgrade, with the older
`TAFLOR_VERSION` ([Restore](backup.md#restore)). This is the supported way back.

Without Docker, install the older package, collect the static files with `--clear` and install the
server extensions again for the older version, then start Taflor again:

```sh
sudo -u taflor /var/lib/taflor/venv/bin/pip install "taflor-server==<older version>"
sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor manage collectstatic --noinput --clear'
sudo -u taflor sh -c 'set -a && . /etc/taflor/taflor.env && /var/lib/taflor/venv/bin/taflor extension sync'
```

`--clear` empties the folder of the static files first. Taflor 1.9 and later keep a compressed copy
next to each of them, and an older release would send the newer copies to the browsers.

The older release does start on a database that the newer one has migrated: 1.0 starts on a 1.1
database, and `taflor doctor` reports its migrations as applied. It doesn't know the new data,
though. What you change with it may be lost or inconsistent after the next upgrade, since the new
release's migrations have run already and don't run again. A game created with 1.0, for example,
gets no cover of its own. So restore the backup instead of starting the older release on the
migrated database.

## Server extensions after an upgrade { #extensions }

The server extensions stay at their version. Taflor resolves their dependencies again for the new
release. An extension that doesn't fit it any more is marked `incompatible` and left out until a
version that fits is installed. `taflor extension list` shows which and why
([Server extensions](extensions.md#upgrade)).

## Plugins after an upgrade { #plugins }

Bundled plugins update with Taflor. Installed plugins stay at their version. Each plugin names the
range of the plugin API it works with, and the update check on a plugin's page under *Plugins*
offers the versions that fit the new release ([Plugins](plugins.md)).

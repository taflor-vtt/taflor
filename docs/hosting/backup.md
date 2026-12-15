---
id: backup
summary: Backing up and restoring a whole instance, and exporting and importing single games.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Backup and restore { #backup }

An instance's data lies in two places: the database and the uploads in the data directory
(`/data/media` in the image). A backup holds both. To move a single game instead, export it
([below](#export)).

Keep a copy of `.env` somewhere safe as well. Without `POSTGRES_PASSWORD` the database volume
can't be reached. The secret key is in `.env` too when you set one there, else in
`/data/secret-key` ([The secret key](unattended.md#secret-key)), which the archive doesn't hold.
Without it every session ends and nothing else is lost.

## Back up { #back-up }

From the directory with `compose.yaml`:

```sh
docker compose exec taflor taflor backup
```

It prints the archive's name, `/data/backups/taflor-<time>.tar`, readable only by Taflor's user.
The archive holds the database (`database.pgdump`, in `pg_dump`'s custom format) and the uploads
(`media/`). The dump is consistent while the instance runs. Uploads that arrive during the backup
may be missing from it, so take backups at a quiet time.

The archive lies in the `data` volume, on the same disk as the instance. Copy it off the machine,
with the name `taflor backup` printed:

```sh
docker compose cp taflor:/data/backups/taflor-20261207-004208.tar .
```

Without `--keep`, `taflor backup` deletes no old archives, and once they fill the disk the instance
turns unhealthy. With `--keep 7` it keeps the seven newest after writing the new one. It only
deletes files named `taflor-<time>.tar` in that folder:

```sh
docker compose exec taflor taflor backup --keep 7
```

To back up every night, run that line from cron or a systemd timer on the host, followed by the
copy off the machine.

## Restore { #restore }

A backup restores into the same release or a newer one. Put the archive next to `compose.yaml`.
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
state.

Restore into a release older than the backup only from a backup taken with that release, because
a newer release's migrations may have changed the database. In a script, give the `exec` lines
`</dev/null`, since `docker compose exec` reads the script's input otherwise.

## Export a game { #export }

To move a single game to another instance, or to keep a copy of it, export it as
`<key>.taflor.zip`: its tables with their objects, fog and combat, its documents and the files they
use. The game's game masters and the admins find *Export this game* on the game's page under
*Games* ([Managing a game](../using/managing-a-game.md#export)). The command line does the same:

```sh
docker compose exec taflor taflor game export nordlicht --output /data/backups
docker compose cp taflor:/data/backups/nordlicht.taflor.zip .
```

The archive holds no people: no accounts, memberships, invites, saved views or rolls, and no owner
of a token or a document. An export is also the way back to an older version of a game's system:
import the export taken before the update. The archive names the plugins with their version but
doesn't include them, so the other instance needs them installed. `--output` takes a folder or a
file name, and only `--force` replaces an existing file.

The page writes the archive into the data directory before the download starts, and one export of
a game runs at a time. A game whose archive would be larger than 512 MiB is exported on the command
line only, and the page says so.

## Import a game { #import }

An exported archive becomes a new game on this instance. The admins, and everyone who may create
games ([Users and sign-in](users.md#creators)), find *Import a game* under *Games*, also when they
lead no game yet. The command line does the same and names the account that leads the new game:

```sh
docker compose cp nordlicht.taflor.zip taflor:/data/backups/
docker compose exec taflor taflor game import /data/backups/nordlicht.taflor.zip --gm anna
```

An archive imports into the release that made it or a newer one. An older release refuses it
and names what it doesn't know. Taflor 1.0, for example, refuses an archive of 1.1 with:

```text
export.json doesn't fit the game archive format.
  export.json#/game: Additional properties are not allowed ('cover', 'cover_art' were unexpected)
```

An import never replaces a game. The new game gets the archive's key, or the key with `-2` when
that is taken (`--key` sets another). The importer leads it and owns its documents. Invite the
players again and give them their tokens and documents. A token that was linked to a character of
the old instance keeps its values without the link.

The archive's plugins are pinned at their version where this instance has it installed, and at
another installed version where it hasn't. Plugins the instance lacks are listed afterwards. Their
objects keep their data and show as placeholders until you install them. An archive with documents
of a game system the instance doesn't have, or only in a version that doesn't take them, is
refused and names `id@version`: install the system first. Documents of an older version of the
system are migrated. When that is more than a page may do, the page names the command line, which
has no such limit.

Taflor checks the whole archive before it writes anything: its size, its entries, every record and
every file, which it checks like an upload. Objects and table settings go through the same checks
as when someone creates them on a table. An object whose data names a style, font or skin of a
plugin this instance lacks refuses the archive, and the message names the missing plugins: install
them, then import again. Objects of a plugin the archive leaves out but this instance has are
checked against its newest installed version and stored as a create would store them. Objects that
version wouldn't take, of a kind it dropped or with data its changed schema refuses, don't refuse
the archive: they stay placeholders with their data, as they were in the game they came from. The
same holds for objects of a plugin the game has on, when the game they came from kept them as
placeholders. The import's report lists them per plugin, such as "clocks@2.0.0: 3 objects", on the
page and in `taflor game import`. Switching the plugin on, or on at another version, checks them
again ([Managing a game](../using/managing-a-game.md#plugins)). A refused archive leaves nothing
behind. The page takes archives up to 2,000 MB, and the `[import]` section of `taflor.toml`
changes the limits ([Settings](settings-reference.md#instance-settings)).

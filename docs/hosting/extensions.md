---
id: hosting-extensions
summary: "Installing server extensions on a standalone instance: from the official registry, the management screen, taflor extension, [extensions] in taflor.toml, restarting, where the files go, upgrades, safe mode and removing an extension."
kind: how-to
since: 1.0.0
applies_to: pre-release
---

# Server extensions { #hosting-extensions }

A [server extension](../glossary.md#server-extension) is a Django app that adds to the Taflor
server itself, for example object kinds with rules of their own or a login method. It runs with the
server's full rights, so install only extensions whose authors you trust. An install, a removal
and every change in `taflor.toml` take effect at the next start.

An instance admin installs and removes extensions on the management screen *Server extensions*
([below](#screen)). The operator can also use the `taflor` command or name them in the
[operator file](../glossary.md#operator-file) `taflor.toml`.

## Installing an extension { #install }

```sh
docker compose exec taflor taflor extension install registry:clocks
docker compose restart taflor
```

Without Docker, run `taflor extension install …` as the user the instance runs as, then restart
`taflor serve`. Instead of a restart of the container or the service you can use the button of
the "Restart required" banner ([Restarting](#restart)).

The source is one of four kinds:

| source | example | what Taflor does |
|---|---|---|
| `registry:<id>` or `registry:<id>@<version>` | `registry:clocks@1.0.0` | downloads the wheel the official registry lists from its mirror, pinned by the hash of the signed index ([From the registry](#registry)) |
| `pip:<requirement>` | `pip:pbta-table==1.2.0` | downloads the package's wheel from the package index, pinned to one version and its hash |
| `git+https://<host>/<path>@<tag or commit>` | `git+https://github.com/example/pbta-table@v1.2.0` | clones the repository at that tag and builds a wheel with `uv build`. It keeps the commit |
| `path:/<folder>` | `path:/srv/ext/pbta-table` | builds a wheel from a copy of the folder, which may be read-only |

The package names its Django app in the entry-point group `taflor.extensions`
([Server extensions](../extending/server-extensions.md#packaging)). For a package that doesn't,
`--app <module>` names it. [Your first server extension](../extending/first-server-extension.md)
installs an example from its folder.

The package index is PyPI. For another index, or one in addition, set uv's `UV_INDEX_URL` or
`UV_EXTRA_INDEX_URL` in the container's environment. Taflor passes uv's own variables, the proxy
variables such as `HTTPS_PROXY` and the certificate paths on to uv and git, but not the server's
secrets. The index has to give the hash of each wheel. A folder of wheels in `UV_FIND_LINKS`
doesn't, and Taflor refuses a `pip:` source from there with "resolves to no single wheel".

The extension's dependencies come only as wheels, so the image needs no compiler. Taflor resolves
them with the versions of its own packages as constraints. A dependency that needs another version
of a package the server has, such as another Django, refuses the install, and nothing changes.
Taflor builds the new environment next to the old one and swaps it in only when everything is in
it.

The start after the install applies the extension's migrations: the image runs
`taflor serve --migrate`. Without Docker, run `taflor migrate` before `taflor serve`, or start
it with `--migrate`.

## From the registry { #registry }

The official Taflor registry lists server extensions that its maintainers reviewed, and keeps a
copy of each wheel on taflor.org. One of them is `clocks`, which the plugin of the same name needs
([Your first server extension](../extending/first-server-extension.md)). `registry:<id>` installs the newest version whose extension API
range admits this server's (`>=1.1,<2` admits Taflor's server API 1.1.0, for example).
`registry:<id>@<version>` installs that version. Taflor reads the signed index again for every
install, downloads the wheel from the mirror and checks its size and SHA-256 hash against the
index. The extension's dependencies come from the package index, as for a `pip:` source. The
registry reviews the extension, not its dependencies.

The registry is one of the catalogues in `plugins.catalogs`, as for plugins
([Installing plugins](plugins.md)). When `plugins.catalogs` or the allowed sources leave it out,
`registry:` sources are refused. The registry can mark a version:

| mark | what Taflor does |
|---|---|
| yanked | `registry:<id>` doesn't take it. `registry:<id>@<version>` still installs it, with the registry's reason as a warning |
| blocked | refused from every source: a `pip:` or `git+` source of the same wheel too, matched by its hash. An installed copy keeps running, and the management screen shows the reason |
| blocked as malware, by the signed official index | switched off at the next start, see below |

A running server can't unload a server extension: its code is part of the server process. When
the signed index blocks an installed wheel as malware, Taflor notes the wheel's hash in
`extensions/blocked.json`, writes `extension.block` to the audit log and shows a banner on every
management screen. From the next start the extension stays out of the server, whether the screen,
`taflor extension install` or `taflor.toml` installed it, and `taflor extension sync` builds the
environment without it. The "Restart required" banner offers that restart. Taflor checks the index
when you install, when an admin opens the management screen *Status* (once a day) and when
`taflor manage taflor_catalogues_check` runs. Then remove the extension: it isn't loaded any more,
so only with its tables kept. After a false positive, once the registry has lifted the block,
install it again.

`taflor extension list` shows each extension with its version, where it comes from (`ui` for
`taflor extension install`, `operator` for `taflor.toml`) and its state:

| state | meaning |
|---|---|
| `pending-restart` | installed, loads at the next start |
| `active` | loaded and running |
| `incompatible` | doesn't fit this version of Taflor or its packages. The list says why |
| `failed` | not loaded: its descriptor is broken, it can't be imported, or safe mode is on. The list says which |
| `blocked` | the registry blocks its wheel as malware: it stays out from the next start ([above](#registry)) |

## The management screen { #screen }

*Server extensions* in the management interface lists every extension with its version, its
source and its state, an `incompatible` one with the reason. Only instance admins see it.

*From the catalogue* lists the server extensions of the official registry, each with its licence,
the plugin it belongs to, whether a version fits this server's extension API, its dependencies and
the registry's notes on yanked and blocked versions. *Install* takes the newest version that fits,
*Update to* a newer one than the installed. When the index can't be read, the list says why.

To install one from elsewhere, enter its source and, for a package that doesn't name its Django app, the app.
The screen accepts fewer sources than `taflor extension install`:

- `registry:<id>` or `registry:<id>@<version>` from the official registry.
- `pip:<requirement>` from the package index the server uses.
- `git+https://<host>/<path>@<tag or commit>` from a host that `extensions.git_hosts` lists
  (by default `github.com`, `gitlab.com` and `codeberg.org`). The host must resolve to public
  addresses only, and git connects to the address Taflor checked, over https, without
  following redirects. Behind a proxy (`HTTPS_PROXY`) the proxy resolves the host itself, so
  this pin of the address doesn't apply there.
- No `path:` sources: a folder on the server is the operator's to install with
  `taflor extension install`.

Before anything happens, the screen says what an install means and asks you to confirm that you
trust the source. Then the install runs in the background, which takes a few minutes, and its
page updates by itself. When it is done, the extension loads at the next restart, which the page
and the "Restart required" banner offer ([Restarting](#restart)).

*Remove* takes out an extension that the screen or `taflor extension install` installed. You
choose whether its tables go: then Taflor writes a backup with `taflor backup` first and undoes
the extension's migrations. Tables can only be dropped while the extension is loaded.

Every install and removal goes into the audit log as `extension.install`, `extension.update`
(another version of an installed extension) or `extension.remove`.
The screen is read-only on a preconfigured instance and when `ui_install = false` (the `hosted`
preset), and the `taflor` command on the server does the installs and removals there.

## Extensions in taflor.toml { #taflor-toml }

The operator file can name extensions too:

```toml
[extensions]
enabled = ["pbta_table"]

[extensions.sources]
pbta_table = "pip:pbta-table==1.2.0"
```

`enabled` lists the Django apps that load. `[extensions.sources]` says where to install an app
from, in the same three forms as above. The image installs them at every start that finds them
missing or changed (see [below](#upgrade)). An app in `enabled` without a source has to be in
Taflor's own Python environment already, for example in an image you build on top of Taflor's.
An app with a source that `enabled` doesn't list is installed but doesn't load. A `path:` or git
source is built once: a changed folder, or a moved tag, is built again only when the source text
changes, or after you remove the entry and add it again.

`taflor extension install` and `remove` refuse the apps that `taflor.toml` names. Change them in the
file and restart.

`ui_install = false` in `[extensions]` keeps the management screen from installing or removing
extensions, which leaves that to the operator. The `hosted` preset sets it. The `taflor` command
isn't affected.

## Restarting { #restart }

As long as a change waits for the next start, every management screen shows an instance admin
the banner "Restart required" with the list of changes: an extension installed, updated or
removed, or safe mode switched on or off.

`taflor serve`, which the image runs, starts hypercorn as a process of its own and watches it.
The banner's button *Restart now* asks it to start hypercorn again, and the container keeps
running:

1. It runs `taflor extension sync` and `taflor migrate` in new processes, which load what the
   next start loads. When the migrations fail, the server runs on as before, and the banner
   shows the error. Then it notes the state of each extension as the next start loads it, as
   a start does, so `taflor extension list` shows `active` afterwards.
2. It closes the open connections of the tables with the close code 1012 ("service restart").
   The tables connect again on their own once the server is back, and changes made in the
   meantime are sent then.
3. It stops hypercorn and starts it again. The server is gone for a few seconds.

The request reaches every `taflor serve` that shares the data directory. They run the sync and
the migrations one after the other, so the later ones find the migrations applied. Processes that
don't
share it, such as replicas on other hosts, and a server that runs without `taflor serve` (for
example under another ASGI server) need a restart of their own. Their banner has no button and
says so. The audit log records each request as `server.restart`.

## Where the files go { #files }

Everything lives in `extensions/` in the data directory (`/data/extensions/` in the image):

| path | what |
|---|---|
| `extensions.lock` | what is installed: per extension its source, the exact version or commit, the wheel's SHA-256 hash, and the dependencies with their hashes. `taflor extension` writes it, never `taflor.toml` |
| `wheels/` | the wheels built from git and folder sources, and those downloaded from the registry |
| `blocked.json` | the hashes of the wheels the registry blocks as malware, which stay out from the next start ([From the registry](#registry)). Removing the extension takes its wheel out again |
| `venv` | a link to the Python environment the extensions are installed in. Taflor's own packages come first, so an extension can't replace them |
| `venvs/` | the environments themselves. An install builds a new one, and a running server keeps the one it started with until it restarts. One that no process uses any more is deleted at the next restart with the banner's button, the next `taflor extension sync` (the image runs it at every start) or the next install |
| `jobs/` | the installs and removals of the management screen, kept for a day |

A backup of the data directory ([Backup and restore](backup.md)) includes these files. Leave them
to `taflor extension`: an `extensions.lock` changed by hand no longer matches the environment, and
Taflor then loads none of these extensions until the next `taflor extension sync`.

## At the start and after an upgrade { #upgrade }

Before every start the image runs `taflor extension sync`. It installs the extensions again when
`venv` is missing, for example in a new volume restored from a backup, with the exact versions and
hashes of the lock. After an upgrade to a new Taflor or Python version it resolves the dependencies
again under the new versions. An extension that no longer fits is marked `incompatible` with the
reason and left out, and the server starts without it. Once a later version fits again, the next
sync takes it back in.

Building a wheel from a git or folder source needs the package index as well, for the build
backend that `[build-system] requires` names in the extension's `pyproject.toml` (setuptools
without one). Taflor installs it only as a wheel, pinned with its hash. A backend that asks for
further packages while it builds fails the build: name them in `requires` too.

A sync that builds needs the package index and the git hosts. When it fails, the server starts
without the extensions, and the log of the container says why.

Without Docker, run `taflor extension sync` after you upgrade `taflor-server`. Until then the
extensions don't load, and `taflor serve` says so at the start.

## Safe mode { #safe-mode }

[Safe mode](../glossary.md#safe-mode) (`taflor safe-mode on`, `TABLE_SAFE_MODE=1` or
`security.safe_mode = true` in `taflor.toml`) leaves out, from the next start, the extensions
installed with `taflor extension install`. Those named in `taflor.toml` still load.

An extension that fails while the server loads it stops every start, and the container restarts
again and again. `taflor safe-mode`, `taflor doctor`, `taflor extension list` and
`taflor extension sync` don't load extensions, so they still work. Since `docker compose exec`
needs a running container, start a new one for the command:

```sh
docker compose run --rm taflor safe-mode on
docker compose restart taflor
```

`TABLE_SAFE_MODE=1` in the `environment` of the `taflor` service in `compose.yaml` does the same
until you take it out again. Then remove the extension (see [below](#remove)) and switch safe mode
off.

An extension named in `taflor.toml` loads in safe mode too: take it out of `[extensions] enabled`
instead.

## Removing an extension { #remove }

On the management screen, *Remove* does this ([above](#screen)). From the command line:

```sh
docker compose exec taflor taflor extension remove pbta_table
docker compose restart taflor
```

When the extension has tables, `remove` asks first, writes a backup with `taflor backup` and
drops the tables by undoing the extension's migrations. Then it uninstalls the extension. `--yes` skips the question, `--no-backup` the backup,
and `--keep-data` leaves its tables in the database.

The tables can only be dropped while the extension loads. In safe mode it doesn't, and
`TABLE_SAFE_MODE=0 taflor extension remove <app>` loads it for that one command. An extension that
can't load at all can only be removed with `--keep-data`.

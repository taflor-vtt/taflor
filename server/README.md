# taflor-server

Taflor's server and client: the Django app `taflor_server` (app label `table`), the standalone
project around it and its test runner. The client lives in `taflor_server/static/table/js/` and is
served as static files, without a build step. `taflor_server/README.md` describes the table itself.

## Development setup

You need Python 3.14, [uv](https://docs.astral.sh/uv/) and PostgreSQL 15 or later, the only
database Taflor runs on (a user's preferences rely on `NULLS NOT DISTINCT`). Node is only needed for
the client tests.

```sh
cd server
uv sync                  # the dependencies and the dev tools into server/.venv
uv sync --extra redis    # also channels-redis and redis, for the multi-process model
```

The settings (`taflor_server/standalone/settings.py`) come from the environment:

| variable | default | |
|---|---|---|
| `DATABASE_NAME` | `taflor` | also names the test databases (`test_<name>…`) |
| `DATABASE_USER`, `DATABASE_PASSWORD`, `DATABASE_HOST`, `DATABASE_PORT` | libpq's defaults | empty: the local socket and the current user |
| `DEBUG` | `false` | `true` for development |
| `SECRET_KEY` | generated into `secret-key` in `TABLE_DATA_DIR`, a fixed key with `DEBUG` | `SECRET_KEY_FILE` names a file with it instead |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` with `DEBUG` | comma-separated |
| `TABLE_BEHIND_PROXY` | `false` | `true` behind a TLS-terminating proxy that sets `X-Forwarded-Proto` and `-Host` |
| `CSRF_TRUSTED_ORIGINS` | none | comma-separated, e.g. `https://table.example.org` |
| `TABLE_SECURE_COOKIES` | on unless `DEBUG` | session and CSRF cookies only over HTTPS |
| `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | off | Django's settings of the same names |
| `REDIS_URL` | none | Redis channel layer and cache; without it, both are in-process |
| `TABLE_DATA_DIR` | `server/.data` | uploads go to its `media/` |
| `TABLE_MAX_UPLOAD_MB` | `50` | the largest file a table takes, in MiB, as a whole number of 1 or more |
| `TABLE_HOST` | `taflor_server.standalone.host.StandaloneHost` | the `TableHost` implementation (SPEC §5.8): the standalone host takes roles from game membership |
| `TABLE_CSP` | `enforce` | the table page's Content Security Policy (SPEC §10.9): `enforce` blocks and reports violations, `report-only` reports them and blocks nothing, `false` sends no policy |

A host project with its own settings lists `taflor_server.bundled.BundledPluginsFinder` in
`STATICFILES_FINDERS`, next to Django's two finders, as the standalone settings do. It serves the
bundled plugins (`taflor_server/plugins/`) as `table/plugins/<id>/…`; without it, `manage.py check`
reports `taflor_server.E001` once there are bundled plugins.

A release ships each bundled code plugin twice: as its source modules and as a pre-built bundle in
`plugins/<id>/_bundle/`, which the browser loads as one module instead of one per source file.
`TAFLOR_PLUGIN_BUNDLES` decides which one runs. With `auto` (the default) a plugin runs its bundle
when `DEBUG` is off, with `on` also under `DEBUG`, and with `off` it always runs its sources. A
bundle only runs while it matches the plugin's current files, so after an edit the plugin runs its
sources until the bundle is built again. Where bundles are allowed and a plugin still runs its
sources, `manage.py check` warns with `taflor_server.W001` and names the reason, for example "no
bundle" in a checkout or a git install. Build the bundles with
`npm ci --ignore-scripts --prefix scripts/bundle` and `node scripts/bundle/bundle-plugins.mjs`, or
set `off` to run the sources on purpose. Any other
value is the error `taflor_server.E002`.

The database user needs the right to create databases, for the tests.

```sh
createdb taflor
DEBUG=true uv run python manage.py migrate
DEBUG=true uv run python manage.py setup reset    # prints a setup token
DEBUG=true uv run hypercorn taflor_server.standalone.asgi:application
```

Until the setup wizard has finished, every page leads to it (`/setup/`). It asks for the token
that `setup reset` printed, and creates the administrator account.

With `DEBUG`, hypercorn serves the static files too. Without `REDIS_URL`, run one worker only:
the in-memory channel layer and the local cache only hold within one process (SPEC §2.2).

## Tests

```sh
DATABASE_NAME=taflor_me uv run python manage.py test                      # all
DATABASE_NAME=taflor_me uv run python manage.py test taflor_server.tests.test_notes
```

`manage.py test` uses `taflor_server.testing.settings`. The runner
(`taflor_server.testing.runner.TaflorTestRunner`):

- migrates a template database once per set of migration files, named
  `test_<DATABASE_NAME>_template_<fingerprint>`, and clones the test databases from it. They are
  kept between runs (`--keepdb` is always on) and cloned again only after a run that did not end
  cleanly or when the migrations change. Templates unused for 7 days are dropped.
- runs in 12 processes unless `--parallel` says otherwise, the slowest test classes first. The
  durations of the last runs are kept in `~/.cache/taflor/test-durations.json`.
- isolates the runs: uploads go to a temporary `MEDIA_ROOT`, the cache is in memory, passwords
  use a fast hasher, expected 4xx responses are not logged, and every test starts in the default
  language.

Runs with the same `DATABASE_NAME` wait for each other. Give every checkout that runs tests at the
same time its own `DATABASE_NAME`.

The client tests run in node: `node --test 'taflor_server/tests/js/*.mjs'`.

## Migrations

Hosts run the migrations while replicas of the old release still serve, and may roll back to the
old image afterwards. The old code then writes rows without the columns the new release added.
So for a migration:

- A column added to an existing table has a `db_default` (or `null=True`), not only a `default`.
  Django's `default` fills the existing rows and then drops the column's default in the
  database, so an old replica's insert fails.
- Its table and column go into `ADDED_COLUMNS` in `taflor_server/tests/test_old_inserts.py`,
  with the release that adds it. That test fails for an `AddField` that the list lacks and for a
  listed column without a default in the database.
- A released migration stays as it is. A fix comes as a new migration, as `table.0012` does for
  `table.0011`.

## Checks

`scripts/check.sh` in the repository root runs every check, for the team's `claude-herdr check`
hook and for CI (`.forgejo/workflows/ci.yml`):

```sh
scripts/check.sh run              # quick checks: ruff, makemigrations --check, lint-imports, reuse lint
scripts/check.sh run server client website   # and the tests of these units
scripts/check.sh full             # everything
```

The client unit also runs the plugin bundler's tests (`scripts/bundle/`): they bundle every code
plugin into a temporary folder and check that each behaves the same from its sources and from its
bundle. They need node and the bundler's pinned esbuild, which
`npm ci --ignore-scripts` in `scripts/bundle` installs from the npm registry or its cache, on
developer machines as in CI. `--ignore-scripts` skips esbuild's install script, which could fetch a
binary. esbuild finds its binary through the pinned platform package instead. Hosts need neither,
and neither does development without the checks: without a bundle, plugins run from their sources.

The package unit (`scripts/check.sh run package`, and in `full`) builds the release's Python
packages from a copy of what git tracks (`tracked-copy`, see below) with
`scripts/build-packages.sh`, as the release job does, and fails
unless every code plugin in the wheel and the sdist has a fresh bundle. It needs uv and the
bundler's esbuild.

The browser unit (`scripts/check.sh run browser`, and in `full`; `claude-herdr check` runs it for
every change under `server/`) is the browser smoke, `scripts/browser-smoke.sh`: the checkout's
standalone served as in production, with a GM, a player and a viewer at one table in headless
Chromium, driven by the testkit's pinned playwright-core (`npm ci` in `testkit/`). It takes about
45 s. It needs a Chromium: the system's (`chromium`, on Debian `apt install chromium`), the one
`TAFLOR_CHROMIUM` names, or Playwright's (`npx playwright-core install chromium` in `testkit/`).
Without one the unit fails with "no Chromium". `scripts/browser-smoke.sh firefox` runs it in
Playwright's Firefox (`npx playwright-core install firefox`), as CI does nightly.

The website unit builds from a copy of what git tracks, as it is in the working tree
(`scripts/check.sh tracked-copy DIR`): untracked files and empty directories in the checkout can't
make the build pass where a clean checkout fails.

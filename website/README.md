# Taflor website

Static site for taflor.org: the product page in English (`/`) and German (`/de/`), the docs
(`/docs/`, MkDocs) and the demo table (`/demo/`). No server code, database or accounts.

## Layout

- `src/`: product page sources. `index.html` (en), `de/index.html` (de), `404.html`, `assets/`
  (CSS, `scheme.js`, favicon, the table screenshot, self-hosted fonts with their OFL licences).
  HTML may include `<!-- include: partials/<file> -->`; `build_pages.py` resolves it. `partials/`
  holds the shared header, footer and logo, `placeholders/` the pages shown at `/docs/` and
  `/demo/` until those exist.
- `src/plugins/`, `src/de/plugins/`: the plugins pages, a search over the registry's catalogue
  (`/registry/index.json`, catalogue/v1), which they fetch at runtime. Without the index (until the
  registry is deployed) they say so. `assets/plugins/catalogue.js` reads the index and judges
  compatibility by the plugin API, the protocol and the server API, which `build_pages.py` writes
  into the pages from `protocol/version.js` and `server/taflor_server/extensions.py`.
  `assets/plugins/page.js` draws the tiles, the filters and one listing at `?p=<id>`.
- `src/impressum/`, `src/datenschutz/`: Impressum and Datenschutzerklärung (German, binding);
  `src/imprint/`, `src/privacy/`: English translations. Linked from every footer and the docs footer.
  The operator's street, postcode and town, and phone number are not in the repository: the pages
  hold `${TAFLOR_LEGAL_STREET}`, `${TAFLOR_LEGAL_PLACE}` and `${TAFLOR_LEGAL_PHONE}`, which
  `nginx/legal.sh` fills in when the container starts (see Deploy).
- `mkdocs.yml`, `docs-overrides/`: docs site (MkDocs Material, sources in the repository's `docs/`;
  `design/` and `assets.md` are not published, and the design specification is `SPEC.md` in the
  repository). The build runs `mkdocs build --strict` from the repository root
  into `dist/docs`, with `llms.txt`, `llms-full.txt` and a `.md` copy of every page. Requirements: `requirements-docs.txt` (the Docker build installs them). Every docs page carries
  YAML front matter (`id`, `summary`, `kind`, `since`, `applies_to`, SPEC §13.1).
- `demo/`: demo table (English only). The table client runs on `SandboxSync`, an in-memory
  stand-in for the server: no server, socket, account or storage on load; a reload resets the
  scene, `?as=player` shows it as a player. `index.html` (the bar), `demo.js` (entry), `scene.js`
  (the scene in the v2 object shape: the battlemap with only a few things on it, and the travel
  map that the saved views lead to; the rest the visitor adds from the menu. It started from the
  server's `sandbox.py`, without its host and music), `travel-map.svg` (drawn by
  `travel_map.py`). `demo/build.sh OUTDIR` copies these and
  the client parts the page loads (`server/taflor_server/static/table`: `js/` without `js/dev/`,
  seven stylesheets, `fonts/`, `patterns/`, the battlemap, licence notes) to `OUTDIR` and
  `OUTDIR/table/`; `build.sh` calls it.
- `nginx/`: server config for the image. The product page gets a strict CSP (one script of its
  own, `assets/scheme.js`, and nothing from other origins), the plugins pages the same plus
  `connect-src 'self'` for the index; `/docs/`
  and `/demo/` have their own (the demo: scripts, fonts and connections from the site only;
  `'unsafe-inline'` styles because the client writes SVG markup and one `<style>` element;
  `blob:` images and media for fog textures and files dropped on the table). `legal.sh` runs
  from the image's `/docker-entrypoint.d/` and fills the legal pages' placeholders from the
  environment. Without a value the container stops.
- `deploy/`: swarm stack and deploy script for `~/deployments/taflor` (traefik, `myresolver`;
  www.taflor.org, taflor.de and www.taflor.de redirect permanently to https://taflor.org), and
  the plugin registry's parts: `registry-receive.sh`, `registry.yml`, `registry-manage.sh` (see
  Deploy).

## Build

```sh
pip install -r website/requirements-docs.txt
website/build.sh                       # → website/dist
docker build -f website/Dockerfile -t lorebase.eu/sven/taflor-website:dev .
docker run --rm -p 8080:80 -e TAFLOR_LEGAL_STREET="Musterweg 1" \
    -e TAFLOR_LEGAL_PLACE="12345 Musterstadt" -e TAFLOR_LEGAL_PHONE="0123 456789" \
    lorebase.eu/sven/taflor-website:dev
```

The build context is the repository root. BuildKit filters it with `website/Dockerfile.dockerignore`.
The Dockerfile copies only what the build reads: `docs/`, `website/`, `CHANGELOG.md`,
`LICENSES/MPL-2.0.txt`, the table client (`server/taflor_server/static/table/`), the bundled plugins
(`server/taflor_server/plugins/`) and the files the docs hooks read (`protocol/data/hooks.json`,
`protocol/schemas/manifest/v2.json`, `server/taflor_server/manifests.py`). So the image stays the
same with the legacy builder. `tests/test_dockerfile.py` fails when a script reads a repository
path the Dockerfile doesn't copy.

## Deploy

`deploy/deployment.yml` and `deploy/deploy.sh` go to `~/deployments/taflor` on the server. Next
to them, a `.env` holds the registry token and the legal pages' values, quoted:

```sh
REGISTRY_TOKEN="..."
TAFLOR_LEGAL_STREET="<street and number>"
TAFLOR_LEGAL_PLACE="<postcode and town>"
TAFLOR_LEGAL_PHONE="<phone number>"
```

`deploy.sh` refuses to deploy without them, and `deployment.yml` passes them to the container,
where `nginx/legal.sh` writes them into the four legal pages. Changing a value needs another
`deploy.sh` run, not a new image.

### The plugin registry

nginx serves the registry's signed index and mirror, `/registry/index.json` and
`/registry/files/`, from `~/deployments/taflor/registry/current` on the host, mounted read-only
at `/srv/registry` (`deploy.sh` creates the folder). The registry's publish workflow
(taflor/registry) fills it over ssh with a deploy key whose `authorized_keys` line allows only
`registry-receive.sh`:

```text
restrict,command="/home/<user>/deployments/taflor/registry-receive.sh" ssh-ed25519 AAAA... taflor-registry-publish
```

The script lets rsync write into `registry/incoming/` (rrsync, write-only) and, on `activate`,
checks the upload against the run's `SHA256SUMS`, hard-links exactly those files into
`registry/releases/<time>-<hash>/` and points `current` at it in one rename. The five newest
releases stay. A rollback points `current` back at an older one:

```sh
cd ~/deployments/taflor/registry
ln -s releases/<older> current.new && mv -T current.new current
```

Instances refuse an index older than the newest they have accepted, so a rollback helps against
broken files, not against a bad index: for that the registry publishes a new one.

The submission service (`/registry/submit/`, `/registry/review/`) runs in the same stack once
`.env` sets `TAFLOR_REGISTRY_SERVICE=1` and the service's settings (`registry.yml` lists them).
Its image is `lorebase.eu/sven/taflor-registry-service` (taflor/registry, `service/Dockerfile`).
Its data (the SQLite queue, its clone of the queue repository taflor/registry-queue,
`ssh/known_hosts` for lorebase.eu) lives in `~/deployments/taflor/registry-service`, and its
deploy key for lorebase.eu is the swarm secret `taflor_registry_git_key`. That key writes only to
the queue's branch `pending`. Main moves on through taflor/registry's promote workflow or a
maintainer's merge (taflor/registry's README, "The queue"). Without the service those paths answer 502 and the rest of the
site works. Cron runs its commands through `registry-manage.sh`, each run skipped while the last
one still runs:

```cron
* * * * *  flock -n /tmp/taflor-registry-check.lock ~/deployments/taflor/registry-manage.sh check_submissions
17 * * * * flock -n /tmp/taflor-registry-poll.lock ~/deployments/taflor/registry-manage.sh poll_listings
```

## Writing

German texts follow Sven's style guide (svenspeak): no dashes as punctuation, no semicolons,
straight quotes, "du". Both languages state the project status plainly: the latest release, that it
installs from PyPI (`taflor-server`, `taflor-protocol`) as a Django app
for a host project, that it runs on its own from the container image since 0.8.0, no dates, and where the source is: the
repository on lorebase (https://lorebase.eu/taflor/taflor) for issues and changes, GitHub
(https://github.com/taflor-vtt/taflor) as its read-only mirror. The product pages take the latest
release from `CHANGELOG.md` (`<!-- release: version -->`, `<!-- release: date -->`, filled by
`build_pages.py`), and the docs page `changelog.md` is generated from it (`docs_hooks.py`).

## Light and dark

The site and the docs follow the system's `prefers-color-scheme` until the visitor switches with
the button in the header. The choice is stored only then, in localStorage under `taflor-scheme`,
which both read: `src/assets/scheme.js` for the product pages (it sets `data-scheme` on `<html>`,
and `site.css` picks its colours with `light-dark()`), `docs-overrides/assets/taflor/scheme.js`
for the docs. The docs replace Material's palette toggle (`docs-overrides/partials/palette.html`
and `partials/javascripts/palette.html`) because it stores the palette on every visit. The privacy
pages name the key.

## The table screenshot

`src/assets/table-1122.{webp,jpg}` and `table-2244.webp` show the demo table as the game master
sees it, the battlemap without the note beside it. Taken in a headless Chromium at 1440 × 900
CSS px and device scale 2.1031 from `/demo/` of a local build, after 10 s with motion on, then
cropped to 2208 × 1551 from (745, 212) and scaled to 2244 × 1576, and to 1122 px for the 1×
files. The plugin labels on it (`.plugin-labels` in `site.css`) point at
positions in percent of the picture, so a new screenshot needs them checked.

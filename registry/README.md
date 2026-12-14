# Registry service

The plugin registry of taflor.org, in `registry/` of taflor/taflor. Authors submit a version at
`https://taflor.org/registry/submit/`, maintainers review it at `/registry/review/`, and the
service writes the index that instances read, `https://taflor.org/registry/index.json`. Its
database holds the listings and their versions. A version gets in only through a maintainer's
Accept. The rules are SPEC §10.12 and the reference "Plugin registry"
(`docs/extending/reference/plugin-registry.md`).

The service is a small Django project. It installs taflor-server from this checkout (`../server`,
a uv path dependency) for Taflor's install validator and its safe fetch, so it checks with the
server code of the same commit. Its package `registry_tools` holds the archive check
(`registry_tools.validate`) and the fetch (`.fetch`).

## What it does

1. **The form.** Anyone gives the https URL of a release zip, the kind (plugin or system, which
   the checks take from the manifest in the end), a mail address and a note. The
   registry lists that URL, so the file has to stay there. A hidden honeypot field drops bots
   without a word. One mailbox gets at most `REGISTRY_MAILS_PER_ADDRESS` confirmation mails a
   day (case and a `+tag` don't make another mailbox), and the form takes
   `REGISTRY_SUBMISSIONS_PER_HOUR` submissions an hour from everyone together. See "Limits" for
   why no limit counts per client address.
2. **The confirmation.** The mail holds a link to a page with a button. Opening the link
   confirms nothing, so a mail scanner can't confirm. Unconfirmed submissions are deleted after
   `REGISTRY_CONFIRM_HOURS`. The same link shows the submission's status afterwards.
3. **The checks** (`check_submissions`, every minute). The service fetches the zip through
   taflor-server's fetch (https only, public addresses only, 20 MB, a deadline), runs Taflor's
   install validator, computes the sha256 and compares the version with the newest listed one:
   files added, removed and changed, the text files line by line, the tier and the API range.
   The previous version comes from its download URL, and only with the sha256 the registry
   recorded. If the author has changed or removed that file, the diff says so and shows
   nothing. Every checked submission goes to the queue, also one with errors, so the
   maintainer can reject it with the reason. A submission whose checks were started three times
   without a result (the process was killed) goes to the queue with that error.
4. **The review.** Maintainers log in and see the queue: the validator's output, the tier, the
   licence, the files and the diff. Accept lists the version with its URL, sha256, size, API
   range and tier, and writes the index. A new listing needs its owner and source repository.
   The newest version's manifest gives the listing its title, description, kind, category,
   tags, systems and licence. Reject needs a reason, which goes to the submitter by mail.
   "Check again" puts a submission back to the checks.
5. **Yank, block, lift.** The listing pages under `/registry/review/listings/` show each
   listing's versions and its audit. A maintainer yanks a version (instances offer it no more
   but keep it where it runs), blocks it (instances refuse to install or enable it and warn
   about installed copies, SPEC §10.12) or makes it stable again. A yank and a block need a
   reason, a block also its reason type. The index keeps a blocked version with its reason but
   without its download.
6. **The index** (`submissions/index.py`). Every decision writes `index.json` from the database
   into `REGISTRY_PUBLIC_DIR`, and so does `manage.py write_index`, which the container runs at
   each start. It is an unsigned catalogue/v1 with the listings that have a version, validated
   against the schema before the write, and replaced in one rename. While the database has no
   listing, nothing is written and an existing file stays. If the write fails at the start,
   the service starts anyway and nginx keeps serving the last index. Every decision, a "Check
   again" included, also gets an audit entry: who, when, what and why.
7. **The comparison** (`manage.py write_index --check OLD`). It writes nothing. It compares the
   index the database gives with an old one, a file or an https URL, and prints the
   differences. The fields the registry leaves out on purpose (signatures, expires, extensions,
   manifest, protocol, a listing's tier, icon, media) are one summary line. It fails when a
   listing or version is in only one of the two, or when a version's sha256, size, tier or
   download differs. A download that moved from the old mirror `https://taflor.org/registry/files/`
   to the author's URL doesn't count.

## Running it

```sh
cd registry
uv sync --frozen
uv run --frozen python manage.py migrate
uv run --frozen python manage.py collectstatic --noinput
uv run --frozen python manage.py add_maintainer sven --name "Sven Bröckling" --email sven@example.org
uv run --frozen hypercorn --bind 127.0.0.1:8200 registry_service.asgi:application
```

`add_maintainer` asks for the password (or reads `REGISTRY_MAINTAINER_PASSWORD`) and creates or
updates the user. The password needs 12 characters and must not be a common one. The login is
throttled per user name ("Limits"). Only maintainers can log in, and the audit names them.

For development, `REGISTRY_DEBUG=1` uses an SQLite file in `registry/data/`, prints mails to the
console, writes the index into `registry/data/public/` and needs no secret key. The tests use no
network:

```sh
uv run --frozen python manage.py test submissions registry_tools
```

## Cutover

Until December 2026 the listings were TOML files in taflor/registry, from which a CI job built a
signed index with a mirror. `manage.py import_listings DIR [--commit SHA] [--no-fetch]` takes
them over once (`submissions/importing.py`). DIR holds `plugins/*.toml`, such as `git archive
--prefix=registry/ <commit> plugins` unpacked into `/tmp`. Server extensions are refused: the
registry lists plugins and systems only.

- Each file becomes a listing with its owner, source, category and tags, each `[[versions]]`
  entry a version with its download, sha256, size, API range, tier and status, and `reviewed`
  as who accepted it and when it was published. `path`, `manifest` and `homepage` are ignored.
  A file without versions becomes a listing without versions, and an Accept adds the first.
- The texts (title, description, kind, licence, systems) were never in the files. The import
  reads them as an Accept does, from the manifest in the newest version's archive, fetched
  through Taflor's fetch and used only with the file's sha256. A failed fetch is a note, and
  the next Accept sets them. `--no-fetch` skips the fetch.
- Each listing and version gets the audit row "imported from taflor/registry <commit>" by
  `import`. An accepted submission of the same plugin and version becomes the version's record,
  so nothing is listed twice. A submission that still waits for review of a version the import
  listed is printed: Accept refuses it ("listed already"), so reject it.
- All or nothing: a problem in one file stops the import before it writes. A second run changes
  nothing. A version that is in the database with another download, sha256 or size stops it.
- It doesn't write the index. The order on taflor.org, as the runbook has it: back up, deploy the
  new image and nginx together, then

  ```sh
  registry-manage.sh import_listings /tmp/registry --commit <commit>
  registry-manage.sh write_index
  registry-manage.sh write_index --check /tmp/old-index.json
  ```

  with the old index from the backup in `/tmp/old-index.json`. `--check` must end with "no
  difference in id, version, download, sha256, size or tier".

## Settings

Everything comes from the environment.

| variable | default | meaning |
|---|---|---|
| `REGISTRY_SECRET_KEY` | required | Django's secret key. It also keys the hashes of mailboxes and user names, and signs the device cookies |
| `REGISTRY_DEBUG` | off | development mode |
| `REGISTRY_ALLOWED_HOSTS` | `taflor.org` | comma-separated host names |
| `REGISTRY_BASE_URL` | `https://taflor.org` | the public address, for the links in mails and CSRF |
| `REGISTRY_DB_HOST` | empty | the PostgreSQL host. Empty: SQLite |
| `REGISTRY_DB_PORT`, `REGISTRY_DB_NAME`, `REGISTRY_DB_USER`, `REGISTRY_DB_PASSWORD` | `5432`, `taflor_registry`, `taflor_registry`, empty | PostgreSQL |
| `REGISTRY_DB_PATH` | `registry/data/service.sqlite3` | the SQLite file |
| `REGISTRY_STATIC_ROOT` | `registry/data/static` | where `collectstatic` writes. WhiteNoise serves it under `/registry/static/` |
| `REGISTRY_EMAIL_HOST` | empty | the SMTP server. Empty: mails go to the console |
| `REGISTRY_EMAIL_PORT`, `REGISTRY_EMAIL_USER`, `REGISTRY_EMAIL_PASSWORD`, `REGISTRY_EMAIL_USE_TLS` | `587`, empty, empty, on | SMTP |
| `REGISTRY_EMAIL_FROM` | `Taflor registry <registry@taflor.org>` | the sender |
| `REGISTRY_MAINTAINER_EMAILS` | empty | comma-separated addresses that hear about new items in the queue |
| `REGISTRY_SUBMISSIONS_PER_HOUR` | `20` | submissions through the form in an hour, from everyone together. Each one sends a confirmation mail, so the cap also keeps the sender's reputation |
| `REGISTRY_MAILS_PER_ADDRESS` | `3` | confirmation mails per mailbox and day |
| `REGISTRY_CONFIRM_HOURS` | `48` | how long a confirmation link works |
| `REGISTRY_LOGIN_GLOBAL_FAILURES` | `100` | failed logins in 15 minutes, from browsers without a device cookie together, before such logins answer 429 |
| `REGISTRY_KEEP_DAYS` | `30` | days after the decision until the submitter's address, note and mailbox hash are blanked |
| `REGISTRY_PUBLIC_DIR` | `registry/data/public` | where `index.json` goes. nginx serves it as `/registry/index.json` |

## Limits

On taflor.org traefik publishes its ports through swarm's ingress mesh, so every client reaches
nginx and the service from an ingress address (10.0.0.x). A limit per client address would be
one limit for everyone. So nothing in the service counts per address (`submissions/limits.py`):

- The login counts failed attempts per user name: after 10 in 15 minutes, logins at that name
  answer 429 until the oldest failure is 15 minutes old. Names that don't exist count the same
  way, each in its own bucket, so trying names locks no real maintainer and doesn't tell which
  names exist. A browser that has logged in to a name before carries the device cookie
  `registry_device` (signed, 180 days, only below `/registry/review/`). Its attempts at that name
  count for that browser alone, so neither a flood nor someone who knows a maintainer's name
  can lock the maintainer out of a browser they have used. Attempts without such a cookie also
  count together: after `REGISTRY_LOGIN_GLOBAL_FAILURES` in 15 minutes they all answer 429. The
  check comes before the password hash, so a flood costs no hashing. nginx limits login POSTs
  per `registry_device` value too, but it can't check the signature: random values give an
  attacker a fresh nginx bucket each. Against a flood it is this cap in the service that
  counts.
- The form counts confirmation mails per mailbox (`REGISTRY_MAILS_PER_ADDRESS` a day, beyond
  them it pretends to send) and all submissions together (`REGISTRY_SUBMISSIONS_PER_HOUR` an
  hour, then 429). The confirmation link, a 64-character secret, needs no limit.

Only a browser that has logged in before gets through a flood or a lockout of its name. So log
in once on every device you review from, before you need it. A maintainer locked out in a new
browser waits 15 minutes, or empties the failures on the server: `registry-manage.sh shell -c
"from submissions.models import LoginFailure; LoginFailure.objects.all().delete()"`.

## Personal data

For the privacy notice: the service stores a submitter's mail address, their note and a keyed
hash of the mailbox, for the limit on mails. It stores no IP address. An unconfirmed submission
is deleted after
`REGISTRY_CONFIRM_HOURS`. `check_submissions` blanks the address, the note and the hash
`REGISTRY_KEEP_DAYS` after the decision. A submission that waits for review keeps them, since
the decision goes to that address. The URL, the check results and the decision stay, as the
record of what was listed. Failed maintainer logins (a keyed hash of the name tried or of the
browser's device cookie, and the time) are deleted after a day. A maintainer's browser keeps
the device cookie `registry_device` for 180 days after a login. To delete a submitter's data on
request:

```sh
uv run --frozen python manage.py shell -c \
  "from submissions.models import Submission; Submission.objects.filter(email__iexact='ADDRESS').update(email='', note='', sender='')"
```

## Deployment

`registry/Dockerfile` builds the image `lorebase.eu/sven/taflor-registry-service` from the
repository root, since it installs `server/` and `protocol/` of the same checkout:

```sh
docker build -f registry/Dockerfile -t taflor-registry-service:dev .
```

- The image runs as uid 10001. On start it migrates the database, writes the index, then serves
  on port 8200 without an access log. A health check asks for the form as the first of
  `REGISTRY_ALLOWED_HOSTS`. With arguments it runs them instead. A failed index write is
  logged and doesn't stop the start.
- `/data`, a mount owned by uid 10001, holds the SQLite database (`REGISTRY_DB_PATH`).
- `/public` (`REGISTRY_PUBLIC_DIR`) gets `index.json` with mode 0644. The image's folder is owned
  by uid 10001 with mode 0755, which an empty volume mounted there takes over.

On taflor.org the service runs in the taflor stack: `website/deploy/registry.yml`, and
`website/README.md`, "The plugin registry".

- nginx proxies `/registry/submit/`, `/registry/review/`, `/registry/language/` and
  `/registry/static/` to the service, with `X-Forwarded-Proto`, which the service trusts. So it
  must never publish a port of its own. nginx serves `/registry/index.json` from the volume
  `registry-public`, read-only.
- A `limit_req` on the login and the form's POSTs only stops floods. Under the ingress mesh it
  counts everyone together ("Limits").
- Cron runs the checks in the running container through `registry-manage.sh`, skipped while the
  last run is still going, so two runs never check the same submission:

  ```cron
  * * * * *  flock -n /tmp/taflor-registry-check.lock ~/deployments/taflor/registry-manage.sh check_submissions
  ```

- An Accept, a yank or a block reaches instances with their next fetch of the index. Every
  instance checks the sha256 of a download against the index, so an author who replaces the
  file at the URL breaks the install of that version, and doesn't change what gets installed.

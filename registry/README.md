# Submission service

The registry's service, in `registry/` of taflor/taflor. The form at `https://taflor.org/registry/submit/` and the maintainers' review queue at
`/registry/review/`. A submission becomes a listing or a new version here only through a
maintainer's Accept, or through the update polling for a T0 to T2 version of a listed plugin.
Either way the service pushes it to the branch `pending` of the queue repository, never to
taflor/registry's main (that repository's README, "The queue").
The rules are SPEC §10.12 and the reference "Plugin registry" (`docs/extending/reference/plugin-registry.md`).

The service is a small Django project. It installs taflor-server from this checkout (`../server`,
a uv path dependency) for Taflor's install validator and its safe fetch, so it checks with the
server code of the same commit. Its package `registry_tools` holds the listing format and the
checks (`registry_tools.entries`, `.validate`, `.fetch`, `.semver`) and the queue's rule
(`.promote`), which came from the package `registry` of taflor/registry.

## What it does

1. **The form.** Anyone gives the URL of a manifest (`table-plugin.json` with `download` and
   `sha256`), of a release zip, or of a server extension's wheel, the kind, a mail address and
   a note. A hidden honeypot field drops bots without a word. One mailbox gets at most
   `REGISTRY_MAILS_PER_ADDRESS` confirmation mails a day (case and a `+tag` don't make another
   mailbox), and the form takes `REGISTRY_SUBMISSIONS_PER_HOUR` submissions an hour from
   everyone together. See "Limits" for why no limit counts per client address.
2. **The confirmation.** The mail holds a link to a page with a button. Opening the link
   confirms nothing, so a mail scanner can't confirm. Unconfirmed submissions are deleted after
   `REGISTRY_CONFIRM_HOURS`. The same link shows the submission's status afterwards.
3. **The checks** (`check_submissions`, every minute). The service fetches the manifest and the
   archive through taflor-server's fetch (https only, public addresses only, 20 MB, a
   deadline), runs Taflor's install validator, and compares the version with the newest listed
   one: files added, removed and changed, the text files line by line, the tier and the API
   range. The previous version comes from the mirror, else from the author's URL, and only with
   the sha256 its listing names. Every checked submission goes to the queue, also one with
   errors, so the maintainer can reject it with the reason. A wheel with more than 2,000 files
   or 100 MB unpacked gets no file list and no diff. A submission whose checks were started
   three times without a result (the process was killed) goes to the queue with that error.
4. **The review.** Maintainers log in and see the queue: the validator's output, the tier, the
   licence, the files and the diff. Accept writes the listing or the new version with
   `registry_tools.entries`, commits it with a sign-off as the maintainer and pushes it to `pending`
   with the deploy key. A new listing needs its owner and source repository. A new server
   extension also needs its title and API range, which its wheel doesn't name. Reject needs a reason, which
   goes to the submitter by mail.
5. **The update polling** (`poll_listings`, every hour). Every plugin or system listing with a
   `manifest` URL is asked for its version. A version the listing doesn't have goes through
   the checks. A T0, T1 or T2 version without errors is accepted at once as `ci`, committed by
   `REGISTRY_GIT_BOT_NAME`, and pushed to `pending`, when its download is a release asset of the
   listing's source repository as the queue's rule asks. With any other download it waits for a
   maintainer, with a warning that says why, since in `pending` it would hold every later
   acceptance. A T3 version, a version with errors and anything of a blocked
   listing wait for a maintainer. A manifest without `download` and `sha256`, or one whose
   archive can't be fetched yet (a version bumped before its release), is skipped with a log
   line and polled again the next hour. Only an archive that was fetched and refused becomes
   a queue item. Server extensions have no manifest URL: their versions come
   through the form and always wait.

6. **The merge into main.** An accepted submission is "Accepted, waiting for the merge into
   main" until its version is in main. The registry's promote workflow moves main to `pending`
   within minutes when the change only adds T0 to T2 versions to listed plugins. Anything
   else waits for the maintainer's merge, and the review queue shows why under "In the branch
   pending", as does the submission's page. `check_submissions` follows these every minute:
   it merges a moved main into `pending` and pushes the merge, marks a version that reached
   main as accepted, and one that was reverted out of `pending` as rejected. If `pending` and
   main conflict, Accept fails with that message until the maintainer has merged `pending`
   by hand.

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
throttled per user name ("Limits"). Only maintainers can log in, and their name and address
sign the commits of their acceptances. The service needs `git` and `ssh` on the PATH.

For development, `REGISTRY_DEBUG=1` uses an SQLite file in `registry/data/`, prints mails to the
console and needs no secret key. The tests use a throwaway git repository and no network:

```sh
uv run --frozen python manage.py test submissions registry_tools
```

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
| `REGISTRY_REPO` | `registry/data/registry` | the service's own clone of the queue repository. It is reset to the remote branch before every change, so nobody edits it by hand. `<REPO>.lock` next to it serialises the web process and the cron commands |
| `REGISTRY_GIT_REMOTE`, `REGISTRY_GIT_BRANCH` | `origin`, `pending` | where Accept pushes: the clone's remote (the queue repository) and its branch |
| `REGISTRY_GIT_UPSTREAM`, `REGISTRY_GIT_UPSTREAM_BRANCH` | empty, `main` | where main comes from: `https://lorebase.eu/taflor/registry.git`. Empty: the same remote, when `pending` is a branch of taflor/registry |
| `REGISTRY_GIT_SSH_KEY` | empty | the deploy key's private key file: write access to the queue repository and nothing else |
| `REGISTRY_GIT_KNOWN_HOSTS` | empty | a known_hosts file with lorebase.eu's host key. With it, ssh refuses any other host key |
| `REGISTRY_GIT_BOT_NAME`, `REGISTRY_GIT_BOT_EMAIL` | `Taflor registry`, `registry@taflor.org` | the author and sign-off of automatic acceptances |
| `REGISTRY_MIRROR_URL` | `https://taflor.org/registry/files` | the mirror, for the previous versions in the diff |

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
hash of the mailbox, for the limit on mails. It stores no IP address. An unconfirmed submission is deleted after
`REGISTRY_CONFIRM_HOURS`. `check_submissions` blanks the address, the note and the hash
`REGISTRY_KEEP_DAYS` after the decision. A submission that waits for review keeps them, since
the decision goes to that address. The URL, the check results and the decision stay, as the
record of what was listed. Failed maintainer logins (a keyed hash of the name tried or of the
browser's device cookie, and the time) are deleted after a day. A maintainer's browser keeps
the device cookie `registry_device` for 180 days after a login. To delete a submitter's data on request:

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

- The image runs as uid 10001. On start it migrates the database, then serves on port 8200
  without an access log. A health check asks for the form as the first of
  `REGISTRY_ALLOWED_HOSTS`. With arguments it runs them instead.
- `/data`, a mount owned by uid 10001, holds the SQLite queue (`REGISTRY_DB_PATH`), the clone
  (`REGISTRY_REPO`) and its lock. Clone the queue repository over ssh into it once, with the
  deploy key, before the first start.
- The deploy key comes from a mounted file, such as a swarm secret readable by uid 10001 only,
  named by `REGISTRY_GIT_SSH_KEY`.

On taflor.org the service runs in the taflor stack: `website/deploy/registry.yml`, and
`website/README.md`, "The plugin registry".

- nginx proxies `/registry/submit/`, `/registry/review/`, `/registry/language/` and
  `/registry/static/` to the service, with `X-Forwarded-Proto`, which the service trusts. So it
  must never publish a port of its own. Everything else under `/registry/` stays static: the
  index and the mirror.
- A `limit_req` on the login and the form's POSTs only stops floods. Under the ingress mesh it
  counts everyone together ("Limits").
- Cron runs both commands in the running container through `registry-manage.sh`, each skipped
  while its last run is still going:

  ```cron
  * * * * *  flock -n /tmp/taflor-registry-check.lock ~/deployments/taflor/registry-manage.sh check_submissions
  17 * * * * flock -n /tmp/taflor-registry-poll.lock ~/deployments/taflor/registry-manage.sh poll_listings
  ```

  `flock -n` skips a run while the previous run of the same command is still busy, so two runs
  never check the same submission. The commands and an Accept wait for each other only on the
  registry clone's lock, which they hold just for a sync or a commit.
- An acceptance reaches instances once it is in main, with the next index that the registry's
  CI builds and signs. The service never touches main, the index, the mirror or the signing key.
  Its deploy key writes only to the queue repository, which has no Actions and no secrets.
  Whoever holds that key can get a T0 to T2 version of a listed plugin into the index, and only
  one that the plugin's own source repository published as a release.

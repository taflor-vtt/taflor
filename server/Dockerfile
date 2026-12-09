# syntax=docker/dockerfile:1
# The standalone Taflor image (SPEC §2.6): one hypercorn process, whitenoise for the static files,
# the uploads and the setup token in the /data volume, PostgreSQL in its own container
# (compose.yaml). Build from the repository root:
#   docker build -f server/Dockerfile -t lorebase.eu/sven/taflor:<version> .
# The release job (.forgejo/workflows/release.yml) builds it from the release tag.

# --- the bundled plugins' bundles (scripts/bundle), as the release packages carry them
FROM node:26-slim AS bundles
WORKDIR /src
COPY scripts/bundle/ scripts/bundle/
COPY server/taflor_server/plugins/ server/taflor_server/plugins/
# The standalone host's own plugins (its TABLE_HOST_PLUGIN_DIRS), bundled the same way.
COPY server/taflor_server/standalone/characters/table_plugins/ server/taflor_server/standalone/characters/table_plugins/
RUN cd scripts/bundle && npm ci --ignore-scripts --no-audit --no-fund --silent
RUN node scripts/bundle/bundle-plugins.mjs && node scripts/bundle/bundle-plugins.mjs --check
RUN node scripts/bundle/bundle-plugins.mjs --plugins server/taflor_server/standalone/characters/table_plugins \
    && node scripts/bundle/bundle-plugins.mjs --plugins server/taflor_server/standalone/characters/table_plugins --check

# --- the wheels of taflor-protocol and taflor-server, and a virtual environment with them and
# the locked dependencies (server/uv.lock) without the dev group
FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /src
COPY LICENSES/ LICENSES/
# server/taflor_server/CHANGELOG.md links to it (the cockpit's "What's new").
COPY CHANGELOG.md CHANGELOG.md
COPY protocol/ protocol/
COPY server/ server/
COPY --from=bundles /src/server/taflor_server/plugins/ server/taflor_server/plugins/
COPY --from=bundles /src/server/taflor_server/standalone/characters/table_plugins/ server/taflor_server/standalone/characters/table_plugins/
RUN cd protocol && uv build --wheel --out-dir /wheels
RUN cd server && uv build --wheel --out-dir /wheels
# The redis extra too: REDIS_URL switches to the multi-process model without another image.
RUN cd server && uv export --frozen --no-dev --extra redis --no-emit-project \
        --no-emit-package taflor-protocol --output-file /requirements.txt \
    && uv venv /venv \
    && uv pip install --python /venv/bin/python --require-hashes -r /requirements.txt \
    && uv pip install --python /venv/bin/python --no-deps /wheels/*.whl

# --- pg_dump of PostgreSQL 18, like the compose database: an older pg_dump refuses a newer
# server, and Debian has 17. From the PostgreSQL project's own repository. Only the programs and
# libpq go into the image: the client package brings Perl (50 MB) for its wrappers.
# The repository's signing key is committed (docker/apt.postgresql.org.asc, from
# https://www.postgresql.org/media/keys/ACCC4CF8.asc, fingerprint
# B97B 0AFC AA1A 47F0 44F2 44A0 7FCC 7D46 ACCC 4CF8), so a changed key at the source can't sign
# what goes into the image.
FROM python:3.14-slim AS pgclient
COPY server/docker/apt.postgresql.org.asc /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $VERSION_CODENAME-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install --yes --no-install-recommends postgresql-client-18

# --- the image
FROM python:3.14-slim
# pg_dump and pg_restore for `taflor backup`, from the client stage above: libpq's Kerberos and
# LDAP libraries from Debian, libpq and the two programs from that stage. git and uv for
# `taflor extension` (SPEC §9.5): uv builds an extension from git or a folder into a wheel and
# installs the extensions into /data/extensions/venv. tini as PID 1 (see ENTRYPOINT).
RUN apt-get update \
    && apt-get install --yes --no-install-recommends libgssapi-krb5-2 libldap2 git ca-certificates \
        tini \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
COPY --from=pgclient /usr/lib/x86_64-linux-gnu/libpq.so.5* /usr/lib/x86_64-linux-gnu/
COPY --from=pgclient /usr/lib/postgresql/18/bin/pg_dump /usr/lib/postgresql/18/bin/pg_restore \
    /usr/local/bin/
# A fixed uid, so a host directory mounted at /data can be given to it (chown 10001).
RUN groupadd --system --gid 10001 taflor \
    && useradd --system --uid 10001 --gid taflor --home-dir /data --no-create-home taflor \
    && mkdir /data && chown taflor:taflor /data
COPY --from=build /venv /venv
COPY server/docker/entrypoint.sh server/docker/healthcheck.py /usr/local/lib/taflor/
ENV PATH=/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=taflor_server.standalone.settings \
    TABLE_DATA_DIR=/data \
    TAFLOR_IMAGE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1 \
    STATIC_ROOT=/var/lib/taflor/static
# The static files belong to the image's version, so they live in the image, not in /data.
# collectstatic reads no secret and no database; the key only satisfies the settings.
RUN SECRET_KEY=collectstatic-only taflor manage collectstatic --noinput --verbosity 0 \
    && python -m compileall -q /venv/lib \
    && pg_dump --version && pg_restore --version
USER taflor
WORKDIR /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "/usr/local/lib/taflor/healthcheck.py"]
# tini is PID 1: it reaps the processes whose parent ended, such as the workers of a hypercorn
# that `taflor serve` restarts, which would stay zombies of a PID 1 that never waits for them,
# and passes the signals on to the entrypoint. -s makes it a subreaper where it isn't PID 1
# (`docker run --init`).
ENTRYPOINT ["/usr/bin/tini", "-s", "--", "/usr/local/lib/taflor/entrypoint.sh"]
CMD ["serve"]

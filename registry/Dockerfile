# syntax=docker/dockerfile:1
# The registry's submission service (registry/README.md), as the taflor stack on taflor.org runs it
# (website/deploy/registry.yml). Build from the repository root, which holds the server and
# protocol packages the service validates with (../server, ../protocol):
#
#   docker build -f registry/Dockerfile -t lorebase.eu/sven/taflor-registry-service:<tag> .
#
# The image runs as uid 10001. /data, a mount owned by that uid, holds the SQLite database: the
# submissions, the listings and their versions. /public, a volume that nginx mounts read-only,
# gets index.json (REGISTRY_PUBLIC_DIR). Every other setting comes from the environment
# (registry/README.md, "Settings").

# The base by digest: a rebuild gets the same Python until someone moves the pin.
ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58

FROM ${PYTHON_IMAGE} AS build
# As UV_VERSION in the workflows.
RUN pip install --no-cache-dir "uv==0.13.13"
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app/registry
# The server and protocol packages of this checkout, installed into the venv as wheels (not
# editable), with the other dependencies at the versions registry/uv.lock pins with their hashes.
# server/ links LICENSES and CHANGELOG.md from the root, so they come along. The table client's
# plugin bundles aren't built: the validator and the fetch don't use them.
COPY LICENSES/ /app/LICENSES/
COPY CHANGELOG.md /app/CHANGELOG.md
COPY protocol/ /app/protocol/
COPY server/ /app/server/
COPY registry/pyproject.toml registry/uv.lock ./
RUN uv sync --frozen --no-dev --no-editable --no-install-project
COPY registry/ /app/registry/
# The service's own static files, served by WhiteNoise. collectstatic needs only a placeholder key.
RUN REGISTRY_SECRET_KEY=collectstatic-only REGISTRY_DB_PATH=/tmp/build.sqlite3 \
    REGISTRY_STATIC_ROOT=/app/static /opt/venv/bin/python manage.py collectstatic --noinput

FROM ${PYTHON_IMAGE}
# /public owned by 10001: an empty volume mounted there takes the owner and mode of the image's
# folder, so the service can write the index and nginx (uid 101) can read it.
RUN groupadd --gid 10001 registry \
    && useradd --uid 10001 --gid 10001 --home-dir /data --no-create-home --shell /usr/sbin/nologin registry \
    && install -d -o 10001 -g 10001 /data \
    && install -d -m 0755 -o 10001 -g 10001 /public
COPY --from=build /opt/venv /opt/venv
COPY --from=build /app/registry /app/registry
COPY --from=build /app/static /app/static
COPY registry/entrypoint.sh /usr/local/bin/registry-service
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REGISTRY_STATIC_ROOT=/app/static \
    REGISTRY_DB_PATH=/data/service.sqlite3 \
    REGISTRY_PUBLIC_DIR=/public \
    HOME=/data
WORKDIR /app/registry
USER 10001:10001
EXPOSE 8200
# Asks as the first allowed host: Django answers 400 to a host it doesn't serve.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; host = os.environ.get('REGISTRY_ALLOWED_HOSTS', 'taflor.org').split(',')[0].strip(); u.urlopen(u.Request('http://127.0.0.1:8200/registry/submit/', headers={'Host': host, 'X-Forwarded-Proto': 'https'}), timeout=4)"]
ENTRYPOINT ["registry-service"]

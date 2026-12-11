# syntax=docker/dockerfile:1
# Taflor website: product page, docs and demo as static files behind nginx.
# Build from the repository root:
#   docker build -f website/Dockerfile -t lorebase.eu/sven/taflor-website:<tag> .

FROM python:3.14-alpine AS build
RUN apk add --no-cache bash
WORKDIR /src
# Only what the site is built from (the legacy builder ignores Dockerfile.dockerignore).
# The product pages show the newest release of CHANGELOG.md. The docs hooks (website/docs_hooks.py)
# read the changelog, the bundled plugins' manifests, the hook catalogue, the manifest schema and
# manifests.py. The docs include the characters app's code (pymdownx.snippets in mkdocs.yml).
# build_schemas.py copies every JSON Schema to /schemas/, where their $id points. The plugins page
# names the plugin API, the protocol and the server API (protocol/version.js, extensions.py). The demo (website/demo/build.sh) copies the table client, the bundled plugins and
# the client's licence. website/tests/test_dockerfile.py holds this list to those scripts.
COPY CHANGELOG.md CHANGELOG.md
COPY docs/ docs/
COPY LICENSES/MPL-2.0.txt LICENSES/MPL-2.0.txt
COPY protocol/data/hooks.json protocol/data/hooks.json
COPY protocol/schemas/ protocol/schemas/
COPY protocol/version.js protocol/version.js
COPY server/taflor_server/extensions.py server/taflor_server/extensions.py
COPY server/taflor_server/manifests.py server/taflor_server/manifests.py
COPY server/taflor_server/plugins/ server/taflor_server/plugins/
COPY server/taflor_server/standalone/characters/ server/taflor_server/standalone/characters/
COPY server/taflor_server/static/table/ server/taflor_server/static/table/
COPY website/ website/
RUN if [ -f website/requirements-docs.txt ]; then \
        pip install --no-cache-dir -r website/requirements-docs.txt; \
    fi
RUN DIST=/out website/build.sh

FROM nginx:stable-alpine
COPY website/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY website/nginx/headers.conf /etc/nginx/snippets/headers.conf
COPY --from=build /out/ /usr/share/nginx/html/
# The legal pages get the operator's address and phone number at start (website/nginx/legal.sh).
COPY website/nginx/legal.sh /docker-entrypoint.d/40-taflor-legal.sh
RUN chmod 755 /docker-entrypoint.d/40-taflor-legal.sh
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/healthz || exit 1
EXPOSE 80

#!/bin/sh
# The container's start (registry/Dockerfile): the database's migrations, then hypercorn on port
# 8200 for nginx. With arguments it runs them instead, for example `manage.py add_maintainer ...`
# through `docker run` (a running container takes `docker exec ... python manage.py ...`).
set -eu
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
python manage.py migrate --noinput
# No access log: taflor.org keeps no record of requests (its privacy policy).
exec hypercorn --bind 0.0.0.0:8200 registry_service.asgi:application

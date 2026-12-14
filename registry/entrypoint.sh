#!/bin/sh
# The container's start (registry/Dockerfile): the database's migrations, the index, then
# hypercorn on port 8200 for nginx. With arguments it runs them instead, for example `manage.py add_maintainer ...`
# through `docker run` (a running container takes `docker exec ... python manage.py ...`).
set -eu
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
python manage.py migrate --noinput
# The index from the database, so a new volume or a restored database serves it at once. It
# writes nothing while there is no listing yet. A failure doesn't stop the start: nginx keeps
# serving the last index, and the next decision or write_index writes it again.
python manage.py write_index || echo "registry-service: the index wasn't written, see above" >&2
# No access log: taflor.org keeps no record of requests (its privacy policy).
exec hypercorn --bind 0.0.0.0:8200 registry_service.asgi:application

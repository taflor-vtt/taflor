---
id: swarm
summary: "Running a standalone instance as a Docker Swarm stack: the secrets, the stack file, one replica without Redis, and the operator commands."
kind: how-to
since: 1.1.0
applies_to: pre-release
---

# Docker Swarm { #swarm }

On a Docker Swarm, Taflor runs as a stack with two services, Taflor and PostgreSQL 18, like
the `compose.yaml` of [Installing with Docker](docker.md). The differences are the secrets, which
Swarm keeps encrypted and hands to the containers as files, and the [unattended
setup](unattended.md), which spares you the setup token.

## One replica { #replicas }

Without Redis, Taflor keeps the table's messages inside one process ([More
processes](scaling.md)). In that case, run one replica of the `taflor` service. More replicas need
two things: `REDIS_URL` and a `/data` that every replica shares, since the uploads and the plugins
live there. A Swarm volume belongs to one node, so the stack below pins both services to one node
with a label. With a shared file system you can drop that.

## The secrets { #secrets }

Create three secrets on a manager node:

```sh
openssl rand -hex 24 | docker secret create taflor_db_password -
openssl rand -base64 48 | docker secret create taflor_secret_key -
printf '%s' '<the instance admin password>' | docker secret create taflor_admin_password -
```

Label the node that keeps the volumes:

```sh
docker node update --label-add taflor.data=true <node>
```

## The stack file { #stack }

Save this as `taflor-stack.yaml` and change the names and the address:

```yaml
services:
  taflor:
    image: lorebase.eu/sven/taflor:1.13.0
    environment:
      DATABASE_HOST: db
      DATABASE_NAME: taflor
      DATABASE_USER: taflor
      DATABASE_PASSWORD_FILE: /run/secrets/taflor_db_password
      SECRET_KEY_FILE: /run/secrets/taflor_secret_key
      ALLOWED_HOSTS: table.example.org
      CSRF_TRUSTED_ORIGINS: https://table.example.org
      TABLE_BEHIND_PROXY: "true"
      TAFLOR_ADMIN_USERNAME: ada
      TAFLOR_ADMIN_PASSWORD_FILE: /run/secrets/taflor_admin_password
      TAFLOR_INSTANCE_NAME: Nordlicht
      TAFLOR_INSTANCE_PUBLIC_URL: https://table.example.org
    secrets:
      - taflor_db_password
      - taflor_secret_key
      - taflor_admin_password
    volumes:
      - data:/data
    ports:
      - target: 8000
        published: 8000
        mode: host
    deploy:
      replicas: 1
      placement:
        constraints: [node.labels.taflor.data == true]
      update_config:
        order: stop-first

  db:
    image: postgres:18
    environment:
      POSTGRES_DB: taflor
      POSTGRES_USER: taflor
      POSTGRES_PASSWORD_FILE: /run/secrets/taflor_db_password
    secrets:
      - taflor_db_password
    volumes:
      - db:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready --username taflor --dbname taflor"]
      interval: 5s
      timeout: 5s
      retries: 12
    deploy:
      placement:
        constraints: [node.labels.taflor.data == true]

secrets:
  taflor_db_password:
    external: true
  taflor_secret_key:
    external: true
  taflor_admin_password:
    external: true

volumes:
  data:
  db:
```

Deploy it:

```sh
docker stack deploy -c taflor-stack.yaml taflor
docker service logs -f taflor_taflor
```

Swarm doesn't wait for the database the way Compose's `depends_on` does. When PostgreSQL doesn't
answer yet, the first `taflor` container stops with a database error, and Swarm starts it again.
The log then shows the migrations and the line "Unattended setup: created the
administrator 'ada'. Setup is complete."

The stack publishes port 8000 on the node itself (`mode: host`), for a reverse proxy on that
node ([Reverse proxy and TLS](reverse-proxy.md)). The proxy's address as Taflor sees it goes into
`TABLE_TRUSTED_PROXIES`. Without a proxy and without TLS, read [In a local network](lan.md).

`update_config: order: stop-first` stops the old container before the new one starts, so an
upgrade never runs two servers on the same data. Upgrade by changing the image tag in the file
and deploying it again ([Upgrading](upgrading.md)).

## Operator commands { #commands }

The `taflor` command runs in the service's container, on the node that runs it:

```sh
docker exec -it $(docker ps -q -f name=taflor_taflor) taflor doctor
docker exec -it $(docker ps -q -f name=taflor_taflor) taflor backup
```

The backups land in the `data` volume. Copy them off the node ([Backup and
restore](backup.md)).

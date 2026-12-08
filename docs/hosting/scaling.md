---
id: scaling
summary: Running Taflor in more than one process with Redis.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# More processes { #scaling }

One process serves a group of tables comfortably, and it is the default. More processes need
Redis, because without it the table's messages and the presence of the players stay inside one
process, and players on different processes wouldn't see each other. Taflor refuses to start with
more than one process and no Redis.

## With Docker { #docker }

`compose.yaml` brings no Redis. Add it in a `compose.override.yaml` next to `compose.yaml`, which
Compose reads together with it:

```yaml
services:
  redis:
    image: redis:8
    restart: unless-stopped
  taflor:
    depends_on:
      - redis
```

Then add to `.env`:

```sh
REDIS_URL=redis://redis:6379/0
TAFLOR_WORKERS=4
```

and restart with `docker compose up -d`. The health check then checks Redis as well.

## Without Docker { #without-docker }

Install the package with its `redis` extra (`pip install "taflor-server[redis]==0.12.2"`), run a
Redis server, and set `REDIS_URL` and `TAFLOR_WORKERS` in the environment file.

## Settings { #settings }

| variable | what | default |
|---|---|---|
| `TAFLOR_WORKERS` | the number of server processes | `1` |
| `REDIS_URL` | Redis for the messages between processes and for the cache | none: in memory, one process |

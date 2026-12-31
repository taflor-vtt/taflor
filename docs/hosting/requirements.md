---
id: requirements
summary: "What a standalone instance needs: architecture, PostgreSQL, Python, Docker Compose, disk space, a domain and browsers."
kind: reference
since: 0.8.0
applies_to: pre-release
---

# Requirements { #requirements }

A standalone [instance](../glossary.md#instance) is one server process with a PostgreSQL
database. This page lists what it needs, for the two ways to install it.

## With Docker { #docker }

| what | needs |
|---|---|
| machine | Linux on amd64 (x86-64). The image is built for amd64 only |
| software | Docker Engine with Docker Compose 2.24 or later |
| database | none of your own: `compose.yaml` starts PostgreSQL 18 in a second container |

[Installing with Docker](docker.md) describes the install.

## Without Docker { #without-docker }

| what | needs |
|---|---|
| Python | 3.14 |
| database | PostgreSQL, with `pg_dump` and `pg_restore` of the server's version for backups |
| process manager | something that keeps `taflor serve` running, such as systemd |

[Installing without Docker](without-docker.md) describes the install.

## For both { #both }

- A domain name and a reverse proxy that terminates TLS, as soon as players connect over the
  internet ([Reverse proxy and TLS](reverse-proxy.md)). On your own computer or in a LAN, plain
  HTTP works.
- Disk space for the uploads and the backups. The health check warns when less than 2 GiB are free
  on the data volume and fails below 256 MiB. A file on the table may be up to 50 MB
  (`TABLE_MAX_UPLOAD_MB`, [Files](settings-reference.md#files)), a game archive for the import up to
  2,000 MB.
- Redis, only for more than one server process ([More processes](scaling.md)).
- A mail server, only for the password reset of instance accounts ([Configuration](configuration.md#mail)).

The players need a current browser and nothing else ([Troubleshooting](../using/troubleshooting.md#browsers)).

---
id: hosting
summary: "Running a standalone Taflor instance: what it needs, how to install, configure, back up and upgrade it."
kind: explanation
since: 0.8.0
applies_to: pre-release
---

# Hosting Taflor { #hosting }

This part is for the person who runs a Taflor [instance](../glossary.md#instance) for a group or a
community. A [standalone](../glossary.md#standalone) instance is a complete server with accounts,
games, characters and management screens. You run it from the container image
`lorebase.eu/sven/taflor` with Docker Compose, or from the Python package `taflor-server`.

To add Taflor to an application you already run, such as a Django site with its own users, read
[Integrating Taflor](../integrating/index.md) instead.

## Pages in this part { #pages }

Installing:

- [Requirements](requirements.md)
- [Installing with Docker](docker.md), the usual way
- [In a local network](lan.md), for players in the same network
- [Docker Swarm](swarm.md) and [Kubernetes](kubernetes.md)
- [Installing without Docker](without-docker.md)
- [The first start](first-start.md): the setup wizard
- [Unattended setup](unattended.md): a configured start without the wizard, secrets from files
- [Reverse proxy and TLS](reverse-proxy.md)

Running:

- [Configuration](configuration.md)
- [Users and sign-in](users.md)
- [Plugins](plugins.md): installing plugins, their trust tiers and safe mode
- [Management screens](management-screens.md)
- [Backup and restore](backup.md)
- [Upgrading](upgrading.md)
- [More processes](scaling.md)

Reference:

- [The taflor command](commands.md)
- [Settings](settings-reference.md)

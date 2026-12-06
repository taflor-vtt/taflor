---
id: operations
summary: Running a Taflor instance. Placeholder until milestone M1.
kind: how-to
since: unreleased
applies_to: pre-release
---

# Operations { #operations }

!!! note "Not available yet"
    The container image, the compose file and the setup wizard arrive with milestone M1.

What is already decided (§2 of the [design specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md)):

- Two modes: standalone (one image or `pip install` plus the `taflor` CLI) and preconfigured
  (inside a host project, or the standalone image started with a preset).
- PostgreSQL only, in every mode. The default install is a `compose.yaml` that brings PostgreSQL
  along.
- One process by default. More workers need Redis for the channel layer and the cache.
- Settings come from the environment, an operator-owned `taflor.toml`, the database (written by
  the setup wizard and the management interface) and defaults, in that order of precedence.

Planned how-tos (§13.1): self-host, log in with OIDC, migrate from PhaseSix's table.

---
id: server-extensions
summary: Extending the Taflor server with Django apps. Placeholder until milestone M4.
kind: how-to
since: unreleased
applies_to: pre-release
---

# Server extensions { #server-extensions }

!!! note "Not available yet"
    Server extensions arrive with milestone M4, together with the "first server extension"
    tutorial.

A server extension is an ordinary Django app, installed from pip, a Git URL or a local path. It runs
with the server's full rights, talks to the core only through `taflor_server.api` and its
registries, and needs a restart to activate. What a host implements and calls, and which of it is
stable, is on [Host interface](../reference/host.md). §9 of the [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) describes the extension
descriptor, the hooks and the versioned server API.

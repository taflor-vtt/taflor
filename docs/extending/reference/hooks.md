---
id: hooks
summary: "The client hook catalogue of plugin API 1.0: every hook a plugin can listen to, filter or provide, generated from protocol/data/hooks.json."
kind: reference
since: 0.3.0
applies_to: pre-release
---

# Hooks { #hooks }

A plugin uses a hook through `ctx.hooks` in the role the catalogue gives it:

| role | call | semantics |
|---|---|---|
| listener | `ctx.hooks.on(name, fn)` | observes. The return value is ignored, and errors are caught and reported |
| filter | `ctx.hooks.filter(name, fn, {priority})` | gets a value and returns it, changed or not. Filters are chained by ascending priority, then the core's, then by load order. A filter that throws, or returns `undefined` or a promise, is skipped |
| provider | `ctx.hooks.provide(name, impl)` | an exclusive slot. A second provider throws, naming both plugins, and its plugin's activation is rolled back |

A name outside the catalogue, or a hook used in another role, is refused. Each call returns what
removes the handler, and all of them go when the plugin stops. Payloads are frozen copies. No hook
fires per frame, during drags, or while a full state is applied. The catalogue is data:
`protocol/data/hooks.json` in `@taflor/protocol`, with each hook's payload schema. The table
below is generated from it.

<!-- generated: hooks -->

Server hooks (for server extensions, snake_case names such as `object_changed`) are a separate
catalogue. They run once per change on the server, not per browser.

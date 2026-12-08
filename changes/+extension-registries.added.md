Server extensions register object kinds, object shapes (`meta.<id>`), data-key policies,
capabilities and document kinds through `api.registry`, each entry under the extension's id. A
name the core or another extension has already fails the extension that registers it, and an
extension with a `plugin` counts only in the games that use that plugin. An object kind's
`clean(patch, obj)` runs after the schema check, so it gets only data of the types its schema
promises, and data it changes is checked again.

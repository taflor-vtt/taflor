The first part of installing plugins (SPEC §10):
- The models `PluginRecord`, one installed plugin version, and `AuditEntry`, the audit log, with migration `table.0004`. The admin shows both read-only.
- The permission `table.manage_instance` for the instance role admin.
- The install policy, set with `TABLE_PLUGINS`. A host that doesn't set it allows bundled plugins only, so it installs nothing and never a module plugin. The standalone server uses §10.10's standalone defaults.
- The plugin storage `STORAGES["plugins"]`, by default `TABLE_DATA_DIR/plugins/`.

Nothing can be installed yet: the steps behind `taflor_server.installs.services` follow in later 0.8.0 work.

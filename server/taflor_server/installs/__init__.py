"""Installing plugins (SPEC §10): the records, the policy and the services the management
screens and the CLI share.

- The records: ``taflor_server.models.PluginRecord`` (one installed ``id@version``) and
  ``AuditEntry`` (the audit log), written through ``installs.audit.record``.
- ``installs.policy``: ``policy()``, the ``[plugins]`` and ``[security]`` keys of §10.10 from
  ``TABLE_PLUGINS``, and ``is_instance_admin``.
- ``installs.services``: ``install``, ``review``, ``commit``, ``update``, ``rollback``,
  ``remove``, ``verify``, ``enable``, ``disable``, ``disable_everywhere``,
  ``update_all_games``.
- ``installs.storage``: ``plugins_storage()`` and ``plugins_root()``.

The package itself imports nothing: the models module imports ``installs.policy``, and the
name ``policy`` stays the module's.
"""

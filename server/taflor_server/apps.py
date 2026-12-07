from django.apps import AppConfig


class TableConfig(AppConfig):
    name = "taflor_server"
    label = "table"
    # Integer ids, as the tables have had since PhaseSix (SPEC §14.3).
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        # Connects the reset of the cached host to ``setting_changed``.
        # Reads the bundled plugins: a broken manifest stops the start, and
        # registers the check of their staticfiles finder.
        # Connects the removal of a deleted row's file (``file_cleanup``).
        # Registers the check of TABLE_PLUGINS (``installs.policy``).
        import taflor_server.installs.policy  # noqa: F401
        from taflor_server import (
            bundled,  # noqa: F401
            client_ip,
            csp,
            file_cleanup,  # noqa: F401
            host,  # noqa: F401
        )

        # A bad TABLE_TRUSTED_PROXIES entry or TABLE_CSP value stops the start.
        client_ip.trusted_networks()
        csp.header()

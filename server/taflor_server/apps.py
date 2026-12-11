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
        # Connects the removal of a deleted row's file (``file_cleanup``) and
        # the closing of a showcase whose image players lose (``showcase_guard``).
        # Registers the check of TABLE_PLUGINS (``installs.policy``).
        import taflor_server.installs.policy  # noqa: F401
        from taflor_server import (
            bundled,  # noqa: F401
            client_ip,
            csp,
            file_cleanup,  # noqa: F401
            hooks,
            host,  # noqa: F401
            showcase_guard,  # noqa: F401
        )

        # A bad TABLE_TRUSTED_PROXIES entry or TABLE_CSP value stops the start.
        client_ip.trusted_networks()
        csp.header()
        # The server extensions' descriptors, checked once (SPEC §9.2). An incompatible or
        # broken one is logged and stays inactive, and the process keeps running. Only once:
        # an extension listed before this app has loaded them already, through a registry,
        # and loading again would forget the failures its registrations caused.
        from taflor_server import extensions

        extensions.all_extensions()
        # The listener hooks (§9.3): the model signals connect on import, the document
        # store's listener here.
        hooks.connect_store()
        # The management banner for blocked plugins (SPEC §10.12).
        from taflor_server.manage import banners
        from taflor_server.manage.plugins import notices

        banners.register("registry", notices.banner)

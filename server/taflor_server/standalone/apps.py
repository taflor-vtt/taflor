from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class StandaloneConfig(AppConfig):
    """The standalone host's own models (SPEC §4.1, §4.5, §2.1): memberships,
    invites, game accounts and the instance settings the setup wizard writes.

    Only the standalone settings install it, under its own label, so a
    preconfigured host that installs ``taflor_server`` never gets these
    tables. The core never imports it (``lint-imports``).
    """

    name = "taflor_server.standalone"
    label = "taflor_standalone"
    verbose_name = _("Standalone host")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.signals import user_logged_in
        from django.db.models.signals import post_delete, post_save, pre_save

        from taflor_server.manage import banners
        from taflor_server.standalone import (
            manage_extensions,
            manage_users,
            operator,
            restart,
        )
        from taflor_server.standalone.accounts import sessions
        from taflor_server.standalone.ext_install import records, registry
        from taflor_server.standalone.models import (
            InstanceSetting,
            keep_game_account_name,
        )

        # A broken taflor.toml stops the start here, with the file and the line.
        operator.check_at_start()

        pre_save.connect(
            keep_game_account_name,
            sender=get_user_model(),
            dispatch_uid="taflor_keep_game_account_name",
        )
        # Safe mode leaves the installed extensions out from the next start (SPEC §10.11).
        for signal in (post_save, post_delete):
            signal.connect(
                records.keep_safe_mode_marker,
                sender=InstanceSetting,
                dispatch_uid=f"taflor_safe_mode_marker_{signal is post_save}",
            )
        # "Restart required" above every management screen (SPEC §10.7).
        banners.register("restart", restart.banner)
        # A server extension the registry blocks as malware (SPEC §10.12): the notice above
        # every management screen, and the block itself when the signed index comes in.
        from taflor_server.standalone.manage_extensions.views import (
            blocked_banner,
            warned_banner,
        )

        banners.register("extensions-blocked", blocked_banner)
        banners.register("extensions-warned", warned_banner)
        registry.connect()
        # Every login: its session in the index, its row in the audit log.
        user_logged_in.connect(
            sessions.logged_in, dispatch_uid="taflor_standalone_logged_in"
        )
        # The management UI's screens of the standalone host.
        manage_users.register_sections()
        manage_extensions.register_sections()

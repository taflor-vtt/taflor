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
        from django.db.models.signals import pre_save

        from taflor_server.standalone import operator
        from taflor_server.standalone.models import keep_game_account_name

        # A broken taflor.toml stops the start here, with the file and the line.
        operator.check_at_start()

        pre_save.connect(
            keep_game_account_name,
            sender=get_user_model(),
            dispatch_uid="taflor_keep_game_account_name",
        )

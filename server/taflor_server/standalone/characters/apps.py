from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class CharactersConfig(AppConfig):
    """Characters of the standalone host: the example of every host seam.

    A game's characters (a name, a picture, health, an initiative bonus and a
    condition) become token sources through ``CharactersHost``, the standalone
    default ``TABLE_HOST``. Its own label keeps the tables apart from the core
    (``table``) and the standalone host (``taflor_standalone``), so a
    preconfigured host that installs only ``taflor_server`` never gets them.
    """

    name = "taflor_server.standalone.characters"
    label = "taflor_characters"
    verbose_name = _("Characters")
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from django.contrib.auth import get_user_model
        from django.db.models.signals import pre_delete

        from taflor_server.standalone.characters.sync import owner_deleted

        pre_delete.connect(
            owner_deleted,
            sender=get_user_model(),
            dispatch_uid="taflor_characters_owner_deleted",
        )

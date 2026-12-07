"""The standalone host's screens in the management UI (SPEC §11.1): users and
auth (``views``), and the store the core's Security screen writes the install
policy to (``store``). ``register_sections`` adds both from
``StandaloneConfig.ready``, so the core never imports them.
"""

from django.utils.translation import gettext_lazy as _


def register_sections():
    from taflor_server.manage import sections
    from taflor_server.manage.security import store as security_store
    from taflor_server.standalone.manage_users.store import InstanceSettingsStore

    sections.register(
        sections.Section(
            "users", _("Users"), "standalone_users:list", gm=True, order=50
        )
    )
    security_store.register(InstanceSettingsStore())

"""The Server extensions screen of the management UI (SPEC §9.5, §10.7, §11.1): the
extensions of the instance with their state, an install from a source after a confirmation, and
the removal of one the UI installed. ``register_sections`` adds it from
``StandaloneConfig.ready``.
"""

from django.utils.translation import gettext_lazy as _


def register_sections():
    from taflor_server.manage import sections

    sections.register(
        sections.Section(
            "extensions", _("Server extensions"), "standalone_extensions:list", order=60
        )
    )

"""The screens of the management UI in its navigation (SPEC §11.1).

The core registers its own here. A host registers more from its ``AppConfig.ready``, so the
core never imports the host's screens::

    sections.register(sections.Section("users", _("Users"), "standalone_users:list", order=50))
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class Section:
    """A screen: ``url_name`` is its URL's name, ``gm`` whether a GM who isn't an instance
    admin sees it (for their own games, §11.1), ``importer`` whether a user who may import a
    game sees it (§11.4). ``order`` sorts the navigation: a host's screens go between 10
    (Games) and 1000 (Status, always last)."""

    key: str
    title: str
    url_name: str
    gm: bool = False
    order: int = 100
    importer: bool = False


_sections = {}


def register(section):
    """Add ``section``, or replace the one with its key."""
    _sections[section.key] = section


def unregister(key):
    _sections.pop(key, None)


def visible(access):
    """The sections ``access`` (a ``manage.access.Access``) may open, in order."""
    return sorted(
        (
            section
            for section in _sections.values()
            if access.is_admin
            or (section.gm and access.led_game_ids)
            or (section.importer and access.may_import)
        ),
        key=lambda section: (section.order, section.key),
    )


# Games come first: /manage/ opens the first tab the user sees (``views.index``). The status
# (the dashboard) is last, after the audit log and the screens a host adds.
register(Section("games", _("Games"), "manage:games", gm=True, order=10, importer=True))
register(Section("plugins", _("Plugins"), "manage:plugins", gm=True, order=20))
register(Section("systems", _("Systems"), "manage:systems", gm=True, order=45))
register(Section("props", _("3D objects"), "manage:props", order=60))
register(Section("security", _("Security"), "manage:security", order=70))
register(Section("audit", _("Audit log"), "manage:audit", gm=True, order=90))
register(Section("dashboard", _("Status"), "manage:dashboard", order=1000))

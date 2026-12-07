"""Where the Security screen writes the policy's keys, and which it may not
change (SPEC §11.1, §2.1).

A store has ``lock(key)``: who set the key so the screen must show it as
locked ("set by the operator"), as a short text, or None when the screen may
change it; and ``save(key, value)``. Keys are dotted, as ``taflor.toml`` names
them: ``plugins.sources``, ``security.safe_mode``.

The core's own store locks every key: a preconfigured host sets
``TABLE_PLUGINS`` in its settings, and no screen changes those. A host with
values of its own registers another store from its ``AppConfig.ready``::

    from taflor_server.manage.security import store

    store.register(MyStore())
"""

from django.utils.translation import gettext_lazy as _


class HostSettingsStore:
    """``TABLE_PLUGINS`` in the host's settings: every key locked, nothing saved."""

    def lock(self, key):
        return _("the host's settings (TABLE_PLUGINS)")

    def save(self, key, value):
        raise PermissionError(f"{key} is set in the host's settings.")


_store = HostSettingsStore()


def register(store):
    """Make ``store`` the one the Security screen uses."""
    global _store
    _store = store


def reset():
    """Back to the core's own store (tests)."""
    register(HostSettingsStore())


def current():
    return _store

"""The audit log's rows (SPEC §11.1): every install, update, enable change, setting change and
login, with who, when, what and which hash. The screen is the management UI's."""

from taflor_server import host
from taflor_server.models import AuditEntry

#: The plugin actions of the install services. Other callers name their own action, lower-case
#: dotted words (``setting.change``, ``login``).
PLUGIN_INSTALL = "plugin.install"
PLUGIN_UPDATE = "plugin.update"
PLUGIN_ROLLBACK = "plugin.rollback"
PLUGIN_REMOVE = "plugin.remove"
PLUGIN_ENABLE = "plugin.enable"
PLUGIN_DISABLE = "plugin.disable"


def record(action, *, actor=None, target="", game=None, detail=None, sha256=""):
    """Write one audit row and return it. ``actor`` is the user who acted, None for the
    operator's CLI without an account or for a failed login. Their name is kept, so the row
    still says who after the account is gone. ``detail`` is a dict that JSON can hold, never a
    secret. A ``ValidationError`` for an action that isn't lower-case dotted words or a hash
    that isn't 64 hex digits."""
    entry = AuditEntry(
        actor=actor if actor is not None and actor.is_authenticated else None,
        actor_name=host.display_name(actor)[:150]
        if actor is not None and actor.is_authenticated
        else "",
        action=action,
        target=str(target)[:200],
        game=game,
        detail=detail or {},
        sha256=sha256,
    )
    entry.full_clean(validate_unique=False, validate_constraints=True)
    entry.save()
    return entry

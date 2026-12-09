"""The audit log in words: a label, a tone and an icon per action, and the details of a row as
labelled facts. An action nobody named here shows as its code."""

import json

from django.utils.translation import gettext_lazy as _

#: ``action: (label, tone, icon)``. The tone colours the badge: "" plain, "ok", "warn",
#: "fail". The icon is one of the design system's (``taflor_ui/icons.html``).
ACTIONS = {
    "account.create": (_("Account created"), "ok", "users"),
    "document.access": (_("Document access changed"), "", "scroll"),
    "extension.install": (_("Server extension installed"), "ok", "plugin"),
    "extension.remove": (_("Server extension removed"), "warn", "plugin"),
    "game.archive": (_("Game archived"), "warn", "games"),
    "game.create": (_("Game created"), "ok", "games"),
    "game.export": (_("Game exported"), "", "games"),
    "game.import": (_("Game imported"), "ok", "games"),
    "game.restore": (_("Game restored"), "ok", "games"),
    "game.system": (_("Game system changed"), "", "dice"),
    "game_account.password": (_("Game account password set"), "", "key"),
    "identity.link": (_("Login connected"), "", "key"),
    "identity.unlink": (_("Login removed"), "warn", "key"),
    "login": (_("Logged in"), "", "account"),
    "login.failed": (_("Login failed"), "fail", "account"),
    "member.remove": (_("Member removed"), "warn", "users"),
    "member.role": (_("Role changed"), "", "users"),
    "plugin.disable": (_("Plugin switched off"), "warn", "plugin"),
    "plugin.enable": (_("Plugin switched on"), "ok", "plugin"),
    "plugin.install": (_("Plugin installed"), "ok", "plugin"),
    "plugin.remove": (_("Plugin removed"), "warn", "plugin"),
    "plugin.rollback": (_("Plugin rolled back"), "warn", "plugin"),
    "plugin.update": (_("Plugin updated"), "ok", "plugin"),
    "prop.change": (_("3D object changed"), "", "dice"),
    "prop.delete": (_("3D object deleted"), "warn", "dice"),
    "prop.disable": (_("3D object switched off"), "warn", "dice"),
    "prop.enable": (_("3D object offered"), "ok", "dice"),
    "prop.import": (_("3D object imported"), "ok", "dice"),
    "server.restart": (_("Server restarted"), "", "pulse"),
    "sessions.end": (_("Sessions ended"), "warn", "users"),
    "setting.change": (_("Setting changed"), "", "shield"),
    "table.delete": (_("Table deleted"), "warn", "games"),
}

#: The areas the log's filter offers: ``key: (label, action prefixes)``.
AREAS = {
    "plugins": (_("Plugins and extensions"), ("plugin.", "extension.")),
    "games": (_("Games and tables"), ("game.", "table.", "member.", "document.")),
    "accounts": (
        _("Logins and accounts"),
        ("login", "account.", "identity.", "sessions.", "game_account."),
    ),
    "props": (_("3D objects"), ("prop.",)),
    "settings": (_("Settings and server"), ("setting.", "server.")),
}

#: The keys of a row's ``detail`` in words.
DETAIL_LABELS = {
    "data": _("Data"),
    "fields": _("Changed fields"),
    "file": _("File"),
    "from": _("Before"),
    "games": _("Games"),
    "growth": _("Asks for more"),
    "keep_data": _("Data kept"),
    "kind": _("Kind"),
    "left": _("Left behind"),
    "license": _("License"),
    "method": _("Sign-in method"),
    "name": _("Name"),
    "note": _("Note"),
    "provider": _("Provider"),
    "reason": _("Reason"),
    "role": _("Role"),
    "sessions": _("Sessions"),
    "source": _("Source"),
    "table": _("Table"),
    "tier": _("Tier"),
    "to": _("After"),
    "user": _("Account"),
    "value": _("Value"),
    "verified": _("Verified"),
    "version": _("Version"),
}


#: Facts that read best in this order come first, the rest follow by name.
FIRST_FACTS = ("from", "to")


def _fact_order(key):
    return (0, FIRST_FACTS.index(key)) if key in FIRST_FACTS else (1, key)


def label(action):
    return ACTIONS.get(action, (action, "", "info"))[0]


def _text(value):
    if value is None or value == "" or value == []:
        return "–"
    if isinstance(value, bool):
        return _("yes") if value else _("no")
    if isinstance(value, list | tuple):
        return ", ".join(_text(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def readable(entry):
    """``{label, tone, icon, facts}`` of an ``AuditEntry``: ``facts`` are ``(label, text)``
    pairs of its detail, before and after first (the database keeps no key order)."""
    title, tone, icon = ACTIONS.get(entry.action, (entry.action, "", "info"))
    detail = entry.detail if isinstance(entry.detail, dict) else {}
    return {
        "label": title,
        "tone": tone,
        "icon": icon,
        "facts": [
            (DETAIL_LABELS.get(key, key), _text(detail[key]))
            for key in sorted(detail, key=_fact_order)
        ],
    }

"""The audit log in words: a label, a tone and an icon per action, and the details of a row as
labelled facts. An action nobody named here shows as its code."""

import json

from django.utils.translation import gettext_lazy as _

#: ``action: (label, tone, icon)``. The tone colours the badge: "" plain, "ok", "warn",
#: "fail". The icon is one of the design system's (``taflor_ui/icons.html``).
ACTIONS = {
    "account.create": (_("Account created"), "ok", "users"),
    "document.access": (_("Document access changed"), "", "scroll"),
    "extension.block": (_("Server extension blocked as malware"), "fail", "plugin"),
    "extension.install": (_("Server extension installed"), "ok", "plugin"),
    "extension.remove": (_("Server extension removed"), "warn", "plugin"),
    "extension.update": (_("Server extension updated"), "ok", "plugin"),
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
    "plugin.switch_off": (_("Plugin switched off as malware"), "fail", "plugin"),
    "plugin.switch_off_undo": (_("Malware switch-off undone"), "warn", "plugin"),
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
    "catalog": _("Catalogue"),
    "data": _("Data"),
    "fields": _("Changed fields"),
    "file": _("File"),
    "from": _("Before"),
    "games": _("Games"),
    "growth": _("Asks for more"),
    "keep_data": _("Data kept"),
    "kind": _("Kind"),
    "left": _("Left behind"),
    "license": _("Licence"),
    "method": _("Sign-in method"),
    "name": _("Name"),
    "note": _("Note"),
    "provider": _("Provider"),
    "reason": _("Reason"),
    "reasonType": _("Kind of block"),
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


#: The values of a detail in words, where they are codes: ``key: {value: label}``. An OIDC
#: login (``oidc:<provider>``) reads as "Login with <provider>".
VALUE_LABELS = {
    "reasonType": {
        "malware": _("Malware"),
        "license": _("Licence or rights"),
        "broken": _("Broken"),
        "other": _("Other"),
    },
    "method": {
        "password": _("Password"),
        "game-account": _("Game account"),
    },
}
OIDC_PREFIX = "oidc:"

#: The actions whose target is a 3D object's identifier; the log shows its name.
PROP_ACTIONS = ("prop.",)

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


def _value(key, value):
    if key == "method" and isinstance(value, str) and value.startswith(OIDC_PREFIX):
        return _("Login with %(provider)s") % {"provider": value[len(OIDC_PREFIX) :]}
    if isinstance(value, str) and value in VALUE_LABELS.get(key, {}):
        return VALUE_LABELS[key][value]
    return _text(value)


def prop_names(entries):
    """The names of the 3D objects ``entries`` name as their target, by identifier."""
    from taflor_server.models import TableProp

    identifiers = {
        entry.target
        for entry in entries
        if entry.target and entry.action.startswith(PROP_ACTIONS)
    }
    if not identifiers:
        return {}
    return {
        prop.identifier: prop.name
        for prop in TableProp.objects.filter(identifier__in=identifiers)
    }


def readable(entry, names=None):
    """``{label, tone, icon, target, facts}`` of an ``AuditEntry``: ``facts`` are
    ``(label, text)`` pairs of its detail, before and after first (the database keeps no key
    order). ``target`` is the entry's target, a 3D object by its name from ``names``
    (``prop_names``) while it exists."""
    title, tone, icon = ACTIONS.get(entry.action, (entry.action, "", "info"))
    detail = entry.detail if isinstance(entry.detail, dict) else {}
    target = entry.target
    if target and entry.action.startswith(PROP_ACTIONS):
        target = (names or {}).get(target, target)
    return {
        "label": title,
        "tone": tone,
        "icon": icon,
        "target": target,
        "facts": [
            (DETAIL_LABELS.get(key, key), _value(key, detail[key]))
            for key in sorted(detail, key=_fact_order)
        ],
    }

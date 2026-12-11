"""The Security screen's form: one field per policy key it shows (SPEC §10.10).

Each value is checked as ``installs.policy`` checks ``TABLE_PLUGINS``, so the
screen never stores what ``policy()`` would refuse. A locked key's field is
disabled: Django then keeps its current value, whatever a crafted POST sends,
and the view skips it on top of that.
"""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server.installs import policy as install_policy
from taflor_server.installs.policy import GM_TIERS, KEYS, SOURCES, TIERS

SOURCE_LABELS = {
    "bundled": _("Bundled with Taflor"),
    "folder": _("A folder on the server"),
    "zip": _("An uploaded zip file"),
    "github": _("A GitHub release"),
    "manifest_url": _("A manifest URL"),
    "catalog": _("A catalogue"),
}
TIER_LABELS = {
    install_policy.TIER_CONTENT: _("Content (T0): data and pictures"),
    install_policy.TIER_SKIN: _("Skins (T1): stylesheets and fonts"),
    install_policy.TIER_IFRAME: _("Frames (T2): pages in a sandbox"),
    install_policy.TIER_MODULE: _("Modules (T3): code in the table page"),
}

#: The keys the screen shows, by field name, in the order of the form.
FIELDS = {
    "sources": "plugins.sources",
    "allow_tiers": "plugins.allow_tiers",
    "gm_may_install": "plugins.gm_may_install",
    "catalogs": "plugins.catalogs",
    "plugin_csp": "plugins.plugin_csp",
    "frames_origin": "plugins.frames_origin",
    "safe_mode": "security.safe_mode",
}


def value_of(current, key):
    """The value of ``key`` in ``current`` (a ``Policy``), as the store keeps it: lists as
    lists."""
    value = getattr(current, key.split(".", 1)[1])
    return list(value) if isinstance(value, tuple) else value


class SecurityForm(forms.Form):
    sources = forms.MultipleChoiceField(
        label=_("Where plugins may come from"),
        choices=[(source, SOURCE_LABELS[source]) for source in SOURCES],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    allow_tiers = forms.MultipleChoiceField(
        label=_("Which plugins may be installed"),
        choices=[(tier, TIER_LABELS[tier]) for tier in TIERS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text=_(
            "Modules run in the table page with every player's rights. Allow them only for "
            "plugins you trust."
        ),
    )
    gm_may_install = forms.MultipleChoiceField(
        label=_("What game masters may install into their games"),
        choices=[(tier, TIER_LABELS[tier]) for tier in GM_TIERS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    catalogs = forms.CharField(
        label=_("Catalogues"),
        widget=forms.Textarea(attrs={"rows": 3}),
        required=False,
        help_text=_(
            "One https address per line. The official Taflor registry, "
            "https://taflor.org/registry/index.json, is in the list by default. Remove it to "
            "switch the registry off."
        ),
    )
    plugin_csp = forms.ChoiceField(
        label=_("Origins that plugins add to the page's security policy"),
        choices=[
            ("allow", _("Allowed, as each plugin's manifest names them")),
            ("deny", _("Refused: plugins reach only this server")),
        ],
        widget=forms.RadioSelect,
    )
    frames_origin = forms.CharField(
        label=_("Origin of the plugin frames"),
        required=False,
        max_length=200,
        help_text=_(
            "Empty: the frames come from this server, in a sandbox. Or an https origin such as "
            "https://frames.example.net."
        ),
    )
    safe_mode = forms.BooleanField(
        label=_("Safe mode: switch off every plugin that isn't bundled"),
        required=False,
    )

    def __init__(self, *args, current, store, **kwargs):
        initial = {name: value_of(current, key) for name, key in FIELDS.items()}
        initial["catalogs"] = "\n".join(initial["catalogs"])
        super().__init__(*args, initial=initial, **kwargs)
        self.locks = {}
        for name, key in FIELDS.items():
            lock = store.lock(key)
            if lock:
                self.fields[name].disabled = True
                self.locks[name] = lock

    def clean_catalogs(self):
        value = self.cleaned_data["catalogs"]
        return [line.strip() for line in value.splitlines() if line.strip()]

    def clean(self):
        cleaned = super().clean()
        for name, key in FIELDS.items():
            if name not in cleaned or name in self.locks:
                continue
            table, option = key.split(".", 1)
            problem = KEYS[table][option](key, cleaned[name])
            if problem:
                self.add_error(name, problem)
        return cleaned

    def changes(self, current):
        """``{key: (old, new)}`` for every field that isn't locked and changed."""
        found = {}
        for name, key in FIELDS.items():
            if name in self.locks:
                continue
            old, new = value_of(current, key), self.cleaned_data[name]
            if old != new:
                found[key] = (old, new)
        return found

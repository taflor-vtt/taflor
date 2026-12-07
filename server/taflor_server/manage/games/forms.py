"""The Games screen's forms (SPEC §11.1). The choices come from what the user may see."""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server.models import Game

ENABLE = "enable"
DISABLE = "disable"
PIN = "pin"


class NewGameForm(forms.Form):
    name = forms.CharField(
        label=_("Name"), max_length=Game._meta.get_field("name").max_length
    )


class PluginForm(forms.Form):
    """One change of a game's lock: switch a plugin on or off, or pin another version.
    ``confirm`` confirms an update that asks for more (§10.5)."""

    action = forms.ChoiceField(
        choices=[(ENABLE, ENABLE), (DISABLE, DISABLE), (PIN, PIN)]
    )
    plugin = forms.RegexField(regex=r"^[a-z0-9][a-z0-9-]{1,31}$", max_length=32)
    version = forms.CharField(required=False, max_length=100)
    confirm = forms.BooleanField(required=False)


class RemoveForm(forms.Form):
    """Remove one version of the game's own install (§10.5)."""

    plugin = forms.RegexField(regex=r"^[a-z0-9][a-z0-9-]{1,31}$", max_length=32)
    version = forms.CharField(max_length=100)


class SkinForm(forms.Form):
    skin = forms.ChoiceField(label=_("Skin"), required=False)

    def __init__(self, *args, skins, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["skin"].choices = [("", _("Taflor's own look")), *skins]


class UpdateAllForm(forms.Form):
    """The admin's "update all games" (§10.6): an instance plugin's version for every game
    that enables it."""

    target = forms.ChoiceField(label=_("Plugin version"))
    confirm = forms.BooleanField(required=False)

    def __init__(self, *args, targets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target"].choices = targets

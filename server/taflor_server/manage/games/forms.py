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


class ImportForm(forms.Form):
    """The archive of a game import (§11.4). Its size is the upload handler's to check."""

    archive = forms.FileField(label=_("Archive (.taflor.zip)"))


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


#: The game's real dice (``host.MANUAL_ROLLS``, SPEC §8.5): which rolls its players make with
#: their own dice and enter by hand.
REAL_DICE = [
    ("none", _("Off")),
    ("initiative", _("For initiative")),
    ("all", _("For every roll")),
]
#: How the hint names what a game's system asks for (``dice.manual_rolls``).
REAL_DICE_FORCED = {
    "initiative": _("for initiative"),
    "all": _("for every roll"),
}


class RealDiceForm(forms.Form):
    """Which rolls the game's players make with real dice (§8.5)."""

    manual_rolls = forms.ChoiceField(label=_("Real dice"), choices=REAL_DICE)


class SystemForm(forms.Form):
    """The game's system (§8.1): one of ``services.system_choices``."""

    system = forms.ChoiceField(label=_("System"))

    def __init__(self, *args, systems, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["system"].choices = [("", _("None")), *systems]


#: The access levels of a document (§5.5).
LEVELS = [
    (0, _("none")),
    (1, _("limited")),
    (2, _("observer")),
    (3, _("owner")),
]


class AccessForm(forms.Form):
    """A document's owner, default access and one level per member of the game (Q12)."""

    owner = forms.TypedChoiceField(
        label=_("Owner"), coerce=int, empty_value=None, required=False
    )
    default_access = forms.TypedChoiceField(
        label=_("Players without a level of their own"), coerce=int, choices=LEVELS
    )

    def __init__(self, *args, members, **kwargs):
        super().__init__(*args, **kwargs)
        self.members = members
        self.fields["owner"].choices = [
            ("", _("Nobody")),
            *[(m.user_id, m.name) for m in members],
        ]
        for member in members:
            self.fields[f"level_{member.user_id}"] = forms.TypedChoiceField(
                label=member.name, coerce=int, choices=LEVELS
            )

    def users(self):
        return {
            member.user_id: self.cleaned_data[f"level_{member.user_id}"]
            for member in self.members
        }


class UpdateAllForm(forms.Form):
    """The admin's "update all games" (§10.6): an instance plugin's version for every game
    that enables it."""

    target = forms.ChoiceField(label=_("Plugin version"))
    confirm = forms.BooleanField(required=False)

    def __init__(self, *args, targets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target"].choices = targets

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server import api
from taflor_server.models import Table
from taflor_server.standalone.models import Membership


class GameForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=api.GAME_NAME_MAX_LENGTH)
    system = forms.ChoiceField(
        label=_("System"),
        help_text=_("The rules the game's sheets and documents follow."),
        required=False,
    )

    def clean_system(self):
        from taflor_server.installs import services

        return self.cleaned_data["system"] or services.DEFAULT_SYSTEM

    def __init__(self, *args, **kwargs):
        from taflor_server.installs import services

        super().__init__(*args, **kwargs)
        self.fields["system"].choices = services.system_choices()
        self.fields["system"].initial = services.DEFAULT_SYSTEM

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the game a name."))
        return name


class RoleForm(forms.Form):
    """A member's new role, on the game page."""

    role = forms.ChoiceField(label=_("Role"), choices=Membership.Role.choices)


class TableForm(forms.Form):
    name = forms.CharField(
        label=_("Name"), max_length=Table._meta.get_field("name").max_length
    )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the table a name."))
        return name

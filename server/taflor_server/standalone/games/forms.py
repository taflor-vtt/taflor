from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server import api
from taflor_server.models import Table


class GameForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=api.GAME_NAME_MAX_LENGTH)

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the game a name."))
        return name


class TableForm(forms.Form):
    name = forms.CharField(
        label=_("Name"), max_length=Table._meta.get_field("name").max_length
    )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the table a name."))
        return name

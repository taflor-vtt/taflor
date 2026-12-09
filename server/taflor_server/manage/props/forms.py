"""The props library's forms: a prop's settings, and the list's filter."""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server.forms import TablePropForm
from taflor_server.models import TableProp


class PropForm(TablePropForm):
    """What the props library changes on a prop: its names (one field per language, see
    ``TablePropForm``), its size, its light, where it stands in the picker, whether tables
    offer it, and its credits. The model and the identifier stay: importing the model again
    updates the file, and tables refer to the identifier."""

    #: The fields by group, for the page.
    GROUPS = {
        "look": ("size", "ordering", "is_active"),
        "light": ("light_color", "light_radius", "light_intensity", "light_flicker"),
        "credits": ("source", "license", "source_url", "author", "author_url"),
    }

    class Meta(TablePropForm.Meta):
        fields = (
            "size",
            "light_color",
            "light_radius",
            "light_intensity",
            "light_flicker",
            "ordering",
            "is_active",
            "source",
            "license",
            "source_url",
            "author",
            "author_url",
        )
        widgets = {
            "light_color": forms.TextInput(attrs={"placeholder": "#ffb35c"}),
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("license") not in (
            None,
            TableProp.LICENSE_OWN,
            TableProp.LICENSE_CC0,
        ) and not cleaned.get("author"):
            self.add_error("author", _("CC-BY licences need the author."))
        return cleaned


class PropFilterForm(forms.Form):
    STATES = (
        ("", _("All")),
        ("active", _("Offered at the tables")),
        ("inactive", _("Not offered yet")),
    )

    q = forms.CharField(label=_("Search"), max_length=100, required=False)
    state = forms.ChoiceField(label=_("State"), choices=STATES, required=False)

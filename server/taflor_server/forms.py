from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

from taflor_server.models import Table, TableProp


class TableForm(forms.ModelForm):
    class Meta:
        model = Table
        fields = ("name",)


#: The longest name of a prop in one language.
MAX_PROP_NAME = 120


def prop_name_field(code):
    """The form field of a prop's name in the language ``code``."""
    return f"name_{code}"


class TablePropForm(forms.ModelForm):
    """A prop with ``names`` as one text field per language of the site.

    Build it with ``for_languages()``: the fields follow ``LANGUAGES``.
    Names in other languages stay as stored, an emptied field drops its
    language.
    """

    class Meta:
        model = TableProp
        # The admin adds the fields of its fieldsets; ``names`` is never one.
        fields = ("identifier",)

    @classmethod
    def for_languages(cls):
        fields = {
            prop_name_field(code): forms.CharField(
                label=_("Name (%(language)s)") % {"language": label},
                max_length=MAX_PROP_NAME,
                required=False,
            )
            for code, label in settings.LANGUAGES
        }
        return type(cls.__name__, (cls,), fields)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        names = self.instance.names if isinstance(self.instance.names, dict) else {}
        for code, _label in settings.LANGUAGES:
            field = self.fields.get(prop_name_field(code))
            if field is not None:
                field.initial = names.get(code, "")

    def clean(self):
        cleaned = super().clean()
        stored = self.instance.names if isinstance(self.instance.names, dict) else {}
        codes = {code for code, _label in settings.LANGUAGES}
        names = {code: text for code, text in stored.items() if code not in codes}
        for code, _label in settings.LANGUAGES:
            text = (cleaned.get(prop_name_field(code)) or "").strip()
            if text:
                names[code] = text
        self.instance.names = names
        return cleaned

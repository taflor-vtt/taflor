"""The audit log's filter (SPEC §11.1)."""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server import formats
from taflor_server.manage import audit_labels
from taflor_server.models import Game


class DateInput(forms.DateInput):
    """Shows its date in the first of the language's formats (``formats.date_input_formats``)."""

    def format_value(self, value):
        if hasattr(value, "strftime"):
            return value.strftime(formats.date_input_formats()[0])
        return super().format_value(value)


class _LanguageFormats:
    """The active language's date formats each time a field parses: a form's fields live as
    long as the process, the language changes per request."""

    def __iter__(self):
        return iter(formats.date_input_formats())


class DateField(forms.DateField):
    """A date as text in the language's own format (``formats.date_input_formats``), the
    format the pages show their dates in. A browser's date field would show the browser's
    format instead. Taflor's formats, not the host's (``FORMAT_MODULE_PATH``), so the
    placeholder and the parsing agree on every host; ISO dates work too."""

    widget = DateInput

    def __init__(self, **kwargs):
        super().__init__(input_formats=_LanguageFormats(), **kwargs)

    def widget_attrs(self, widget):
        return {
            **super().widget_attrs(widget),
            "placeholder": DATE_PLACEHOLDER,
            "autocomplete": "off",
            "size": 10,
        }


# How to type a date, in the language's order of day, month and year.
DATE_PLACEHOLDER = _("DD/MM/YYYY")


class AuditFilterForm(forms.Form):
    """Filters by action, actor, game and date, all optional. ``actions`` and ``games`` are
    what the user may see."""

    area = forms.ChoiceField(label=_("Area"), required=False)
    action = forms.ChoiceField(label=_("Action"), required=False)
    actor = forms.CharField(
        label=_("Actor"),
        required=False,
        max_length=150,
        help_text=_("A part of the name is enough."),
    )
    game = forms.ModelChoiceField(
        label=_("Game"),
        required=False,
        queryset=Game.objects.none(),
        empty_label=_("All games"),
    )
    since = DateField(label=_("From"), required=False)
    until = DateField(label=_("To"), required=False)

    def __init__(self, *args, actions=(), games=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["area"].choices = [("", _("Everything"))] + [
            (key, title) for key, (title, _prefixes) in audit_labels.AREAS.items()
        ]
        self.fields["action"].choices = [("", _("All actions"))] + sorted(
            ((action, audit_labels.label(action)) for action in actions),
            key=lambda choice: str(choice[1]),
        )
        if games is not None:
            self.fields["game"].queryset = games

    def clean(self):
        cleaned = super().clean()
        since, until = cleaned.get("since"), cleaned.get("until")
        if since and until and since > until:
            self.add_error("until", _("The end lies before the start."))
        return cleaned

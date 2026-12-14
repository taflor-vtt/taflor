from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.core.validators import RegexValidator
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from registry_tools import entries
from submissions.models import Submission


class SubmitForm(forms.Form):
    url = forms.URLField(
        label=_("URL"),
        max_length=500,
        assume_scheme="https",
        help_text=_(
            "A plugin or system: the URL of its manifest (table-plugin.json with download and "
            "sha256) or of its release zip. A server extension: the URL of its wheel (.whl)."
        ),
    )
    kind = forms.ChoiceField(label=_("Kind"), choices=Submission.Kind.choices)
    email = forms.EmailField(
        label=_("Your email address"),
        help_text=format_lazy(
            _(
                "We send you a link to confirm the submission, and later the decision. {days} "
                "days after the decision we delete your address and your note."
            ),
            days=settings.KEEP_DAYS,
        ),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=_("What should the reviewer know? Who you are, where the source is, which licence the assets have."),
    )
    # The honeypot: hidden from people by CSS, filled in by bots that fill in everything.
    website = forms.CharField(
        required=False,
        label=_("Leave this empty"),
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )

    def clean_url(self):
        url = self.cleaned_data["url"]
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise forms.ValidationError(_("The URL must start with https://."))
        if parts.username or parts.password:
            raise forms.ValidationError(_("The URL must not hold a user name or password."))
        return url

    def clean(self):
        cleaned = super().clean()
        url, kind = cleaned.get("url"), cleaned.get("kind")
        if url and kind:
            is_wheel = urlsplit(url).path.lower().endswith(".whl")
            if kind == Submission.Kind.EXTENSION and not is_wheel:
                self.add_error("url", _("A server extension is submitted as the URL of its wheel (.whl)."))
            if kind != Submission.Kind.EXTENSION and is_wheel:
                self.add_error("kind", _("A wheel is a server extension."))
        return cleaned


class AcceptForm(forms.Form):
    """For a new listing: who owns it and where its source is. A new version of a listed
    plugin needs nothing."""

    plugin_id = forms.CharField(
        label=_("Listing id"),
        max_length=32,
        required=False,
        validators=[
            RegexValidator(
                f"^{entries.ID.pattern}$",
                _("Lower-case letters, digits and hyphens, 2 to 32 characters."),
            )
        ],
    )
    owner = forms.CharField(label=_("Owner"), max_length=100, required=False)
    source = forms.URLField(label=_("Source repository"), max_length=500, required=False, assume_scheme="https")
    title = forms.CharField(
        label=_("Title (English)"),
        max_length=100,
        required=False,
        help_text=_("For a new server extension: its wheel has no title."),
    )
    api = forms.CharField(
        label=_("Server API range"),
        max_length=100,
        required=False,
        help_text=_("For a server extension: the range of its descriptor's api, such as >=1.1,<2."),
    )


class RejectForm(forms.Form):
    reason = forms.CharField(
        label=_("Reason"),
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("The submitter gets it by mail."),
    )

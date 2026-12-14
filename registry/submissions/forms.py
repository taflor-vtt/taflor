from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from submissions.models import Submission, Version


class SubmitForm(forms.Form):
    url = forms.URLField(
        label=_("URL"),
        max_length=500,
        assume_scheme="https",
        help_text=_(
            "The https URL of the release zip of a plugin or game system, one version each. The "
            "registry lists this URL, so keep the file there."
        ),
    )
    #: What the submitter says it is. The checks take the kind from the archive's manifest.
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
        if not parts.path.lower().endswith(".zip"):
            raise forms.ValidationError(_("The URL must name the release zip (.zip)."))
        return url


class AcceptForm(forms.Form):
    """For a new listing: who owns it and where its source is. A new version of a listed
    plugin needs nothing."""

    owner = forms.CharField(label=_("Owner"), max_length=100, required=False)
    source = forms.URLField(label=_("Source repository"), max_length=500, required=False, assume_scheme="https")

    def clean_source(self):
        source = self.cleaned_data["source"]
        if source and urlsplit(source).scheme != "https":
            raise forms.ValidationError(_("The URL must start with https://."))
        return source


class RejectForm(forms.Form):
    reason = forms.CharField(
        label=_("Reason"),
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("The submitter gets it by mail."),
    )


class StatusForm(forms.Form):
    """Yank, block or lift a version."""

    status = forms.ChoiceField(choices=Version.Status.choices, widget=forms.HiddenInput)
    reason = forms.CharField(
        label=_("Reason"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=_("Instances show it to the admins and game masters."),
    )
    reason_type = forms.ChoiceField(
        label=_("Reason type"),
        required=False,
        choices=[("", "-"), *Version.ReasonType.choices],
    )

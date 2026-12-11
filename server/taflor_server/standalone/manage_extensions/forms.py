"""The forms of the Server extensions screen.

An install from the UI takes fewer sources than ``taflor extension install`` (review E4): a
listing of the official registry (``registry:<id>[@<version>]``), a ``pip:`` requirement from
the package index the server is set up with, or a git repository on one of the hosts
``extensions.git_hosts`` names, over https and at a public address (``installs.fetch.check``).
Never ``path:``: a folder on the server is the operator's to install.
"""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from taflor_server.installs import fetch
from taflor_server.standalone.ext_install import registry
from taflor_server.standalone.ext_install.pipeline import (
    APP,
    PipelineError,
    parse_source,
)
from taflor_server.standalone.models import instance_setting

GIT_HOSTS = "extensions.git_hosts"
#: The hosts a git source may come from when ``extensions.git_hosts`` isn't set.
DEFAULT_GIT_HOSTS = ["github.com", "gitlab.com", "codeberg.org"]


def git_hosts():
    return list(instance_setting(GIT_HOSTS, DEFAULT_GIT_HOSTS) or [])


class InstallForm(forms.Form):
    """The source and, for a package that doesn't name it, the Django app. A valid form has
    ``parsed`` (``pipeline.Source``), for git ``address``: the one address the clone may
    connect to, and for the registry ``release`` (``registry.Release``, from the cached
    index: the install reads it again)."""

    source = forms.CharField(
        label=_("Source"),
        max_length=500,
        help_text=_(
            "registry:<id> from the official registry, pip:<package>==<version> from the "
            "package index, or git+https://<host>/<path>@<tag> from an allowed host."
        ),
        widget=forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"}),
    )
    app = forms.CharField(
        label=_("Django app"),
        max_length=200,
        required=False,
        help_text=_(
            "Only when the package doesn't name its app in the entry-point group "
            "taflor.extensions."
        ),
        widget=forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"}),
    )

    parsed = None
    address = None
    release = None

    def clean_source(self):
        text = self.cleaned_data["source"].strip()
        try:
            source = parse_source(text)
        except PipelineError:
            raise ValidationError(
                gettext(
                    "Write registry:<id>, pip:<package>==<version> or "
                    "git+https://<host>/<path>@<tag>."
                )
            ) from None
        if source.kind == "path":
            raise ValidationError(
                gettext(
                    "A folder on the server is installed with taflor extension install on "
                    "the server, not here."
                )
            )
        if source.kind == "git":
            hosts = git_hosts()
            try:
                target = fetch.check(source.url, hosts=hosts)
            except fetch.FetchError as error:
                message = str(error)
                if hosts:
                    message += " " + gettext("Allowed hosts: %(hosts)s.") % {
                        "hosts": ", ".join(hosts)
                    }
                raise ValidationError(message) from None
            self.address = str(target.address)
        if source.kind == "registry":
            try:
                self.release = registry.resolve(
                    source.requirement, source.ref or None, fresh=False
                )
            except PipelineError as error:
                raise ValidationError(str(error)) from None
        self.parsed = source
        return source.text

    def clean_app(self):
        app = self.cleaned_data["app"].strip()
        if app and not APP.fullmatch(app):
            raise ValidationError(gettext("A Django app is a Python module path."))
        return app


class ConfirmForm(InstallForm):
    """The install form again, with the confirmation (SPEC §9.1)."""

    confirm = forms.BooleanField(
        label=_(
            "I trust this source: the extension runs with all the rights of the server."
        ),
        required=True,
    )


class RemoveForm(forms.Form):
    """Drop the extension's tables after a backup, or keep them. ``loaded``: whether the
    extension is loaded in this process, which dropping its tables needs."""

    DROP = "drop"
    KEEP = "keep"

    data = forms.ChoiceField(
        label=_("Its tables in the database"),
        choices=[
            (DROP, _("Drop them after a backup of the instance")),
            (KEEP, _("Keep them")),
        ],
        initial=DROP,
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, loaded=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not loaded:
            self.fields["data"].choices = [(self.KEEP, _("Keep them"))]
            self.fields["data"].initial = self.KEEP

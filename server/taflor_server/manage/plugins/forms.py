"""The forms of the plugin screens: one per install source, the review's confirmations and the
uninstall choice. A source form only describes the source: what is allowed is the services'
to decide (``installs.services.install``)."""

from django import forms
from django.utils.translation import gettext_lazy as _

from taflor_server.installs.policy import TIERS
from taflor_server.installs.sources import GITHUB_SPEC

#: The sources a GM may use for their game: never a folder on the server.
GM_SOURCES = ("zip", "github", "manifest_url", "catalog")


class SourceForm(forms.Form):
    """The fields every source shares: the game, for a game-scoped install. ``games`` are the
    games the user may install into. ``game_required``: a GM installs into one of theirs."""

    source_type = None
    title = ""

    game = forms.ModelChoiceField(
        label=_("Game"),
        required=False,
        queryset=None,
        empty_label=_("The whole instance"),
        help_text=_("Into one game only: content and skins."),
    )

    def __init__(self, *args, games=None, game_required=False, **kwargs):
        kwargs.setdefault("prefix", self.source_type)
        super().__init__(*args, **kwargs)
        field = self.fields["game"]
        field.queryset = games
        field.required = game_required
        if game_required:
            field.empty_label = None
            field.help_text = _("Content and skins, into a game you lead.")

    def source(self):
        """The source in ``services.install``'s shape."""
        raise NotImplementedError


class FolderForm(SourceForm):
    source_type = "folder"
    title = _("A folder on the server")

    path = forms.CharField(
        label=_("Folder"),
        max_length=1000,
        help_text=_(
            "The absolute path of the plugin's folder, with table-plugin.json in it."
        ),
    )

    field_order = ("path", "game")

    def clean_path(self):
        path = self.cleaned_data["path"].strip()
        if not path.startswith("/"):
            raise forms.ValidationError(_("Give the folder's absolute path."))
        return path

    def source(self):
        return {"type": "folder", "path": self.cleaned_data["path"]}


class ZipForm(SourceForm):
    source_type = "zip"
    title = _("A zip archive")

    archive = forms.FileField(
        label=_("Archive"), help_text=_("A .zip file of the plugin.")
    )

    field_order = ("archive", "game")

    def __init__(self, *args, max_bytes, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_bytes = max_bytes

    def clean_archive(self):
        archive = self.cleaned_data["archive"]
        if archive.size > self.max_bytes:
            raise forms.ValidationError(
                _("The archive is larger than %(size)s MB.")
                % {"size": self.max_bytes // (1024 * 1024)}
            )
        return archive

    def source(self):
        archive = self.cleaned_data["archive"]
        return {"type": "zip", "upload": archive.read(), "filename": archive.name}


class GitHubForm(SourceForm):
    source_type = "github"
    title = _("A GitHub repository")

    repo = forms.CharField(
        label=_("Repository"),
        max_length=300,
        help_text=_("owner/repo for its latest release, or owner/repo@tag."),
    )

    field_order = ("repo", "game")

    def clean_repo(self):
        repo = self.cleaned_data["repo"].strip()
        if not GITHUB_SPEC.match(repo):
            raise forms.ValidationError(_("Write owner/repo or owner/repo@tag."))
        return repo

    def source(self):
        repo, _at, tag = self.cleaned_data["repo"].partition("@")
        source = {"type": "github", "repo": repo}
        if tag:
            source["tag"] = tag
        return source


class ManifestUrlForm(SourceForm):
    source_type = "manifest_url"
    title = _("A manifest URL")

    url = forms.URLField(
        label=_("Manifest URL"),
        max_length=1000,
        assume_scheme="https",
        help_text=_("The https address of the plugin's table-plugin.json."),
    )

    field_order = ("url", "game")

    def clean_url(self):
        url = self.cleaned_data["url"]
        if not url.startswith("https://"):
            raise forms.ValidationError(_("Only https addresses."))
        return url

    def source(self):
        return {"type": "manifest_url", "manifest": self.cleaned_data["url"]}


class CatalogueForm(SourceForm):
    """An entry the catalogue browser lists: its fields are hidden, and the services check
    the catalogue against the policy. ``one_click`` with ``tier`` is the card's install
    button: the tier the card showed, which the job compares with the plugin's
    (``installs.jobs.held``)."""

    source_type = "catalog"
    title = _("From a catalogue")

    catalog = forms.URLField(widget=forms.HiddenInput, assume_scheme="https")
    plugin = forms.RegexField(
        regex=r"^[a-z0-9][a-z0-9-]{1,31}$", widget=forms.HiddenInput
    )
    version = forms.CharField(max_length=100, widget=forms.HiddenInput)
    one_click = forms.BooleanField(required=False, widget=forms.HiddenInput)
    tier = forms.ChoiceField(
        choices=[(tier, tier) for tier in TIERS],
        required=False,
        widget=forms.HiddenInput,
    )

    def one_click_tier(self):
        """The tier the card showed when its install button sent the form, else None."""
        data = self.cleaned_data
        return (data.get("tier") or None) if data.get("one_click") else None

    def source(self):
        data = self.cleaned_data
        return {
            "type": "catalog",
            "catalog": data["catalog"],
            "id": data["plugin"],
            "version": data["version"],
        }


SOURCE_FORMS = {
    form.source_type: form
    for form in (FolderForm, ZipForm, GitHubForm, ManifestUrlForm, CatalogueForm)
}


class CatalogueFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    kind = forms.ChoiceField(
        label=_("Kind"),
        required=False,
        choices=[
            ("", _("All kinds")),
            ("content", _("Content")),
            ("skin", _("Skin")),
            ("client", _("Client")),
            ("system", _("System")),
        ],
    )
    tier = forms.ChoiceField(
        label=_("Tier"),
        required=False,
        choices=[
            ("", _("All tiers")),
            ("content", _("T0 content")),
            ("skin", _("T1 skin")),
            ("iframe", _("T2 frame")),
            ("module", _("T3 code")),
        ],
    )


class CommitForm(forms.Form):
    """The review's confirmations. ``trust_code`` is required for a module (T3) plugin,
    ``accept_growth`` when an update asks for more or shows players more, ``all_games`` moves every game that uses
    the plugin to the new version."""

    trust_code = forms.BooleanField(
        label=_(
            "I trust this code. It runs in the table page with the rights of everyone who opens it."
        ),
        required=False,
    )
    accept_growth = forms.BooleanField(
        label=_("I accept what this version asks for or shows in addition."),
        required=False,
    )
    all_games = forms.BooleanField(
        label=_("Move every game that uses the plugin to this version."), required=False
    )

    def __init__(self, *args, review, may_move_games, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trust_code"].required = review["tier"] == "module"
        if review["tier"] != "module":
            del self.fields["trust_code"]
        if review.get("grew"):
            self.fields["accept_growth"].required = True
        else:
            del self.fields["accept_growth"]
        if not (review.get("update_of") and may_move_games):
            del self.fields["all_games"]


class ConfirmGrowthForm(forms.Form):
    accept_growth = forms.BooleanField(
        label=_("I accept what this version asks for or shows in addition."),
        required=True,
    )


class RemoveForm(forms.Form):
    """Keep (the default) or delete the plugin's data. Without a backup of the host's own,
    deleting needs ``backup_done``."""

    KEEP, DELETE = "keep", "delete"

    data = forms.ChoiceField(
        label=_("Its data"),
        choices=[
            (
                KEEP,
                _(
                    "Keep it: the table shows fallbacks, and a re-install brings it back."
                ),
            ),
            (DELETE, _("Delete it, in one go.")),
        ],
        initial=KEEP,
        widget=forms.RadioSelect,
    )
    backup_done = forms.BooleanField(
        label=_("I have a current backup of the instance."), required=False
    )

    def __init__(self, *args, host_backs_up, **kwargs):
        super().__init__(*args, **kwargs)
        if host_backs_up:
            del self.fields["backup_done"]

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("data") == self.DELETE
            and "backup_done" in self.fields
            and not cleaned.get("backup_done")
        ):
            self.add_error(
                "backup_done", _("Back up the instance before deleting data.")
            )
        return cleaned

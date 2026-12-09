"""A game's cover: on the cockpit and the game page (``cockpit_views.change_cover``), and on
the New game page (``views.new_game``, ``NewGameCoverForm``)."""

from django import forms
from django.core.validators import FileExtensionValidator
from django.utils.translation import gettext_lazy as _

from taflor_server import api, covers

#: The pictures a cover may come from. Pillow checks the content too (``covers.encode``).
COVER_TYPES = ("jpg", "jpeg", "png", "gif", "webp")


class CoverForm(forms.Form):
    """A game's cover: a picture of its own, or one of the default covers."""

    picture = forms.FileField(
        label=_("Or upload your own"),
        required=False,
        validators=[FileExtensionValidator(COVER_TYPES)],
        help_text=_("JPEG, PNG, GIF or WebP. Taflor cuts it to 16:9."),
    )
    art = forms.ChoiceField(
        label=_("Choose a cover"),
        required=False,
        choices=[(name, name) for name in covers.DEFAULT_COVERS],
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["picture"].widget.attrs["accept"] = ",".join(
            f"image/{kind}" for kind in ("jpeg", "png", "gif", "webp")
        )

    def clean_picture(self):
        picture = self.cleaned_data.get("picture")
        if picture is not None and picture.size > api.max_upload_bytes():
            raise forms.ValidationError(
                _("The picture is too large: at most %(megabytes)s MB.")
                % {"megabytes": api.max_upload_bytes() // (1024 * 1024)}
            )
        return picture

    def clean(self):
        data = super().clean()
        if not data.get("picture") and not data.get("art") and not self.errors:
            raise forms.ValidationError(_("Choose a picture or one of the covers."))
        return data


class NewGameCoverForm(CoverForm):
    """The cover of a new game: optional, without one the game shows a default cover."""

    def clean(self):
        return forms.Form.clean(self)


def apply(game, data):
    """Give ``game`` the cover of a valid form's ``data``: its picture, else its default cover,
    else nothing. ``UploadError`` for a picture that isn't one (``covers.encode``)."""
    if data.get("picture"):
        covers.set_cover(game, data["picture"])
    elif data.get("art"):
        covers.set_art(game, data["art"])

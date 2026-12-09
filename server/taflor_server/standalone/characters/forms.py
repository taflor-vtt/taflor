"""The forms of the character pages."""

from django import forms
from django.contrib.auth import get_user_model
from django.core.validators import FileExtensionValidator
from django.utils.translation import gettext_lazy as _

from taflor_server import api
from taflor_server.standalone.characters import rules
from taflor_server.standalone.characters.models import CONDITION_MAX_LENGTH, Character
from taflor_server.standalone.host import member_name

#: The pictures a browser shows everywhere. Pillow checks the content too.
PICTURE_TYPES = ("jpg", "jpeg", "png", "gif", "webp")
PICTURE_WIDGET = "taflor_characters/widgets/picture.html"


class PlayerChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return member_name(obj)


class CharacterForm(forms.ModelForm):
    """Name, picture, maximum health and initiative bonus. The GM also
    chooses who plays the character: a player of the game, or nobody for an
    NPC. A player's characters are always their own."""

    class Meta:
        model = Character
        fields = ["name", "image", "health_max", "initiative_bonus", "owner"]

    def __init__(self, *args, game, may_choose_owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].validators.append(FileExtensionValidator(PICTURE_TYPES))
        # The file input and a box that removes a stored picture: the page shows the picture.
        self.fields["image"].widget.template_name = PICTURE_WIDGET
        self.fields["image"].widget.attrs["accept"] = ",".join(
            f"image/{kind}" for kind in ("jpeg", "png", "gif", "webp")
        )
        if may_choose_owner:
            self.fields["owner"] = PlayerChoiceField(
                queryset=get_user_model()
                .objects.filter(pk__in=rules.players(game))
                .select_related("game_account")
                .order_by("username"),
                required=False,
                empty_label=_("The game master (NPC)"),
                label=_("Played by"),
            )
        else:
            del self.fields["owner"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(_("Give the character a name."))
        return name

    def clean_image(self):
        image = self.cleaned_data.get("image")
        size = getattr(image, "size", None)
        if size is not None and size > api.max_upload_bytes():
            raise forms.ValidationError(
                _("The picture is too large: at most %(megabytes)s MB.")
                % {"megabytes": api.max_upload_bytes() // (1024 * 1024)}
            )
        return image


class ConditionForm(forms.Form):
    condition = forms.CharField(
        label=_("Condition"), max_length=CONDITION_MAX_LENGTH, required=False
    )

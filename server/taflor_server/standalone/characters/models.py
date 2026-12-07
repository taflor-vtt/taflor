"""The characters of the standalone host's example app (design-ex §3).

A ``Character`` belongs to a game. With an ``owner`` it is a player character,
without one an NPC the game master plays. Its reference as a token source is
``SourceRef("characters", "character", str(pk))`` (``ref``).

``CharacterRoll`` keeps a game's rolls for ``CharacterRollLog`` (``rolls.py``).
"""

import uuid
from pathlib import PurePath

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from taflor_server.host import SourceRef

#: The provider's id and the kind of its references (``provider.py``). The
#: table opens the sheet panel for the kind ``character`` (SPEC §7.14).
PROVIDER_ID = "characters"
KIND = "character"

HEALTH_MAX = 999
BONUS_MIN, BONUS_MAX = -20, 20
CONDITION_MAX_LENGTH = 40


def character_image_path(instance, filename):
    """``characters/<random hex>/<file name>``: media is served without a
    login, so a picture's address can't be guessed from its name."""
    return f"characters/{uuid.uuid4().hex}/{PurePath(filename).name}"


class Character(models.Model):
    game = models.ForeignKey(
        "table.Game",
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("game"),
    )
    #: None: an NPC, played by the game master.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name=_("played by"),
    )
    name = models.CharField(_("name"), max_length=80)
    image = models.ImageField(_("picture"), upload_to=character_image_path, blank=True)
    health = models.PositiveSmallIntegerField(
        _("health"), default=10, validators=[MaxValueValidator(HEALTH_MAX)]
    )
    health_max = models.PositiveSmallIntegerField(
        _("maximum health"),
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(HEALTH_MAX)],
    )
    #: Initiative is 1d20 plus this, which also breaks ties.
    initiative_bonus = models.SmallIntegerField(
        _("initiative bonus"),
        default=0,
        validators=[MinValueValidator(BONUS_MIN), MaxValueValidator(BONUS_MAX)],
    )
    #: A short state every token shows, "Poisoned" or "Hidden in the barrel".
    condition = models.CharField(
        _("condition"), max_length=CONDITION_MAX_LENGTH, blank=True
    )
    #: The table object this character was kept from ("Keep as character").
    kept_from = models.CharField(max_length=64, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("character")
        verbose_name_plural = _("characters")
        constraints = [
            models.CheckConstraint(
                condition=Q(health_max__gte=1, health_max__lte=HEALTH_MAX),
                name="taflor_character_health_max",
            ),
            models.CheckConstraint(
                condition=Q(health__lte=models.F("health_max")),
                name="taflor_character_health",
            ),
            models.CheckConstraint(
                condition=Q(
                    initiative_bonus__gte=BONUS_MIN, initiative_bonus__lte=BONUS_MAX
                ),
                name="taflor_character_initiative_bonus",
            ),
            models.UniqueConstraint(
                fields=["game", "kept_from"],
                condition=~Q(kept_from=""),
                name="taflor_character_kept_once",
            ),
        ]
        indexes = [models.Index(fields=["game", "owner"])]

    def __str__(self):
        return self.name

    @property
    def ref(self):
        return SourceRef(PROVIDER_ID, KIND, str(self.pk))

    @property
    def is_npc(self):
        return self.owner_id is None

    @property
    def image_url(self):
        return self.image.url if self.image else None

    def clamp(self):
        """Health within 0 and the maximum, the condition at most its length."""
        self.health = max(0, min(self.health, self.health_max))
        self.condition = self.condition.strip()[:CONDITION_MAX_LENGTH]


class CharacterRoll(models.Model):
    """A roll of a game, kept for the dice log (``CharacterRollLog``):
    ``entry`` is the core's log entry as given (SPEC §8.5)."""

    game = models.ForeignKey("table.Game", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    at = models.DateTimeField(auto_now_add=True)
    entry = models.JSONField()

    class Meta:
        indexes = [models.Index(fields=["game", "-id"])]

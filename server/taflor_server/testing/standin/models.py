"""The stand-in host's records: what a game platform keeps besides the table.

A campaign (a GM, players through their characters, public or not) or a master plot (staff
who may edit it, no players) is linked to one Taflor ``Game`` (``ScopeLink``). Characters
(player characters and NPCs), their pets and vehicles, and foes (of a plot or of the world)
are token sources; handouts and locations are plot items a table image can be kept as;
wiki pages are the world library. ``TokenLink`` ties a table object to the plot item it was
kept as.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q


class World(models.Model):
    name = models.CharField(max_length=80)

    def __str__(self):
        return self.name


class Campaign(models.Model):
    name = models.CharField(max_length=80)
    gm = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    world = models.ForeignKey(World, null=True, blank=True, on_delete=models.SET_NULL)
    public = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class Plot(models.Model):
    name = models.CharField(max_length=128)
    campaign = models.ForeignKey(
        Campaign, null=True, blank=True, on_delete=models.CASCADE
    )
    #: A master plot: a template that staff edit and campaigns adopt.
    is_master = models.BooleanField(default=False)
    editors = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="+"
    )
    #: A master plot's world (a campaign plot has its campaign's).
    world = models.ForeignKey(World, null=True, blank=True, on_delete=models.SET_NULL)
    cloned_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL
    )

    def __str__(self):
        return self.name


class ScopeLink(models.Model):
    """The record a Taflor ``Game`` belongs to: a campaign or a master plot."""

    game = models.OneToOneField(
        "table.Game", on_delete=models.CASCADE, related_name="standin_scope"
    )
    campaign = models.OneToOneField(
        Campaign, null=True, blank=True, on_delete=models.CASCADE
    )
    plot = models.OneToOneField(Plot, null=True, blank=True, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(campaign__isnull=False, plot__isnull=True)
                | Q(campaign__isnull=True, plot__isnull=False),
                name="standin_scope_one",
            )
        ]

    def __str__(self):
        return str(self.campaign or self.plot)


class Character(models.Model):
    """A player character (with a player) or an NPC (of a campaign or a plot)."""

    name = models.CharField(max_length=80)
    campaign = models.ForeignKey(
        Campaign, null=True, blank=True, on_delete=models.CASCADE
    )
    plot = models.ForeignKey(Plot, null=True, blank=True, on_delete=models.CASCADE)
    player = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    token_image = models.CharField(max_length=200, blank=True)
    portrait = models.CharField(max_length=200, blank=True)
    private_portrait = models.BooleanField(default=False)
    health = models.IntegerField(default=10)
    max_health = models.IntegerField(default=10)
    status_effects = models.JSONField(default=list, blank=True)
    #: Standing in the setting's society, where the setting has one (else None).
    civic = models.IntegerField(null=True, blank=True)
    #: Initiative: 1d6 plus this, ties by ``agility`` then ``luck``.
    initiative_bonus = models.IntegerField(default=0)
    agility = models.IntegerField(default=1)
    luck = models.IntegerField(default=1)

    def __str__(self):
        return self.name

    @property
    def is_pc(self):
        return self.player_id is not None


class Pet(models.Model):
    name = models.CharField(max_length=80)
    owner = models.ForeignKey(Character, on_delete=models.CASCADE, related_name="pets")
    token_image = models.CharField(max_length=200, blank=True)
    health = models.IntegerField(default=5)
    max_health = models.IntegerField(default=5)

    def __str__(self):
        return self.name


class Vehicle(models.Model):
    name = models.CharField(max_length=80)
    owner = models.ForeignKey(
        Character, on_delete=models.CASCADE, related_name="vehicles"
    )
    token_image = models.CharField(max_length=200, blank=True)
    #: The footprint in grid cells.
    width = models.PositiveSmallIntegerField(default=1)
    length = models.PositiveSmallIntegerField(default=1)

    def __str__(self):
        return self.name


class Foe(models.Model):
    """A plot's foe (``plot``) or one of the world's bestiary (``world``)."""

    ROLES = (("brute", "Brute"), ("skirmisher", "Skirmisher"), ("caster", "Caster"))

    name = models.CharField(max_length=80)
    plot = models.ForeignKey(Plot, null=True, blank=True, on_delete=models.CASCADE)
    world = models.ForeignKey(World, null=True, blank=True, on_delete=models.CASCADE)
    token_image = models.CharField(max_length=200, blank=True)
    tier = models.PositiveSmallIntegerField(default=1)
    role = models.CharField(max_length=20, choices=ROLES, default="brute")
    health = models.IntegerField(default=6)
    protection = models.IntegerField(default=0)
    dexterity = models.IntegerField(default=1)

    def __str__(self):
        return self.name


class Handout(models.Model):
    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name="handouts")
    name = models.CharField(max_length=120)
    image = models.FileField(upload_to="standin/handouts/", blank=True)
    text = models.TextField(blank=True)

    def __str__(self):
        return self.name


class Location(models.Model):
    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name="locations")
    name = models.CharField(max_length=120)
    image = models.FileField(upload_to="standin/locations/", blank=True)

    def __str__(self):
        return self.name


class SceneFoe(models.Model):
    """Foes a plot's scene brings, ``count`` of them."""

    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name="scene_foes")
    foe = models.ForeignKey(Foe, on_delete=models.CASCADE)
    count = models.PositiveSmallIntegerField(default=1)


class WikiPage(models.Model):
    world = models.ForeignKey(World, on_delete=models.CASCADE, related_name="pages")
    title = models.CharField(max_length=120)
    text = models.TextField(blank=True)
    image = models.FileField(upload_to="standin/wiki/", blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.title


class TokenLink(models.Model):
    """A table object kept as a plot item (a handout or a location): the
    platform's side of ``LibraryProvider.keep_as``, shown as
    ``meta.standin.plot_item``. Tokens need no row here: ``TableObject.source``
    is their link, and the signals of ``signals.py`` follow the records'
    changes and deletions through it (``api.sync_source``,
    ``api.source_removed``)."""

    table_object = models.OneToOneField(
        "table.TableObject", on_delete=models.CASCADE, related_name="standin_link"
    )
    handout = models.ForeignKey(
        Handout, null=True, blank=True, on_delete=models.CASCADE
    )
    location = models.ForeignKey(
        Location, null=True, blank=True, on_delete=models.CASCADE
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(handout__isnull=False, location__isnull=True)
                | Q(handout__isnull=True, location__isnull=False),
                name="standin_token_link_one",
            )
        ]

    @property
    def item(self):
        return self.handout or self.location


class Roll(models.Model):
    """The campaign's roll log."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    actor = models.JSONField(null=True, blank=True)
    expression = models.CharField(max_length=100)
    total = models.IntegerField(null=True)
    result = models.JSONField(default=dict)
    #: The roll's log entry as the core gave it (``RollLog.record``, SPEC §8.5).
    entry = models.JSONField(default=dict, blank=True)
    visibility = models.CharField(max_length=10, default="all")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

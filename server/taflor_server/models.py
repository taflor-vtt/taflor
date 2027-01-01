import posixpath
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import F, Func, Q
from django.db.models.lookups import Exact
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _

from taflor_server import host
from taflor_server.host import SourceRef, visible_data
from taflor_server.installs.policy import GM_TIERS, TIERS

#: A plugin id (SPEC §7.3): what ``Game.system`` names.
PLUGIN_ID_RE = r"^[a-z0-9][a-z0-9-]{1,31}$"
#: An audit action: lower-case dotted words (``plugin.install``, ``login``).
AUDIT_ACTION_RE = r"^[a-z][a-z_]*(\.[a-z][a-z_]*)*$"


class TimestampedModel(models.Model):
    """``created_at`` and ``modified_at``, the columns every table model has
    had since PhaseSix (``PhaseSixModel``), so the data moves over unchanged."""

    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    modified_at = models.DateTimeField(_("modified at"), auto_now=True)

    class Meta:
        abstract = True


def game_cover_path(instance, filename):
    """``covers/<random hex>/<file name>``: media is served without a login, so a cover's
    address can't be guessed from its game."""
    return posixpath.join("covers", uuid.uuid4().hex, posixpath.basename(filename))


class Game(TimestampedModel):
    """What tables, members and documents belong to (SPEC §5.1).

    The standalone host owns games; a host such as PhaseSix links its own
    records (a campaign, a master plot) to a game in its own tables (§12.2).
    ``system`` is the plugin id of the game's system, blank while it has
    none. ``settings`` holds the plugin lock and the game-scope plugin
    settings (§7.4, §7.12). ``public_view``: anyone may watch its tables as a
    viewer, where the host allows that. ``archived_at``: set while the game is
    archived (``api.archive_game``): its tables don't open, and its lock and
    data stay until ``api.restore_game``.

    For hosts (SPEC §9.4): a foreign key to ``"table.Game"``, reading
    ``pk``, ``key``, ``name``, ``system``, ``created_at``,
    ``modified_at`` and ``archived_at``. Create one with
    ``api.create_game``. Everything else here is the core's.
    """

    key = models.SlugField(_("key"), max_length=60, unique=True)
    name = models.CharField(_("name"), max_length=128)
    system = models.CharField(
        _("system"),
        max_length=32,
        blank=True,
        validators=[RegexValidator(PLUGIN_ID_RE)],
    )
    settings = models.JSONField(_("settings"), default=dict, blank=True)
    public_view = models.BooleanField(_("public view"), default=False)
    archived_at = models.DateTimeField(_("archived at"), null=True, blank=True)
    #: The game's own cover picture (``covers.set_cover``), else ``cover_art``.
    #: The ``db_default``s let an older release's code insert games (0012).
    cover = models.ImageField(
        _("cover"), upload_to=game_cover_path, blank=True, db_default=""
    )
    #: One of the default covers (``covers.DEFAULT_COVERS``), shown while ``cover`` is empty.
    cover_art = models.CharField(
        _("default cover"), max_length=20, blank=True, db_default=""
    )
    #: When a member last came to one of its tables (``Game.mark_played``).
    played_at = models.DateTimeField(_("last played"), null=True, blank=True)

    class Meta:
        ordering = ("name", "key")
        verbose_name = _("game")
        verbose_name_plural = _("games")

    def __str__(self):
        return self.name or self.key

    #: The key of ``settings`` that holds the skin of the game's table pages (§7.6).
    SKIN_KEY = "skin"

    #: ``played_at`` moves at most this often: a member's every join doesn't write the row.
    PLAYED_RESOLUTION = timedelta(minutes=5)

    @classmethod
    def mark_played(cls, game_id, now=None):
        """Stamp ``played_at`` of the game: a member came to one of its tables. Leaves
        ``modified_at`` as it is."""
        now = now or timezone.now()
        cls.objects.filter(pk=game_id).filter(
            Q(played_at=None) | Q(played_at__lt=now - cls.PLAYED_RESOLUTION)
        ).update(played_at=now)

    @property
    def skin(self):
        """The skin the game's table pages wear, a ``skins`` id (``<plugin>:<name>``), "" for
        Taflor's own look. The management UI's Games screen sets it."""
        settings = self.settings if isinstance(self.settings, dict) else {}
        skin = settings.get(self.SKIN_KEY)
        return skin if isinstance(skin, str) else ""


def table_cloth_upload_path(instance, filename):
    return posixpath.join("table", str(instance.pk), filename)


class TableQuerySet(models.QuerySet):
    def newest(self):
        """The most recently modified table, or None."""
        return self.order_by("-modified_at", "-pk").first()


class Table(TimestampedModel):
    """A table of a game.

    Who may do what at it is the host's to say (``TableHost.role_for``,
    ``table_capabilities``; SPEC §5.8), not the table's.

    For hosts (SPEC §9.4): a foreign key to ``"table.Table"``, reading
    ``pk``, ``game`` (``game_id``), ``name``, ``created_at`` and
    ``modified_at``, and its deletion signals.
    Find them with ``api.tables``, change them with ``api.create_table`` and
    ``api.update_table``. Everything else here is the core's.
    """

    game = models.ForeignKey(
        Game, on_delete=models.CASCADE, related_name="tables", verbose_name=_("game")
    )
    name = models.CharField(_("name"), max_length=80)
    background_color = models.CharField(
        _("background color"), max_length=32, default="#1b1d22"
    )
    cloth_image = models.FileField(
        _("table cloth image"),
        upload_to=table_cloth_upload_path,
        max_length=256,
        blank=True,
    )
    # ``grid_defaults`` for new battlemaps and the cloth's ``pattern``, see
    # ``table_settings``.
    settings = models.JSONField(_("settings"), default=dict, blank=True)
    # ``{x, y, scale}``: the world point in the middle of the screen and the zoom
    # a table opens with; null shows everything. See ``table_settings.start_view``.
    start_view = models.JSONField(_("start view"), null=True, blank=True)

    objects = TableQuerySet.as_manager()

    class Meta:
        ordering = ("name",)
        verbose_name = _("table")
        verbose_name_plural = _("tables")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("table:detail", kwargs={"pk": self.pk})

    ROLE_GM = host.ROLE_GM
    ROLE_PLAYER = host.ROLE_PLAYER
    ROLE_VIEWER = host.ROLE_VIEWER
    ROLE_DENIED = host.ROLE_DENIED

    @property
    def gm_group(self):
        return f"table-{self.pk}-gm"

    @property
    def players_group(self):
        return f"table-{self.pk}-players"

    def user_group(self, user_id):
        """The sockets of one user at this table (their tabs): their saved views."""
        return f"table-{self.pk}-user-{user_id}"

    def as_dict(self):
        """The table as the client sees it (SPEC §6.4, ``common.json#/$defs/table``)."""
        from taflor_server.table_settings import table_ext, table_settings

        return {
            "id": self.pk,
            "name": self.name,
            "settings": table_settings(self),
            "ext": table_ext(self),
        }


def table_object_upload_path(instance, filename):
    return posixpath.join("table", str(instance.table_id), filename)


def _source_ref_check():
    """True for a ``source`` that ``with_source`` finds again: an object with
    exactly ``provider``, ``kind`` and ``id``, each a non-empty string. Written
    so that no part raises on other JSON values (``->`` on a scalar is null,
    ``<@`` between different types is false)."""
    keys = ("provider", "kind", "id")
    parts = [
        f"jsonb_typeof(%(expressions)s -> '{key}') = 'string'"
        f" AND (%(expressions)s ->> '{key}') <> ''"
        for key in keys
    ]
    pairs = ", ".join(f"'{key}', %(expressions)s -> '{key}'" for key in keys)
    parts.append(f"%(expressions)s <@ jsonb_build_object({pairs})")
    return Exact(
        Func(
            F("source"),
            # COALESCE: a missing key makes a part NULL, and a CHECK that
            # is NULL passes.
            template="COALESCE((" + " AND ".join(parts) + "), false)",
            output_field=models.BooleanField(),
        ),
        True,
    )


SOURCE_REF_CHECK = _source_ref_check()


class TableObjectQuerySet(models.QuerySet):
    def for_state(self):
        """With what ``TableObject.as_dict`` reads, for a whole table's objects."""
        return self.prefetch_related("controlled_by")

    def with_source(self, ref):
        """The objects that link the source ``ref`` (a ``SourceRef``). The
        core's, hosts call ``api.objects_with_source``."""
        return self.filter(source=ref.as_dict())

    def visible_to_players(self):
        """What players may see: neither hidden by the GM nor in unexplored
        fog, and never GM info (whatever its ``hidden`` says)."""
        return self.filter(hidden=False, fogged=False).exclude(
            kind=TableObject.KIND_GMINFO
        )


class TableObject(TimestampedModel):
    """An object on a table: an image, map, token, note, prop or a plugin's.

    For hosts (SPEC §9.4): a foreign key to ``"table.TableObject"``, reading
    ``pk`` (a UUID), ``table`` (``table_id``), ``kind``, ``name``, ``x``,
    ``y``, ``width``, ``height``, ``hidden``, ``data``, ``file``,
    ``created_by``, ``created_at`` and ``modified_at``, and its deletion
    signals. ``modified_at`` changes on ``save()`` only. The kinds are ``api.KIND_*``, a token's source is
    ``api.source_of``, and hosts write through the ``api`` operations. Everything else
    here is the core's.
    """

    # The core's kinds (SPEC §5.2) are bare. ``kind`` is an open string: a
    # plugin's kind is ``<plugin>:<name>`` (§7.7) and is checked against the
    # kind registry at run time, so a new kind needs no migration.
    KIND_IMAGE = "image"
    KIND_MAP = "map"
    KIND_TOKEN = "token"
    KIND_NOTE = "note"
    KIND_PROP = "prop"
    # The bundled base plugins' kinds, which the server handles itself.
    KIND_AUDIO = "media:audio"
    KIND_VIDEO = "media:video"
    KIND_MEASURE = "measure:measure"
    KIND_PATH = "paths:path"
    KIND_MARKER = "markers:marker"
    # Text for the game master alone, anchored at a point (see the README's
    # "GM info"); always hidden from players.
    KIND_GMINFO = "gminfo:gminfo"
    # A placed die of 4 to 20 sides showing a value (see the README's "Dice
    # on the table").
    KIND_DIE = "dice:die"
    CORE_KINDS = (KIND_IMAGE, KIND_MAP, KIND_TOKEN, KIND_NOTE, KIND_PROP)
    #: The bundled base plugins' kinds: always available, like the core's
    #: (``bundled.kinds()`` names the same, a test holds them equal).
    BUNDLED_KINDS = (
        KIND_AUDIO,
        KIND_VIDEO,
        KIND_MEASURE,
        KIND_PATH,
        KIND_MARKER,
        KIND_GMINFO,
        KIND_DIE,
    )

    LAYER_MAP = "map"
    LAYER_OBJECTS = "objects"
    LAYER_TOKENS = "tokens"
    LAYER_CHOICES = (
        (LAYER_MAP, _("map")),
        (LAYER_OBJECTS, _("objects")),
        (LAYER_TOKENS, _("tokens")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, verbose_name=_("table"))
    kind = models.CharField(_("kind"), max_length=80)
    name = models.CharField(_("name"), max_length=120, blank=True)
    x = models.FloatField(_("x"), default=0)
    y = models.FloatField(_("y"), default=0)
    width = models.FloatField(_("width"), default=100)
    height = models.FloatField(_("height"), default=100)
    rotation = models.FloatField(_("rotation"), default=0)
    z = models.IntegerField(_("z"), default=0)
    layer = models.CharField(
        _("layer"), max_length=10, choices=LAYER_CHOICES, default=LAYER_OBJECTS
    )
    hidden = models.BooleanField(_("hidden"), default=False)
    locked = models.BooleanField(_("locked"), default=False)
    file = models.FileField(
        _("file"), upload_to=table_object_upload_path, max_length=256, blank=True
    )
    controlled_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        through="TableObjectController",
        related_name="controlled_table_objects",
        verbose_name=_("controlled by"),
    )
    data = models.JSONField(_("data"), default=dict, blank=True)
    # The token source this object links (SPEC §5.4): ``{"provider", "kind",
    # "id"}``, all strings, or null. The core treats it as opaque; the host's
    # token source providers resolve it (``host.SourceRef``).
    source = models.JSONField(_("source"), null=True, blank=True)
    # A battlemap's explored fog of war, written by the server only (see
    # ``taflor_server.fog``); empty while nothing is explored. Copies start
    # without it.
    fog_explored = models.BinaryField(
        _("explored fog of war"), default=b"", blank=True, editable=False
    )
    # Whether the object lies in a battlemap's unexplored fog of war, kept up
    # to date by the server (``taflor_server.fog``); players don't get it then.
    fogged = models.BooleanField(_("in fog of war"), default=False, editable=False)
    # Its data or layer failed its plugin kind's checks when the plugin's version in the
    # game last changed (``kind_recheck``): the table shows it as a fallback object.
    # ``db_default`` too (0012): code of an older release leaves the column
    # out of its INSERTs, during a rolling deploy or after a rollback.
    unfit = models.BooleanField(
        _("doesn't fit its kind"), default=False, db_default=False, editable=False
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_table_objects",
        verbose_name=_("created by"),
    )

    objects = TableObjectQuerySet.as_manager()

    class Meta:
        ordering = ("z", "created_at")
        verbose_name = _("table object")
        verbose_name_plural = _("table objects")
        constraints = (
            # A host's pass 1 (§14.3) copies this check verbatim, with
            # SOURCE_REF_CHECK, into its own migration and diffs the schema
            # against ours: a change here is a schema change for those hosts
            # too, so it needs a changelog entry that says so.
            models.CheckConstraint(
                condition=Q(source__isnull=True) | Q(SOURCE_REF_CHECK),
                name="table_object_source_ref",
            ),
        )
        indexes = (
            # ``api.sync_source`` and ``source_removed`` find tokens by source.
            # A host's pass 1 copies this partial index (name, field and
            # condition) verbatim: a change here needs a changelog entry that
            # says so.
            models.Index(
                fields=["source"],
                name="table_object_source",
                condition=Q(source__isnull=False),
            ),
        )

    def __str__(self):
        return self.name or f"{self.kind} {self.pk}"

    @property
    def hidden_from_players(self):
        """Hidden by the GM, in unexplored fog or GM info: players neither see
        nor change it."""
        return self.hidden or self.fogged or self.kind == self.KIND_GMINFO

    def controller_ids(self):
        return sorted(user.pk for user in self.controlled_by.all())

    @staticmethod
    def controller_ids_of(objects):
        """``{pk: controller_ids()}`` for ``objects``, in one query, for a
        batch that is shaped together (``api._publish``). Nothing is kept
        on the objects, so they read their controllers anew afterwards."""
        ids = {obj.pk: [] for obj in objects}
        if ids:
            rows = (
                TableObject.controlled_by.through.objects.filter(
                    tableobject_id__in=list(ids)
                )
                .order_by("user_id")
                .values_list("tableobject_id", "user_id")
            )
            for object_id, user_id in rows:
                ids[object_id].append(user_id)
        return ids

    def is_controlled_by(self, user):
        """Whether ``user`` is one of ``controlled_by``. Owners of the
        object's source (``SourceRecord.owner_user_ids``) and the host's
        ``controls`` come on top of this core rule; see ``host``."""
        if not user or not user.is_authenticated:
            return False
        return user.pk in self.controller_ids()

    @property
    def source_ref(self):
        """``source`` as a ``SourceRef``, or None. The core's, hosts call
        ``api.source_of``."""
        return SourceRef.from_dict(self.source) if self.source else None

    @source_ref.setter
    def source_ref(self, ref):
        self.source = ref.as_dict() if ref is not None else None

    def get_url(self):
        """The uploaded file, else None. A token's picture from its source
        comes from the source's provider (``SourceRecord.image_url``)."""
        return self.file.url if self.file else None

    def as_dict(
        self,
        for_gm=False,
        *,
        policies=(),
        owner=None,
        meta=None,
        url=None,
        controllers=None,
        note_text=None,
        ext_rules=None,
    ):
        """The only shape of a table object the client ever sees (protocol v2,
        SPEC §6.5).

        ``policies`` are the data-key policies that shape ``data`` for
        players. ``owner`` (``{"user_ids", "frame_user_id"}`` from the
        source's record), ``meta`` (``{<host or extension id>: {...}}`` from
        ``TableHost.extend_object``) and ``url`` (a token's picture from its
        source, where it has no file) come from the host and its providers;
        the caller works them out once per object, not per message.
        ``controllers``: ``controller_ids()`` when the caller read them
        already (both shapes of one broadcast, a batch); read here if None.

        A note and GM info also carry ``html``, their text rendered by the
        server: it is outside ``data``, so no client can write it.
        ``note_text`` is the text to render instead of ``data.text``, the
        host's (``TableHost.note_text``), already asked by the caller.
        ``ext_rules`` (``data_policies.ExtRules``) say what players get of the
        plugins' parts in ``data.ext``: nothing without them. A map-layer
        object (and any object with explored fog) carries ``fog``, its
        explored fog of war or None (``fog.wire``). A marker carries
        ``created_by_id``. An object whose data or layer its plugin kind
        refused (``kind_recheck``) carries ``unfit: true``, and the client
        shows it as a fallback object.
        """
        shape = {
            "id": str(self.pk),
            "kind": self.kind,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "z": self.z,
            "layer": self.layer,
            "hidden": self.hidden,
            "fogged": self.fogged,
            "locked": self.locked,
            "url": self.get_url() or url,
            "controlled_by": (
                self.controller_ids() if controllers is None else list(controllers)
            ),
            "source": self.source,
            "owner": owner,
            "data": self._shaped_data(policies, ext_rules, for_gm),
            "meta": meta or {},
        }
        if self.unfit:
            shape["unfit"] = True
        if self.kind in (self.KIND_NOTE, self.KIND_GMINFO):
            from taflor_server.note_markup import note_html

            if note_text is None:
                note_text = (
                    self.data.get("text") if isinstance(self.data, dict) else None
                )
            shape["html"] = note_html(note_text)
        if self.kind == self.KIND_MARKER:
            shape["created_by_id"] = self.created_by_id
        if self.layer == self.LAYER_MAP or self.fog_explored:
            from taflor_server.fog import wire

            shape["fog"] = wire(self.fog_explored)
        return shape

    def _shaped_data(self, policies, ext_rules, for_gm):
        """``data`` as the GM or a player gets it."""
        data = visible_data(self, policies, for_gm=for_gm)
        if for_gm or not isinstance(data, dict) or not data.get("ext"):
            return data
        from taflor_server.data_policies import ExtRules, visible_ext

        ext = visible_ext(self.kind, self.source, data["ext"], ext_rules or ExtRules())
        if ext:
            return {**data, "ext": ext}
        return {key: value for key, value in data.items() if key != "ext"}


class TableObjectController(models.Model):
    """A row of ``TableObject.controlled_by``.

    Spelled out so that its table, id type and constraints are the same
    wherever it is migrated: Django's automatic one takes its id type from
    the project's ``DEFAULT_AUTO_FIELD``.
    """

    id = models.AutoField(primary_key=True)
    tableobject = models.ForeignKey(
        TableObject, on_delete=models.CASCADE, related_name="+"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )

    class Meta:
        db_table = "table_tableobject_controlled_by"
        unique_together = (("tableobject", "user"),)
        verbose_name = _("controller")
        verbose_name_plural = _("controllers")


class UserPrefs(TimestampedModel):
    """A user's preferences in one scope (SPEC §5.1, §7.12, OD-9): the
    instance (``game`` null) or one game.

    ``values`` maps namespaced keys ``<plugin>.<key>`` to JSON values: the
    ``user`` scope of plugin settings, and the core's own preferences under
    the ids of the base plugins they move to (``taflor_server.preferences``
    lists them, e.g. ``token-frames.frame``) and ``core.*``. One row per user
    and scope; a game's row overrides the instance row key by key.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="taflor_prefs",
        verbose_name=_("user"),
    )
    game = models.ForeignKey(
        Game,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="user_prefs",
        verbose_name=_("game"),
        help_text=_("Empty: the preferences for the whole instance."),
    )
    values = models.JSONField(_("values"), default=dict, blank=True)

    class Meta:
        verbose_name = _("user preferences")
        verbose_name_plural = _("user preferences")
        constraints = [
            # A host's pass 1 (§14.3) copies both constraints verbatim
            # (names, fields, conditions) into its own migration and diffs the
            # schema against ours: a change here needs a changelog entry that
            # says so.
            # One row for the instance (game NULL) and one per game.
            models.UniqueConstraint(
                fields=("user", "game"),
                nulls_distinct=False,
                name="table_userprefs_one_per_scope",
            ),
            models.CheckConstraint(
                condition=Exact(
                    Func(
                        F("values"),
                        function="jsonb_typeof",
                        output_field=models.CharField(),
                    ),
                    "object",
                ),
                name="table_userprefs_values_object",
            ),
        ]

    def __str__(self):
        return f"{self.user} ({self.game or _('instance')})"


class SavedView(TimestampedModel):
    """A named view a user saved on a table, only for themselves: the world
    point in the middle of the screen and the zoom, like ``Table.start_view``.
    ``key`` is the client's id of the view; see ``taflor_server.saved_views``.
    """

    table = models.ForeignKey(
        Table,
        on_delete=models.CASCADE,
        related_name="saved_views",
        verbose_name=_("table"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_table_views",
        verbose_name=_("user"),
    )
    key = models.CharField(_("key"), max_length=32)
    name = models.CharField(_("name"), max_length=60)
    x = models.FloatField("x")
    y = models.FloatField("y")
    scale = models.FloatField(_("scale"))
    position = models.PositiveSmallIntegerField(_("position"), default=0)

    class Meta:
        ordering = ("position", "pk")
        verbose_name = _("saved view")
        verbose_name_plural = _("saved views")
        constraints = (
            models.UniqueConstraint(
                fields=("table", "user", "key"), name="table_savedview_unique_key"
            ),
        )

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "id": self.key,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "scale": self.scale,
        }


class Combat(TimestampedModel):
    """The running combat of a table: initiative order, round and active turn.

    ``started`` is false while initiative is still being collected; once the
    order is fixed the combatants are sorted (see ``taflor_server.combat``).
    """

    table = models.OneToOneField(
        Table, on_delete=models.CASCADE, related_name="combat", verbose_name=_("table")
    )
    round = models.PositiveIntegerField(_("round"), default=1)
    started = models.BooleanField(_("started"), default=False)
    active = models.ForeignKey(
        "Combatant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("active combatant"),
    )

    class Meta:
        verbose_name = _("combat")
        verbose_name_plural = _("combats")

    def __str__(self):
        return f"{self.table} ({self.round})"


class Combatant(TimestampedModel):
    """A token taking part in a combat; two tokens of one foe are two combatants."""

    combat = models.ForeignKey(
        Combat,
        on_delete=models.CASCADE,
        related_name="combatants",
        verbose_name=_("combat"),
    )
    token = models.ForeignKey(
        TableObject,
        on_delete=models.CASCADE,
        related_name="combatants",
        verbose_name=_("token"),
    )
    # None until rolled or entered.
    initiative = models.IntegerField(_("initiative"), null=True, blank=True)
    # Breaks initiative ties: quickness or dexterity, then a random part.
    tiebreak = models.IntegerField(_("tiebreak"), default=0)
    joined_round = models.PositiveIntegerField(_("joined in round"), default=1)

    class Meta:
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(
                fields=("combat", "token"), name="table_combatant_unique_token"
            ),
        )
        verbose_name = _("combatant")
        verbose_name_plural = _("combatants")

    def __str__(self):
        return str(self.token)


class TablePropQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


def localized(names, fallback=""):
    """The entry of ``names`` (``{language code: text}``) for the active
    language, else its base language, English, or any; ``fallback`` if empty."""
    if not isinstance(names, dict) or not names:
        return fallback
    language = translation.get_language() or ""
    for code in (language, language.split("-")[0], "en"):
        if names.get(code):
            return names[code]
    return next((text for text in names.values() if text), fallback)


class TableProp(TimestampedModel):
    """A 3D object of the table's library ("props"): editorial content, not the GM's.

    It is either a ``.glb`` model or one of the client's procedural meshes. A
    prop may give light (``light_color``); sizes are in metres. ``names`` is
    ``{language code: name}``. Which props a table offers is the host's to say.
    """

    SOURCE_OWN = "own"
    SOURCE_POLY_PIZZA = "polypizza"
    SOURCE_POLY_HAVEN = "polyhaven"
    SOURCE_SKETCHFAB = "sketchfab"
    SOURCE_DIRECT = "direct"
    SOURCE_CHOICES = (
        (SOURCE_OWN, _("own work")),
        (SOURCE_POLY_PIZZA, "Poly Pizza"),
        (SOURCE_POLY_HAVEN, "Poly Haven"),
        (SOURCE_SKETCHFAB, "Sketchfab"),
        (SOURCE_DIRECT, _("direct link")),
    )
    LICENSE_OWN = "own"
    LICENSE_CC0 = "cc0"
    LICENSE_CC_BY_3 = "cc-by-3.0"
    LICENSE_CC_BY_4 = "cc-by-4.0"
    LICENSE_CC_BY_SA_4 = "cc-by-sa-4.0"
    LICENSE_CHOICES = (
        (LICENSE_OWN, _("own work")),
        (LICENSE_CC0, "CC0"),
        (LICENSE_CC_BY_3, "CC-BY 3.0"),
        (LICENSE_CC_BY_4, "CC-BY 4.0"),
        (LICENSE_CC_BY_SA_4, "CC-BY-SA 4.0"),
    )
    LICENSE_URLS = {
        LICENSE_CC0: "https://creativecommons.org/publicdomain/zero/1.0/",
        LICENSE_CC_BY_3: "https://creativecommons.org/licenses/by/3.0/",
        LICENSE_CC_BY_4: "https://creativecommons.org/licenses/by/4.0/",
        LICENSE_CC_BY_SA_4: "https://creativecommons.org/licenses/by-sa/4.0/",
    }

    # The props-basic plugin's procedural meshes (its ``props``).
    PROCEDURAL_CANDLE = "props-basic:candle"
    PROCEDURAL_LAMP = "props-basic:lamp"
    PROCEDURAL_CHOICES = (
        (PROCEDURAL_CANDLE, _("candle")),
        (PROCEDURAL_LAMP, _("electric lamp")),
    )

    objects = TablePropQuerySet.as_manager()

    names = models.JSONField(
        _("names"),
        default=dict,
        blank=True,
        help_text=_('One name per language, like {"en": "Candle", "de": "Kerze"}.'),
    )
    identifier = models.SlugField(_("identifier"), max_length=60, unique=True)
    model_file = models.FileField(
        _("3D model (.glb)"),
        upload_to="table_props",
        max_length=256,
        blank=True,
        validators=[FileExtensionValidator(["glb"])],
    )
    procedural = models.CharField(
        _("procedural mesh"), max_length=20, choices=PROCEDURAL_CHOICES, blank=True
    )
    preview = models.ImageField(
        _("preview image"), upload_to="table_props/previews", max_length=256, blank=True
    )
    size = models.FloatField(
        _("size in metres"),
        default=0.3,
        help_text=_("The longest horizontal extent."),
        validators=[MinValueValidator(0.01), MaxValueValidator(100)],
    )
    light_color = models.CharField(
        _("light colour"),
        max_length=7,
        blank=True,
        help_text=_("Like #ffb35c; empty for a prop that gives no light."),
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
    )
    light_radius = models.FloatField(
        _("light radius in metres"),
        default=3.0,
        validators=[MinValueValidator(0.1), MaxValueValidator(100)],
    )
    light_intensity = models.FloatField(
        _("light intensity"),
        default=1.0,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    light_flicker = models.BooleanField(_("light flickers"), default=False)
    ordering = models.IntegerField(_("ordering"), default=0)
    is_active = models.BooleanField(_("is active"), default=True)
    # Credits, shown to everyone at the table ("3D props" in README.md).
    source = models.CharField(
        _("source"), max_length=20, choices=SOURCE_CHOICES, default=SOURCE_OWN
    )
    source_url = models.URLField(
        _("source link"),
        max_length=500,
        blank=True,
        db_index=True,
        help_text=_("The model's page; importing it again updates this prop."),
    )
    author = models.CharField(_("author"), max_length=120, blank=True)
    author_url = models.URLField(_("author link"), max_length=500, blank=True)
    license = models.CharField(
        _("license"), max_length=20, choices=LICENSE_CHOICES, default=LICENSE_OWN
    )

    class Meta:
        ordering = ("ordering", "identifier")
        verbose_name = _("table prop")
        verbose_name_plural = _("table props")
        constraints = [
            models.CheckConstraint(
                condition=(Q(model_file="") & ~Q(procedural=""))
                | (~Q(model_file="") & Q(procedural="")),
                name="table_prop_model_file_xor_procedural",
                violation_error_message=_(
                    "Give either a 3D model or a procedural mesh, not both."
                ),
            )
        ]

    def __str__(self):
        return self.name

    @property
    def name(self):
        """The name in the active language (``localized``)."""
        return localized(self.names, self.identifier)

    def clean(self):
        super().clean()
        if not isinstance(self.names, dict) or not all(
            isinstance(code, str) and isinstance(text, str)
            for code, text in self.names.items()
        ):
            raise ValidationError(
                {"names": _('Give the names as {"language code": "name"}.')}
            )
        if bool(self.model_file) == bool(self.procedural):
            raise ValidationError(
                _("Give either a 3D model or a procedural mesh, not both.")
            )
        # The meshes are the bundled plugins' (``props``, D16): the field's choices
        # stay as migration 0001 froze them, what a client can build decides.
        from taflor_server import locks

        if self.procedural and self.procedural not in locks.ids("props"):
            raise ValidationError(
                {"procedural": _("No bundled plugin builds this procedural mesh.")}
            )

    def as_dict(self):
        """The prop definition the table client renders ("3D props" in README.md)."""
        light = None
        if self.light_color:
            light = {
                "color": self.light_color,
                "radius": self.light_radius,
                "intensity": self.light_intensity,
                "flicker": self.light_flicker,
            }
        return {
            "identifier": self.identifier,
            "name": self.name,
            "model_url": None if self.procedural else self.model_file.url,
            "procedural": self.procedural or None,
            "preview_url": self.preview.url if self.preview else None,
            "size": self.size,
            "light": light,
            "credit": self.credit(),
        }

    @property
    def license_url(self):
        return self.LICENSE_URLS.get(self.license, "")

    def credit(self):
        """Who made the model and under which license; None for our own props."""
        if self.source == self.SOURCE_OWN and not self.author:
            return None
        return {
            "author": self.author,
            "author_url": self.author_url,
            "source": ""
            if self.source == self.SOURCE_OWN
            else self.get_source_display(),
            "source_url": self.source_url,
            "license": str(self.get_license_display()),
            "license_url": self.license_url,
        }


#: The plugin kinds of the manifest (``protocol/schemas/manifest/v2.json``).
PLUGIN_KINDS = ("content", "skin", "client", "system")
SHA256_RE = r"^[0-9a-f]{64}$"


class PluginRecord(models.Model):
    """One installed plugin version, ``plugin_id@version`` (SPEC §10.2).

    ``tier`` is computed from the contents (§10.4), never taken from the manifest. ``source``
    says where it came from, with its ``type`` from ``installs.policy.SOURCES``
    (``{"type": "github", "repo": …, "tag": …, "commit": …}``). ``verified``: the archive's
    ``sha256`` matched a catalogue or manifest value, else it was trusted on first use.
    ``manifest`` is the validated manifest, for the review and diff screens. ``game`` is set for
    a game-scoped install (§10.5), which is content or a skin only.

    One ``id@version`` per namespace: the instance (``game`` empty) or one game. Its files never
    change (§10.2 immutability), so a new upload of the same version is refused, not stored.

    Rows are written only by the install services (``taflor_server.installs.services``), never
    by the admin, which shows them read-only (§11.2).
    """

    plugin_id = models.CharField(
        _("plugin id"), max_length=32, validators=[RegexValidator(PLUGIN_ID_RE)]
    )
    version = models.CharField(_("version"), max_length=100)
    kind = models.CharField(
        _("kind"), max_length=16, choices=[(kind, kind) for kind in PLUGIN_KINDS]
    )
    tier = models.CharField(
        _("tier"), max_length=16, choices=[(tier, tier) for tier in TIERS]
    )
    source = models.JSONField(_("source"), default=dict)
    sha256 = models.CharField(_("SHA-256"), max_length=64, blank=True)
    verified = models.BooleanField(_("verified"), default=False)
    manifest = models.JSONField(_("manifest"), default=dict)
    game = models.ForeignKey(
        Game,
        verbose_name=_("game"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="plugin_records",
    )
    installed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("installed by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    installed_at = models.DateTimeField(_("installed at"), default=timezone.now)
    bundled = models.BooleanField(_("bundled"), default=False)

    class Meta:
        ordering = ("plugin_id", "installed_at", "pk")
        verbose_name = _("plugin record")
        verbose_name_plural = _("plugin records")
        # The instance role admin (SPEC §4.3, §11.1), for whoever isn't a superuser.
        permissions = [("manage_instance", _("Can manage the instance"))]
        constraints = [
            # One id@version per namespace: the instance's NULL game counts as one game.
            models.UniqueConstraint(
                fields=("plugin_id", "version", "game"),
                nulls_distinct=False,
                name="taflor_plugin_record_unique_version",
            ),
            models.CheckConstraint(
                condition=Q(plugin_id__regex=PLUGIN_ID_RE),
                name="taflor_plugin_record_id",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=PLUGIN_KINDS),
                name="taflor_plugin_record_kind",
            ),
            models.CheckConstraint(
                condition=Q(tier__in=TIERS), name="taflor_plugin_record_tier"
            ),
            # Every installed archive has its hash. A bundled plugin comes with the package.
            models.CheckConstraint(
                condition=Q(sha256__regex=SHA256_RE) | Q(bundled=True, sha256=""),
                name="taflor_plugin_record_sha256",
            ),
            # Game-scoped installs are content or a skin, never bundled (§10.5).
            models.CheckConstraint(
                condition=Q(game__isnull=True) | Q(tier__in=GM_TIERS, bundled=False),
                name="taflor_plugin_record_game_scope",
            ),
        ]

    def __str__(self):
        return f"{self.plugin_id}@{self.version}"


class RemovedPluginVersion(models.Model):
    """A plugin version that was installed once and is gone (SPEC §10.2 immutability): its
    ``sha256``, so the same ``id@version`` comes back only with the same bytes. A browser caches
    ``/plugins/<id>/<version>/`` as immutable, and the lock reads a version's files once per
    process, so other bytes under the same version would never reach them. The row also tells
    that the id was a plugin's: what it left in ``data.ext.<id>`` goes to players only while a
    plugin with the id is loaded, even if the host or an extension has the id too (§5.3). So
    rows are never pruned. One row per ``id@version`` and namespace, written by
    ``installs.services``."""

    plugin_id = models.CharField(
        _("plugin id"), max_length=32, validators=[RegexValidator(PLUGIN_ID_RE)]
    )
    version = models.CharField(_("version"), max_length=100)
    game = models.ForeignKey(
        Game,
        verbose_name=_("game"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    sha256 = models.CharField(_("SHA-256"), max_length=64)
    removed_at = models.DateTimeField(_("removed at"), default=timezone.now)

    class Meta:
        verbose_name = _("removed plugin version")
        verbose_name_plural = _("removed plugin versions")
        constraints = [
            models.UniqueConstraint(
                fields=("plugin_id", "version", "game"),
                nulls_distinct=False,
                name="taflor_removed_plugin_unique_version",
            ),
            models.CheckConstraint(
                condition=Q(sha256__regex=SHA256_RE),
                name="taflor_removed_plugin_sha256",
            ),
        ]

    def __str__(self):
        return f"{self.plugin_id}@{self.version}"


#: The states of a ``PluginInstallJob``, in the order a job goes through them.
INSTALL_JOB_STATUSES = (
    "queued",
    "running",
    "staged",
    "current",
    "failed",
    "committed",
    "discarded",
)


#: ``ExtensionRecord.status`` (SPEC §10.2).
EXTENSION_STATUSES = ("pending-restart", "active", "incompatible", "failed")


class CatalogueState(models.Model):
    """What the instance keeps of a catalogue it read (SPEC §10.12), one row per URL.

    ``statuses`` are the versions its last accepted index marks as yanked or blocked, so they
    apply between fetches and after a fetch that fails or is refused (``installs.catalogues``).
    For a signed official index ``generated`` is the newest one accepted, against an old index
    served again, and ``expires`` ends the use of its yanks. An unsigned index leaves
    ``expires`` empty. ``problem`` says why the last fetch failed or was refused, empty after one
    that worked.
    """

    url = models.URLField(_("URL"), max_length=500, unique=True)
    generated = models.DateTimeField(_("generated"), null=True, blank=True)
    expires = models.DateTimeField(_("expires"), null=True, blank=True)
    accepted_at = models.DateTimeField(_("accepted at"), null=True, blank=True)
    statuses = models.JSONField(_("statuses"), default=list, blank=True)
    problem = models.TextField(_("problem"), blank=True)
    problem_at = models.DateTimeField(_("problem at"), null=True, blank=True)

    class Meta:
        ordering = ("url",)
        verbose_name = _("catalogue state")
        verbose_name_plural = _("catalogue states")

    def __str__(self):
        return self.url


#: ``ExtensionRecord.origin``: installed with ``taflor extension install`` (or the management UI),
#: or named in ``[extensions]`` of ``taflor.toml``.
EXTENSION_ORIGINS = ("ui", "operator")


class ExtensionRecord(models.Model):
    """One server extension of the instance's ``extensions.lock`` or of ``[extensions] enabled``
    in ``taflor.toml`` (SPEC §9.5, §10.2), as the server last saw it.

    ``app_name`` is the module ``INSTALLED_APPS`` names, ``app_label`` its Django label once it
    loaded. ``ext_id`` and ``version`` are the descriptor's, else the package's. ``lock_hash``
    is the sha256 of its wheel. ``status`` is ``pending-restart`` from the install until the
    next start, then ``active``, ``incompatible`` or ``failed``, with ``detail`` saying why.

    Rows are written only by ``taflor_server.standalone.ext_install``: the lock is the truth,
    and a start brings the rows in line with it.
    """

    app_name = models.CharField(_("app"), max_length=200, unique=True)
    app_label = models.CharField(_("app label"), max_length=100, blank=True)
    ext_id = models.CharField(_("extension id"), max_length=100, blank=True)
    version = models.CharField(_("version"), max_length=100, blank=True)
    source = models.CharField(_("source"), max_length=500, blank=True)
    origin = models.CharField(
        _("origin"),
        max_length=16,
        choices=[(origin, origin) for origin in EXTENSION_ORIGINS],
    )
    lock_hash = models.CharField(_("SHA-256"), max_length=64, blank=True)
    status = models.CharField(
        _("status"),
        max_length=16,
        choices=[(status, status) for status in EXTENSION_STATUSES],
    )
    detail = models.TextField(_("detail"), blank=True)
    updated_at = models.DateTimeField(_("updated at"), default=timezone.now)

    class Meta:
        ordering = ("app_name",)
        verbose_name = _("extension record")
        verbose_name_plural = _("extension records")
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=EXTENSION_STATUSES),
                name="taflor_extension_record_status",
            ),
            models.CheckConstraint(
                condition=Q(origin__in=EXTENSION_ORIGINS),
                name="taflor_extension_record_origin",
            ),
        ]

    def __str__(self):
        return f"{self.app_name} ({self.status})"


class PluginInstallJob(models.Model):
    """One install from the management UI (SPEC §11.1): the fetch, validation and staging run
    in the background while the page polls this row, then the review shows ``review`` and the
    commit takes the staged plugin from ``staged``, never from the form. ``installs.jobs``
    writes it."""

    QUEUED = "queued"
    RUNNING = "running"
    STAGED = "staged"
    #: An update check found nothing newer.
    CURRENT = "current"
    FAILED = "failed"
    COMMITTED = "committed"
    DISCARDED = "discarded"
    STATUSES = INSTALL_JOB_STATUSES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(
        _("created at"), default=timezone.now, db_index=True
    )
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("actor"),
        on_delete=models.CASCADE,
        related_name="+",
    )
    game = models.ForeignKey(
        Game,
        verbose_name=_("game"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    status = models.CharField(
        _("status"),
        max_length=16,
        choices=[(status, status) for status in STATUSES],
        default=QUEUED,
    )
    #: The source as ``installs.services.install`` takes it, without an upload's bytes, or
    #: ``{"type": "update", "plugin": id}`` for an update check.
    source = models.JSONField(_("source"), default=dict)
    message = models.TextField(_("message"), blank=True)
    errors = models.JSONField(_("errors"), default=list, blank=True)
    #: The ``installs.services.Staged`` fields, with ``path`` as text and ``game`` as its id.
    staged = models.JSONField(_("staged"), null=True, blank=True)
    #: What ``installs.services.review`` returned.
    review = models.JSONField(_("review"), null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("plugin install job")
        verbose_name_plural = _("plugin install jobs")
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=INSTALL_JOB_STATUSES),
                name="taflor_install_job_status",
            ),
        ]

    def __str__(self):
        return f"{self.source.get('type', '?')} {self.status}"


#: The states of a ``GameImportJob``.
IMPORT_JOB_STATUSES = ("queued", "running", "done", "failed")


class GameImportJob(models.Model):
    """One game import from the management UI (SPEC §11.4): the uploaded archive waits in
    ``path`` (in the data directory) while the import runs in the background and the page polls
    this row. ``transfer.jobs`` writes it and removes the archive when the job ends."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    STATUSES = IMPORT_JOB_STATUSES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(
        _("created at"), default=timezone.now, db_index=True
    )
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("actor"),
        on_delete=models.CASCADE,
        related_name="+",
    )
    status = models.CharField(
        _("status"),
        max_length=16,
        choices=[(status, status) for status in STATUSES],
        default=QUEUED,
    )
    #: The uploaded archive's file name, as the user's browser sent it.
    file_name = models.CharField(_("file name"), max_length=255, blank=True)
    #: Where the uploaded archive waits, until the job ends.
    path = models.CharField(_("path"), max_length=1024, blank=True)
    game = models.ForeignKey(
        Game,
        verbose_name=_("game"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    message = models.TextField(_("message"), blank=True)
    errors = models.JSONField(_("errors"), default=list, blank=True)
    #: What ``transfer.importer.Report.as_dict`` says.
    report = models.JSONField(_("report"), null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("game import job")
        verbose_name_plural = _("game import jobs")
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=IMPORT_JOB_STATUSES),
                name="taflor_import_job_status",
            ),
            # One running import per user (``transfer.jobs.start``).
            models.UniqueConstraint(
                fields=["actor"],
                condition=models.Q(status__in=("queued", "running")),
                name="taflor_import_job_one_running",
            ),
        ]

    def __str__(self):
        return f"{self.file_name} {self.status}"


class AuditEntry(models.Model):
    """One change the management UI or the CLI made, or a login (SPEC §11.1): who, when, what,
    which hash.

    ``action`` is a dotted word such as ``plugin.install`` (``installs.audit.ACTIONS``).
    ``target`` names what changed (``lantern@1.2.0``, a setting's key, a user). ``game`` is the
    game it concerns, for the GM's audit log. ``actor_name`` keeps the name when the account is
    deleted later. Write rows with ``installs.audit.record``.
    """

    at = models.DateTimeField(_("at"), default=timezone.now, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("actor"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    actor_name = models.CharField(_("actor name"), max_length=150, blank=True)
    action = models.CharField(_("action"), max_length=64)
    target = models.CharField(_("target"), max_length=200, blank=True)
    game = models.ForeignKey(
        Game,
        verbose_name=_("game"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    detail = models.JSONField(_("detail"), default=dict, blank=True)
    sha256 = models.CharField(_("SHA-256"), max_length=64, blank=True)

    class Meta:
        ordering = ("-at", "-pk")
        verbose_name = _("audit entry")
        verbose_name_plural = _("audit entries")
        indexes = [models.Index(fields=("game", "-at"), name="taflor_audit_game_at")]
        constraints = [
            models.CheckConstraint(
                condition=Q(action__regex=AUDIT_ACTION_RE),
                name="taflor_audit_action_dotted",
            ),
            models.CheckConstraint(
                condition=Q(sha256="") | Q(sha256__regex=SHA256_RE),
                name="taflor_audit_sha256",
            ),
        ]

    def __str__(self):
        return f"{self.action} {self.target}".strip()


# ------------------------------------------------------------- the document store


def document_image_path(instance, filename):
    """Where a document's picture lies (§5.6): ``docs/<game>/<random>.<ext>``. The
    caller names the file with ``uuid4().hex``."""
    return posixpath.join("docs", str(instance.game_id), filename)


class Document(TimestampedModel):
    """A record of a system that exists only as JavaScript plus data (SPEC §5.5): an actor, an
    item, a journal entry or a plugin's state. ``taflor_server.documents`` reads and writes
    them, never the views or a host directly.

    ``system`` is the id of the plugin whose manifest declares the schema of ``type`` and
    ``subtype`` (``types``). ``schema_version`` is the version of that schema the data was
    last validated with. ``parent`` embeds a document in a top-level one (an actor's items),
    and an embedded document has the access of its parent. ``size`` is the encoded size of
    ``name`` and ``data`` in bytes, which the quotas add up. ``revision`` counts the writes.
    """

    NONE = 0
    LIMITED = 1
    OBSERVER = 2
    OWNER = 3
    LEVELS = (NONE, LIMITED, OBSERVER, OWNER)
    LEVEL_CHOICES = [
        (NONE, _("none")),
        (LIMITED, _("limited")),
        (OBSERVER, _("observer")),
        (OWNER, _("owner")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    game = models.ForeignKey(
        Game, verbose_name=_("game"), on_delete=models.CASCADE, related_name="+"
    )
    system = models.CharField(
        _("system"), max_length=32, validators=[RegexValidator(PLUGIN_ID_RE)]
    )
    type = models.SlugField(_("type"), max_length=64)
    subtype = models.SlugField(_("subtype"), max_length=64, blank=True)
    schema_version = models.PositiveIntegerField(_("schema version"))
    name = models.CharField(_("name"), max_length=200)
    data = models.JSONField(_("data"), default=dict)
    image = models.FileField(
        _("picture"), upload_to=document_image_path, max_length=256, blank=True
    )
    parent = models.ForeignKey(
        "self",
        verbose_name=_("parent"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("owner"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    default_access = models.PositiveSmallIntegerField(
        _("default access"), choices=LEVEL_CHOICES, default=NONE
    )
    revision = models.PositiveIntegerField(_("revision"), default=1)
    size = models.PositiveIntegerField(_("size"), default=0)

    class Meta:
        verbose_name = _("document")
        verbose_name_plural = _("documents")
        indexes = [
            models.Index(
                fields=("game", "system", "type", "subtype"),
                name="taflor_doc_game_type",
            ),
            models.Index(fields=("game", "owner"), name="taflor_doc_game_owner"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(default_access__lte=3), name="taflor_doc_default_access"
            ),
        ]

    def __str__(self):
        return self.name


class DocumentAccess(models.Model):
    """A user's level on a top-level document (§5.5), which the game master sets. A user's
    level is the highest of this row's, the document's ``default_access`` and the owner's."""

    document = models.ForeignKey(
        Document,
        verbose_name=_("document"),
        on_delete=models.CASCADE,
        related_name="access",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("user"),
        on_delete=models.CASCADE,
        related_name="+",
    )
    level = models.PositiveSmallIntegerField(_("level"), choices=Document.LEVEL_CHOICES)

    class Meta:
        verbose_name = _("document access")
        verbose_name_plural = _("document access")
        constraints = [
            models.UniqueConstraint(
                fields=("document", "user"), name="taflor_doc_access_once"
            ),
            models.CheckConstraint(
                condition=Q(level__gte=1, level__lte=3), name="taflor_doc_access_level"
            ),
        ]


class DocumentMigration(models.Model):
    """One run of a plugin's migration steps over a game's documents (§5.5): from which
    version of the plugin (``system``, the documents' field) to which, how many documents it
    changed, and when."""

    game = models.ForeignKey(
        Game, verbose_name=_("game"), on_delete=models.CASCADE, related_name="+"
    )
    system = models.CharField(
        _("system"), max_length=32, validators=[RegexValidator(PLUGIN_ID_RE)]
    )
    from_version = models.CharField(_("from version"), max_length=64)
    to_version = models.CharField(_("to version"), max_length=64)
    documents = models.PositiveIntegerField(_("documents"), default=0)
    ran_at = models.DateTimeField(_("ran at"), default=timezone.now)

    class Meta:
        ordering = ("-ran_at", "-pk")
        verbose_name = _("document migration")
        verbose_name_plural = _("document migrations")
        indexes = [
            models.Index(fields=("game", "system"), name="taflor_doc_migration_game"),
        ]


class RollRecord(models.Model):
    """A roll of a game, kept by the core's roll log (SPEC §5.1, §8.5,
    ``rolls.RecordLog``) for hosts that keep no log of their own.

    ``entry`` is the roll's log entry as the core hands it to
    ``RollLog.record``, ``roll_id`` and ``at`` (server time, ms) are its own
    copied out. The rows go with their game, and a deleted user or table
    leaves them without one. A host that overrides ``TableHost.roll_log``
    writes none here."""

    game = models.ForeignKey(
        Game, verbose_name=_("game"), on_delete=models.CASCADE, related_name="+"
    )
    table = models.ForeignKey(
        Table,
        verbose_name=_("table"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("user"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    actor = models.JSONField(_("actor"), null=True, blank=True)
    roll_id = models.CharField(_("roll id"), max_length=64, blank=True)
    at = models.BigIntegerField(_("at"), null=True, blank=True)
    entry = models.JSONField(_("entry"))
    visibility = models.CharField(_("visibility"), max_length=16, default="all")
    created_at = models.DateTimeField(_("created at"), default=timezone.now)

    class Meta:
        ordering = ("-pk",)
        verbose_name = _("roll")
        verbose_name_plural = _("rolls")
        indexes = [models.Index(fields=("game", "-id"), name="taflor_roll_game_id")]

    def __str__(self):
        return self.entry.get("roll_string", "") if isinstance(self.entry, dict) else ""

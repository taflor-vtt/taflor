"""``StandInHost``: a game platform's host, for the core's host-specific tests.

It does what a real preconfigured host (SPEC §12.1, e.g. PhaseSix) does, on the stand-in's
own models (``models.py``):

- Roles (§4.3): a campaign's GM is the table's GM, players of its player characters are
  players, anyone may watch a public campaign. A master plot's editors and staff are its GMs;
  it has no players.
- Capabilities: master tables drop ``players``, ``combat`` and ``view-pull`` (§12.2) and keep
  no roll log; campaign tables add ``rolls``.
- Token sources (``StandInTokens``): picker kinds ``character``, ``npc``, ``pet``, ``vehicle``,
  ``plot_foe``, ``world_foe``; the references carry the models' kinds (``character``,
  ``pet``, ``vehicle``, ``foe``; §8.4, OQ-1). Filters (role, tier), vehicle footprints,
  mirrored keys (health, status effects, civic standing), write-back of pet health, private
  portraits and data-key policies.
- ``extend_object``: a table object kept as a plot item carries ``plot_item`` for the GM, a
  foe token its role and tier; both under ``meta.standin`` (the host's id).
- Libraries (§8.6): ``AdventureLibrary`` (the plots' handouts, locations and scene foes; keep
  a table image as a handout or location) and ``WorldLibrary`` (wiki pages).
- ``CampaignRollLog`` over ``Roll``; ``SheetProvider`` URLs per reference.
- ``table_created`` lays out a campaign table's welcome note. ``clone_plot_tables`` copies a
  master plot's tables into a campaign with ``api.clone_table`` and a remap of the sources.
"""

import re

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils.translation import pgettext

from taflor_server import api
from taflor_server.host import (
    DEFAULT_CAPABILITIES,
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DataKeyPolicy,
    DefaultHost,
    InitiativeSpec,
    Member,
    SourceBadge,
    SourceEntry,
    SourceFilter,
    SourceKind,
    SourceRecord,
    SourceRef,
)
from taflor_server.testing.standin.models import (
    Character,
    Foe,
    Handout,
    Location,
    Pet,
    Plot,
    Roll,
    SceneFoe,
    ScopeLink,
    TokenLink,
    Vehicle,
    WikiPage,
)

HOST_ID = "standin"
PROVIDER_ID = "standin"

#: What master tables leave out (§12.2).
MASTER_DROPS = frozenset({"players", "combat", "view-pull"})

POLICIES = (
    DataKeyPolicy("token", "health", writable_by="controller"),
    DataKeyPolicy(
        "token",
        "protection_used",
        writable_by="server",
        visible_to="gm",
        when={"source.kind": "foe"},
    ),
    DataKeyPolicy(
        "token", "status_effects", writable_by="server", hidden_by="hide_status"
    ),
    DataKeyPolicy("token", "hide_status", writable_by="gm", visible_to="gm"),
    DataKeyPolicy("token", "civic", writable_by="server", hidden_by="hide_civic"),
    DataKeyPolicy("token", "hide_civic", writable_by="gm", visible_to="gm"),
)

ROLE_FILTER = SourceFilter(
    "role", "Role", tuple((key, label) for key, label in Foe.ROLES)
)
#: The tiers a foe's badge draws as a meter (the stand-in's foes go up to 3, PhaseSix's to 4).
FOE_TIERS = 4
TIER_FILTER = SourceFilter("tier", "Tier", (("1", "1"), ("2", "2"), ("3", "3")))

#: The picker's kinds: ``(id, label, group, filters, the references' kind)``.
PICKER_KINDS = (
    ("character", "Player characters", "people", (), "character"),
    ("npc", "NPCs", "people", (), "character"),
    ("pet", "Pets", "people", (), "pet"),
    ("vehicle", "Vehicles", "things", (), "vehicle"),
    ("plot_foe", "Plot foes", "foes", (ROLE_FILTER, TIER_FILTER), "foe"),
    ("world_foe", "World foes", "foes", (ROLE_FILTER, TIER_FILTER), "foe"),
)
REF_KINDS = ("character", "pet", "vehicle", "foe")
MODELS = {"character": Character, "pet": Pet, "vehicle": Vehicle, "foe": Foe}


def ref_of(record):
    """The ``SourceRef`` of a stand-in record."""
    kind = next(kind for kind, model in MODELS.items() if isinstance(record, model))
    return SourceRef(PROVIDER_ID, kind, str(record.pk))


def roll(dice, bonus):
    """A standard roll expression: ``1d6``, ``1d6+2``, ``1d6-1``."""
    return f"{dice}{bonus:+d}" if bonus else dice


def number(text):
    """``text`` as a whole number of at most nine ASCII digits, else None.
    ``str.isdigit`` takes "²" and other digits ``int`` refuses, and a longer
    number overflows the database's integer columns."""
    text = str(text if text is not None else "")
    return int(text) if re.fullmatch(r"[0-9]{1,9}", text) else None


def health(value, maximum):
    return {"value": value, "max": maximum}


# -- scope -------------------------------------------------------------------


class Scope:
    """What a table's game belongs to: a campaign or a master plot."""

    def __init__(self, link):
        self.campaign = link.campaign if link else None
        self.plot = link.plot if link else None

    @classmethod
    def of(cls, table):
        link = ScopeLink.objects.select_related("campaign", "plot").filter(
            game_id=table.game_id
        )
        return cls(link.first())

    @property
    def exists(self):
        return self.campaign is not None or self.plot is not None

    @property
    def is_master(self):
        return self.plot is not None and self.plot.is_master

    @property
    def world_id(self):
        if self.campaign is not None:
            return self.campaign.world_id
        return self.plot.world_id if self.plot is not None else None

    def plots(self):
        if self.campaign is not None:
            return Plot.objects.filter(campaign=self.campaign)
        if self.plot is not None:
            return Plot.objects.filter(pk=self.plot.pk)
        return Plot.objects.none()

    def characters(self):
        if self.campaign is not None:
            return Character.objects.filter(
                Q(campaign=self.campaign) | Q(plot__campaign=self.campaign)
            )
        if self.plot is not None:
            return Character.objects.filter(plot=self.plot)
        return Character.objects.none()

    def foes(self, where=None):
        plot_foes = Q(plot__in=self.plots())
        world_foes = Q(world_id=self.world_id) if self.world_id else Q(pk__in=[])
        query = {"plot": plot_foes, "world": world_foes}.get(
            where, plot_foes | world_foes
        )
        return Foe.objects.filter(query)

    def gm_ids(self):
        if self.campaign is not None:
            return [self.campaign.gm_id]
        if self.plot is not None:
            return sorted(self.plot.editors.values_list("pk", flat=True))
        return []

    def player_ids(self):
        if self.campaign is None:
            return []
        return sorted(
            set(
                Character.objects.filter(
                    campaign=self.campaign, player__isnull=False
                ).values_list("player_id", flat=True)
            )
            - {self.campaign.gm_id}
        )


# -- token sources -------------------------------------------------------------


class StandInTokens:
    """The platform's characters, pets, vehicles and foes as token sources."""

    id = PROVIDER_ID

    def kinds(self, table):
        scope = Scope.of(table)
        return [
            SourceKind(kind, label, group=group, filters=filters)
            for kind, label, group, filters, _ref_kind in PICKER_KINDS
            if not (scope.is_master and kind in ("character", "pet", "vehicle"))
        ]

    def _listed(self, scope, kind):
        characters = scope.characters()
        if kind == "character":
            return characters.filter(player__isnull=False)
        if kind == "npc":
            return characters.filter(player__isnull=True)
        if kind == "pet":
            return Pet.objects.filter(owner__in=characters.filter(player__isnull=False))
        if kind == "vehicle":
            return Vehicle.objects.filter(
                owner__in=characters.filter(player__isnull=False)
            )
        if kind == "plot_foe":
            return scope.foes("plot")
        if kind == "world_foe":
            return scope.foes("world")
        return None

    def list(self, table, user, query, kind, filters):
        scope = Scope.of(table)
        entries = []
        for picker_kind, *_rest in PICKER_KINDS:
            if kind is not None and kind != picker_kind:
                continue
            records = self._listed(scope, picker_kind)
            if records is None:
                continue
            if query:
                records = records.filter(name__icontains=query)
            if picker_kind.endswith("_foe"):
                if filters.get("role"):
                    records = records.filter(role=filters["role"])
                tier = number(filters.get("tier"))
                if tier is not None:
                    records = records.filter(tier=tier)
            for record in records.order_by("name", "pk")[:200]:
                entries.append(
                    SourceEntry(
                        ref=ref_of(record),
                        name=record.name,
                        image_url=record.token_image or None,
                        group=picker_kind,
                        **self._line(record),
                    )
                )
        return entries

    @staticmethod
    def _line(record):
        """What the picker's line shows besides the name: a foe's role and
        tier as badges (the tier as a meter of ``FOE_TIERS`` bars) and its
        health, a pet's or vehicle's owner."""
        if isinstance(record, Foe):
            tier = min(max(record.tier, 0), FOE_TIERS)
            return {
                "badges": (
                    SourceBadge(record.get_role_display()),
                    SourceBadge(
                        pgettext("stand-in foe", "Tier {tier}").format(tier=tier),
                        title=pgettext("stand-in foe", "Tier {tier} of {max}").format(
                            tier=tier, max=FOE_TIERS
                        ),
                        meter=(tier, FOE_TIERS),
                    ),
                ),
                "health": (record.health, record.health),
            }
        if isinstance(record, (Pet, Vehicle)):
            return {"detail": record.owner.name}
        return {}

    def _get(self, table, ref, scope=None):
        """The record of ``ref`` in ``table``'s scope; LookupError without."""
        if ref.provider != self.id or ref.kind not in MODELS or number(ref.id) is None:
            raise LookupError(ref)
        scope = scope or Scope.of(table)
        characters = scope.characters()
        records = {
            "character": characters,
            "pet": Pet.objects.filter(owner__in=characters),
            "vehicle": Vehicle.objects.filter(owner__in=characters),
            "foe": scope.foes(),
        }[ref.kind]
        record = records.filter(pk=int(ref.id)).first()
        if record is None:
            raise LookupError(ref)
        return record

    def resolve(self, table, ref):
        record = self._get(table, ref)
        owner = None
        fields = {}
        if isinstance(record, Character):
            owner = record.player_id
            data = {
                "health": health(record.health, record.max_health),
                "status_effects": list(record.status_effects),
            }
            if record.civic is not None:
                data["civic"] = record.civic
            fields = {
                "data": data,
                "mirrored_keys": tuple(data),
                "initiative": InitiativeSpec(
                    roll("1d6", record.initiative_bonus),
                    (record.agility, record.luck),
                ),
            }
        elif isinstance(record, Pet):
            # Pets and vehicles belong to the player but explore nothing for
            # them: only characters reveal fog.
            owner = record.owner.player_id
            fields = {
                "data": {"health": health(record.health, record.max_health)},
                "mirrored_keys": ("health",),
                "reveals_fog": False,
            }
        elif isinstance(record, Vehicle):
            owner = record.owner.player_id
            fields = {
                "footprint": (record.width, record.length),
                "reveals_fog": False,
            }
        else:
            fields = {
                "data": {"health": health(record.health, record.health)},
                "initiative": InitiativeSpec(
                    roll("1d6", record.dexterity), (record.dexterity,)
                ),
            }
        return SourceRecord(
            ref=ref,
            name=record.name,
            image_url=record.token_image or None,
            owner_user_ids=(owner,) if owner else (),
            frame_user_id=owner,
            **fields,
        )

    def image(self, table, ref, user, size):
        scope = Scope.of(table)
        try:
            record = self._get(table, ref, scope)
        except LookupError:
            return None
        if isinstance(record, Character) and record.portrait:
            user_id = getattr(user, "pk", None)
            if (
                not record.private_portrait
                or user_id == record.player_id
                or user_id in scope.gm_ids()
            ):
                return record.portrait
            return None
        return record.token_image or None

    def apply_token_patch(self, token, patch):
        """A pet's health goes back to the pet (and from there to all its
        tokens); the other mirrored keys are the records' alone."""
        data = patch.get("data")
        ref = token.source_ref
        if not isinstance(data, dict) or ref is None or ref.provider != self.id:
            return patch
        mirrored = {
            "character": ("health", "status_effects", "civic"),
            "pet": ("health",),
        }
        kept = {k: v for k, v in data.items() if k not in mirrored.get(ref.kind, ())}
        value = data.get("health")
        if ref.kind == "pet" and isinstance(value, dict):
            pet = Pet.objects.select_for_update().filter(pk=number(ref.id)).first()
            current = value.get("value")
            if (
                pet is not None
                and isinstance(current, int)
                and not isinstance(current, bool)
            ):
                pet.health = max(0, min(current, pet.max_health))
                pet.save(update_fields=["health"])
                kept["health"] = health(pet.health, pet.max_health)
        return {**patch, "data": kept}

    def policies(self):
        return list(POLICIES)


# -- libraries -------------------------------------------------------------------

#: How many entries a browse lists at most.
MAX_ENTRIES = 50
#: How tall a note of a page's text gets at most, and per line.
NOTE_WIDTH = 320
NOTE_LINE = 22
NOTE_MAX_HEIGHT = 480
WIKI_LINK = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]")


def note_spec(name, text):
    lines = max(3, len(text) // 40 + text.count("\n") + 2)
    return {
        "kind": "note",
        "name": name[:120],
        "width": NOTE_WIDTH,
        "height": min(NOTE_MAX_HEIGHT, lines * NOTE_LINE),
        "data": {"text": text},
    }


def image_spec(kind, name, field):
    with field.open("rb") as handle:
        content = handle.read()
    return {
        "kind": kind,
        "name": name[:120],
        "file": content,
        "content_type": _content_type(field.name),
    }


def _content_type(name):
    extension = name.rsplit(".", 1)[-1].lower()
    return {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}.get(
        extension, f"image/{extension}"
    )


class AdventureLibrary:
    """The plots of the table's scope: their handouts and locations (images
    with their text) and their scene foes. A scene foe's entry offers its
    ``count``: ``add`` gives one token, and the core places as many as the
    GM asks (the scene's count unless they change it), numbered.

    Entry ids: ``handout:<pk>``, ``location:<pk>``, ``foe:<scene foe pk>``;
    ``path`` is a plot's pk (all of the scope's plots without one)."""

    id = "adventure"
    label = "Adventure"
    KEEP_KINDS = ("handout", "location")
    # Pictures only: what ``keep_as`` takes (§8.6).
    keep_kinds = [
        {"kind": "handout", "label": "Handout", "objects": ["image"]},
        {"kind": "location", "label": "Location", "objects": ["image"]},
    ]

    def _plots(self, table, path):
        plots = Scope.of(table).plots()
        if path:
            pk = number(path)
            plots = plots.filter(pk=pk) if pk is not None else plots.none()
        return plots

    def browse(self, table, user, query, path):
        plots = self._plots(table, path)
        entries = []
        for model, kind, label in (
            (Handout, "handout", pgettext("stand-in library", "Handout")),
            (Location, "location", pgettext("stand-in library", "Location")),
        ):
            items = model.objects.filter(plot__in=plots).order_by("pk")
            if query:
                items = items.filter(name__icontains=query)
            for item in items:
                entries.append(
                    {
                        "id": f"{kind}:{item.pk}",
                        "name": item.name,
                        "kind": kind,
                        "label": label,
                        "icon": kind,
                        "image_url": item.image.url if item.image else None,
                        "path": str(item.plot_id),
                    }
                )
        scene_foes = (
            SceneFoe.objects.filter(plot__in=plots).select_related("foe").order_by("pk")
        )
        if query:
            scene_foes = scene_foes.filter(foe__name__icontains=query)
        for scene_foe in scene_foes:
            entries.append(
                {
                    "id": f"foe:{scene_foe.pk}",
                    "name": scene_foe.foe.name,
                    "kind": "foe",
                    "label": pgettext("stand-in library", "Scene foe"),
                    "icon": "foe",
                    "count": scene_foe.count,
                    "image_url": scene_foe.foe.token_image or None,
                    "path": str(scene_foe.plot_id),
                }
            )
        return entries[:MAX_ENTRIES]

    def add(self, table, user, entry_id, at):
        kind, _sep, pk = str(entry_id).partition(":")
        if number(pk) is None:
            raise LookupError(entry_id)
        plots = self._plots(table, None)
        if kind in ("handout", "location"):
            model = Handout if kind == "handout" else Location
            item = model.objects.filter(plot__in=plots, pk=int(pk)).first()
            if item is None:
                raise LookupError(entry_id)
            specs = []
            if item.image:
                specs.append(image_spec("image", item.name, item.image))
            text = getattr(item, "text", "")
            if text:
                specs.append(note_spec(item.name, text))
            return specs
        if kind == "foe":
            scene_foe = (
                SceneFoe.objects.filter(plot__in=plots, pk=int(pk))
                .select_related("foe")
                .first()
            )
            if scene_foe is None:
                raise LookupError(entry_id)
            return [{"kind": "token", "source": ref_of(scene_foe.foe).as_dict()}]
        raise LookupError(entry_id)

    def keep_as(self, table, user, obj, kind, name):
        """Keep an image of the table as a handout or location of the plot
        of the table's scope (the master plot, or the campaign's newest).

        An unknown ``kind`` keeps nothing (None). Refuses (``api.KeepRefused``)
        what isn't an image with a file, a table without a plot and a file it
        can't read; ``api.AlreadyKept`` with the item (and its picture's
        ``url``) for an image kept before."""
        if kind not in self.KEEP_KINDS:
            return None
        if obj.kind != api.KIND_IMAGE or not obj.file:
            raise api.KeepRefused("Only pictures can be kept as a handout or location.")
        plot = self._plots(table, None).order_by("-pk").first()
        if plot is None:
            raise api.KeepRefused("This table belongs to no plot.")
        with api.remove_files_on_error(), transaction.atomic():
            # The table's lock, so a second keep (a double click) waits and
            # then finds the first one's link.
            api.table_lock(table)
            link = TokenLink.objects.filter(table_object=obj).first()
            if link is not None:
                item = link.item
                kept = describe(item)
                if item.image:
                    kept["url"] = item.image.url
                raise api.AlreadyKept(kept)
            model = Handout if kind == "handout" else Location
            item = model(plot=plot, name=(name or obj.name or kind)[:120])
            try:
                with obj.file.open("rb") as handle:
                    content = ContentFile(handle.read())
            except OSError:
                raise api.KeepRefused("The picture could not be read.") from None
            api.save_file(
                item.image, obj.file.name.rsplit("/", 1)[-1], content, save=False
            )
            item.save()
            TokenLink.objects.create(table_object=obj, **{kind: item})
        return describe(item)

    def kept(self, table, object_ids):
        """The plot items the table's objects were kept as, with their
        pictures as ``url``, as ``api.AlreadyKept`` gives them."""
        links = TokenLink.objects.filter(
            table_object__table=table, table_object_id__in=object_ids
        ).select_related("handout", "location")
        kept = {}
        for link in links:
            item = link.item
            kept[str(link.table_object_id)] = {
                **describe(item),
                **({"url": item.image.url} if item.image else {}),
            }
        return kept


def describe(item):
    """A plot item as ``meta.standin.plot_item`` and ``keep_as`` give it."""
    kind = "handout" if isinstance(item, Handout) else "location"
    return {"kind": kind, "id": item.pk, "name": item.name, "plot_id": item.plot_id}


class WorldLibrary:
    """The active wiki pages of the table's world: a page offers its picture
    (entry ``image:<pk>``) and its text as a note (``text:<pk>``; wiki links
    become their labels)."""

    id = "world"
    label = "World"

    def _pages(self, table):
        world_id = Scope.of(table).world_id
        if world_id is None:
            return WikiPage.objects.none()
        return WikiPage.objects.filter(world_id=world_id, is_active=True)

    def browse(self, table, user, query, path):
        pages = self._pages(table).order_by("title", "pk")
        if query:
            pages = pages.filter(title__icontains=query)
        entries = []
        for page in pages:
            if page.image:
                entries.append(
                    {
                        "id": f"image:{page.pk}",
                        "name": page.title,
                        "kind": "image",
                        "label": pgettext("stand-in library", "Wiki picture"),
                        "icon": "image",
                        "image_url": page.image.url,
                    }
                )
            if page.text:
                entries.append(
                    {
                        "id": f"text:{page.pk}",
                        "name": page.title,
                        "kind": "text",
                        "label": pgettext("stand-in library", "Wiki page"),
                        "icon": "text",
                    }
                )
        return entries[:MAX_ENTRIES]

    def add(self, table, user, entry_id, at):
        what, _sep, pk = str(entry_id).partition(":")
        pk = number(pk)
        page = self._pages(table).filter(pk=pk).first() if pk is not None else None
        if page is None:
            raise LookupError(entry_id)
        if what == "image" and page.image:
            return [image_spec("image", page.title, page.image)]
        if what == "text" and page.text:
            return [note_spec(page.title, WIKI_LINK.sub(r"\1", page.text))]
        raise LookupError(entry_id)

    def keep_as(self, table, user, obj, kind, name):
        return None


# -- sheets and rolls ------------------------------------------------------------


class StandInSheets:
    """Sheet pages per reference (§7.14): the GM's for every source of the
    scope, a player's for their own character, pets and vehicles."""

    def sheet_url(self, table, user, ref):
        tokens = StandInTokens()
        scope = Scope.of(table)
        try:
            record = tokens._get(table, ref, scope)
        except LookupError:
            return None
        user_id = getattr(user, "pk", None)
        owner = (
            record if isinstance(record, Character) else getattr(record, "owner", None)
        )
        if user_id not in scope.gm_ids() and (
            owner is None or user_id is None or owner.player_id != user_id
        ):
            return None
        return f"/standin/sheets/{ref.kind}/{ref.id}/"

    def allowed_origins(self, table):
        return []


class CampaignRollLog:
    """The campaign's rolls (``Roll``): the GM reads all, players their own
    and everyone's open rolls."""

    def __init__(self, campaign):
        self.campaign = campaign

    def record(self, game, table, user, actor, result, visibility, entry):
        return Roll.objects.create(
            campaign=self.campaign,
            user=user if getattr(user, "is_authenticated", False) else None,
            actor=actor.as_dict() if actor is not None else None,
            expression=result.expression,
            total=result.total,
            result={
                "dice": [[face.sides, face.value] for face in result.dice],
                "classes": list(result.classes),
            },
            entry=entry,
            visibility=visibility,
        )

    def history(self, game, user, cursor, limit):
        rolls = Roll.objects.filter(campaign=self.campaign)
        if getattr(user, "pk", None) != self.campaign.gm_id:
            rolls = rolls.filter(
                Q(visibility="all") | Q(user_id=getattr(user, "pk", None))
            )
        start = number(cursor) or 0
        page = list(rolls[start : start + limit + 1])
        return {
            "records": [roll.entry or _entry_of(roll) for roll in page[:limit]],
            "cursor": str(start + limit) if len(page) > limit else None,
        }


def _entry_of(roll):
    """The log entry of a roll stored before ``Roll.entry``: what its columns
    still tell (no label, no explosions). Whether its token was hidden from
    the players is unknown, so it names no roller and no actor (SPEC §8.5)."""
    return {
        "roll_id": f"standin-{roll.pk}",
        "at": int(roll.created_at.timestamp() * 1000),
        "roller": None,
        "actor": None,
        "color_user_id": roll.user_id,
        "by_user_id": roll.user_id,
        "header": "",
        "description": "",
        "roll_string": roll.expression,
        "modifier": 0,
        "total": roll.total,
        "classes": list(roll.result.get("classes", [])),
        "dice": [
            {"value": value, "sides": sides, "exploded": False}
            for sides, value in roll.result.get("dice", [])
        ],
    }


# -- the host ----------------------------------------------------------------------


class StandInHost(DefaultHost):
    id = HOST_ID

    def role_for(self, table, user):
        scope = Scope.of(table)
        authenticated = user is not None and user.is_authenticated
        if scope.plot is not None:
            if authenticated and (user.is_staff or user.pk in scope.gm_ids()):
                return ROLE_GM
            return ROLE_DENIED
        if scope.campaign is None:
            return ROLE_DENIED
        if authenticated:
            if user.pk == scope.campaign.gm_id:
                return ROLE_GM
            if user.pk in scope.player_ids():
                return ROLE_PLAYER
        return ROLE_VIEWER if scope.campaign.public else ROLE_DENIED

    def gm_user_ids(self, table):
        return Scope.of(table).gm_ids()

    def members(self, table):
        from django.contrib.auth import get_user_model

        scope = Scope.of(table)
        roles = {user_id: ROLE_GM for user_id in scope.gm_ids()}
        for user_id in scope.player_ids():
            roles.setdefault(user_id, ROLE_PLAYER)
        users = get_user_model().objects.filter(pk__in=roles).order_by("pk")
        return [Member(user.pk, user.get_username(), roles[user.pk]) for user in users]

    def table_capabilities(self, table):
        scope = Scope.of(table)
        if scope.is_master:
            return set(DEFAULT_CAPABILITIES) - MASTER_DROPS
        return set(DEFAULT_CAPABILITIES) | {"rolls"}

    def extend_object(self, obj, for_gm):
        meta = {}
        if for_gm:
            link = (
                TokenLink.objects.filter(table_object_id=obj.pk)
                .select_related("handout", "location")
                .first()
            )
            if link is not None:
                meta["plot_item"] = describe(link.item)
        ref = api.source_of(obj) if obj.kind == api.KIND_TOKEN else None
        if ref is not None and ref.provider == PROVIDER_ID and ref.kind == "foe":
            foe = (
                Foe.objects.filter(pk=number(ref.id)).first()
                if number(ref.id) is not None
                else None
            )
            if foe is not None:
                meta["foe"] = {"role": foe.role, "tier": foe.tier}
        return meta

    def token_providers(self, table):
        return [StandInTokens()]

    def library_providers(self, table):
        return [AdventureLibrary(), WorldLibrary()]

    def sheet_provider(self, table):
        return StandInSheets()

    def roll_log(self, table):
        campaign = Scope.of(table).campaign
        return CampaignRollLog(campaign) if campaign is not None else None

    def page_config(self, request, table):
        """The way back to the table's campaign or plot."""
        scope = Scope.of(table)
        if scope.campaign is not None:
            back = (f"/campaigns/{scope.campaign.pk}/", str(scope.campaign))
        elif scope.plot is not None:
            back = (f"/plots/{scope.plot.pk}/", str(scope.plot))
        else:
            return {}
        return {"identity": {"backUrl": back[0], "backLabel": back[1]}}

    def table_created(self, table, user):
        scope = Scope.of(table)
        if scope.campaign is None:
            return
        api.create_object(
            table,
            user,
            api.KIND_NOTE,
            {
                "name": str(scope.campaign),
                "x": -160,
                "y": -80,
                "width": 320,
                "height": 160,
                "data": {"text": f"Welcome to {scope.campaign}."},
            },
        )


# -- cloning (master plot → campaign) ----------------------------------------------


def adopt_plot(master, campaign):
    """Copy the master plot ``master`` into ``campaign``: a campaign plot with
    copies of its NPCs and foes. Returns the new plot and ``{SourceRef of the
    master's record: SourceRef of the copy}``."""
    refs = {}
    with transaction.atomic():
        plot = Plot.objects.create(
            name=master.name, campaign=campaign, cloned_from=master
        )
        for npc in Character.objects.filter(plot=master, player__isnull=True):
            old = ref_of(npc)
            npc.pk = None
            npc.plot = plot
            npc.save()
            refs[old] = ref_of(npc)
        for foe in Foe.objects.filter(plot=master):
            old = ref_of(foe)
            foe.pk = None
            foe.plot = plot
            foe.save()
            refs[old] = ref_of(foe)
    return plot, refs


def clone_plot_tables(master, campaign, game, user=None):
    """Adopt ``master`` into ``campaign`` (whose tables live in ``game``) and
    copy the master plot's tables there (``api.clone_table``): plot sources
    point to the copies, world foes stay, player characters' tokens are
    dropped, and kept plot items stay linked to the copies' objects."""
    plot, refs = adopt_plot(master, campaign)

    def remap(ref):
        if ref in refs:
            return refs[ref]
        if ref.provider == PROVIDER_ID and ref.kind in ("pet", "vehicle"):
            return None
        if ref.provider == PROVIDER_ID and ref.kind == "character":
            return None
        return ref

    master_game = ScopeLink.objects.get(plot=master).game
    clones = []
    for table in api.tables(master_game).order_by("pk"):
        object_map = {}
        clone = api.clone_table(
            table, game, remap=remap, created_by=user, object_map=object_map
        )
        for link in TokenLink.objects.filter(table_object__table=table):
            copy = object_map.get(link.table_object_id)
            if copy is not None:
                TokenLink.objects.create(
                    table_object=copy, handout=link.handout, location=link.location
                )
        clones.append(clone)
    return plot, clones


def forget(record):
    """Send ``record``'s tokens again: something the core cached of them
    changed (name, picture, owners, footprint, a foe's role or tier)."""
    tokens = list(api.objects_with_source(ref_of(record)))
    for token in tokens:
        api.object_changed(token)
    return tokens

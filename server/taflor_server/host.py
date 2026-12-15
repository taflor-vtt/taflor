"""The server host interface (SPEC §5.8) and the types it speaks in.

A host is what a table lives in: the standalone Taflor instance, or another
application such as PhaseSix that embeds Taflor. The core asks the host who
may do what at a table, what a table offers, where tokens come from
(token source providers, §8.4), what can be added from libraries (§8.6),
which dice rules apply (§8.5) and what a page needs (§3.5).

The setting ``TABLE_HOST`` names the host class (a dotted path); without it
the core uses ``DefaultHost``. ``get_host()`` returns the one instance.

Hosts subclass ``DefaultHost`` and override what they need: every method but
``role_for`` has a core default. The core caches what a socket needs again
and again (role, capabilities) per connection and never calls the host per
frame (P-7). The one call a preview can cause is ``controls``, for a player
previewing a token they neither control nor own, at most once per 2 seconds
per connection.

This module imports no models, so ``models`` can import it.

The stable surface (frozen with 0.5, SPEC §12.2): ``TableHost`` and
``DefaultHost``'s defaults, ``TokenSourceProvider``, ``LibraryProvider``,
``DiceSystem``, ``RollLog``, the types they speak in (``Role`` and the
``ROLE_*`` names, ``Member``, ``SourceRef``, ``SourceKind``, ``SourceFilter``,
``SourceEntry``, ``SourceBadge`` (since 0.8.0), ``SourceRecord``, ``InitiativeSpec``, ``DataKeyPolicy``,
``DieFace``, ``RollResult``) and ``get_host``. After 0.5 they change only as
an announced, versioned break: a MINOR release whose changelog marks it and
says what a host has to change. ``SheetProvider`` is not part of it: the
core doesn't call it, and the sheet contract is the page config's
``host.sheets`` (``TableHost.page_config``). The other names here
(``policies_for``, ``visible_data``, ``WHEN_FIELDS``, the constants) are the
core's. docs/extending/reference/host.md lists every method with its contract.
"""

import functools
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.module_loading import import_string

from taflor_server import capabilities

if TYPE_CHECKING:
    from taflor_server.models import Game, Table, TableObject

# -- roles (§4.3) -----------------------------------------------------------

ROLE_GM = "gm"
ROLE_PLAYER = "player"
ROLE_VIEWER = "viewer"
ROLE_DENIED = "denied"
ROLES = (ROLE_GM, ROLE_PLAYER, ROLE_VIEWER, ROLE_DENIED)
Role = Literal["gm", "player", "viewer", "denied"]


@dataclass(frozen=True)
class Member:
    """Someone at a table, for presence and pings: ``color`` blank for the
    automatic colour."""

    user_id: int
    name: str
    role: Role
    color: str = ""


# -- capabilities (§6.4) ----------------------------------------------------

#: The capability catalogue's names (``taflor_server.capabilities``).
CAPABILITIES = capabilities.NAMES
#: What a table offers unless its host says otherwise. ``docs`` comes with the
#: document store, ``rolls`` with a roll log (``TableHost.roll_log``).
DEFAULT_CAPABILITIES = frozenset(CAPABILITIES) - {"docs", "rolls"}

# -- token sources (§5.4, §8.4) ---------------------------------------------


@dataclass(frozen=True)
class SourceRef:
    """A reference to a token source: the provider's id and the provider's
    own ``kind`` and ``id``, all strings. The core treats it as opaque."""

    provider: str
    kind: str
    id: str

    def __post_init__(self):
        for name in ("provider", "kind", "id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"SourceRef.{name} must be a non-empty string")

    @classmethod
    def from_dict(cls, value):
        """The reference stored in ``TableObject.source``; ValueError if it is
        not one."""
        if not isinstance(value, Mapping):
            raise ValueError("a source reference is an object")
        try:
            return cls(str(value["provider"]), str(value["kind"]), str(value["id"]))
        except KeyError as error:
            raise ValueError(f"a source reference needs {error}") from None

    def as_dict(self):
        return {"provider": self.provider, "kind": self.kind, "id": self.id}


#: What ``TableHost.game_transfer`` answers (SPEC §11.4): which of game
#: export and import the screens and the CLI offer.
TRANSFER_NONE = "none"
TRANSFER_EXPORT = "export"
TRANSFER_IMPORT = "import"
TRANSFER_BOTH = "both"
GAME_TRANSFER = (TRANSFER_NONE, TRANSFER_EXPORT, TRANSFER_IMPORT, TRANSFER_BOTH)

#: Which rolls a game's players make with real dice and enter by hand
#: (``Game.settings["manual_rolls"]``, ``DefaultHost.manual_rolls``, SPEC
#: §8.5), from none to every roll.
MANUAL_ROLLS = ("none", "initiative", "all")


@dataclass(frozen=True)
class InitiativeSpec:
    """How a combatant rolls initiative: a dice ``expression``, then
    ``tiebreak`` values compared in order on equal totals, then chance.

    ``manual`` asks for the result by hand instead (``combat.manual``), as
    for a combatant without a spec. ``label`` is the roll's description in
    the dice tray and the roll log, e.g. "Initiative (*Quickness*d6)"."""

    expression: str = ""
    tiebreak: tuple[int, ...] = ()
    manual: bool = False
    label: str = ""


@dataclass(frozen=True)
class SourceFilter:
    """A filter the token picker offers for a kind, e.g. role or tier."""

    id: str
    label: str
    choices: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SourceKind:
    """A kind of token source a provider lists: its id (the picker's group
    of entries, ``SourceEntry.group``), label, heading and filters.

    ``group`` here is a heading that gathers several kinds in the picker
    (e.g. "people" over characters and NPCs); it is not the ``group`` of an
    entry, which names one of these kinds by its ``id``."""

    id: str
    label: str
    group: str = ""
    filters: tuple[SourceFilter, ...] = ()


#: The most bars a badge's meter draws (``SourceBadge.meter``).
BADGE_METER_MAX = 10
#: The longest badge label and title, in characters.
BADGE_TEXT_MAX = 60


@dataclass(frozen=True)
class SourceBadge:
    """A small badge on a line of the token picker (since 0.8.0): ``label`` as
    text, ``title`` as its tooltip, and an optional ``meter`` ``(value, max)``
    drawn as ``max`` bars of which ``value`` are filled, e.g. a foe's tier as
    ``SourceBadge("Tier 2", meter=(2, 4))``. Screen readers hear the meter as
    "value of max", or as ``title`` when it has one. The host chooses and
    translates the texts. The core knows no roles or tiers. A badge the
    picker can't draw (``problem()``) is left out of the ``/sources/`` answer
    and logged as a warning, and the rest of the line still shows."""

    label: str
    title: str = ""
    meter: tuple[int, int] | None = None

    def __post_init__(self):
        # A meter given as a list is kept as a tuple. Anything else stays as
        # given, for ``problem()`` to name.
        if isinstance(self.meter, list) and len(self.meter) == 2:
            object.__setattr__(self, "meter", tuple(self.meter))

    def problem(self):
        """Why the picker can't draw this badge, or None when it can."""
        if not isinstance(self.label, str) or not self.label.strip():
            return "the label is not a non-empty string"
        if not isinstance(self.title, str):
            return "the title is not a string"
        for name in ("label", "title"):
            if len(getattr(self, name)) > BADGE_TEXT_MAX:
                return f"the {name} is longer than {BADGE_TEXT_MAX} characters"
        if self.meter is None:
            return None
        if not isinstance(self.meter, tuple) or len(self.meter) != 2:
            return "the meter is not (value, max)"
        value, maximum = self.meter
        numbers = all(
            isinstance(n, int) and not isinstance(n, bool) for n in (value, maximum)
        )
        if (
            not numbers
            or not 1 <= maximum <= BADGE_METER_MAX
            or not 0 <= value <= maximum
        ):
            return (
                f"the meter is not (value, max) with 0 <= value <= max and "
                f"1 <= max <= {BADGE_METER_MAX}"
            )
        return None

    def as_dict(self):
        """The badge on the wire (the ``/sources/`` answer). Only for a badge
        without a ``problem()``."""
        return {
            "label": self.label,
            "title": self.title,
            "meter": (
                {"value": self.meter[0], "max": self.meter[1]}
                if self.meter is not None
                else None
            ),
        }


@dataclass(frozen=True)
class SourceEntry:
    """One line of the token picker. ``group`` is the ``SourceKind.id`` it is
    listed under, which may differ from ``ref.kind`` (the provider's own kind,
    §8.4); empty means ``ref.kind``.

    The rest is what the line shows: ``detail`` and ``type`` as text (e.g. a
    foe's creature type), ``badges`` (``SourceBadge``, since 0.8.0) in their
    order, and ``health`` as ``(value, max)``. ``badges`` that aren't
    ``SourceBadge`` are left out of the ``/sources/`` answer and logged as a
    warning, as are badges the picker can't draw. A foe's role and tier, for
    example, are badges the host builds (the fields of 0.7 for them were
    removed in 0.9.0)."""

    ref: SourceRef
    name: str
    image_url: str | None = None
    group: str = ""
    detail: str = ""
    type: str = ""
    health: tuple[int, int] | None = None
    badges: tuple[SourceBadge, ...] = ()

    def __post_init__(self):
        # A list of badges is kept as a tuple. Anything else stays as given,
        # and the view leaves it out.
        if isinstance(self.badges, list):
            object.__setattr__(self, "badges", tuple(self.badges))


@dataclass
class SourceRecord:
    """What a provider knows about a source: the token's name, picture,
    footprint in grid cells, initial ``data``, the keys it keeps equal to the
    source (``mirrored_keys``), the users who own it (and so control its
    tokens), whose frame its tokens wear, and how it rolls initiative.

    ``image_url`` is the token's picture, sent to everyone at the table
    (players and viewers included); a private portrait belongs behind
    ``TokenSourceProvider.image``.

    An owned source's tokens are never fogged, and they reveal fog while
    ``reveals_fog`` is true. A host sets it false for sources that belong to
    players without exploring for them, such as pets or vehicles.

    ``initiative`` may stay None when the provider answers it through its
    optional ``initiative(table, ref)`` (since 0.8.0), which the core asks
    only when the combat needs it."""

    ref: SourceRef
    name: str
    image_url: str | None = None
    footprint: tuple[int, int] = (1, 1)
    data: dict = field(default_factory=dict)
    mirrored_keys: tuple[str, ...] = ()
    owner_user_ids: tuple[int, ...] = ()
    frame_user_id: int | None = None
    initiative: InitiativeSpec | None = None
    reveals_fog: bool = True

    def owner(self):
        """The object's ``owner`` on the wire (§6.5), or None without owners."""
        if not self.owner_user_ids and self.frame_user_id is None:
            return None
        return {
            "user_ids": list(self.owner_user_ids),
            "frame_user_id": self.frame_user_id,
        }


# -- data-key policies (§5.3) -----------------------------------------------

WRITABLE_BY = ("server", "gm", "controller")
PLAYER_PERMISSION = "player-permission:"
VISIBLE_TO = ("all", "gm")


@dataclass(frozen=True)
class DataKeyPolicy:
    """Who may write a key of ``TableObject.data`` and who sees it.

    ``writable_by``: ``server`` (only the server and providers), ``gm``,
    ``controller`` (the GM or a user who controls the object) or
    ``player-permission:<switch>``. ``visible_to``: ``all`` or ``gm``.
    ``hidden_by`` names a GM switch key in the same ``data`` that hides the
    key from players while it is true. ``when`` limits the policy to objects
    whose fields match, e.g. ``{"source.kind": "foe"}``. ``kind`` ``"*"``
    applies to every kind.
    """

    kind: str
    key: str
    writable_by: str = "controller"
    visible_to: str = "all"
    hidden_by: str | None = None
    when: Mapping[str, str] | None = None

    def __post_init__(self):
        if self.writable_by not in WRITABLE_BY and not (
            self.writable_by.startswith(PLAYER_PERMISSION)
            and len(self.writable_by) > len(PLAYER_PERMISSION)
        ):
            raise ValueError(f"unknown writable_by {self.writable_by!r}")
        if self.visible_to not in VISIBLE_TO:
            raise ValueError(f"unknown visible_to {self.visible_to!r}")
        for path in self.when or {}:
            if path not in WHEN_FIELDS:
                raise ValueError(f"unknown when field {path!r}")

    def applies_to(self, kind, source):
        """Whether the policy covers an object of ``kind`` with ``source``
        (its ``TableObject.source``, a dict or None)."""
        if self.kind not in ("*", kind):
            return False
        for path, wanted in (self.when or {}).items():
            if WHEN_FIELDS[path](kind, source) != wanted:
                return False
        return True


def _source_field(name):
    def read(kind, source):
        return source.get(name) if isinstance(source, Mapping) else None

    return read


#: What ``DataKeyPolicy.when`` may test.
WHEN_FIELDS: dict[str, Callable[[str, Any], Any]] = {
    "source.provider": _source_field("provider"),
    "source.kind": _source_field("kind"),
}


def policies_for(policies, kind, source):
    """``{key: policy}`` of the ``policies`` that cover the object; the first
    one per key wins."""
    found = {}
    for policy in policies:
        if policy.key not in found and policy.applies_to(kind, source):
            found[policy.key] = policy
    return found


def visible_data(obj, policies, for_gm):
    """``obj.data`` as a GM (``for_gm``) or a player gets it.

    Players don't get keys a policy keeps for the GM, nor keys hidden behind
    a GM switch that is on (``hidden_by``). Keys without a policy are
    visible: they are refused on write (§5.3), so only the server put them
    there. The dict is shared with ``obj`` when nothing is left out.
    """
    data = obj.data
    if for_gm or not isinstance(data, dict) or not data or not policies:
        return data
    covering = policies_for(policies, obj.kind, obj.source)
    hidden = [
        key
        for key, policy in covering.items()
        if key in data
        and (
            policy.visible_to == "gm"
            or (policy.hidden_by is not None and data.get(policy.hidden_by) is True)
        )
    ]
    if not hidden:
        return data
    return {key: value for key, value in data.items() if key not in hidden}


# -- providers (§8.4, §8.6, §7.14) ------------------------------------------


@runtime_checkable
class TokenSourceProvider(Protocol):
    """Where tokens come from: characters, foes, actors in the document
    store, a host's records. Stable since 0.5.

    Optional since 0.7.1: ``initial_data(table, ref) -> dict``, the ``data``
    a new token of ``ref`` starts with. The core asks it only when it
    creates a token or copies one, never for a table's state or a shape,
    so a provider whose data is costly builds it there and leaves
    ``SourceRecord.data`` empty. Without it the core takes the record's
    ``data`` as before. LookupError as for ``resolve``.

    Optional since 0.8.0: ``initiative(table, ref) -> InitiativeSpec | None``,
    how a token of ``ref`` rolls initiative when its record leaves
    ``SourceRecord.initiative`` None. The core asks it only when a token
    joins the combat (for its tiebreak) and when its initiative is rolled,
    never for a table's state or a shape, so a provider whose initiative is
    costly to build leaves it out of ``resolve``. The answer isn't cached:
    each join and roll asks again. It runs on the server's shared thread for
    synchronous code, like the socket's handlers, so it has to be quick.
    A record that has an initiative wins, None or LookupError means none,
    and without the method the record's ``initiative`` counts, as before.
    Any other exception refuses the join or the roll, as from ``resolve``:
    on the websocket the sender gets ``internal.error``, and an
    ``api.add_combatant`` raises it and changes nothing. The dice system's
    ``initiative(record, token)`` gets the completed record."""

    id: str

    def kinds(self, table: "Table") -> list[SourceKind]: ...

    def list(
        self, table: "Table", user, query: str, kind: str | None, filters: dict
    ) -> list[SourceEntry]: ...

    def resolve(self, table: "Table", ref: SourceRef) -> SourceRecord:
        """The record of ``ref``; LookupError if it is not in the table's game."""
        ...

    def image(self, table: "Table", ref: SourceRef, user, size: int) -> str | None:
        """The source's whole portrait for ``user`` (permission-checked), or
        None. Unlike ``SourceRecord.image_url``, which every reader of the
        table gets as the token's picture, this may be private."""
        ...

    def apply_token_patch(self, token: "TableObject", patch: dict) -> dict:
        """Write the mirrored keys of a client's ``patch`` to the source
        (inside the core's transaction) and return the patch to store."""
        ...

    def policies(self) -> list[DataKeyPolicy]: ...


#: An entry of a library: ``{"id", "name", "kind", "image_url"?, "path"?,
#: "count"?, "icon"?, "label"?, ...}``.
LibraryEntry = dict
#: The icons a library entry may name (``LibraryEntry["icon"]``); the
#: picker draws the generic one for any other.
LIBRARY_ICONS = (
    "image",
    "text",
    "foe",
    "map",
    "handout",
    "location",
    "folder",
    "note",
    "token",
    "generic",
)
#: What a library adds: the fields of one object to create (kind, name,
#: size, data, source, hidden, a file); the core places and creates it and
#: never fetches a URL.
ObjectSpec = dict


@runtime_checkable
class LibraryProvider(Protocol):
    """Content a GM can add to a table: plot elements, wiki pages, packs.
    Stable since 0.5.

    ``keep_kinds`` (optional) lists what ``keep_as`` turns table objects into,
    as ``[{"kind", "label", "objects"?}]``: ``kind`` is the ``kind`` the client
    sends to keep, ``label`` what the GM reads ("Keep as <label>"), and
    ``objects`` the table object kinds it takes (any kind without it). The
    page config passes it on as the library's ``keep``; without it the
    client offers no keeping. A malformed entry is left out and logged.
    """

    id: str
    label: str

    def browse(
        self, table: "Table", user, query: str, path: str | None
    ) -> list[LibraryEntry]:
        """The entries under ``path`` that match ``query``. An entry's
        ``count`` (1 to 99) lets the GM place its token that many times,
        numbered (``add`` then gives tokens of one source). ``kind`` is the
        provider's machine word; ``label`` (optional) is the text the GM
        reads for it, in the GM's language, and ``icon`` (optional) one of
        ``LIBRARY_ICONS`` for an entry without a picture."""
        ...

    def add(self, table: "Table", user, entry_id: str, at) -> list[ObjectSpec]: ...

    def keep_as(
        self, table: "Table", user, obj: "TableObject", kind: str, name: str
    ) -> dict | None:
        """Turn ``obj`` into library content of ``kind``; optional. Returns
        what was kept (``name`` and ``url`` let the client name and link
        it), None for a kind it doesn't keep. Raises ``api.KeepRefused`` to
        refuse with a reason and ``api.AlreadyKept(kept)`` for an object it
        kept before, which it MUST NOT keep again."""
        ...

    def kept(self, table: "Table", object_ids: list[str]) -> dict[str, dict]:
        """What the library kept of the table's objects; optional, since 0.7.0.
        ``object_ids`` are the ids of all of ``table``'s objects; the answer
        maps those it kept to what ``keep_as`` returned for them (``name``,
        ``url``). Asked once per load of the GM's table page, so the table
        shows "Kept as" after a reload; never for players."""
        ...


@runtime_checkable
class SheetProvider(Protocol):
    """Sheet and panel pages for sources (§7.14). Not stable: a draft the
    core doesn't call. A host gives its sheet and panel URLs in the page
    config (``host.sheets`` from ``TableHost.page_config``)."""

    def sheet_url(self, table: "Table", user, ref: SourceRef) -> str | None: ...

    def allowed_origins(self, table: "Table") -> list[str]: ...


# -- dice (§8.5) ------------------------------------------------------------


@dataclass(frozen=True)
class DieFace:
    sides: int
    value: int
    exploded: bool = False
    rerolled: bool = False


@dataclass
class RollResult:
    expression: str
    dice: list[DieFace]
    total: int | None
    classes: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)
    #: The dice system's own data for its client plugin (``dice.classify``,
    #: ``dice.summary``), keyed by the system's id: ``{"phasesix": {"minimum":
    #: 5}}``. JSON only, at most ``dice.EXT_MAX_BYTES`` encoded (SPEC §8.5).
    ext: dict = field(default_factory=dict)
    #: The line under the total in every language it has, ``{"en": "Miss",
    #: "de": "Fehlschlag"}`` (``en`` required), or None for none. A declarative
    #: spec gives the label of the first of the roll's classes that has one
    #: (SPEC §8.5). Since 0.11.
    summary: dict | None = None


#: A parsed roll, the dice system's own (``DiceSystem.parse``).
RollPlan = Any


@runtime_checkable
class DiceSystem(Protocol):
    """A game's dice rules on the server (§8.5). Stable since 0.5.

    It may also have a ``manual_rolls`` attribute (one of ``MANUAL_ROLLS``):
    the least its games roll by hand, whatever the game's own setting says
    (``dice.manual_rolls``)."""

    id: str
    spec: dict

    def parse(self, expression: str) -> RollPlan:
        """ValueError on bad input."""
        ...

    def evaluate(self, plan: RollPlan, context: dict, rng) -> RollResult: ...

    def initiative(
        self, record: SourceRecord | None, token: "TableObject"
    ) -> InitiativeSpec | None: ...


@runtime_checkable
class RollLog(Protocol):
    """Where a game's rolls are kept (§8.5). Stable since 0.5."""

    def record(
        self,
        game,
        table,
        user,
        actor: SourceRef | None,
        result: RollResult,
        visibility: str,
        entry: dict,
    ) -> Any:
        """Keep the roll; the stored record, or None: not logged.

        ``entry`` is the roll's log entry (SPEC §8.5), JSON: the fields of
        its ``dice.rolled`` the dice log shows, ``roll_id`` and ``at``
        included. ``history`` returns it as given. An initiative roll has
        ``entry["initiative"]`` true, its ``description`` the
        ``InitiativeSpec.label``. A roll on a token hidden from the players
        has ``entry["hidden"]`` true.

        The core calls it once per roll, before the roll is broadcast: a
        dice tray roll, each token's initiative roll of a ``combat.roll``,
        ``api.broadcast_roll(record=True)`` and
        ``api.broadcast_game_roll(record=True)`` (once, with the first of the
        tables by name, of the chosen ones with ``tables=``). Placed dice,
        initiative entered by hand and host rolls without ``record`` don't
        come here. Of two racing initiative rolls for one token both come
        here, and the combat keeps the first. ``visibility`` is always
        ``"all"``: the core has no rolls for the GM alone.

        Tray and initiative rolls come from the websocket's sync consumer
        without an atomic block, so it runs in autocommit there and
        ``transaction.on_commit`` fires at once, or at the end of an atomic
        block ``record`` opens itself, on the same thread either way.
        ``api.broadcast_roll`` and ``api.broadcast_game_roll`` run in the
        caller's transaction, if any. It runs before the broadcast, on the
        websocket on the thread all sync consumers of the process share, so
        it must return fast: slow side effects (a chat webhook) go to a
        queue such as a Celery task (docs: Host interface, "When record
        runs"). An exception stops the roll: on the websocket the roller
        gets ``internal.error``, nothing is broadcast, and of a
        ``combat.roll`` for several tokens the later ones don't roll."""
        ...

    def history(self, game, user, cursor: str | None, limit: int) -> Any:
        """A page of the rolls ``user`` may see, newest first:
        ``{"records": [entry, ...], "cursor": <the next older page's> or
        None}``, at most ``limit`` entries as ``record`` got them. The cursor
        is the host's own text; ``cursor`` None asks for the newest page."""
        ...


# -- the host ---------------------------------------------------------------

#: The longest text of a hint in an empty picker (``TableHost.empty_hints``), in characters.
HINT_TEXT_MAX = 500
#: The most links a hint carries.
HINT_LINKS_MAX = 4


@runtime_checkable
class TableHost(Protocol):
    """What the core asks of its host (§5.8). Stable since 0.5.

    Hosts MUST subclass ``DefaultHost``: the core also uses its helpers
    (``token_provider``, ``resolve``, ``policies``), which this protocol does
    not list. ``sheet_provider`` is part of the protocol but not stable (see
    ``SheetProvider``)."""

    #: The key of the host's additions in object shapes (``meta.<id>``) and
    #: the page config's ``host_id``.
    id: str

    # identity and roles (§4.3)
    def role_for(self, table: "Table", user) -> Role: ...

    def recheck_role(self, table: "Table", user, role: Role) -> Role: ...

    def gm_user_ids(self, table: "Table") -> list[int]: ...

    def members(self, table: "Table") -> list[Member]: ...

    def display_name(self, user, table: "Table | None" = None) -> str:
        """The name people see for ``user`` (since 1.1.0). With ``table``, the name the
        people at that table know: presence, pings and the table documents' owners. Without
        one, a name that tells the user apart on the whole instance, which the audit log
        keeps for good. A host whose accounts carry an internal username answers here, so
        the screens never show it. Anything but a non-empty ``str`` raises
        ``ImproperlyConfigured``."""
        ...

    def controls(self, obj: "TableObject", user) -> bool | None: ...

    # what a table offers (§6.4, §6.5)
    def table_capabilities(self, table: "Table") -> set[str]: ...

    def extend_object(self, obj: "TableObject", for_gm: bool) -> dict: ...

    # content (§8)
    def token_providers(self, table: "Table") -> list[TokenSourceProvider]: ...

    def library_providers(self, table: "Table") -> list[LibraryProvider]: ...

    def sheet_provider(self, table: "Table") -> SheetProvider | None: ...

    def dice_system(self, table: "Table") -> DiceSystem | None: ...

    def roll_log(self, table: "Table") -> RollLog | None: ...

    def manual_rolls(self, table: "Table") -> str: ...

    # pages (§3.5)
    def page_config(self, request, table: "Table") -> dict:
        """The host's part of the table page's config (``#table-config``,
        ``page-config/v1.json``): a fragment of it, with only these keys::

            {"identity": {"backUrl", "backLabel", "links", "myActors",
                          "me": {"locked"}},
             "host": {"sheets", "theme", "dice": {"roller"}}}

        ``links`` are more links beside the way back, ``[{"url", "label"}]``
        (a preview of the table, say). ``backUrl`` and each ``url`` are a path
        or an http(s) URL. The core fills the rest from the
        other methods. ``host.dice.roller`` (a boolean, since 0.12.0) gives the
        dice log its roll field. It gives ``myActors``, ``sheets`` and
        ``dice`` only to the GM and the players, and refuses any other key
        (``ImproperlyConfigured``)."""
        ...

    def denied_links(self, request, table: "Table") -> dict:
        """The way back for a visitor ``role_for`` denies (anonymous ones
        included): ``{"backUrl", "backLabel"}``, both optional, ``backUrl``
        a path or an http(s) URL. The core asks for nothing else of the host
        on a denied page and never calls ``page_config`` for one. The label
        is shown to anyone who opens the table's address, so it MUST NOT
        name the table, its game or anything else the visitor may not know
        ("Back to the campaigns", not the campaign's name). Any other key or
        value raises ``ImproperlyConfigured``."""
        ...

    def page_head(self, request, table: "Table") -> list[dict]:
        """What the host adds to the table page's ``<head>``, for every role
        but ``denied`` (an href can name what a stranger may not know):
        ``[{"rel", "href", "type"?, "sizes"?}]`` with ``rel`` one of
        ``stylesheet``, ``icon`` and ``apple-touch-icon`` (the host's icon
        font, its favicon), ``href`` a path or an http(s) URL. Rendered after
        the core's stylesheets. The page's Content Security Policy allows
        stylesheets and fonts only from the site and ``STATIC_URL``'s origin
        (blocked under the default ``TABLE_CSP = "enforce"``, only reported
        with ``"report-only"``). Any other key, ``rel`` or scheme raises
        ``ImproperlyConfigured``."""
        ...

    def empty_hints(self, request, table: "Table", role: Role) -> dict:
        """What the table's pickers say when they list nothing (since 1.1.0):
        how the user fills them, with links that open in a new tab. Asked
        for the GM and the players only; ``role`` is the user's here, so a
        host gives links to pages the user can act on and a plain text to
        the others. The page config carries it as ``host.hints``::

            {"tokens": hint, "tokenKinds": {kind: hint},
             "library": hint, "libraries": {library id: hint},
             "props": hint}

        A hint is ``{"text", "links"?}``: ``text`` a non-empty text of at most
        ``HINT_TEXT_MAX`` characters, ``links`` at most ``HINT_LINKS_MAX``
        ``{"url", "label"}``, each ``url`` a path or an http(s) URL. All keys
        are optional. ``tokens`` is the token picker's when it lists nothing
        for all kinds, ``tokenKinds`` one kind's (``SourceKind.id``) when the
        GM narrowed the list to it; ``libraries`` one library's
        (``LibraryProvider.id``), ``library`` any other's; ``props`` the prop
        picker's. Only an empty list without a search or a filter shows one;
        without it the client shows the core's neutral text. Any other key
        or value raises ``ImproperlyConfigured``."""
        ...

    def note_text(
        self, table: "Table", obj: "TableObject", text: str, for_gm: bool
    ) -> str:
        """The Markdown the core renders for a note's or GM info's text (since 1.1.0):
        ``text`` is the object's ``data.text``, unchanged in the database. A host
        turns its own notation into Markdown here, its wiki links into links,
        say. ``for_gm`` is the role the shape is for, so a host can keep a link
        to a page players may not open from them. The core renders the result
        like any note text, so links survive and HTML, images and scripts don't.
        Asked only for a non-empty text and cached per object and role until
        the text changes, ``api.object_changed`` or ``TABLE_SOURCE_CACHE_SECONDS``.
        Anything but a ``str`` raises ``ImproperlyConfigured``."""
        ...

    def table_page_redirect(self, request, table: "Table", role: Role) -> str | None:
        """Where the core's address of the table page (``table:detail``)
        sends ``role`` instead: a URL, or None to show the page there. Asked
        on every request of that address, never at a host's own address of
        the page (``TableDetailView`` with ``host_redirect=False``)."""
        ...

    def table_props(self, table: "Table", props):
        """The props ``table`` offers: a subset of ``props`` (a queryset of
        the active ``TableProp`` rows), e.g. those of the game's world."""
        ...

    # hooks
    def table_created(self, table: "Table", user) -> None:
        """A new table was saved (``operations.create_table``), inside its
        transaction: the place for a starting layout."""
        ...

    def game_transfer(self) -> str:
        """Which of game export and import (§11.4) the host offers, one of
        ``GAME_TRANSFER``. Optional since 0.11.0: ``DefaultHost`` answers
        ``"none"``, since an imported game has none of a host's own links."""
        ...

    def may_import_game(self, user) -> bool:
        """Whether ``user`` may import a game: whoever may create games
        (§4.3). Asked only when the host offers import. Optional since
        0.11.0: ``DefaultHost`` says no."""
        ...

    def game_imported(self, game: "Game", user) -> None:
        """A game was imported for ``user``, inside the import's
        transaction: the host links its own records, and makes ``user`` the
        game's GM. Optional since 0.11.0."""
        ...

    # the management UI (§11)
    def new_game_url(self, request) -> str | None:
        """Where "New game" on the Games screen of the management UI leads
        (since 1.1.0): a page of the host's own, for a host that asks more
        than a name. A path or an http(s) URL, or None, and then the screen
        offers its own form, which creates the game through
        ``manage_create_game`` where the host has it."""
        ...

    def game_url(self, request, game: "Game") -> str | None:
        """The host's own page of ``game`` for the user of ``request`` (since
        1.1.0): the management UI's screen of the game links it as the way
        back to the game. A path or an http(s) URL, or None for no link."""
        ...


class DefaultHost:
    """The core's defaults for every host method. Stable since 0.5: a
    host that leaves a method to it gets this behaviour.

    ``role_for`` is the one method a real host must answer itself. The
    default lets superusers in as GM and nobody else, so an instance without
    a host gives nothing away; the standalone host (games, memberships,
    invites; §4.5) replaces it.
    """

    #: The host's id: the key of its ``meta`` in object shapes.
    id = "host"

    def role_for(self, table, user) -> Role:
        if user is not None and user.is_authenticated and user.is_superuser:
            return ROLE_GM
        return ROLE_DENIED

    def recheck_role(self, table, user, role) -> Role:
        """The role of a connected user, a GM too, asked again at most every
        10 seconds while they act at the table. A changed role ends the
        connection, except that a viewer who becomes a player keeps viewing:
        with 4403 when access ended, else with an ordinary close, so the
        client comes back with the new role (a player who may still view as a
        viewer, a GM who is a player now as a player)."""
        return self.role_for(table, user)

    def gm_user_ids(self, table):
        return []

    def members(self, table):
        return []

    def display_name(self, user, table=None):
        """The username, at a table and on the instance alike."""
        return user.get_username()

    def controls(self, obj, user):
        """None: the core rule decides (source owners, ``controlled_by``)."""
        return None

    def table_capabilities(self, table):
        capabilities = set(DEFAULT_CAPABILITIES)
        if self.roll_log(table) is not None:
            capabilities.add("rolls")
        return capabilities

    def extend_object(self, obj, for_gm):
        return {}

    def token_providers(self, table):
        return []

    def library_providers(self, table):
        return []

    def sheet_provider(self, table):
        return None

    def dice_system(self, table):
        """The dice of the game's system plugin (§8.1, §8.5): a plugin of
        kind ``system`` with the game's ``system`` id in its lock. Its server
        extension's ``DiceSystem`` (``registry.dice_systems``) where it has
        one, else its declarative spec. None for any other id, a host's own
        system included: the core then rolls plain ``NdS±M``
        (``dice.roll_expression``). A host that overrides this keeps its own
        system, and one that falls back to ``super()`` gets the plugin's."""
        from taflor_server import dice_spec

        return dice_spec.game_system(table)

    def roll_log(self, table):
        return None

    def manual_rolls(self, table):
        """Which rolls the players of ``table``'s game make with real dice
        (one of ``MANUAL_ROLLS``): the game's setting
        ``Game.settings["manual_rolls"]``, which its GM sets on the game's
        management page, "none" without one. A host that
        keeps this setting itself (PhaseSix: a campaign's "roll on site")
        answers from there.

        Read afresh: a socket's ``table.game`` is the copy it loaded when it
        connected, and the GM may switch to real dice during the session."""
        from taflor_server.models import Game

        settings = (
            Game.objects.filter(pk=table.game_id)
            .values_list("settings", flat=True)
            .first()
        )
        value = settings.get("manual_rolls") if isinstance(settings, dict) else None
        return value if value in MANUAL_ROLLS else "none"

    def page_config(self, request, table):
        """Nothing of its own: no way back, no actors, no sheets."""
        return {}

    def denied_links(self, request, table):
        """No way back: a denied visitor gets only the core's login link."""
        return {}

    def page_head(self, request, table):
        """Nothing in the page's head."""
        return []

    def empty_hints(self, request, table, role):
        """None: empty pickers show the core's neutral text."""
        return {}

    def note_text(self, table, obj, text, for_gm):
        """The text as it is."""
        return text

    def table_page_redirect(self, request, table, role):
        """Every table page is shown at the core's address."""
        return None

    def table_props(self, table, props):
        """Every active prop."""
        return props

    def table_created(self, table, user):
        """An empty table: the core lays out nothing."""

    def game_transfer(self):
        """Neither export nor import (§11.4): an imported game would have
        none of the host's own links."""
        return TRANSFER_NONE

    def offers_export(self):
        """Whether the screens and the CLI offer game export."""
        return self.game_transfer() in (TRANSFER_EXPORT, TRANSFER_BOTH)

    def offers_import(self):
        """Whether the screens and the CLI offer game import."""
        return self.game_transfer() in (TRANSFER_IMPORT, TRANSFER_BOTH)

    def may_import_game(self, user):
        """Nobody: the core offers no import."""
        return False

    def game_imported(self, game, user):
        """Nothing to link."""

    def new_game_url(self, request):
        """None: the Games screen offers its own "New game" form."""
        return None

    def game_url(self, request, game):
        """None: the management UI's screen of a game links no page of the host."""
        return None

    # The management UI (§11). Not part of ``TableHost``: a host adds them when it has them.

    def led_game_ids(self, user):
        """The ids of the games ``user`` leads as GM, for the screens a GM sees for their own
        games (§11.1: the audit log). None here: an instance admin sees every game anyway, and
        a host without games of its own (PhaseSix) answers from its campaigns."""
        return []

    def health_checks(self):
        """The checks the dashboard runs (§11.1), each a callable without arguments that
        returns an object with ``name``, ``status`` (``ok``, ``warn`` or ``fail``), ``detail``
        and ``hint``. The core's own: the database, the migrations, the cache and the channel
        layer (``taflor_server.manage.health``)."""
        from taflor_server.manage import health

        return list(health.CORE_CHECKS)

    def backup(self):
        """Back up the instance before the management UI deletes a plugin's data (§10.7), and
        return a text that says where the backup went. None here: the host owns its backups,
        and the screen asks whether one was made. Raise to stop the delete."""
        return None

    # Helpers on top of the interface, for the core.

    def token_provider(self, table, provider_id):
        """The token source provider ``provider_id`` of ``table``, or None: the host's and
        the server extensions' (``registry.token_providers_for``). The core finds a
        provider through this and ``resolve``. A host that overrides either keeps the
        extensions' providers by looking in ``api.registry.token_providers_for(table, self)``."""
        from taflor_server import registry

        return next(
            (
                p
                for p in registry.token_providers_for(table, self)
                if p.id == provider_id
            ),
            None,
        )

    def resolve(self, table, ref):
        """The record of ``ref`` at ``table``; LookupError without one."""
        provider = self.token_provider(table, ref.provider)
        if provider is None:
            raise LookupError(f"no token source provider {ref.provider!r}")
        return provider.resolve(table, ref)

    def policies(self, table) -> list[DataKeyPolicy]:
        """The data-key policies of ``table``'s token source providers, the server
        extensions' included (``registry.token_providers_for``)."""
        from taflor_server import registry

        return [
            policy
            for provider in registry.token_providers_for(table, self)
            for policy in provider.policies()
        ]


@functools.cache
def get_host() -> TableHost:
    """The host ``TABLE_HOST`` names (an instance of it), else ``DefaultHost``."""
    path = getattr(settings, "TABLE_HOST", None)
    host_class = import_string(path) if path else DefaultHost
    return host_class()


def display_name(user, table=None):
    """``TableHost.display_name`` of the host, checked: a non-empty ``str`` or
    ``ImproperlyConfigured``."""
    name = get_host().display_name(user, table)
    if not isinstance(name, str) or not name:
        raise ImproperlyConfigured(
            f"TableHost.display_name must return a non-empty str, not {name!r}."
        )
    return name


@receiver(setting_changed)
def _forget_host(setting, **kwargs):
    if setting == "TABLE_HOST":
        get_host.cache_clear()

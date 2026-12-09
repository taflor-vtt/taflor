"""``FakeHost``: a host for tests, without any game models (SPEC §13.3).

Seats (who has which role at a table), capabilities, the object-shape hook
and a token source provider live in memory on the host instance. Use it with
``TABLE_HOST = "taflor_server.testing.fakehost.FakeHost"`` and
``taflor_server.testing.fixtures.make_table``; ``get_host()`` then returns the
instance the fixtures fill. ``reset()`` empties it.

``FakeProvider`` (id ``fake``) knows characters, pets, vehicles and foes of a
game: filters (role, tier), footprints, mirrored keys with ``update()``
calling ``api.sync_source``, write-back of selected mirrored keys
(``apply_token_patch``), private pictures and data-key policies.
``calls`` counts the host calls, so tests can check that hot paths (moves,
previews, cursors) never reach the host (P-7).
"""

import copy
from collections import Counter
from dataclasses import dataclass, field

from taflor_server.host import (
    DEFAULT_CAPABILITIES,
    ROLE_DENIED,
    ROLE_GM,
    ROLE_VIEWER,
    DataKeyPolicy,
    DefaultHost,
    InitiativeSpec,
    Member,
    SourceEntry,
    SourceFilter,
    SourceKind,
    SourceRecord,
    SourceRef,
)

#: The data-key policies of ``FakeProvider``, like a game system's (§5.3).
POLICIES = (
    DataKeyPolicy("token", "health", writable_by="controller"),
    DataKeyPolicy(
        "token",
        "protection_used",
        writable_by="server",
        visible_to="gm",
        when={"source.kind": "foe"},
    ),
    DataKeyPolicy("token", "protection_used", writable_by="server"),
    DataKeyPolicy(
        "token", "conditions", writable_by="server", hidden_by="hide_conditions"
    ),
    DataKeyPolicy("token", "hide_conditions", writable_by="gm", visible_to="gm"),
    # The GM's other switch (GmActions.setTokenHide): whether players see
    # a renown score.
    DataKeyPolicy("token", "renown", writable_by="server", hidden_by="hide_renown"),
    DataKeyPolicy("token", "hide_renown", writable_by="gm", visible_to="gm"),
)

KINDS = (
    SourceKind(
        "character",
        "Characters",
        group="people",
        filters=(SourceFilter("role", "Role", (("pc", "PC"), ("npc", "NPC"))),),
    ),
    SourceKind("pet", "Pets", group="people"),
    SourceKind("vehicle", "Vehicles", group="things"),
    SourceKind(
        "foe",
        "Foes",
        group="foes",
        filters=(SourceFilter("tier", "Tier", (("1", "1"), ("2", "2"), ("3", "3"))),),
    ),
)


@dataclass
class FakeSource:
    """A source of ``FakeProvider``: what a host's record would hold."""

    game_id: int
    kind: str
    name: str
    #: The token picture: everyone at the table gets it in the object shape.
    image_url: str | None = None
    #: The whole portrait behind ``image``; ``private_portrait`` limits it to
    #: the owners and the table's GMs.
    portrait_url: str | None = None
    footprint: tuple[int, int] = (1, 1)
    data: dict = field(default_factory=dict)
    mirrored_keys: tuple[str, ...] = ()
    write_back: tuple[str, ...] = ()
    owner_user_ids: tuple[int, ...] = ()
    frame_user_id: int | None = None
    private_portrait: bool = False
    tags: dict = field(default_factory=dict)
    initiative: InitiativeSpec | None = None
    #: ``SourceRecord.reveals_fog``.
    reveals_fog: bool = True
    #: What the picker's line shows besides the name: ``SourceEntry``'s
    #: ``detail``, ``type``, ``badges`` and ``health``.
    entry: dict = field(default_factory=dict)


class FakeProvider:
    id = "fake"

    def __init__(self, host=None):
        self.host = host
        self.sources: dict[SourceRef, FakeSource] = {}
        self._next = 0

    # Filling it, as a host's records would change.

    def add(self, game, kind, name, *, id=None, **fields):
        """Add a source of ``kind`` to ``game``; return its reference."""
        self._next += 1
        ref = SourceRef(self.id, kind, str(id if id is not None else self._next))
        self.sources[ref] = FakeSource(game_id=game.pk, kind=kind, name=name, **fields)
        return ref

    def update(self, ref, **values):
        """Change the source's ``data``; mirrored keys reach its tokens
        through ``api.sync_source``, as a host's signal would do it."""
        from taflor_server import api

        source = self.sources[ref]
        source.data.update(values)
        mirrored = {k: v for k, v in values.items() if k in source.mirrored_keys}
        return api.sync_source(ref, mirrored) if mirrored else []

    def change(self, ref, **fields):
        """Change fields of the source other than its data (owners, name,
        picture, footprint, ...), as a host's record would change, and
        forget what the core cached of it (``api.object_changed`` sends the
        tokens again)."""
        from taflor_server import shaping
        from taflor_server.models import TableObject

        source = self.sources[ref]
        for name, value in fields.items():
            if not hasattr(source, name):
                raise AttributeError(name)
            setattr(source, name, value)
        table_ids = TableObject.objects.with_source(ref).values_list(
            "table_id", flat=True
        )
        shaping.forget_source(
            list(table_ids) + list(self.host.seats if self.host else ()), ref
        )

    def remove(self, ref):
        """Delete the source; its tokens lose the link (``api.source_removed``)."""
        from taflor_server import api

        del self.sources[ref]
        return api.source_removed(ref)

    # TokenSourceProvider

    def kinds(self, table):
        return list(KINDS)

    def list(self, table, user, query, kind, filters):
        query = (query or "").casefold()
        entries = []
        for ref, source in self.sources.items():
            if source.game_id != table.game_id:
                continue
            if kind is not None and source.kind != kind:
                continue
            if query and query not in source.name.casefold():
                continue
            if any(source.tags.get(k) != v for k, v in (filters or {}).items()):
                continue
            entries.append(
                SourceEntry(
                    ref=ref,
                    name=source.name,
                    image_url=self.image(table, ref, user, 64),
                    group=source.kind,
                    **source.entry,
                )
            )
        return sorted(entries, key=lambda entry: (entry.name, entry.ref.id))

    def resolve(self, table, ref):
        source = self.sources.get(ref)
        if source is None or source.game_id != table.game_id:
            raise LookupError(f"no source {ref} in game {table.game_id}")
        return SourceRecord(
            ref=ref,
            name=source.name,
            image_url=source.image_url,
            footprint=source.footprint,
            data={
                key: value
                for key, value in source.data.items()
                if key in source.mirrored_keys
            },
            mirrored_keys=source.mirrored_keys,
            owner_user_ids=source.owner_user_ids,
            frame_user_id=source.frame_user_id,
            initiative=source.initiative,
            reveals_fog=source.reveals_fog,
        )

    def image(self, table, ref, user, size):
        source = self.sources.get(ref)
        if source is None or source.game_id != table.game_id:
            return None
        if source.private_portrait:
            user_id = getattr(user, "pk", None)
            is_gm = (
                self.host is not None
                and self.host.seats.get(table.pk, {}).get(user_id) == ROLE_GM
            )
            if user_id not in source.owner_user_ids and not is_gm:
                return None
        return source.portrait_url or source.image_url

    def apply_token_patch(self, token, patch):
        """Write-back: mirrored keys of ``patch["data"]`` the source takes
        (``write_back``) go to the source and stay in the patch; the other
        mirrored keys are the source's alone and are dropped."""
        ref = token.source_ref
        source = self.sources.get(ref) if ref is not None else None
        data = patch.get("data")
        if source is None or not isinstance(data, dict):
            return patch
        kept = {}
        for key, value in data.items():
            if key not in source.mirrored_keys:
                kept[key] = value
            elif key in source.write_back:
                source.data[key] = value
                kept[key] = value
        return {**patch, "data": kept}

    def policies(self):
        return list(POLICIES)


class FakeRollLog:
    def __init__(self):
        self.records = []

    def record(self, game, table, user, actor, result, visibility, entry):
        record = {
            "game_id": game.pk,
            "table_id": getattr(table, "pk", None),
            "user_id": getattr(user, "pk", None),
            "actor": actor.as_dict() if actor is not None else None,
            "result": result,
            "visibility": visibility,
            "entry": entry,
        }
        self.records.append(record)
        return record

    def history(self, game, user, cursor, limit):
        """A page of the game's entries, newest first (SPEC §8.5)."""
        start = int(cursor) if str(cursor or "").isdigit() else 0
        records = [r for r in reversed(self.records) if r["game_id"] == game.pk]
        page = [r["entry"] for r in records[start : start + limit]]
        following = start + limit if start + limit < len(records) else None
        return {
            "records": page,
            "cursor": None if following is None else str(following),
        }


class FakeHost(DefaultHost):
    id = "fake"

    def __init__(self):
        self.reset()

    def __deepcopy__(self, memo):
        # One host per process (``get_host``): Django deep-copies what
        # ``setUpTestData`` sets for every test, and a copy of the host
        # would take sources and seats the core never sees.
        return self

    def reset(self):
        """Forget everything, the shapes the core cached included."""
        from django.core.cache import cache

        cache.clear()
        # The host is one per process: drop the methods a test replaced on
        # the instance (``host.role_for = ...``), so they can't leak into
        # the next test.
        for name in list(vars(self)):
            if callable(getattr(type(self), name, None)):
                delattr(self, name)
        #: ``{table pk: {user pk: role}}``
        self.seats: dict[int, dict[int, str]] = {}
        #: ``{table pk: set of capabilities}``; tables without use the default.
        self.capabilities: dict[int, set[str]] = {}
        #: ``{object pk: (meta for everyone, meta for the GM only)}``
        self.meta: dict = {}
        #: ``{table pk: page config fragment}`` (``page_config``); none: ``{}``.
        self.pages: dict[int, dict] = {}
        #: ``{table pk: way back for a denied visitor}`` (``denied_links``).
        self.denied: dict[int, dict] = {}
        #: ``{table pk: head links}`` (``page_head``); none: ``[]``.
        self.heads: dict[int, list] = {}
        #: ``{table pk: {role: hints}}`` (``empty_hints``); none: ``{}``.
        self.hints: dict[int, dict[str, dict]] = {}
        #: ``{table pk: {role: URL}}`` (``table_page_redirect``); none: shown here.
        self.redirects: dict[int, dict[str, str]] = {}
        #: ``note_text``'s answer: ``callable(table, obj, text, for_gm)``; none:
        #: the text as it is.
        self.note_texts = None
        self.provider = FakeProvider(self)
        self.rolls = FakeRollLog()
        self.calls = Counter()

    def seat(self, table, user, role):
        """Give ``user`` ``role`` at ``table``."""
        self.seats.setdefault(table.pk, {})[user.pk] = role

    def set_meta(self, obj, everyone=None, gm=None):
        """What ``extend_object`` adds to ``obj``'s shape: ``everyone`` for all,
        ``gm`` on top for the GM. Call ``api.object_changed(obj)`` to send it."""
        from taflor_server import shaping

        self.meta[obj.pk] = (dict(everyone or {}), dict(gm or {}))
        shaping.forget_object(obj)

    # TableHost

    def role_for(self, table, user):
        self.calls["role_for"] += 1
        if user is not None and user.is_authenticated:
            role = self.seats.get(table.pk, {}).get(user.pk)
            if role is not None:
                return role
        if table.game.public_view:
            return ROLE_VIEWER
        return ROLE_DENIED

    def recheck_role(self, table, user, role):
        self.calls["recheck_role"] += 1
        # The socket's table was loaded at connect: read whether its game is
        # still public, as a host's own records would be read again.
        table.game.refresh_from_db(fields=["public_view"])
        return self.role_for(table, user)

    def gm_user_ids(self, table):
        self.calls["gm_user_ids"] += 1
        return sorted(
            user_id
            for user_id, role in self.seats.get(table.pk, {}).items()
            if role == ROLE_GM
        )

    def members(self, table):
        from django.contrib.auth import get_user_model

        self.calls["members"] += 1
        seats = self.seats.get(table.pk, {})
        users = get_user_model().objects.filter(pk__in=seats).order_by("pk")
        return [Member(user.pk, user.get_username(), seats[user.pk]) for user in users]

    def table_capabilities(self, table):
        self.calls["table_capabilities"] += 1
        if table.pk in self.capabilities:
            return set(self.capabilities[table.pk])
        capabilities = set(DEFAULT_CAPABILITIES) | {"rolls"}
        return capabilities

    def extend_object(self, obj, for_gm):
        self.calls["extend_object"] += 1
        everyone, gm = self.meta.get(obj.pk, ({}, {}))
        return {**everyone, **gm} if for_gm else dict(everyone)

    def token_providers(self, table):
        self.calls["token_providers"] += 1
        return [self.provider]

    def roll_log(self, table):
        return self.rolls

    def page_config(self, request, table):
        return copy.deepcopy(self.pages.get(table.pk, {}))

    def denied_links(self, request, table):
        return copy.deepcopy(self.denied.get(table.pk, {}))

    def page_head(self, request, table):
        return copy.deepcopy(self.heads.get(table.pk, []))

    def empty_hints(self, request, table, role):
        self.calls["empty_hints"] += 1
        return copy.deepcopy(self.hints.get(table.pk, {}).get(role, {}))

    def table_page_redirect(self, request, table, role):
        return self.redirects.get(table.pk, {}).get(role)

    def note_text(self, table, obj, text, for_gm):
        self.calls["note_text"] += 1
        if self.note_texts is None:
            return text
        return self.note_texts(table, obj, text, for_gm)

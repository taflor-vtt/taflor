from django.apps import AppConfig

#: The test extension's object kind (``registry.object_kinds``).
COUNTER = "test-extension:counter"
#: Its data's schema: a count from 0 to 99, a step and a note only the GM sees.
COUNTER_SCHEMA = {
    "type": "object",
    "properties": {
        "count": {"type": "integer", "minimum": 0, "maximum": 99},
        "step": {"type": "integer", "minimum": 1, "maximum": 10},
        "secret": {"type": "string", "maxLength": 200},
    },
    "additionalProperties": False,
}


def clean_counter(patch, obj):
    """Counts in steps: a count off its step is refused."""
    from taflor_server import api

    data = patch.get("data")
    if data is None or "count" not in data:
        return patch
    step = data.get("step", (obj.data or {}).get("step", 1) if obj is not None else 1)
    if data["count"] % step:
        raise api.ProtocolError(f"the count goes in steps of {step}")
    return patch


def counter_meta(obj, for_gm):
    """``meta.test-extension`` of a counter: whether the count is at its top."""
    if obj.kind != COUNTER:
        return None
    return {"full": (obj.data or {}).get("count") == 99}


#: Its command (``registry.messages``): add ``by`` to a counter's count.
BUMP = "x.test-extension.bump"
BUMP_SCHEMA = {
    "type": "object",
    "required": ["id"],
    "properties": {
        "id": {"type": "string", "maxLength": 64},
        "by": {"type": "integer", "minimum": 1, "maximum": 10},
    },
    "additionalProperties": False,
}
#: Its relay: a cheer for everyone else at the table, viewers included.
CHEER = "x.test-extension.cheer"


def bump_counter(message):
    """``x.test-extension.bump``: the counter's count goes up by ``by``, at most to 99.
    Replies with the new count. ``x.test-extension.full`` for a counter at its top.
    ``api.get_object`` gives hidden objects too, so a counter the sender can't see is
    unknown to them, as at the socket."""
    from taflor_server import api

    obj = api.get_object(message.table, message.payload["id"])
    if message.role != "gm" and obj.hidden_from_players:
        raise api.ProtocolError("no such object", code="object.unknown")
    if obj.kind != COUNTER:
        raise api.ProtocolError(
            "that is no counter", code="x.test-extension.no-counter"
        )
    count = (obj.data or {}).get("count", 0)
    if count >= 99:
        raise api.ProtocolError("the counter is full", code="x.test-extension.full")
    count = min(99, count + message.payload.get("by", 1))
    api.update_object(
        message.table,
        obj.pk,
        {"data": {**obj.data, "count": count}},
        by=message.user.pk,
    )
    return {"count": count}


class TestExtensionConfig(AppConfig):
    name = "taflor_server.testing.extension"
    label = "test_extension"
    verbose_name = "Test extension"

    #: The descriptor (SPEC §9.2): instance-wide, since it names no plugin.
    table_extension = {
        "id": "test-extension",
        "version": "1.0.0",
        "api": ">=1.0,<2",
        "protocol": [3],
        "urls": "taflor_server.testing.extension.urls",
    }

    def ready(self):
        """Registers one entry in each registry of §9.3 that ``api.registry`` has."""
        from taflor_server import api

        registry = api.registry
        extension = self.table_extension["id"]
        registry.object_kinds.register(
            COUNTER,
            {
                "defaults": {
                    "width": 64,
                    "height": 64,
                    "data": {"count": 0, "step": 1},
                },
                "playerFields": {"create": True, "update": ["data.count"]},
                "minSize": 32,
            },
            schema=COUNTER_SCHEMA,
            clean=clean_counter,
            extension=extension,
        )
        registry.data_policies.register(
            registry.DataKeyPolicy(
                COUNTER, "secret", writable_by="gm", visible_to="gm"
            ),
            extension=extension,
        )
        registry.object_shape.register(counter_meta, extension=extension)
        registry.capabilities.register(
            registry.Capability("test-extension.counting"), extension=extension
        )
        registry.messages.register(
            BUMP,
            bump_counter,
            roles=["gm", "player"],
            schema=BUMP_SCHEMA,
            rate="5/s",
            extension=extension,
        )
        registry.messages.register(
            CHEER,
            mode="relay",
            to="others",
            roles=["gm", "player", "viewer"],
            schema="cheer.json",
            extension=extension,
        )
        registry.doc_kinds.register(
            api.docs.KindDoc(
                COUNTER, "Counters", data_keys={"count": "the count, 0 to 99"}
            ),
            extension=extension,
        )

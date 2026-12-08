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
        registry.doc_kinds.register(
            api.docs.KindDoc(
                COUNTER, "Counters", data_keys={"count": "the count, 0 to 99"}
            ),
            extension=extension,
        )

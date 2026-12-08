from django.apps import AppConfig


class ClocksConfig(AppConfig):
    name = "clocks_table"
    verbose_name = "Clocks"

    table_extension = {
        "id": "clocks",
        "version": "1.0.0",
        "api": ">=1.0,<2",
        "protocol": [3],
        "plugin": "clocks",
    }

    def ready(self):
        from taflor_server import api

        from . import clocks

        registry = api.registry
        registry.object_kinds.register(
            clocks.KIND,
            clocks.SPEC,
            schema=clocks.SCHEMA,
            clean=clocks.clean,
            extension="clocks",
        )
        registry.messages.register(
            "x.clocks.add",
            clocks.add,
            roles=["gm"],
            schema=clocks.ADD_SCHEMA,
            rate="5/s",
            extension="clocks",
        )
        registry.messages.register(
            "x.clocks.tick",
            clocks.tick,
            roles=["gm"],
            schema=clocks.TICK_SCHEMA,
            rate="10/s",
            extension="clocks",
        )

from django.apps import AppConfig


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

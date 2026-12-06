from django.apps import AppConfig


class StandInConfig(AppConfig):
    name = "taflor_server.testing.standin"
    label = "standin"
    verbose_name = "Stand-in host"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from taflor_server.testing.standin import signals  # noqa: F401

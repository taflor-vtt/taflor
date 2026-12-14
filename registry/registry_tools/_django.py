"""Django for taflor-server's validator and fetcher, configured once and only if nobody has."""

import django
from django.conf import settings


def setup():
    """Configure Django with the server app, unless settings are configured already (the
    submission service has its own). The validator reads no setting and opens no database."""
    if not settings.configured:
        settings.configure(
            USE_I18N=False,
            INSTALLED_APPS=[
                "django.contrib.contenttypes",
                "django.contrib.auth",
                "taflor_server",
            ],
        )
        django.setup()
    else:
        from django.apps import apps

        if not apps.ready:
            django.setup()

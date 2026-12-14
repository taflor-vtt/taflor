"""The ASGI entry point, served by hypercorn (a dependency of taflor-server):
``hypercorn --bind 127.0.0.1:8200 registry_service.asgi:application`` from registry/ (README.md)."""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "registry_service.settings")

from django.core.asgi import get_asgi_application

application = get_asgi_application()

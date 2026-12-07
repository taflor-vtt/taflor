"""Where installed plugins live (SPEC §10.2, §10.8).

``STORAGES["plugins"]`` where the host defines it, else a filesystem storage under
``TABLE_DATA_DIR/plugins/``, so no host has to add the key. Installs need a local directory
(the staging step renames folders into place), so ``plugins_root()`` is the storage's path, and
the storage is a ``FileSystemStorage``.
"""

from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage, storages

STORAGE_KEY = "plugins"


def plugins_storage():
    """The plugin storage: ``STORAGES["plugins"]``, else a ``FileSystemStorage`` in
    ``TABLE_DATA_DIR/plugins/``. ``ImproperlyConfigured`` when the host sets neither."""
    if STORAGE_KEY in settings.STORAGES:
        return storages[STORAGE_KEY]
    data_dir = getattr(settings, "TABLE_DATA_DIR", None)
    if not data_dir:
        raise ImproperlyConfigured(
            'Installed plugins need STORAGES["plugins"] or TABLE_DATA_DIR.'
        )
    # The files are served by the /plugins/ routes (§10.8), never under MEDIA_URL.
    return FileSystemStorage(location=Path(data_dir) / "plugins", base_url="/plugins/")


def plugins_root():
    """The plugin storage's local directory, which holds ``.staging/``, ``<id>/<version>/`` and
    ``g/<game>/<id>/<version>/``. Staging renames folders there, so the storage must be a
    ``FileSystemStorage`` (or a subclass): ``ImproperlyConfigured`` for any other."""
    storage = plugins_storage()
    if not isinstance(storage, FileSystemStorage):
        raise ImproperlyConfigured(
            'STORAGES["plugins"] must be a FileSystemStorage: installs rename folders in it.'
        )
    return Path(storage.path(""))

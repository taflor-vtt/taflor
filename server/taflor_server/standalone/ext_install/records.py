"""The ``ExtensionRecord`` rows of a standalone instance (SPEC §10.2): one per extension of
``extensions.lock`` and of ``[extensions] enabled`` in ``taflor.toml``, with the state this
server last saw. ``taflor serve`` brings them in line at each start (``sync``), and
``taflor extension install`` and ``remove`` change the one they touch.
"""

import os

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from taflor_server import extensions
from taflor_server.models import ExtensionRecord
from taflor_server.standalone import operator
from taflor_server.standalone.ext_install import lockfile

PENDING_RESTART = "pending-restart"
ACTIVE = "active"
INCOMPATIBLE = "incompatible"
FAILED = "failed"


def config_path():
    return operator.operator_file()


def _row(app, entry):
    return {
        "app_label": "",
        "ext_id": "",
        "version": entry.get("version", ""),
        "source": entry.get("source", ""),
        "origin": entry.get("origin", lockfile.ORIGIN_UI),
        "lock_hash": lock_hash(entry),
    }


def lock_hash(entry):
    """The sha256 of the entry's wheel: the built one's, or the first of its pinned line."""
    return lockfile.wheel_sha256(entry)


def state():
    """``{app: fields}`` for every extension of the lock and of ``[extensions] enabled``, with
    its status in this process: loaded (``active``, or what the loader found), left out, or
    incompatible in the lock."""
    data_dir = settings.TABLE_DATA_DIR
    lock = lockfile.read_lock(data_dir)
    enabled, _sources, config_safe = lockfile.operator_extensions(config_path())
    safe = lockfile.safe_mode(data_dir, config_safe, os.environ)
    loaded = {
        extension.app_name: extension for extension in extensions.all_extensions()
    }
    installed = set(settings.INSTALLED_APPS)
    rows = {app: _row(app, entry) for app, entry in lock["extensions"].items()}
    for app in enabled:
        rows.setdefault(app, _row(app, {"origin": lockfile.ORIGIN_OPERATOR}))
    for app, row in rows.items():
        entry = lock["extensions"].get(app, {})
        extension = loaded.get(app)
        if entry.get(lockfile.BLOCKED):
            row.update(status=FAILED, detail=blocked_detail(entry[lockfile.BLOCKED]))
        elif entry.get("status") == lockfile.INCOMPATIBLE:
            row.update(status=INCOMPATIBLE, detail=entry.get("detail", ""))
        elif extension is not None:
            row.update(
                status=extension.status,
                detail="; ".join(extension.reasons),
                app_label=extension.app_label,
                ext_id=extension.id,
                version=extension.version or row["version"],
            )
        elif app in installed:
            row.update(
                status=FAILED,
                detail="its AppConfig has no table_extension descriptor (SPEC §9.2)",
            )
        elif row["origin"] == lockfile.ORIGIN_OPERATOR and app not in enabled:
            row.update(
                status=FAILED,
                detail="taflor.toml installs it, but [extensions] enabled doesn't list it",
            )
        elif row["origin"] == lockfile.ORIGIN_UI and safe:
            row.update(status=FAILED, detail="safe mode is on, so it isn't loaded")
        else:
            row.update(
                status=FAILED,
                detail="it can't be imported. `taflor extension sync` installs it again.",
            )
    return rows


def sync():
    """Bring the rows in line with ``state()``: write each, delete those of extensions that are
    gone. Runs at the start, after the migrations."""
    rows = state()
    now = timezone.now()
    with transaction.atomic():
        ExtensionRecord.objects.exclude(app_name__in=rows).delete()
        for app, fields in rows.items():
            ExtensionRecord.objects.update_or_create(
                app_name=app, defaults={**fields, "updated_at": now}
            )
    return rows


def installed(app, entry):
    """``taflor extension install`` installed ``app``: it waits for the restart."""
    ExtensionRecord.objects.update_or_create(
        app_name=app,
        defaults={
            **_row(app, entry),
            "status": PENDING_RESTART,
            "detail": "",
            "updated_at": timezone.now(),
        },
    )


def blocked_detail(blocked):
    """The record's detail for a wheel the registry blocks as malware."""
    return (
        f"the registry blocks it as malware ({blocked.get('reason', '')}): it stays out "
        "from the next start. Remove it."
    )


def blocked(app, reason):
    """The registry blocked ``app``'s wheel as malware (``registry.block``)."""
    ExtensionRecord.objects.filter(app_name=app).update(
        status=FAILED,
        detail=blocked_detail({"reason": reason}),
        updated_at=timezone.now(),
    )


def removed(app):
    ExtensionRecord.objects.filter(app_name=app).delete()


SAFE_MODE_KEY = "security.safe_mode"


def keep_safe_mode_marker(sender, instance, **kwargs):
    """``post_save`` and ``post_delete`` of ``InstanceSetting``: the marker file mirrors the
    stored ``security.safe_mode``, so the settings see it at the next start without the
    database."""
    if instance.key != SAFE_MODE_KEY:
        return
    # post_save passes "created", post_delete doesn't: a deleted row is the default, off.
    on = "created" in kwargs and instance.value is True
    lockfile.write_safe_mode(settings.TABLE_DATA_DIR, on)

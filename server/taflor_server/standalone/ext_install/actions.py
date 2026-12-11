"""Installing and removing a server extension with everything around the pipeline (SPEC §9.5,
§10.7): the lock of ``extensions/``, the ``ExtensionRecord`` row, the audit row and, for a
removal, the backup and ``migrate <app> zero``. ``taflor extension`` and the management screen
(``standalone.manage_extensions``) both call these, so either does the same.

A removal takes the lock before it drops the extension's tables, so two removals of one app
never run ``migrate zero`` at once.
"""

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from taflor_server.installs import audit
from taflor_server.standalone.ext_install import lockfile, records, registry
from taflor_server.standalone.ext_install.pipeline import Pipeline, PipelineError

INSTALL = "extension.install"
#: An install that replaces the version of an app the lock has.
UPDATE = "extension.update"
REMOVE = "extension.remove"


class NotInstalled(PipelineError):
    """The lock has no such extension."""


class OperatorOwned(PipelineError):
    """``taflor.toml`` installs the extension, so only the file removes it."""


class NotLoaded(PipelineError):
    """The extension isn't loaded in this process, so its migrations can't be unapplied."""


def pipeline(runner=None):
    """The pipeline of this instance, refusing blocked wheels (``registry.vet``)."""
    return Pipeline(settings.TABLE_DATA_DIR, runner=runner, vet=registry.vet)


def install(
    source_text,
    *,
    actor=None,
    app=None,
    installed_by="",
    taken=(),
    address=None,
    runner=None,
):
    """Install ``source_text`` (``Pipeline._install``'s arguments) under the lock, then mark it
    pending a restart and write the audit row: ``extension.update`` when the lock had the app
    already, with the version before. ``(app, entry)``."""
    worker = pipeline(runner)
    with worker.locked():
        before = lockfile.read_lock(settings.TABLE_DATA_DIR)["extensions"]
        module, entry = worker._install(
            source_text,
            app=app,
            installed_by=installed_by,
            taken=taken,
            address=address,
        )
    records.installed(module, entry)
    detail = {"source": entry["source"], "version": entry["version"]}
    if module in before:
        detail["from"] = before[module].get("version", "")
    audit.record(
        UPDATE if module in before else INSTALL,
        actor=actor,
        target=module,
        detail=detail,
        sha256=records.lock_hash(entry),
    )
    return module, entry


def entry_of(app):
    """The lock entry of ``app`` that a removal may take out: ``NotInstalled`` or
    ``OperatorOwned`` otherwise."""
    entry = lockfile.read_lock(settings.TABLE_DATA_DIR)["extensions"].get(app)
    if entry is None:
        raise NotInstalled(f"{app} isn't installed (taflor extension list)")
    if entry.get("origin") == lockfile.ORIGIN_OPERATOR:
        raise OperatorOwned(
            f"taflor.toml installs {app}: take it out of [extensions] there"
        )
    return entry


def app_config(app):
    """The loaded ``AppConfig`` of the Django app ``app``, or None."""
    return next(
        (config for config in apps.get_app_configs() if config.name == app), None
    )


def has_tables(app):
    """Whether ``app`` has applied migrations. ``NotLoaded`` when it isn't loaded here."""
    config = app_config(app)
    if config is None:
        raise NotLoaded(
            f"{app} isn't loaded in this process (safe mode is on, or it can't be imported), "
            "so its tables can't be dropped"
        )
    applied = MigrationRecorder(connection).applied_migrations()
    return any(label == config.label for label, _name in applied)


def remove(app, *, actor=None, keep_data=False, backup=True, out=None, runner=None):
    """Remove ``app`` under the lock: unless ``keep_data``, first ``taflor backup`` (unless
    ``backup`` is false) and ``migrate <label> zero``, then the pipeline's removal, the record
    and the audit row. ``out`` gets the commands' output. Returns the lock entry."""
    worker = pipeline(runner)
    with worker.locked():
        entry = entry_of(app)
        if not keep_data and has_tables(app):
            if backup:
                call_command("backup", stdout=out, stderr=out)
            call_command(
                "migrate", app_config(app).label, "zero", interactive=False, stdout=out
            )
        worker._remove(app)
        registry.forget(entry)
    records.removed(app)
    audit.record(
        REMOVE,
        actor=actor,
        target=app,
        detail={"source": entry.get("source", ""), "keep_data": keep_data},
    )
    return entry

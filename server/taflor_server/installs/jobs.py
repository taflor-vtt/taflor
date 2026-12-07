"""Installs from the management UI as jobs (SPEC §11.1): a fetch may take a minute, so the
screen starts a ``PluginInstallJob`` and polls it.

- ``start`` writes the job and runs ``installs.services.install`` in a thread of this process.
  The job keeps the staged plugin (``Staged`` as JSON) and its review, so the commit takes them
  from the database, never from the form.
- ``check_update`` does the same for the on-demand update check (§10.7): it asks the plugin's
  source for a newer version and stages that, or ends as ``current``.
- ``staged_of`` gives the ``Staged`` back for ``services.commit`` and ``services.discard``.
- A job that runs longer than ``STALE_AFTER`` counts as failed: the process that ran it is
  gone. Staged jobs older than ``KEEP_STAGED`` are discarded when the next job starts, so
  abandoned reviews don't keep their files.

``TABLE_INSTALL_JOBS_INLINE = True`` runs the job in the request instead of a thread, for
tests, whose transaction a thread wouldn't see.
"""

import logging
import threading
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from taflor_server.installs import services
from taflor_server.models import Game, PluginInstallJob

logger = logging.getLogger(__name__)

#: How long a job may run before it counts as interrupted.
STALE_AFTER = timedelta(minutes=10)
#: How long a staged plugin waits for its review.
KEEP_STAGED = timedelta(days=1)


def _stored(staged):
    return {
        "plugin_id": staged.plugin_id,
        "version": staged.version,
        "kind": staged.kind,
        "tier": staged.tier,
        "source": staged.source,
        "sha256": staged.sha256,
        "verified": staged.verified,
        "manifest": staged.manifest,
        "path": str(staged.path),
        "game": staged.game.pk if staged.game is not None else None,
    }


def staged_of(job):
    """The ``services.Staged`` of a staged ``job``."""
    stored = dict(job.staged)
    game_id = stored.pop("game")
    return services.Staged(
        **{**stored, "path": Path(stored["path"])},
        game=Game.objects.get(pk=game_id) if game_id is not None else None,
    )


def _without_upload(source):
    return {key: value for key, value in source.items() if key != "upload"}


def start(source, *, actor, game=None):
    """A new job that installs ``source`` (``services.install``'s shape, an upload's bytes
    included) for ``actor``, into ``game`` if given. Runs it in a thread, or inline."""
    discard_abandoned()
    job = PluginInstallJob.objects.create(
        actor=actor, game=game, source=_without_upload(source)
    )
    _launch(job.pk, source)
    return job


def check_update(plugin_id, *, actor, game=None):
    """A new job that checks ``plugin_id``'s source for a newer version and stages it."""
    return start({"type": "update", "plugin": plugin_id}, actor=actor, game=game)


def _launch(job_id, source):
    if getattr(settings, "TABLE_INSTALL_JOBS_INLINE", False):
        run(job_id, source)
        return
    # The thread doesn't inherit the request's language: the job's lines are in the user's.
    language = translation.get_language()
    # After the commit, so the thread sees the job row.
    transaction.on_commit(
        lambda: threading.Thread(
            target=_run_in_thread,
            args=(job_id, source, language),
            name=f"taflor-install-{job_id}",
            daemon=True,
        ).start()
    )


def _run_in_thread(job_id, source, language=None):
    close_old_connections()
    try:
        with translation.override(language):
            run(job_id, source)
    finally:
        close_old_connections()


def run(job_id, source):
    """Fetch, validate and stage for the job ``job_id``, and keep the outcome on it."""
    job = PluginInstallJob.objects.select_related("actor", "game").get(pk=job_id)
    job.status = PluginInstallJob.RUNNING
    job.save(update_fields=["status", "updated_at"])
    try:
        if source.get("type") == "update":
            if not services.is_admin(job.actor) and job.game is None:
                raise services.Refused(
                    "permission", _("Only the instance admin updates plugins.")
                )
            version, source = services.update_source(source["plugin"], game=job.game)
            if version is None:
                job.status = PluginInstallJob.CURRENT
                job.save()
                return
            job.source = _without_upload(source)
        staged = services.install(source, actor=job.actor, game=job.game)
        job.staged = _stored(staged)
        job.review = services.review(staged)
        job.status = PluginInstallJob.STAGED
    except services.Refused as refused:
        job.status = PluginInstallJob.FAILED
        job.message = refused.message
        job.errors = refused.errors
    except Exception:  # noqa: BLE001 - the job must end, the log has the details
        logger.exception("Install job %s failed", job_id)
        job.status = PluginInstallJob.FAILED
        job.message = _("The install failed. The server log has the details.")
    job.save()


def is_stale(job):
    """Whether ``job`` still says it runs but its process is gone."""
    return (
        job.status in (PluginInstallJob.QUEUED, PluginInstallJob.RUNNING)
        and timezone.now() - job.updated_at > STALE_AFTER
    )


def discard_abandoned():
    """Discard staged plugins nobody reviewed within ``KEEP_STAGED``."""
    cutoff = timezone.now() - KEEP_STAGED
    for job in PluginInstallJob.objects.filter(
        status=PluginInstallJob.STAGED, updated_at__lt=cutoff
    ):
        finish(job, PluginInstallJob.DISCARDED)


def finish(job, status):
    """End a staged ``job`` as committed or discarded; a discard removes the staged files."""
    if status == PluginInstallJob.DISCARDED and job.staged:
        try:
            services.discard(staged_of(job))
        except Exception:  # noqa: BLE001 - a missing folder is gone already
            logger.warning("Discarding the staged files of job %s failed", job.pk)
    job.status = status
    job.save(update_fields=["status", "updated_at"])

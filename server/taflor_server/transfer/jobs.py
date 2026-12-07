"""Game imports from the management UI as jobs (SPEC §11.4): an import of a large archive takes
minutes, so the page starts a ``GameImportJob`` and polls it, as the plugin installs do.

- ``start`` writes the job for an archive the upload left in ``export.work_dir`` and runs
  ``importer.import_game`` in a thread of this process, with a page's migration budget
  (``migrations.shared_budget``). One import per user runs at a time (``busy``).
- The job removes the archive when it ends, whatever the outcome.
- A job that runs longer than ``STALE_AFTER`` counts as failed: the process that ran it is
  gone. ``start`` ends such jobs as failed and removes their archives.

``TABLE_IMPORT_JOBS_INLINE = True`` runs the job in the request instead of a thread, for tests,
whose transaction a thread wouldn't see.
"""

import logging
import threading
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from taflor_server.documents import migrations
from taflor_server.installs import audit
from taflor_server.models import GameImportJob
from taflor_server.transfer import importer
from taflor_server.transfer.archive import ImportRefused

logger = logging.getLogger(__name__)

#: How long an import may run before it counts as interrupted.
STALE_AFTER = timedelta(minutes=30)
GAME_IMPORT = "game.import"
RUNNING = (GameImportJob.QUEUED, GameImportJob.RUNNING)


def is_stale(job):
    """Whether ``job`` still says it runs but its process is gone."""
    return job.status in RUNNING and timezone.now() - job.updated_at > STALE_AFTER


def _remove(path):
    if path:
        Path(path).unlink(missing_ok=True)


def end_abandoned():
    """End the jobs whose process is gone as failed, and remove their archives."""
    cutoff = timezone.now() - STALE_AFTER
    for job in GameImportJob.objects.filter(status__in=RUNNING, updated_at__lt=cutoff):
        _remove(job.path)
        job.status = GameImportJob.FAILED
        job.path = ""
        job.save(update_fields=["status", "path", "updated_at"])


def busy(user):
    """Whether an import of ``user``'s runs."""
    end_abandoned()
    return GameImportJob.objects.filter(actor=user, status__in=RUNNING).exists()


def start(path, file_name, *, actor):
    """A new job that imports the archive at ``path`` for ``actor``. Runs it in a thread, or
    inline."""
    job = GameImportJob.objects.create(actor=actor, path=str(path), file_name=file_name)
    if getattr(settings, "TABLE_IMPORT_JOBS_INLINE", False):
        run(job.pk)
        job.refresh_from_db()
        return job
    language = translation.get_language()
    # After the commit, so the thread sees the job row.
    transaction.on_commit(
        lambda: threading.Thread(
            target=_run_in_thread,
            args=(job.pk, language),
            name=f"taflor-import-{job.pk}",
            daemon=True,
        ).start()
    )
    return job


def _run_in_thread(job_id, language=None):
    close_old_connections()
    try:
        with translation.override(language):
            run(job_id)
    finally:
        close_old_connections()


def run(job_id):
    """Import the job's archive and keep the outcome on it; the archive goes either way."""
    job = GameImportJob.objects.select_related("actor").get(pk=job_id)
    job.status = GameImportJob.RUNNING
    job.save(update_fields=["status", "updated_at"])
    try:
        with migrations.shared_budget():
            report = importer.import_game(job.path, job.actor)
        job.status = GameImportJob.DONE
        job.game = report.game
        job.report = report.as_dict()
        audit.record(
            GAME_IMPORT,
            actor=job.actor,
            target=report.game.key,
            game=report.game,
            detail={"file": job.file_name[:200], **job.report},
        )
    except ImportRefused as refused:
        job.status = GameImportJob.FAILED
        job.message = refused.message
        job.errors = refused.errors
    except Exception:  # noqa: BLE001 - the job must end, the log has the details
        logger.exception("Import job %s failed", job_id)
        job.status = GameImportJob.FAILED
        job.message = _("The import failed. The server log has the details.")
    finally:
        _remove(job.path)
        job.path = ""
    job.save()

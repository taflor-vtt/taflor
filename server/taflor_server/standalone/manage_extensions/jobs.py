"""Installs and removals of server extensions from the management UI as jobs: building a venv
takes minutes, so the screen starts a job and its page polls it.

A job is a JSON file in ``extensions/jobs/`` of the data directory, which every process of the
instance sees: ``id``, ``kind`` (``install`` or ``remove``), ``params``, ``actor``, ``status``
(``running``, ``done`` or ``failed``), ``message`` and ``result``. It runs in a thread of the
process that started it, which holds a lock on ``<id>.lock`` while it runs: a job that is
``running`` without that lock held stopped with its process (``is_stale``).

``TABLE_INSTALL_JOBS_INLINE = True`` runs the job in the request instead, for the tests.
"""

import fcntl
import json
import logging
import os
import re
import secrets
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.utils.translation import gettext as _

from taflor_server.standalone.ext_install import actions, lockfile
from taflor_server.standalone.ext_install.pipeline import PipelineError

logger = logging.getLogger(__name__)

INSTALL = "install"
REMOVE = "remove"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
#: How long a finished job's file stays.
KEEP_SECONDS = 24 * 60 * 60
JOB_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")


def folder():
    return lockfile.extensions_dir(settings.TABLE_DATA_DIR) / "jobs"


def path_of(job_id):
    return folder() / f"{job_id}.json"


def lock_path(job_id):
    return folder() / f"{job_id}.lock"


def get(job_id):
    """The job ``job_id`` as a dict, or None."""
    if not JOB_ID.fullmatch(job_id or ""):
        return None
    try:
        job = json.loads(path_of(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    job["stale"] = is_stale(job)
    return job


def save(job):
    folder().mkdir(parents=True, exist_ok=True)
    job = {key: value for key, value in job.items() if key != "stale"}
    job["updated"] = time.time()
    new = path_of(job["id"]).with_suffix(f".{os.getpid()}.new")
    new.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")
    os.replace(new, path_of(job["id"]))


def is_stale(job):
    """Whether ``job`` counts as running while no process runs it any more."""
    if job.get("status") != RUNNING:
        return False
    try:
        with open(lock_path(job["id"]), "a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(stream, fcntl.LOCK_UN)
    except BlockingIOError:
        return False
    except OSError:
        return True
    return True


def recent(limit=5):
    """The newest jobs, newest first."""
    if not folder().is_dir():
        return []
    found = []
    for path in folder().glob("*.json"):
        job = get(path.stem)
        if job is not None:
            found.append(job)
    found.sort(key=lambda job: job.get("created", 0), reverse=True)
    return found[:limit]


def running():
    """The job that runs now, or None."""
    return next(
        (
            job
            for job in recent(limit=50)
            if job["status"] == RUNNING and not job["stale"]
        ),
        None,
    )


def prune():
    """Delete the files of the jobs that ended more than ``KEEP_SECONDS`` ago."""
    if not folder().is_dir():
        return
    now = time.time()
    for path in folder().glob("*.json"):
        job = get(path.stem)
        if job is None or (
            (job["status"] != RUNNING or job["stale"])
            and now - job.get("updated", 0) > KEEP_SECONDS
        ):
            path.unlink(missing_ok=True)
            lock_path(path.stem).unlink(missing_ok=True)


def start(kind, params, *, actor):
    """A new job of ``kind`` with ``params`` for ``actor``, started. Returns its id."""
    prune()
    job = {
        "id": secrets.token_urlsafe(18),
        "kind": kind,
        "params": params,
        "actor": actor.get_username(),
        "actor_id": actor.pk,
        "status": RUNNING,
        "message": "",
        "result": {},
        "created": time.time(),
    }
    folder().mkdir(parents=True, exist_ok=True)
    # The lock before the file: a job is never "running" without it.
    stream = open(lock_path(job["id"]), "a")  # noqa: SIM115 - the job's thread closes it
    fcntl.flock(stream, fcntl.LOCK_EX)
    save(job)
    if getattr(settings, "TABLE_INSTALL_JOBS_INLINE", False):
        _run(job, stream)
    else:
        threading.Thread(
            target=_run_in_thread,
            args=(job, stream),
            name=f"taflor-extension-{job['id']}",
            daemon=True,
        ).start()
    return job["id"]


def _run_in_thread(job, stream):
    close_old_connections()
    try:
        _run(job, stream)
    finally:
        close_old_connections()


def _run(job, stream):
    from django.contrib.auth import get_user_model

    try:
        actor = get_user_model().objects.filter(pk=job["actor_id"]).first()
        params = job["params"]
        if job["kind"] == INSTALL:
            app, entry = actions.install(
                params["source"],
                actor=actor,
                app=params.get("app") or None,
                installed_by=job["actor"],
                taken=params.get("taken", ()),
                address=params.get("address"),
                runner=RUNNER,
            )
            job["result"] = {
                "app": app,
                "distribution": entry.get("distribution", ""),
                "version": entry.get("version", ""),
            }
        else:
            actions.remove(
                params["app"],
                actor=actor,
                keep_data=params.get("keep_data", False),
                runner=RUNNER,
            )
            job["result"] = {"app": params["app"]}
        job["status"] = DONE
    except PipelineError as error:
        job["status"], job["message"] = FAILED, str(error)
    except Exception:  # noqa: BLE001 - the job must end, the log has the details
        logger.exception("Extension job %s failed", job["id"])
        job["status"] = FAILED
        job["message"] = _("It failed. The server log has the details.")
    finally:
        save(job)
        fcntl.flock(stream, fcntl.LOCK_UN)
        stream.close()


#: The pipeline's runner (uv and git) for the jobs; the tests set another.
RUNNER = None

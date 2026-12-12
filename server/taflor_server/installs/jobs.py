"""Installs from the management UI as jobs (SPEC §11.1): a fetch may take a minute, so the
screen starts a ``PluginInstallJob`` and polls it.

- ``start`` writes the job and runs ``installs.services.install`` in a thread of this process.
  The job keeps the staged plugin (``Staged`` as JSON) and its review, so the commit takes them
  from the database, never from the form.
- ``start(..., one_click=tier)`` is the catalogue card's install button (§11.1): the job
  commits the plugin right after staging, as the card showed it, a plugin of ``tier``. When the
  staged plugin asks for more than the card could say (``held``), the job stops at the review
  as any other and keeps the reason in ``review["held"]``.
- ``check_update`` does the same for the on-demand update check (§10.7): it asks the plugin's
  source for a newer version and stages that, or ends as ``current``.
- ``staged_of`` gives the ``Staged`` back for ``services.commit`` and ``services.discard``.
- ``commit`` and ``discard`` end a staged job under a lock on its row, so a review submitted
  twice installs once and the job keeps the outcome of the first.
- A job that runs longer than ``STALE_AFTER`` counts as failed: the process that ran it is
  gone. When the next job starts (``discard_abandoned``), such jobs end as failed, staged jobs
  older than ``KEEP_STAGED`` are discarded, and folders in ``.staging/`` older than that which
  no staged job holds are removed, so abandoned reviews and dead jobs don't keep their files.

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

from taflor_server.installs import semver, services, staging
from taflor_server.installs.policy import TIER_MODULE
from taflor_server.installs.storage import plugins_root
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


def start(source, *, actor, game=None, one_click=None):
    """A new job that installs ``source`` (``services.install``'s shape, an upload's bytes
    included) for ``actor``, into ``game`` if given. Runs it in a thread, or inline.
    ``one_click``: the tier the catalogue card showed, to commit without the review."""
    discard_abandoned()
    job = PluginInstallJob.objects.create(
        actor=actor, game=game, source=_without_upload(source)
    )
    _launch(job.pk, source, one_click)
    return job


def check_update(plugin_id, *, actor, game=None):
    """A new job that checks ``plugin_id``'s source for a newer version and stages it."""
    return start({"type": "update", "plugin": plugin_id}, actor=actor, game=game)


def _launch(job_id, source, one_click=None):
    if getattr(settings, "TABLE_INSTALL_JOBS_INLINE", False):
        run(job_id, source, one_click)
        return
    # The thread doesn't inherit the request's language: the job's lines are in the user's.
    language = translation.get_language()
    # After the commit, so the thread sees the job row.
    transaction.on_commit(
        lambda: threading.Thread(
            target=_run_in_thread,
            args=(job_id, source, language, one_click),
            name=f"taflor-install-{job_id}",
            daemon=True,
        ).start()
    )


def _run_in_thread(job_id, source, language=None, one_click=None):
    close_old_connections()
    try:
        with translation.override(language):
            run(job_id, source, one_click)
    finally:
        close_old_connections()


def run(job_id, source, one_click=None):
    """Fetch, validate and stage for the job ``job_id``, and keep the outcome on it. With
    ``one_click`` (the tier the card showed), commit what was staged unless it is ``held``."""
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
        if one_click is not None:
            reason = held(job.review, one_click, services.available_versions(job.game))
            if reason:
                job.review["held"] = reason
            else:
                _commit_now(job, staged)
    except services.Refused as refused:
        job.status = PluginInstallJob.FAILED
        job.message = refused.message
        job.errors = refused.errors
    except Exception:  # noqa: BLE001 - the job must end, the log has the details
        logger.exception("Install job %s failed", job_id)
        job.status = PluginInstallJob.FAILED
        job.message = _("The install failed. The server log has the details.")
    job.save()


def held(review, tier, available=None):
    """Why a one-click install of a plugin whose card showed ``tier`` stops at the review
    (``review`` as ``services.review`` made it), or "": ``tier`` (it is of another tier),
    ``module`` (code for the table page wants the trust confirmation), ``asks`` (it asks for
    permissions, table capabilities or CSP origins, which the card can't show), ``requires``
    (a plugin it requires is missing from ``available``, ``services.available_versions``, or
    one it conflicts with is there: a catalogue doesn't list either), ``update`` (another
    version is installed: the review shows what changed and offers to move the games) or
    ``yanked``."""
    if review.get("tier") != tier:
        return "tier"
    if tier == TIER_MODULE:
        return "module"
    if review.get("permissions") or review.get("needs") or review.get("csp"):
        return "asks"
    available = available or {}
    if any(
        requirement(item, available)[0] != MET for item in review.get("requires") or ()
    ) or any(_has(available, item) for item in review.get("conflicts") or ()):
        return "requires"
    if review.get("update_of"):
        return "update"
    if review.get("yanked"):
        return "yanked"
    return ""


#: What ``requirement`` finds: the server has it in range, lacks it, or has other versions.
MET, MISSING, RANGE = "met", "missing", "range"
#: A ``requires`` entry's ``type`` for a server extension (§7.3, §9.2).
SERVER_EXTENSION = "server-extension"


def requirement(item, available):
    """Whether this server meets the ``requires`` entry ``item`` (``{"id", "version",
    "type"}``): ``(MET, versions)``, ``(MISSING, [])`` or ``(RANGE, versions)``, ``versions``
    being what it has. A plugin resolves against ``available`` (``services.available_versions``):
    any version for an empty range, and a bundled plugin always (its versions are None). A
    server extension resolves against the active extensions of this process, as a game's lock
    does (``locks._extension_problem``). Whether a game enables it comes later, when a game
    switches the plugin on."""
    wanted = item.get("version") or ""
    if item.get("type", "plugin") == SERVER_EXTENSION:
        from taflor_server import extensions

        extension = extensions.get(item["id"])
        if extension is None:
            return MISSING, []
        versions = [extension.version] if extension.version else []
    elif item["id"] not in available:
        return MISSING, []
    else:
        versions = available[item["id"]]
        if versions is None:
            return MET, []
    if not wanted or any(_satisfies(version, wanted) for version in versions):
        return MET, versions
    return RANGE, versions


def requirements(review, available):
    """The review's ``requires``, each with ``state`` and ``versions`` from ``requirement``,
    for the review screen."""
    found = []
    for item in review.get("requires") or ():
        state, versions = requirement(item, available)
        found.append(
            {
                **item,
                "extension": item.get("type", "plugin") == SERVER_EXTENSION,
                "state": state,
                "versions": ", ".join(versions),
            }
        )
    return found


def _satisfies(version, wanted):
    try:
        return semver.satisfies(version, wanted)
    except ValueError:
        return False


def _has(available, item):
    """Whether ``available`` has a version of the plugin ``item`` (``{"id", "version"}``,
    a ``conflicts`` entry) in its range."""
    return requirement({**item, "type": "plugin"}, available)[0] == MET


def _commit_now(job, staged):
    """Commit ``staged`` for the one-click ``job``: committed, or failed with the refusal and
    the staged files removed."""
    try:
        services.commit(staged, actor=job.actor)
    except services.Refused as refused:
        try:
            services.discard(staged)
        except Exception:  # noqa: BLE001 - the services removed it already
            pass
        job.status = PluginInstallJob.FAILED
        job.message = refused.message
        job.errors = refused.errors
        return
    job.status = PluginInstallJob.COMMITTED


def is_stale(job):
    """Whether ``job`` still says it runs but its process is gone."""
    return (
        job.status in (PluginInstallJob.QUEUED, PluginInstallJob.RUNNING)
        and timezone.now() - job.updated_at > STALE_AFTER
    )


def discard_abandoned():
    """Clean up after jobs nobody finishes: end the jobs whose process is gone (``is_stale``)
    as failed, discard staged plugins nobody reviewed within ``KEEP_STAGED``, and remove what
    is left in ``.staging/`` from before then that no staged job holds (a job that died while
    it staged). A job another request is committing right now is left alone."""
    now = timezone.now()
    cutoff = now - KEEP_STAGED
    # An empty message: the job screen says the install stopped, in the reader's language.
    PluginInstallJob.objects.filter(
        status__in=(PluginInstallJob.QUEUED, PluginInstallJob.RUNNING),
        updated_at__lt=now - STALE_AFTER,
    ).update(status=PluginInstallJob.FAILED, message="", updated_at=now)
    with transaction.atomic():
        for job in PluginInstallJob.objects.select_for_update(skip_locked=True).filter(
            status=PluginInstallJob.STAGED, updated_at__lt=cutoff
        ):
            finish(job, PluginInstallJob.DISCARDED)
    held = {
        Path(path).name
        for path in PluginInstallJob.objects.filter(
            status=PluginInstallJob.STAGED
        ).values_list("staged__path", flat=True)
        if isinstance(path, str)
    }
    for name in staging.sweep(plugins_root(), keep=held, before=cutoff):
        logger.info("Removed the abandoned staging folder %s", name)


def commit(job_id, *, actor, trust_code=False):
    """Commit the staged plugin of the job ``job_id`` (``services.commit``) and end the job,
    under a lock on its row; the new ``PluginRecord``. None when the job isn't staged (any
    more), as for the second of two submits of one review. A ``services.Refused`` ends the job
    as discarded (the services removed the files), except a missing trust confirmation, which
    keeps it staged."""
    refused = record = None
    with transaction.atomic():
        job = PluginInstallJob.objects.select_for_update().get(pk=job_id)
        if job.status != PluginInstallJob.STAGED:
            return None
        try:
            record = services.commit(staged_of(job), actor=actor, trust_code=trust_code)
        except services.Refused as error:
            refused = error
            if error.code != "trust":
                finish(job, PluginInstallJob.DISCARDED)
        else:
            finish(job, PluginInstallJob.COMMITTED)
    # Raised after the block, so the job's new status stays.
    if refused is not None:
        raise refused
    return record


def discard(job_id):
    """Discard the staged plugin of the job ``job_id`` under a lock on its row. A job that is
    no longer staged stays as it is."""
    with transaction.atomic():
        job = PluginInstallJob.objects.select_for_update().get(pk=job_id)
        if job.status == PluginInstallJob.STAGED:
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

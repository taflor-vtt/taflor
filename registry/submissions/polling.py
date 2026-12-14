"""The update polling (SPEC §10.12, "Updates and review"): every listing with a ``manifest``
URL is asked for its current version. A version the listing doesn't have goes through the
checks. A T0 to T2 version of a listed plugin or system is accepted at once, as ``ci``, when
the checks pass and its download is a release asset of the listing's source repository, as
the queue's rule asks (``registry_tools.promote``). A T3 version, any other download and anything with
an error wait in the queue: pushed to the branch pending, they would hold every later
acceptance until the maintainer's merge.

Server extension listings have no manifest URL: their new versions come through the form and
always wait for a maintainer.
"""

import logging
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from registry_tools import entries, promote
from submissions import checks, listings
from submissions.models import Submission

log = logging.getLogger(__name__)
# The highest tier that goes live without a maintainer: T2 (iframe).
AUTO_TIER = 2


def listed_plugins():
    """``(id, listing)`` of every plugin and system listing in the registry clone."""
    for path in sorted((Path(settings.REPO) / "plugins").glob("*.toml")):
        yield path.stem, entries.load(path)


def automatic(submission, listing):
    """Whether a polled version of ``listing`` may go live without a maintainer. A download
    that the queue's rule would refuse waits in the queue, with a warning that says why."""
    result = submission.result
    rank = result.get("tier_rank")
    if not (
        submission.state == Submission.State.REVIEW
        and not submission.errors
        and result.get("listed")
        and result.get("listing_status", "listed") != "blocked"
        and rank is not None
        and rank <= AUTO_TIER
    ):
        return False
    problem = promote.release_asset_problem(result.get("download"), listing.get("source", ""))
    if problem:
        result.setdefault("warnings", []).append(_("Not accepted automatically: %(problem)s.") % {"problem": problem})
        submission.save(update_fields=["result"])
        return False
    return True


def poll():
    """Poll every listing once. Returns ``(new, accepted)``: the submissions made, and those
    accepted automatically. The repo lock is held only to read the listings and for an
    Accept, not across the fetches."""
    with listings.repo_lock():
        listings.sync()
        listed = list(listed_plugins())
    made, accepted = [], []
    for plugin_id, data in listed:
        submission = poll_one(plugin_id, data)
        if submission is None:
            continue
        made.append(submission)
        if automatic(submission, data):
            try:
                listings.accept(
                    submission,
                    by="ci",
                    name=settings.GIT_BOT_NAME,
                    email=settings.GIT_BOT_EMAIL,
                )
            except listings.AcceptError as error:
                log.warning("%s %s: %s", plugin_id, submission.version, error)
                continue
            accepted.append(submission)
    return made, accepted


def poll_one(plugin_id, data):
    """The submission for a new version of one listing, checked, or None: nothing new, or
    nothing to check yet (logged, the next poll tries again)."""
    url = data.get("manifest")
    if not url or data.get("status") == "blocked":
        return None
    try:
        manifest = checks.fetch_json(url)
    except Exception as error:  # noqa: BLE001 (one listing's failure doesn't stop the rest)
        log.warning("%s: %s", plugin_id, error)
        return None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(version, str) or not version:
        log.warning("%s: %s has no version", plugin_id, url)
        return None
    if any(v["version"] == version for v in data.get("versions", [])):
        return None
    if Submission.objects.filter(plugin_id=plugin_id, version=version).exists():
        # Seen before: waiting, accepted (and not pulled yet) or rejected.
        return None
    if not isinstance(manifest.get("download"), str) or not isinstance(manifest.get("sha256"), str):
        # A manifest in a repository, ahead of its release: no archive to check yet.
        log.info("%s %s: %s names no download and sha256 yet", plugin_id, version, url)
        return None
    submission = Submission.objects.create(
        kind=Submission.Kind.SYSTEM if manifest.get("kind") == "system" else Submission.Kind.PLUGIN,
        origin=Submission.Origin.POLL,
        state=Submission.State.QUEUED,
        url=url,
        plugin_id=plugin_id,
        version=version,
    )
    try:
        checks.run(submission)
    except checks.NotYet as error:
        log.info("%s %s: not yet (%s)", plugin_id, version, error)
        submission.delete()
        return None
    if submission.result.get("id") and submission.result["id"] != plugin_id:
        submission.result.setdefault("errors", []).append(
            _("The manifest of the listing %(listing)s is the plugin %(id)s.")
            % {"listing": plugin_id, "id": submission.result["id"]}
        )
        # Kept as the listing's, so the next poll finds this version seen.
        submission.plugin_id = plugin_id
        submission.save()
    return submission

"""The maintainers' decisions: Accept and Reject a submission, Yank, Block and Lift a version.

Each one changes the database and writes an ``AuditEntry`` in one transaction. Before the
transaction ends, the index the change leads to is built and validated, so a change that would
break the index is undone. After it, ``index.write`` publishes the new index.
"""

import logging
from datetime import UTC, datetime

from django.db import transaction
from django.utils.translation import gettext as _

from submissions import index, mails
from submissions.models import AuditEntry, Listing, Submission, Version

log = logging.getLogger(__name__)

#: The listing fields the newest version's manifest sets (checks.listing_fields).
MANIFEST_FIELDS = ("kind", "title", "description", "category", "tags", "systems", "license")
#: What a version needs from the checks' result.
VERSION_FIELDS = ("version", "download", "sha256", "size", "tier")


class DecisionError(Exception):
    """The decision can't be made. The message is for the maintainer."""


def _publish():
    """Write the index after a decision. A failure here leaves the decision in place: the next
    decision or ``manage.py write_index`` writes it again."""
    try:
        index.write()
    except Exception:
        log.exception("the index wasn't written")


def _check_index():
    try:
        index.check(index.build())
    except index.InvalidIndex as error:
        raise DecisionError(_("The index would be invalid: %(error)s") % {"error": error}) from None


def _is_newest(listing, version):
    others = listing.versions.exclude(pk=version.pk).values_list("version", flat=True)
    return all(index.version_key(version.version) > index.version_key(other) for other in others)


def accept(submission, *, by, owner="", source=""):
    """List the version of ``submission``. ``owner`` and ``source`` are for a new listing.
    The newest version's manifest sets the listing's texts, kind, tags and licence, where it
    has them.

    A submission checked by the registry before the database has no listing fields. It can
    still become a version of a listing that is there (one ``import_listings`` brought), whose
    fields then stay as they are. A new listing needs them: such a submission is checked again
    first."""
    with transaction.atomic():
        submission = Submission.objects.select_for_update().get(pk=submission.pk)
        if not submission.acceptable:
            raise DecisionError(_("Only a checked submission without errors can be accepted."))
        result = submission.result
        fields = result.get("listing")
        listing = Listing.objects.select_for_update().filter(plugin_id=submission.plugin_id).first()
        if any(not result.get(name) for name in VERSION_FIELDS) or (fields is None and listing is None):
            raise DecisionError(_("This submission was checked by an older registry. Check it again first."))
        if listing is None:
            if not owner or not source:
                raise DecisionError(_("A new listing needs its owner and its source repository."))
            listing = Listing.objects.create(plugin_id=submission.plugin_id, owner=owner, source=source)
        if listing.versions.filter(version=result["version"]).exists():
            raise DecisionError(_("Version %(version)s is listed already.") % {"version": result["version"]})
        now = datetime.now(UTC)
        version = Version.objects.create(
            listing=listing,
            version=result["version"],
            download=result["download"],
            sha256=result["sha256"],
            size=result["size"],
            api=result.get("api") or "",
            tier=result["tier"],
            published=now,
            accepted_by=by,
            submission=submission,
        )
        if fields is not None and _is_newest(listing, version):
            # A field the manifest leaves out keeps its value: the category and tags of an
            # imported listing came from taflor/registry, not from a manifest.
            for field in MANIFEST_FIELDS:
                if fields.get(field):
                    setattr(listing, field, fields[field])
            listing.save()
        submission.state = Submission.State.ACCEPTED
        submission.decided_by = by
        submission.decided_at = now
        submission.save()
        AuditEntry.objects.create(
            by=by,
            action=AuditEntry.Action.ACCEPT,
            plugin_id=listing.plugin_id,
            version=version.version,
            submission=submission,
        )
        _check_index()
    _publish()
    mails.decided(submission)
    return version


def reject(submission, *, by, reason):
    with transaction.atomic():
        submission = Submission.objects.select_for_update().get(pk=submission.pk)
        if submission.state not in (Submission.State.REVIEW, Submission.State.QUEUED):
            raise DecisionError(_("Only an open submission can be rejected."))
        submission.state = Submission.State.REJECTED
        submission.decided_by = by
        submission.decided_at = datetime.now(UTC)
        submission.reason = reason
        submission.save()
        AuditEntry.objects.create(
            by=by,
            action=AuditEntry.Action.REJECT,
            plugin_id=submission.plugin_id,
            version=submission.version,
            reason=reason,
            submission=submission,
        )
    mails.decided(submission)
    return submission


def recheck(submission, *, by):
    """Put a submission back to the checks, for one checked before a fix upstream or by an
    older registry."""
    with transaction.atomic():
        submission = Submission.objects.select_for_update().get(pk=submission.pk)
        if submission.state != Submission.State.REVIEW:
            raise DecisionError(_("Only a submission that waits for review can be checked again."))
        submission.state = Submission.State.QUEUED
        submission.attempts = 0
        submission.save(update_fields=["state", "attempts"])
        AuditEntry.objects.create(
            by=by,
            action=AuditEntry.Action.RECHECK,
            plugin_id=submission.plugin_id,
            version=submission.version,
            submission=submission,
        )
    return submission


ACTIONS = {
    Version.Status.YANKED: AuditEntry.Action.YANK,
    Version.Status.BLOCKED: AuditEntry.Action.BLOCK,
    Version.Status.STABLE: AuditEntry.Action.LIFT,
}


def set_status(version, status, *, by, reason="", reason_type=""):
    """Yank, block or lift ``version``. A yank needs a reason, a block a reason and a
    reason type. Lifting makes it stable again and drops both from the version, and its
    optional reason goes only into the audit."""
    if status not in ACTIONS:
        raise DecisionError(_("Unknown status %(status)s.") % {"status": status})
    reason = reason.strip()
    if status != Version.Status.STABLE and not reason:
        raise DecisionError(_("A yank or a block needs a reason."))
    if status == Version.Status.BLOCKED and reason_type not in Version.ReasonType.values:
        raise DecisionError(_("A block needs its reason type."))
    with transaction.atomic():
        version = Version.objects.select_for_update().select_related("listing").get(pk=version.pk)
        if version.status == status == Version.Status.STABLE:
            raise DecisionError(_("The version is stable already."))
        version.status = status
        version.reason = reason if status != Version.Status.STABLE else ""
        version.reason_type = reason_type if status == Version.Status.BLOCKED else ""
        version.save()
        AuditEntry.objects.create(
            by=by,
            action=ACTIONS[status],
            plugin_id=version.listing.plugin_id,
            version=version.version,
            # A lift may give a reason too, for the record.
            reason=f"{reason_type}: {reason}" if status == Version.Status.BLOCKED else reason,
        )
        _check_index()
    _publish()
    return version

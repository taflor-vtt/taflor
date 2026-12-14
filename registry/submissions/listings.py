"""Accepting a submission: its listing or version goes into the queue's branch ``pending`` as
TOML (``registry_tools.entries``), committed with a sign-off and pushed with the deploy key. The
service never pushes to taflor/registry's main: the promote workflow moves main forward to
pending when ``registry_tools.promote`` allows it, and the maintainer merges everything else
(README.md, "The queue").

The clone at ``settings.REPO`` belongs to the service. Before every change it is reset to the
remote branch pending, with main merged in, so a failed push leaves nothing behind and the next
Accept starts clean. A lock file next to it (``<REPO>.lock``) keeps the web process and the cron
commands from using the clone at the same time.
"""

import contextlib
import fcntl
import os
import shlex
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext as _

from registry_tools import entries, promote
from submissions import checks, mails
from submissions.models import Submission


class AcceptError(Exception):
    """The listing couldn't be written or pushed. The message is for the maintainer."""


_held = threading.local()


@contextlib.contextmanager
def repo_lock():
    """The clone to the caller alone, across processes. Re-entrant within a thread."""
    depth = getattr(_held, "depth", 0)
    if depth:
        _held.depth = depth + 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    with open(f"{settings.REPO}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0
            fcntl.flock(lock, fcntl.LOCK_UN)


def git_env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if settings.GIT_SSH_KEY:
        command = [
            "ssh",
            "-i",
            settings.GIT_SSH_KEY,
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "BatchMode=yes",
        ]
        if settings.GIT_KNOWN_HOSTS:
            command += [
                "-o",
                f"UserKnownHostsFile={settings.GIT_KNOWN_HOSTS}",
                "-o",
                "StrictHostKeyChecking=yes",
            ]
        env["GIT_SSH_COMMAND"] = shlex.join(command)
    return env


def git(*args):
    try:
        done = subprocess.run(
            ["git", "-C", settings.REPO, *args],
            env=git_env(),
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        raise AcceptError(f"git {args[0]}: {(error.stderr or error.stdout).strip()}") from None
    except subprocess.TimeoutExpired:
        raise AcceptError(f"git {args[0]}: timed out") from None
    return done.stdout.strip()


#: Where the clone keeps the fetched main and pending.
MAIN_REF = "refs/registry/main"
PENDING_REF = "refs/registry/pending"


def sync():
    """The clone at the remote branch pending, without local changes, and with main merged in
    when pending doesn't contain it yet (a commit by the bot, pushed with the next change). A
    missing pending starts at main. Returns whether the clone is ahead of the remote pending."""
    upstream = settings.GIT_UPSTREAM or settings.GIT_REMOTE
    branch = settings.GIT_BRANCH
    git("fetch", "--quiet", "--no-tags", upstream, f"+refs/heads/{settings.GIT_UPSTREAM_BRANCH}:{MAIN_REF}")
    has_pending = bool(git("ls-remote", "--heads", settings.GIT_REMOTE, f"refs/heads/{branch}"))
    if has_pending:
        git("fetch", "--quiet", "--no-tags", settings.GIT_REMOTE, f"+refs/heads/{branch}:{PENDING_REF}")
    base = PENDING_REF if has_pending else MAIN_REF
    git("checkout", "--quiet", "--force", "-B", branch, base)
    git("reset", "--quiet", "--hard", base)
    git("clean", "--quiet", "-fdx")
    if not has_pending:
        return True
    if not promote.is_ancestor(settings.REPO, MAIN_REF, "HEAD"):
        try:
            git(
                "-c",
                f"user.name={settings.GIT_BOT_NAME}",
                "-c",
                f"user.email={settings.GIT_BOT_EMAIL}",
                "merge",
                "--quiet",
                "--no-edit",
                "--signoff",
                "-m",
                f"Merge {settings.GIT_UPSTREAM_BRANCH} into {branch}",
                MAIN_REF,
            )
        except AcceptError:
            with contextlib.suppress(AcceptError):
                git("merge", "--abort")
            raise AcceptError(
                _("The branch pending conflicts with main. Merge pending into main by hand, then accept again.")
            ) from None
    return git("rev-parse", "HEAD") != git("rev-parse", PENDING_REF)


def push():
    git("push", "--quiet", settings.GIT_REMOTE, f"HEAD:refs/heads/{settings.GIT_BRANCH}")


def held():
    """Why main can't simply move to the clone's HEAD (``registry_tools.promote``): empty when the
    promote workflow will move it."""
    try:
        _changed, problems = promote.check(settings.REPO, MAIN_REF, "HEAD")
    except subprocess.SubprocessError as error:
        return [f"git: {error}"]
    return problems


def listed_in(ref, submission):
    """Whether the listing at ``ref`` has the submission's version."""
    text = promote.text_at(settings.REPO, ref, f"{submission.section}/{submission.plugin_id}.toml")
    if text is None:
        return False
    try:
        data = entries.loads(text)
    except ValueError:
        return False
    versions = data.get("versions", [])
    return isinstance(versions, list) and any(
        isinstance(item, dict) and item.get("version") == submission.version for item in versions
    )


def refresh_pending():
    """Follow the pending acceptances: one whose version is in main is accepted, one that left
    pending without reaching main was taken back by a maintainer, the rest get the current
    reasons why they wait. Brings main into pending, as ``sync`` does. Cron runs it every
    minute through ``check_submissions``."""
    waiting = list(Submission.objects.filter(state=Submission.State.PENDING))
    if not waiting:
        return 0
    with repo_lock():
        if sync():
            push()
        reasons = held()
        for submission in waiting:
            if listed_in(MAIN_REF, submission):
                submission.state = Submission.State.ACCEPTED
                submission.held = []
            elif not listed_in("HEAD", submission):
                submission.state = Submission.State.REJECTED
                submission.reason = _("Taken out of the branch pending before the merge into main.")
                submission.held = []
            else:
                submission.held = reasons
            submission.save(update_fields=["state", "held", "reason"])
    return len(waiting)


def version_entry(submission, by, api=""):
    result = submission.result
    entry = {
        "version": result["version"],
        "download": result["download"],
        "sha256": result["sha256"],
        "size": result["size"],
        "reviewed": {"by": by, "at": datetime.now(UTC).replace(microsecond=0)},
    }
    # A plugin's api range where its manifest has one, an extension's from the maintainer.
    if api or result.get("api"):
        entry["api"] = api or result["api"]
    if submission.kind == Submission.Kind.EXTENSION:
        entry["dependencies"] = list(result.get("requires_dist", []))
    else:
        entry["tier"] = result["tier"]
    return entry


def new_listing(submission, *, owner, source, title=""):
    result = submission.result
    data = {"owner": owner, "source": source}
    if result.get("manifest_url"):
        data["manifest"] = result["manifest_url"]
    if submission.kind == Submission.Kind.EXTENSION:
        data["package"] = result["package"]
        # A plugin's title comes from its manifest, an extension's from here.
        title = title or result.get("title", "")
        if title:
            data["title"] = {"en": title}
    return data


def accept(submission, *, by, name, email, owner="", source="", plugin_id="", api="", title=""):
    """Write the listing or version of ``submission``, commit it as ``name <email>`` with a
    sign-off and push it. ``by`` is the ``reviewed.by`` value: the maintainer's user name, or
    ``ci``. ``owner``, ``source`` (and ``plugin_id`` for an extension) are for a new listing.
    ``api`` and, for a new listing, ``title`` are a server extension's, which its wheel
    doesn't name."""
    with repo_lock():
        # Under the lock: a second maintainer's click finds it accepted already.
        submission.refresh_from_db()
        if submission.state != Submission.State.REVIEW or submission.errors:
            raise AcceptError(_("Only a checked submission without errors can be accepted."))
        commit = _commit(submission, by, name, email, owner, source, plugin_id, api, title)
    mails.decided(submission)
    return commit


def _commit(submission, by, name, email, owner, source, plugin_id, api, title):
    plugin_id = plugin_id or submission.plugin_id
    version = submission.result["version"]
    sync()
    try:
        path = checks.listing_path(submission.section, plugin_id)
    except ValueError as error:
        raise AcceptError(str(error)) from None
    entry = version_entry(submission, by, api)
    if path.is_file():
        data = entries.load(path)
        try:
            data = entries.add_version(data, entry)
        except ValueError as error:
            raise AcceptError(str(error)) from None
        message = f"{plugin_id} {version}"
    else:
        if not owner or not source:
            raise AcceptError(_("A new listing needs its owner and its source repository."))
        data = new_listing(submission, owner=owner, source=source, title=title)
        data["versions"] = [entry]
        message = f"New listing: {plugin_id} {version}"
    problems = entries.problems(data, section=submission.section, id=plugin_id)
    if problems:
        raise AcceptError("; ".join(problems))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entries.dump(data), encoding="utf-8")
    relative = str(path.relative_to(Path(settings.REPO)))
    git("add", "--", relative)
    git(
        "-c",
        f"user.name={name}",
        "-c",
        f"user.email={email}",
        "commit",
        "--quiet",
        "--signoff",
        "-m",
        f"{message}\n\nAccepted by {by}: {submission.url}",
    )
    commit = git("rev-parse", "HEAD")
    try:
        push()
    except AcceptError:
        sync()
        raise
    with transaction.atomic():
        submission.state = Submission.State.PENDING
        submission.held = held()
        submission.plugin_id = plugin_id
        submission.decided_by = by
        submission.decided_at = datetime.now(UTC)
        submission.commit = commit
        submission.save()
    return commit


def reject(submission, *, by, reason):
    submission.state = Submission.State.REJECTED
    submission.decided_by = by
    submission.decided_at = datetime.now(UTC)
    submission.reason = reason
    submission.save()
    mails.decided(submission)

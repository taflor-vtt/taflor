from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from submissions import checks, decisions, limits, mails
from submissions.forms import AcceptForm, RejectForm, StatusForm, SubmitForm
from submissions.models import AuditEntry, Listing, LoginFailure, Submission, Version

# -- the public form -----------------------------------------------------------


def submit(request):
    if request.method == "POST":
        form = SubmitForm(request.POST)
        if limits.form_flooded():
            return render(request, "submissions/limited.html", status=429)
        if form.is_valid():
            if form.cleaned_data["website"]:
                # A bot: it sees the same page as a person, and nothing is stored or sent.
                return redirect("submit-sent")
            sender = limits.sender_of(form.cleaned_data["email"])
            if limits.mailed_often(sender):
                # No more mails to one mailbox than this a day, whoever fills in the form.
                return redirect("submit-sent")
            submission = Submission.objects.create(
                url=form.cleaned_data["url"],
                kind=form.cleaned_data["kind"],
                email=form.cleaned_data["email"],
                note=form.cleaned_data["note"],
                language=translation.get_language() or "en",
                sender=sender,
            )
            mails.confirm(submission)
            return redirect("submit-sent")
    else:
        form = SubmitForm()
    return render(request, "submissions/submit.html", {"form": form})


def sent(request):
    return render(request, "submissions/sent.html", {"hours": settings.CONFIRM_HOURS})


def expired(submission):
    return submission.state == Submission.State.UNCONFIRMED and submission.created < datetime.now(UTC) - timedelta(
        hours=settings.CONFIRM_HOURS
    )


def confirm(request, token):
    """GET shows a button, POST confirms: a mail scanner that opens the link confirms
    nothing."""
    submission = get_object_or_404(Submission, token=token, origin=Submission.Origin.FORM)
    if submission.state != Submission.State.UNCONFIRMED:
        return redirect("submit-status", token=token)
    if expired(submission):
        return render(request, "submissions/expired.html", status=410)
    if request.method == "POST":
        submission.state = Submission.State.QUEUED
        submission.confirmed_at = datetime.now(UTC)
        submission.save()
        return redirect("submit-status", token=token)
    return render(request, "submissions/confirm.html", {"submission": submission})


def status(request, token):
    submission = get_object_or_404(Submission, token=token, origin=Submission.Origin.FORM)
    return render(request, "submissions/status.html", {"submission": submission})


# -- the review ----------------------------------------------------------------


@staff_member_required(login_url="review-login")
def queue(request):
    waiting = Submission.objects.filter(state=Submission.State.REVIEW).order_by("created")
    pending = Submission.objects.filter(state=Submission.State.QUEUED).order_by("created")
    decided = Submission.objects.filter(state__in=[Submission.State.ACCEPTED, Submission.State.REJECTED]).order_by(
        "-decided_at"
    )[:30]
    return render(request, "submissions/queue.html", {"waiting": waiting, "pending": pending, "decided": decided})


@staff_member_required(login_url="review-login")
def detail(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    current = checks.listing_of(submission.plugin_id)
    return render(
        request,
        "submissions/detail.html",
        {
            "submission": submission,
            "listing": current,
            "versions": sorted_versions(current) if current else [],
            "accept_form": AcceptForm(initial={"source": source_guess(submission)}),
            "reject_form": RejectForm(initial={"reason": "\n".join(submission.errors)}),
        },
    )


def sorted_versions(listing):
    return sorted(listing.versions.all(), key=lambda v: checks.version_key(v.version), reverse=True)


def source_guess(submission):
    marker = "/releases/download/"
    return submission.url.split(marker)[0] if marker in submission.url else ""


@require_POST
@staff_member_required(login_url="review-login")
def accept(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    form = AcceptForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Check the fields of the acceptance."))
        return redirect("review-detail", pk=pk)
    try:
        version = decisions.accept(
            submission,
            by=request.user.get_username(),
            owner=form.cleaned_data["owner"],
            source=form.cleaned_data["source"],
        )
    except decisions.DecisionError as error:
        messages.error(request, _("Not accepted: %(error)s") % {"error": error})
        return redirect("review-detail", pk=pk)
    messages.success(request, _("%(version)s is listed in the index now.") % {"version": version})
    return redirect("review-queue")


@require_POST
@staff_member_required(login_url="review-login")
def reject(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    form = RejectForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("A rejection needs a reason."))
        return redirect("review-detail", pk=pk)
    try:
        decisions.reject(submission, by=request.user.get_username(), reason=form.cleaned_data["reason"])
    except decisions.DecisionError as error:
        messages.error(request, str(error))
        return redirect("review-detail", pk=pk)
    messages.success(request, _("Rejected."))
    return redirect("review-queue")


@require_POST
@staff_member_required(login_url="review-login")
def recheck(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    try:
        decisions.recheck(submission, by=request.user.get_username())
    except decisions.DecisionError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Back to the checks. The next run of check_submissions checks it again."))
    return redirect("review-detail", pk=pk)


@staff_member_required(login_url="review-login")
def listings(request):
    return render(request, "submissions/listings.html", {"listings": Listing.objects.prefetch_related("versions")})


@staff_member_required(login_url="review-login")
def listing(request, plugin_id):
    current = get_object_or_404(Listing, plugin_id=plugin_id)
    return render(
        request,
        "submissions/listing.html",
        {
            "listing": current,
            "versions": sorted_versions(current),
            "audit": AuditEntry.objects.filter(plugin_id=current.plugin_id)[:100],
            "reason_types": Version.ReasonType.choices,
        },
    )


@require_POST
@staff_member_required(login_url="review-login")
def version_status(request, plugin_id, version):
    current = get_object_or_404(Version, listing__plugin_id=plugin_id, version=version)
    form = StatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Check the fields."))
        return redirect("review-listing", plugin_id=plugin_id)
    try:
        decisions.set_status(
            current,
            form.cleaned_data["status"],
            by=request.user.get_username(),
            reason=form.cleaned_data["reason"],
            reason_type=form.cleaned_data["reason_type"],
        )
    except decisions.DecisionError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("%(version)s changed. The index shows it now.") % {"version": current})
    return redirect("review-listing", plugin_id=plugin_id)


class Login(LoginView):
    """The maintainers' login, throttled per user name and per known browser
    (``limits``): after ``LOGIN_FAILURES`` failed attempts in ``LOGIN_WINDOW_MINUTES`` it
    answers 429 until the oldest of them is old enough. The check comes before the password
    hash, so a flood costs no hashing."""

    def post(self, request, *args, **kwargs):
        name = request.POST.get("username", "")[:150]
        self.bucket = limits.login_bucket(request, name)
        if limits.login_blocked(*self.bucket):
            context = {"minutes": settings.LOGIN_WINDOW_MINUTES}
            return render(request, "submissions/login_limited.html", context, status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        limits.remember_device(self.request, response, form.get_user().get_username())
        return response

    def form_invalid(self, form):
        scope, key = self.bucket
        LoginFailure.objects.create(scope=scope, key=key)
        return super().form_invalid(form)

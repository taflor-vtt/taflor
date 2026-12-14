from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from submissions import checks, limits, listings, mails
from submissions.forms import AcceptForm, RejectForm, SubmitForm
from submissions.models import LoginFailure, Submission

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
    # The newest one's reasons are the branch's current ones.
    merging = list(Submission.objects.filter(state=Submission.State.PENDING).order_by("decided_at"))
    decided = Submission.objects.filter(state__in=[Submission.State.ACCEPTED, Submission.State.REJECTED]).order_by(
        "-decided_at"
    )[:30]
    return render(
        request,
        "submissions/queue.html",
        {"waiting": waiting, "pending": pending, "merging": merging, "decided": decided},
    )


@staff_member_required(login_url="review-login")
def detail(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    current = None
    if submission.plugin_id:
        current = checks.listing(submission.section, submission.plugin_id)
    accept_form = AcceptForm(
        initial={
            "plugin_id": submission.plugin_id,
            "owner": "",
            "source": source_guess(submission),
            "api": previous_api(current),
            "title": submission.result.get("title", ""),
        }
    )
    return render(
        request,
        "submissions/detail.html",
        {
            "submission": submission,
            "listing": current,
            "accept_form": accept_form,
            "reject_form": RejectForm(initial={"reason": "\n".join(submission.errors)}),
        },
    )


def previous_api(current):
    """The API range of the newest listed version, the likely one of a new extension version."""
    version = checks.newest(current)
    return version.get("api", "") if version else ""


def source_guess(submission):
    url = submission.result.get("manifest_url") or submission.url
    marker = "/releases/download/"
    if marker in url:
        return url.split(marker)[0]
    if "/raw/" in url:
        return url.split("/raw/")[0]
    return ""


def maintainer(request):
    user = request.user
    return {
        "by": user.get_username(),
        "name": user.get_full_name() or user.get_username(),
        "email": user.email or settings.GIT_BOT_EMAIL,
    }


@require_POST
@staff_member_required(login_url="review-login")
def accept(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    form = AcceptForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Check the fields of the acceptance."))
        return redirect("review-detail", pk=pk)
    try:
        commit = listings.accept(
            submission,
            owner=form.cleaned_data["owner"],
            source=form.cleaned_data["source"],
            plugin_id=form.cleaned_data["plugin_id"] if submission.result.get("id_guessed") else "",
            api=form.cleaned_data["api"],
            title=form.cleaned_data["title"],
            **maintainer(request),
        )
    except listings.AcceptError as error:
        messages.error(request, _("Not accepted: %(error)s") % {"error": error})
        return redirect("review-detail", pk=pk)
    submission.refresh_from_db()
    if submission.held:
        messages.success(
            request,
            _("Accepted and pushed to pending as %(commit)s. It waits for your merge into main on lorebase.")
            % {"commit": commit[:10]},
        )
    else:
        messages.success(
            request,
            _("Accepted and pushed to pending as %(commit)s. CI moves it into main within minutes.")
            % {"commit": commit[:10]},
        )
    return redirect("review-queue")


@require_POST
@staff_member_required(login_url="review-login")
def reject(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    form = RejectForm(request.POST)
    if submission.state not in (Submission.State.REVIEW, Submission.State.QUEUED) or not form.is_valid():
        messages.error(request, _("A rejection needs a reason, and the submission must be open."))
        return redirect("review-detail", pk=pk)
    listings.reject(submission, by=request.user.get_username(), reason=form.cleaned_data["reason"])
    messages.success(request, _("Rejected."))
    return redirect("review-queue")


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

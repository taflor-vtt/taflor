"""The Security screen (SPEC §11.1), for instance admins only.

It shows the install policy as ``policy()`` reads it, with each locked key
read-only and the one who set it ("set by the operator"). A POST saves the
keys that aren't locked and changed, each with an audit row
``setting.change``; a locked key stays as it is whatever the POST says.
"""

from django.shortcuts import redirect
from django.views.decorators.http import require_http_methods

from taflor_server.installs import audit
from taflor_server.installs.policy import policy
from taflor_server.manage.access import manage_view
from taflor_server.manage.security import store
from taflor_server.manage.security.forms import FIELDS, SecurityForm
from taflor_server.manage.views import render_page

SETTING_CHANGE = "setting.change"


@require_http_methods(["GET", "HEAD", "POST"])
@manage_view()
def security(request):
    current = policy()
    where = store.current()
    form = SecurityForm(
        request.POST if request.method == "POST" else None,
        current=current,
        store=where,
    )
    if request.method == "POST" and form.is_valid():
        for key, (old, new) in form.changes(current).items():
            # Asked again at the write: a key the operator locked meanwhile stays.
            if where.lock(key):
                continue
            where.save(key, new)
            audit.record(
                SETTING_CHANGE,
                actor=request.user,
                target=key,
                detail={"from": old, "to": new},
            )
        return redirect(f"{request.path}?saved=1")
    return render_page(
        request,
        "taflor_manage/security.html",
        {
            "section": "security",
            "form": form,
            "fields": [
                {"field": form[name], "lock": form.locks.get(name)} for name in FIELDS
            ],
            "editable": len(form.locks) < len(FIELDS),
            "saved": request.method == "GET" and request.GET.get("saved") == "1",
            "safe_mode": current.safe_mode,
        },
        status=400 if form.is_bound else 200,
    )

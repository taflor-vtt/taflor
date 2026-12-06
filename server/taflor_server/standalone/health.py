"""``/healthz`` of the standalone instance (SPEC §2.6): the container's ``HEALTHCHECK`` and a
load balancer ask it. 200 with ``{"status": "ok", "checks": {name: state}}`` while every check of
``checks.HEALTH`` holds (the database, the data directory, the disk, Redis if used), 503 with
``"status": "fail"`` otherwise. The answer names no paths, sizes or errors: those go to the log
and to ``taflor doctor``.
"""

import logging

from django.http import JsonResponse
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from taflor_server.standalone import checks

logger = logging.getLogger(__name__)


@never_cache
@require_safe
def healthz(request):
    results = checks.run(checks.HEALTH)
    ok = checks.healthy(results)
    for result in results:
        if result.status == checks.FAIL:
            logger.warning("health: %s fails: %s", result.name, result.detail)
    return JsonResponse(
        {
            "status": "ok" if ok else "fail",
            "checks": {result.name: result.status for result in results},
        },
        status=200 if ok else 503,
    )


urlpatterns = [path("healthz", healthz, name="healthz")]

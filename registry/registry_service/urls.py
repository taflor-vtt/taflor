from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.i18n import set_language

from submissions import views

urlpatterns = [
    path("registry/submit/", views.submit, name="submit"),
    path("registry/submit/sent/", views.sent, name="submit-sent"),
    path("registry/submit/confirm/<str:token>/", views.confirm, name="submit-confirm"),
    path("registry/submit/status/<str:token>/", views.status, name="submit-status"),
    path("registry/language/", set_language, name="set-language"),
    path("registry/review/", views.queue, name="review-queue"),
    path("registry/review/<int:pk>/", views.detail, name="review-detail"),
    path("registry/review/<int:pk>/accept/", views.accept, name="review-accept"),
    path("registry/review/<int:pk>/reject/", views.reject, name="review-reject"),
    path("registry/review/<int:pk>/recheck/", views.recheck, name="review-recheck"),
    path("registry/review/listings/", views.listings, name="review-listings"),
    path("registry/review/listings/<str:plugin_id>/", views.listing, name="review-listing"),
    path(
        "registry/review/listings/<str:plugin_id>/<str:version>/status/",
        views.version_status,
        name="review-version-status",
    ),
    path(
        "registry/review/login/",
        views.Login.as_view(template_name="submissions/login.html"),
        name="review-login",
    ),
    path("registry/review/logout/", auth_views.LogoutView.as_view(), name="review-logout"),
]

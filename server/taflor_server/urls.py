from django.urls import path, re_path

from taflor_server import csp, extensions, views
from taflor_server.documents import views as document_views
from taflor_server.installs import serve
from taflor_server.installs.serve import GAME, PATH, PLUGIN_ID, VERSION

app_name = "table"

urlpatterns = [
    path("<int:pk>/", views.TableDetailView.as_view(), name="detail"),
    path("<int:pk>/dice-log/", views.TableDiceLogView.as_view(), name="dice_log"),
    path("<int:pk>/upload/", views.TableUploadView.as_view(), name="upload"),
    path(
        "<int:pk>/objects/<uuid:object_id>/file/",
        views.TableObjectFileView.as_view(),
        name="object_file",
    ),
    path("<int:pk>/cloth/", views.TableClothView.as_view(), name="cloth"),
    path("<int:pk>/sources/", views.TableSourcesView.as_view(), name="sources"),
    path("<int:pk>/props/", views.TablePropsView.as_view(), name="props"),
    path(
        "<int:pk>/portrait/<uuid:object_id>/",
        views.TablePortraitView.as_view(),
        name="portrait",
    ),
    # The HTTP API (§6.9).
    path(
        "api/v2/tables/<int:pk>/library/<str:provider>/",
        views.TableLibraryView.as_view(),
        name="library",
    ),
    path(
        "api/v2/tables/<int:pk>/library/<str:provider>/<str:action>/",
        views.TableLibraryView.as_view(),
        name="library_action",
    ),
    # Documents (§6.9).
    path(
        "api/v2/tables/<int:pk>/docs/",
        document_views.DocListView.as_view(),
        name="docs",
    ),
    path(
        "api/v2/tables/<int:pk>/docs/<uuid:doc>/",
        document_views.DocView.as_view(),
        name="doc",
    ),
    path(
        "api/v2/tables/<int:pk>/docs/<uuid:doc>/access/",
        document_views.DocAccessView.as_view(),
        name="doc_access",
    ),
    path(
        "api/v2/tables/<int:pk>/docs/<uuid:doc>/image/",
        document_views.DocImageView.as_view(),
        name="doc_image",
    ),
    path("dice-preferences/", views.DicePreferencesView.as_view(), name="dice_prefs"),
    path("preferences/", views.TablePreferencesView.as_view(), name="prefs"),
    # Violations of the table page's Content Security Policy (§10.9).
    path("csp-report/", csp.report_view, name="csp_report"),
    # Installed plugins and their frame pages (§10.8). Plugin ids have two characters at
    # least, so "g" is never one.
    re_path(
        rf"^plugins/g/{GAME}/{PLUGIN_ID}/{VERSION}/{PATH}$",
        serve.plugin_game_file,
        name="plugin_game_file",
    ),
    re_path(
        rf"^plugins/{PLUGIN_ID}/{VERSION}/{PATH}$",
        serve.plugin_file,
        name="plugin_file",
    ),
    re_path(
        rf"^plugin-frames/{PLUGIN_ID}/{VERSION}/{PATH}$",
        serve.plugin_frame,
        name="plugin_frame",
    ),
]

# The active server extensions' URLs, each at x/<id>/ (SPEC §9.2).
urlpatterns += extensions.url_patterns()

from django.urls import path

from taflor_server import csp, views

app_name = "table"

urlpatterns = [
    path("<int:pk>/", views.TableDetailView.as_view(), name="detail"),
    path("<int:pk>/dice-log/", views.TableDiceLogView.as_view(), name="dice_log"),
    path("<int:pk>/upload/", views.TableUploadView.as_view(), name="upload"),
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
    path("dice-preferences/", views.DicePreferencesView.as_view(), name="dice_prefs"),
    path("preferences/", views.TablePreferencesView.as_view(), name="prefs"),
    # Violations of the table page's Content Security Policy (§10.9).
    path("csp-report/", csp.report_view, name="csp_report"),
]

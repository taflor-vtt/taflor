"""The character pages, mounted at ``g/<game>/characters/`` (design-ex §5)."""

from django.urls import path

from taflor_server.standalone.characters import views

app_name = "characters"

urlpatterns = [
    path("", views.character_list, name="list"),
    path("new/", views.new, name="new"),
    path("<int:pk>/edit/", views.edit, name="edit"),
    path("<int:pk>/delete/", views.delete, name="delete"),
    path("<int:pk>/sheet/", views.sheet, name="sheet"),
    path("<int:pk>/sheet/health/", views.sheet_health, name="sheet_health"),
    path("<int:pk>/sheet/condition/", views.sheet_condition, name="sheet_condition"),
    path("<int:pk>/sheet/roll/", views.sheet_roll, name="sheet_roll"),
]

"""The ``game-account`` auth method (SPEC §4.1, §4.2): the per-game login
``g/<game>/login/`` and the password change. Mounted at the root.
"""

from django.urls import path

from taflor_server.standalone.accounts import views

app_name = "accounts"

urlpatterns = [
    path("g/<slug:game>/login/", views.login_view, name="login"),
    path("g/<slug:game>/password/", views.password_change_view, name="password_change"),
]

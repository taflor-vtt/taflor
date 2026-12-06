"""The test project's URLs plus a host's own address of the table page, as a host mounts it
(``TableDetailView`` with ``table_kwarg`` and ``host_redirect=False``)."""

from django.urls import include, path

from taflor_server.views import TableDetailView

urlpatterns = [
    path(
        "desk/plots/<int:plot>/table/<int:table_pk>/",
        TableDetailView.as_view(table_kwarg="table_pk", host_redirect=False),
        name="desk_table",
    ),
    path("", include("taflor_server.standalone.urls")),
]

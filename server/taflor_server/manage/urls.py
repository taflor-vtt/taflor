"""The management UI's URLs (SPEC §11). A host mounts them under a path of its choice:
``path("manage/", include("taflor_server.manage.urls"))``."""

from django.urls import path

from taflor_server.manage import views
from taflor_server.manage.games import views as games
from taflor_server.manage.plugins import views as plugins
from taflor_server.manage.props import views as props
from taflor_server.manage.security import views as security
from taflor_server.manage.systems import views as systems

app_name = "manage"

urlpatterns = [
    path("", views.index, name="index"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/health/", views.health_part, name="health"),
    path("audit/", views.audit, name="audit"),
    path("styleguide/", views.styleguide, name="styleguide"),
    path("games/", games.games, name="games"),
    path("games/new/", games.new_game, name="new_game"),
    path("games/update-all/", games.update_all, name="update_all"),
    path("games/import/", games.import_game, name="game_import"),
    path("games/import/<uuid:job_id>/", games.import_job, name="game_import_job"),
    path(
        "games/import/<uuid:job_id>/status/",
        games.import_job_status,
        name="game_import_job_status",
    ),
    path("games/g/<slug:key>/", games.game, name="game"),
    path("games/g/<slug:key>/plugins/", games.plugin, name="game_plugin"),
    path("games/g/<slug:key>/skin/", games.skin, name="game_skin"),
    path("games/g/<slug:key>/remove/", games.remove, name="game_remove"),
    path("games/g/<slug:key>/archive/", games.archive, name="game_archive"),
    path("games/g/<slug:key>/export/", games.export_game, name="game_export"),
    path("games/g/<slug:key>/system/", games.system, name="game_system"),
    path("games/g/<slug:key>/documents/", games.documents, name="game_documents"),
    path(
        "games/g/<slug:key>/documents/<uuid:document_id>/access/",
        games.document_access,
        name="game_document_access",
    ),
    path("systems/", systems.systems, name="systems"),
    path("plugins/", plugins.installed, name="plugins"),
    path("plugins/install/", plugins.install, name="plugin_install"),
    path("plugins/install/catalogue/", plugins.catalogue, name="plugin_catalogue"),
    path("plugins/jobs/<uuid:job_id>/", plugins.job, name="plugin_job"),
    path(
        "plugins/jobs/<uuid:job_id>/status/",
        plugins.job_status,
        name="plugin_job_status",
    ),
    path(
        "plugins/jobs/<uuid:job_id>/commit/",
        plugins.job_commit,
        name="plugin_job_commit",
    ),
    path(
        "plugins/jobs/<uuid:job_id>/discard/",
        plugins.job_discard,
        name="plugin_job_discard",
    ),
    path("plugins/<slug:plugin_id>/", plugins.detail, name="plugin"),
    path(
        "plugins/<slug:plugin_id>/games/", plugins.move_games, name="plugin_move_games"
    ),
    path(
        "plugins/<slug:plugin_id>/games/<slug:game_key>/",
        plugins.pin_game,
        name="plugin_pin_game",
    ),
    path(
        "plugins/<slug:plugin_id>/disable/",
        plugins.disable_everywhere,
        name="plugin_disable_everywhere",
    ),
    path(
        "plugins/<slug:plugin_id>/update/",
        plugins.check_update,
        name="plugin_check_update",
    ),
    path("plugins/<slug:plugin_id>/remove/", plugins.remove, name="plugin_remove"),
    path(
        "plugins/<slug:plugin_id>/switch-on/",
        plugins.switch_on,
        name="plugin_switch_on",
    ),
    path("security/", security.security, name="security"),
    path("props/", props.props, name="props"),
    path("props/import/", props.prop_import, name="prop_import"),
    path("props/<int:pk>/", props.prop, name="prop"),
    path("props/<int:pk>/active/", props.prop_active, name="prop_active"),
    path("props/<int:pk>/delete/", props.prop_delete, name="prop_delete"),
]

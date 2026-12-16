from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("api/status/", views.api_status, name="api_status"),
    path("modes/switch/", views.switch_mode, name="switch_mode"),
    path("rcon/", views.rcon_view, name="rcon"),
    path("players/action/", views.players_action, name="players_action"),
    path("lineups/", views.lineups_view, name="lineups"),
    path("logs/", views.logs_view, name="logs"),
    path("demos/", views.demos_view, name="demos"),
    path("demos/<str:filename>/download/", views.download_demo, name="download_demo"),
    path("backups/", views.backups_view, name="backups"),
    path("backups/<str:filename>/download/", views.download_backup, name="download_backup"),
    path("audit/", views.audit_view, name="audit"),
    path("settings/", views.settings_view, name="settings_view"),
    path("settings/map/", views.settings_map, name="settings_map"),
    path("settings/scrim/", views.settings_scrim, name="settings_scrim"),
    path("settings/bots/", views.settings_bots, name="settings_bots"),
    path("settings/security/", views.settings_security, name="settings_security"),
]

from django.urls import path

from . import views_manage, views_public, views_register

urlpatterns = [
    # Public competitive portal (no login required)
    path("stats/", views_public.stats_overview, name="stats_overview"),
    path("stats/teams/", views_public.stats_teams, name="stats_teams"),
    path("stats/teams/<slug:slug>/", views_public.stats_team, name="stats_team"),
    path("stats/players/", views_public.stats_players, name="stats_players"),
    path("stats/players/<str:public_id>/", views_public.stats_player, name="stats_player"),
    path("stats/matches/", views_public.stats_matches, name="stats_matches"),
    path("stats/matches/<int:pk>/", views_public.stats_match, name="stats_match"),
    # Public team registration + secret cabinet
    path("register/", views_register.register_team, name="register_team"),
    path("register/team/<str:token>/", views_register.register_cabinet, name="register_cabinet"),
    # Competition management (permissions)
    path("manage/teams/", views_manage.manage_teams, name="manage_teams"),
    path("manage/teams/new/", views_manage.manage_team_create, name="manage_team_create"),
    path("manage/teams/<int:pk>/edit/", views_manage.manage_team_edit, name="manage_team_edit"),
    path("manage/teams/<int:pk>/<str:action>/", views_manage.manage_team_action, name="manage_team_action"),
    path("manage/seasons/", views_manage.manage_seasons, name="manage_seasons"),
    path("manage/seasons/new/", views_manage.manage_season_create, name="manage_season_create"),
    path("manage/seasons/<int:pk>/edit/", views_manage.manage_season_edit, name="manage_season_edit"),
    path("manage/seasons/<int:pk>/<str:action>/", views_manage.manage_season_action, name="manage_season_action"),
    path("manage/matches/<int:pk>/edit/", views_manage.manage_match_edit, name="manage_match_edit"),
    path("manage/scrim/", views_manage.manage_scrim, name="manage_scrim"),
    path("manage/sync/", views_manage.manage_sync, name="manage_sync"),
]

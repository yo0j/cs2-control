from __future__ import annotations

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .models import Match, MatchMap, Player, Season, Team, TeamMember
from .stats import (
    build_player_summaries,
    build_standings,
    match_filters_data,
    player_summary_for,
    prepare_match_detail,
    standing_row,
    team_map_stats,
    team_recent_matches,
)
from .sync import maybe_sync_matchzy
from .views_utils import demo_files_for_match, public_get_or_404, query_without, season_context


def _zero_row(team: Team) -> dict:
    return {
        "team": team,
        "place": "—",
        "played": 0,
        "wins": 0,
        "losses": 0,
        "points": 0,
        "rounds_for": 0,
        "rounds_against": 0,
        "round_diff": 0,
        "winrate": 0.0,
        "form_display": [],
        "elo": 1000.0,
        "points_label": 0,
    }


@require_GET
def stats_overview(request):
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=False)
    season = ctx["current_season"]
    standings = build_standings(season) if season else []
    if season:
        recent_matches = list(
            Match.objects.filter(season=season, ended_at__isnull=False)
            .select_related("team1", "team2", "season")
            .prefetch_related("maps")
            .order_by("-ended_at", "-id")[:6]
        )
        matches_count = Match.objects.filter(season=season, ended_at__isnull=False).count()
    else:
        recent_matches = list(
            Match.objects.filter(ended_at__isnull=False)
            .select_related("team1", "team2", "season")
            .prefetch_related("maps")
            .order_by("-ended_at", "-id")[:6]
        )
        matches_count = Match.objects.filter(ended_at__isnull=False).count()
    summaries = build_player_summaries(season)
    top_players = [row for row in summaries if row["matches"] > 0][:5]
    teams_count = Team.objects.filter(status=Team.Status.APPROVED).count()
    players_count = sum(1 for row in summaries if row["matches"] > 0)
    context = {
        **ctx,
        "standings": standings,
        "recent_matches": recent_matches,
        "top_players": top_players,
        "counts": {"teams": teams_count, "players": players_count, "matches": matches_count},
        "nav_active": "overview",
    }
    return render(request, "competition/public/overview.html", context)


@require_GET
def stats_teams(request):
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=False)
    season = ctx["current_season"]
    standings = build_standings(season) if season else []
    by_team = {row["team"].pk: row for row in standings}
    q = (request.GET.get("q") or "").strip()
    teams = list(Team.objects.filter(status=Team.Status.APPROVED).prefetch_related("members").order_by("name"))
    if q:
        needle = q.casefold()
        teams = [t for t in teams if needle in t.name.casefold() or needle in t.tag.casefold()]
    cards = []
    for team in teams:
        row = by_team.get(team.pk) or _zero_row(team)
        members = list(team.members.all())
        cards.append({"team": team, "standing": row, "members_count": len(members), "captain": team.captain})
    context = {
        **ctx,
        "cards": cards,
        "q": q,
        "hidden_filters": {"q": q},
        "nav_active": "teams",
    }
    return render(request, "competition/public/teams.html", context)


@require_GET
def stats_team(request, slug: str):
    team = get_object_or_404_public_team(slug)
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=False)
    season = ctx["current_season"]
    standings = build_standings(season) if season else []
    standing = standing_row(standings, team) if season else None
    if standing is None:
        standing = _zero_row(team)
    members = list(team.members.all())
    steam_ids = [m.steam_id64 for m in members]
    players = {p.steam_id64: p for p in Player.objects.filter(steam_id64__in=steam_ids)}
    summaries = {item["steam_id64"]: item for item in build_player_summaries(season)} if season else {}
    roster = [
        {
            "member": member,
            "player": players.get(member.steam_id64),
            "summary": summaries.get(member.steam_id64),
        }
        for member in members
    ]
    roster.sort(key=lambda item: (0 if item["member"].is_captain else 1, item["member"].nickname.lower()))
    context = {
        **ctx,
        "team": team,
        "standing": standing,
        "roster": roster,
        "map_stats": team_map_stats(team, season) if season else [],
        "recent_matches": team_recent_matches(team, season),
        "nav_active": "teams",
    }
    return render(request, "competition/public/team.html", context)


def get_object_or_404_public_team(slug: str) -> Team:
    try:
        return Team.objects.prefetch_related("members").get(slug=slug, status=Team.Status.APPROVED)
    except Team.DoesNotExist as exc:
        raise Http404("Команда не найдена") from exc


@require_GET
def stats_players(request):
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=True)
    season = None if ctx["season_all"] else ctx["current_season"]
    summaries = build_player_summaries(season)
    q = (request.GET.get("q") or "").strip()
    if q:
        needle = q.casefold()
        summaries = [
            row
            for row in summaries
            if needle in row["nickname"].casefold()
            or (row["team"] and needle in row["team"].name.casefold())
            or any(needle in alias.casefold() for alias in row["aliases"])
        ]
    sort = (request.GET.get("sort") or "rating").strip()
    sorters = {
        "rating": lambda r: (-r["rating"], -r["adr"], -r["kd"]),
        "adr": lambda r: (-r["adr"], -r["kd"]),
        "kd": lambda r: (-r["kd"], -r["adr"]),
        "winrate": lambda r: (-r["winrate"], -r["matches"]),
        "matches": lambda r: (-r["matches"], -r["rating"]),
    }
    if sort not in sorters:
        sort = "rating"
    summaries.sort(key=sorters[sort])
    summaries = [row for row in summaries if row["matches"] > 0]
    context = {
        **ctx,
        "players": summaries,
        "q": q,
        "sort": sort,
        "hidden_filters": {"q": q, "sort": sort},
        "nav_active": "players",
    }
    return render(request, "competition/public/players.html", context)


@require_GET
def stats_player(request, public_id: str):
    try:
        player = Player.objects.get(public_id=public_id)
    except Player.DoesNotExist as exc:
        raise Http404("Игрок не найден") from exc
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=True)
    season = None if ctx["season_all"] else ctx["current_season"]
    summary = player_summary_for(player, season)
    context = {**ctx, "player": player, "summary": summary, "nav_active": "players"}
    return render(request, "competition/public/player.html", context)


@require_GET
def stats_matches(request):
    maybe_sync_matchzy()
    ctx = season_context(request, allow_all=True)
    season = None if ctx["season_all"] else ctx["current_season"]
    qs = (
        Match.objects.filter(ended_at__isnull=False)
        .select_related("team1", "team2", "season")
        .prefetch_related("maps")
    )
    if season is not None:
        qs = qs.filter(season=season)
    teams = list(Team.objects.filter(status=Team.Status.APPROVED).order_by("name"))
    team_filter = (request.GET.get("team") or "").strip()
    if team_filter.isdigit():
        qs = qs.filter(Q(team1_id=int(team_filter)) | Q(team2_id=int(team_filter)))
    map_filter = (request.GET.get("map") or "").strip()
    if map_filter:
        qs = qs.filter(maps__map_name=map_filter)
    type_filter = (request.GET.get("type") or "").strip()
    if type_filter in (Match.MatchType.TEAM, Match.MatchType.MIX, Match.MatchType.MANUAL):
        qs = qs.filter(match_type=type_filter)
    qs = qs.distinct().order_by("-ended_at", "-id")
    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    context = {
        **ctx,
        "page_obj": page_obj,
        "matches": page_obj.object_list,
        "teams": teams,
        "map_options": match_filters_data()["maps"],
        "filters": {"team": team_filter, "map": map_filter, "type": type_filter},
        "hidden_filters": {"team": team_filter, "map": map_filter, "type": type_filter},
        "query_without_page": query_without(request, "page"),
        "nav_active": "matches",
    }
    return render(request, "competition/public/matches.html", context)


@require_GET
def stats_match(request, pk: int):
    maybe_sync_matchzy()
    try:
        match = (
            Match.objects.select_related("team1", "team2", "season")
            .prefetch_related("maps")
            .get(pk=pk)
        )
    except Match.DoesNotExist as exc:
        raise Http404("Матч не найден") from exc
    maps_payload = prepare_match_detail(match)
    context = {
        "match": match,
        "maps_payload": maps_payload,
        "demos": demo_files_for_match(match),
        "can_edit_match": request.user.is_authenticated and request.user.has_perm("server.manage_competition"),
        "can_view_demos": request.user.is_authenticated and request.user.has_perm("server.view_demos"),
        "nav_active": "matches",
    }
    return render(request, "competition/public/match.html", context)

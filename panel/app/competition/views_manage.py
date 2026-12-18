from __future__ import annotations

import random

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from server.audit import log_action

from .forms import MatchEditForm, SeasonForm, TeamForm
from .models import Match, Season, Team
from .scrim import (
    MAP_RE,
    SCRIM_MODE,
    WINGMAN_MODE,
    ScrimError,
    balance_players,
    build_match_config,
    cleanup_pending_match,
    create_pending_match,
    fetch_online_players,
    launch_match,
    parse_manual_players,
    scrim_overview,
    scrim_status_safe,
    shuffle_players,
    validate_mix_players,
)
from .stats import build_standings
from .sync import MATCHZY_ID_BASE, sync_matchzy
from .teams import admin_save_team, approve_team, archive_team, reject_team, restore_team

MIX_DRAFT_KEY = "scrim_mix_draft"
MIX_DRAFT_KEYS = {"mix": MIX_DRAFT_KEY, "mix2": "scrim_mix2_draft"}
MIX_VARIANTS = {
    "mix": {"format": Match.MatchFormat.FIVE_V5, "team_size": 5, "total": 10, "label": "5×5"},
    "mix2": {"format": Match.MatchFormat.TWO_V2, "team_size": 2, "total": 4, "label": "2×2"},
}


# ---------------------------------------------------------------------------
# teams moderation
# ---------------------------------------------------------------------------

@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_GET
def manage_teams(request):
    status_param = (request.GET.get("status") or "").strip()
    statuses = [choice[0] for choice in Team.Status.choices]
    if status_param not in statuses:
        status_param = ""
    qs = Team.objects.prefetch_related("members").order_by("status", "-created_at")
    counts = {code: Team.objects.filter(status=code).count() for code in statuses}
    counts["all"] = Team.objects.count()
    if status_param:
        qs = qs.filter(status=status_param)
    teams = list(qs)
    tabs = [{"code": "", "label": "Все", "count": counts["all"]}] + [
        {"code": code, "label": label, "count": counts[code]} for code, label in Team.Status.choices
    ]
    context = {
        "teams": teams,
        "status_param": status_param,
        "counts": counts,
        "tabs": tabs,
        "status_choices": Team.Status.choices,
    }
    return render(request, "competition/manage/teams.html", context)


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_http_methods(["GET", "POST"])
def manage_team_create(request):
    form = TeamForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            team = admin_save_team(None, form.cleaned_data)
        except IntegrityError:
            form.add_error(None, "Команда с таким названием или тегом уже существует.")
        else:
            log_action(request, "team.admin_create", target=team.name[:160], detail=f"tag={team.tag}")
            messages.success(request, f"Команда «{team.name}» создана и одобрена.")
            return redirect("manage_teams")
    context = {
        "form": form,
        "rows": form.roster_rows(),
        "mode": "create",
        "team": None,
    }
    return render(request, "competition/manage/team_form.html", context)


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_http_methods(["GET", "POST"])
def manage_team_edit(request, pk: int):
    team = get_object_or_404(Team.objects.prefetch_related("members"), pk=pk)
    form = TeamForm(request.POST or None, instance=team)
    if request.method == "POST" and form.is_valid():
        try:
            admin_save_team(team, form.cleaned_data)
        except IntegrityError:
            form.add_error(None, "Команда с таким названием или тегом уже существует.")
        else:
            log_action(
                request,
                "team.admin_update",
                target=team.name[:160],
                detail=f"status={team.status}; members={team.members.count()}",
            )
            messages.success(request, f"Команда «{team.name}» сохранена.")
            return redirect("manage_teams")
    context = {
        "form": form,
        "rows": form.roster_rows(),
        "mode": "edit",
        "team": team,
    }
    return render(request, "competition/manage/team_form.html", context)


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_POST
def manage_team_action(request, pk: int, action: str):
    team = get_object_or_404(Team, pk=pk)
    if action == "approve":
        conflicts = approve_team(team)
        if conflicts:
            names = ", ".join(f"{c.steam_id64} ({c.team.name})" for c in conflicts[:4])
            messages.error(request, f"Нельзя одобрить: SteamID уже в других командах — {names}.")
            log_action(request, "team.approve", target=team.name[:160], detail="conflict", success=False)
        else:
            log_action(request, "team.approve", target=team.name[:160], detail="approved")
            messages.success(request, f"Команда «{team.name}» одобрена.")
    elif action == "reject":
        reason = (request.POST.get("reason") or "").strip()
        if not reason:
            messages.error(request, "Укажите причину отклонения.")
        else:
            reject_team(team, reason[:1000])
            log_action(request, "team.reject", target=team.name[:160], detail=reason[:1000])
            messages.success(request, f"Заявка «{team.name}» отклонена.")
    elif action == "archive":
        archive_team(team)
        log_action(request, "team.archive", target=team.name[:160], detail="archived")
        messages.success(request, f"Команда «{team.name}» в архиве.")
    elif action == "restore":
        conflicts = restore_team(team)
        if conflicts:
            names = ", ".join(f"{c.steam_id64} ({c.team.name})" for c in conflicts[:4])
            messages.error(request, f"Нельзя восстановить: SteamID заняты — {names}.")
            log_action(request, "team.restore", target=team.name[:160], detail="conflict", success=False)
        else:
            log_action(request, "team.restore", target=team.name[:160], detail="approved")
            messages.success(request, f"Команда «{team.name}» восстановлена.")
    else:
        raise Http404("Неизвестное действие")
    return redirect("manage_teams")


# ---------------------------------------------------------------------------
# seasons
# ---------------------------------------------------------------------------

@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_GET
def manage_seasons(request):
    seasons = list(Season.objects.annotate(matches_count=Count("matches")))
    form = SeasonForm()
    context = {"seasons": seasons, "form": form, "standings": {}}
    return render(request, "competition/manage/seasons.html", context)


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_POST
def manage_season_create(request):
    form = SeasonForm(request.POST)
    if form.is_valid():
        cd = form.cleaned_data
        season = Season(
            name=cd["name"],
            starts_at=cd.get("starts_at"),
            ends_at=cd.get("ends_at"),
            is_active=bool(cd.get("is_active")),
        )
        season.save()
        log_action(request, "season.create", target=season.name[:160], detail=f"active={season.is_active}")
        messages.success(request, f"Сезон «{season.name}» создан.")
    else:
        errors = "; ".join(
            [str(e) for errs in form.errors.values() for e in errs] or ["проверьте поля"]
        )
        messages.error(request, f"Не удалось создать сезон: {errors}")
    return redirect("manage_seasons")


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_http_methods(["GET", "POST"])
def manage_season_edit(request, pk: int):
    season = get_object_or_404(Season, pk=pk)
    form = SeasonForm(request.POST or None, instance=season)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        season.name = cd["name"]
        season.starts_at = cd.get("starts_at")
        season.ends_at = cd.get("ends_at")
        want_active = bool(cd.get("is_active"))
        if want_active:
            season.activate()
        else:
            if season.is_active:
                season.close()
            else:
                season.save()
        log_action(request, "season.update", target=season.name[:160], detail=f"active={season.is_active}")
        messages.success(request, f"Сезон «{season.name}» сохранён.")
        return redirect("manage_seasons")
    return render(request, "competition/manage/season_form.html", {"form": form, "season": season})


@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_POST
def manage_season_action(request, pk: int, action: str):
    season = get_object_or_404(Season, pk=pk)
    if action == "activate":
        season.activate()
        log_action(request, "season.activate", target=season.name[:160], detail="active")
        messages.success(request, f"Активный сезон: «{season.name}».")
    elif action == "close":
        season.close()
        log_action(request, "season.close", target=season.name[:160], detail="closed")
        messages.success(request, f"Сезон «{season.name}» закрыт.")
    else:
        raise Http404("Неизвестное действие")
    return redirect("manage_seasons")


# ---------------------------------------------------------------------------
# match editing
# ---------------------------------------------------------------------------

@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_http_methods(["GET", "POST"])
def manage_match_edit(request, pk: int):
    match = get_object_or_404(Match.objects.select_related("team1", "team2", "season"), pk=pk)
    form = MatchEditForm(request.POST or None, instance=match)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        before = (
            f"season={match.season_id}; teams={match.team1_id}-{match.team2_id}; "
            f"score={match.team1_score}:{match.team2_score}; winner={match.winner_side}; "
            f"in_standings={match.in_standings}; type={match.match_type}; format={match.format}"
        )
        match.season = cd.get("season")
        match.team1 = cd.get("team1")
        match.team2 = cd.get("team2")
        match.team1_score = cd["team1_score"]
        match.team2_score = cd["team2_score"]
        match.winner_side = cd["winner_side"]
        match.in_standings = bool(cd.get("in_standings"))
        match.match_type = cd["match_type"]
        match.format = cd["format"]
        match.manual_edited = True
        match.save()
        after = (
            f"season={match.season_id}; teams={match.team1_id}-{match.team2_id}; "
            f"score={match.team1_score}:{match.team2_score}; winner={match.winner_side}; "
            f"in_standings={match.in_standings}; type={match.match_type}; format={match.format}"
        )
        note = (cd.get("admin_note") or "").strip()
        log_action(
            request,
            "match.edit",
            target=str(match.pk),
            detail=f"{before} -> {after}" + (f"; note={note}" if note else ""),
        )
        messages.success(request, "Матч обновлён. Изменения зафиксированы в журнале действий.")
        return redirect("stats_match", pk=match.pk)
    context = {
        "form": form,
        "match": match,
        "can_view_demos": request.user.has_perm("server.view_demos"),
    }
    return render(request, "competition/manage/match_edit.html", context)


# ---------------------------------------------------------------------------
# scrim launch
# ---------------------------------------------------------------------------

def _validate_map(map_name: str, maps: list[str]) -> bool:
    if maps:
        return map_name in maps
    return bool(MAP_RE.fullmatch(map_name or ""))


def _scrim_base_context(request) -> dict:
    overview = scrim_overview()
    status = scrim_status_safe()
    mode = status.get("mode") or ""
    if not mode:
        from .scrim import current_mode_safe

        mode = current_mode_safe()
    active_season = Season.objects.filter(is_active=True).first()
    loaded_match_pk = None
    st = status.get("status")
    if isinstance(st, dict):
        try:
            mid = int(st.get("matchid")) if st.get("matchid") is not None else None
        except (TypeError, ValueError):
            mid = None
        if mid and mid > MATCHZY_ID_BASE:
            loaded_match_pk = mid - MATCHZY_ID_BASE
    return {
        "overview": overview,
        "maps": overview["maps"],
        "default_map": overview["default_map"],
        "knife_round": overview["knife_round"],
        "ready_required": overview["ready_required"],
        "current_mode": mode or "unknown",
        "needs_switch": mode != SCRIM_MODE,
        "scrim_status": status,
        "loaded_match_pk": loaded_match_pk,
        "active_season": active_season,
    }


def _with_target_mode(base: dict, target_mode: str) -> dict:
    data = dict(base)
    data["target_mode"] = target_mode
    data["needs_switch"] = base.get("current_mode") != target_mode
    return data


def _target_mode_for_variant(variant: str) -> str:
    return WINGMAN_MODE if variant == "mix2" else SCRIM_MODE


def _approved_teams():
    return list(Team.objects.filter(status=Team.Status.APPROVED).prefetch_related("members").order_by("name"))


def _find_team(team_id: str):
    if not str(team_id).isdigit():
        return None
    return Team.objects.filter(pk=int(team_id), status=Team.Status.APPROVED).prefetch_related("members").first()


def _render_teams_step1(request, base: dict, error: str = "", selected_a: str = "", selected_b: str = "", selected_map: str = ""):
    base = _with_target_mode(base, SCRIM_MODE)
    context = {
        **base,
        "variant": "teams",
        "teams": _approved_teams(),
        "selected_a": str(selected_a or ""),
        "selected_b": str(selected_b or ""),
        "selected_map": selected_map or base["default_map"],
        "error": error,
        "nav_active": "scrim",
    }
    return render(request, "competition/manage/scrim.html", context)


def _render_teams_step2(
    request,
    base: dict,
    team_a: Team,
    team_b: Team,
    map_name: str,
    selected_a=None,
    selected_b=None,
    error: str = "",
):
    members_a = list(team_a.members.all())
    members_b = list(team_b.members.all())
    selected_a = list(selected_a) if selected_a is not None else [m.steam_id64 for m in members_a[:5]]
    selected_b = list(selected_b) if selected_b is not None else [m.steam_id64 for m in members_b[:5]]
    base = _with_target_mode(base, SCRIM_MODE)
    context = {
        **base,
        "variant": "teams",
        "step": 2,
        "team_a": team_a,
        "team_b": team_b,
        "members_a": members_a,
        "members_b": members_b,
        "selected_a": selected_a,
        "selected_b": selected_b,
        "selected_map": map_name,
        "error": error,
        "nav_active": "scrim",
    }
    return render(request, "competition/manage/scrim.html", context)


def _get_mix_draft(request, variant: str = "mix") -> dict | None:
    spec = MIX_VARIANTS.get(variant)
    if not spec:
        return None
    draft = request.session.get(MIX_DRAFT_KEYS[variant])
    if not isinstance(draft, dict):
        return None
    players = draft.get("players")
    if not isinstance(players, list) or len(players) != spec["total"]:
        return None
    return draft


def _save_mix_draft(request, draft: dict, variant: str = "mix") -> None:
    key = MIX_DRAFT_KEYS.get(variant)
    if not key:
        return
    request.session[key] = draft
    request.session.modified = True


def _draft_team_players(draft: dict, team: int) -> list[dict]:
    return [p for p in draft.get("players", []) if int(p.get("team", 0)) == team]


def _online_players_safe():
    try:
        return fetch_online_players(), ""
    except ScrimError as exc:
        return [], str(exc)


def _render_mix_select(
    request,
    base: dict,
    error: str = "",
    online_players=None,
    online_error: str = "",
    selected_ids=None,
    manual_text: str = "",
    selected_map: str = "",
    variant: str = "mix",
):
    spec = MIX_VARIANTS[variant]
    base = _with_target_mode(base, _target_mode_for_variant(variant))
    if online_players is None:
        online_players, online_error = _online_players_safe()
    if selected_ids is None:
        if 0 < len(online_players) <= spec["total"]:
            selected_set = {p["steam_id64"] for p in online_players}
        else:
            selected_set = set()
    else:
        selected_set = set(selected_ids)
    context = {
        **base,
        "variant": variant,
        "mix_spec": spec,
        "online_players": online_players,
        "online_error": online_error,
        "selected_ids": selected_set,
        "manual_text": manual_text,
        "selected_map": selected_map or base["default_map"],
        "error": error,
        "nav_active": "scrim",
    }
    return render(request, "competition/manage/scrim.html", context)


def _render_mix_preview(request, base: dict, draft: dict, error: str = "", variant: str = "mix"):
    spec = MIX_VARIANTS[variant]
    base = _with_target_mode(base, _target_mode_for_variant(variant))
    team1 = _draft_team_players(draft, 1)
    team2 = _draft_team_players(draft, 2)
    context = {
        **base,
        "variant": variant,
        "mix_spec": spec,
        "step": "preview",
        "draft": draft,
        "team1_players": team1,
        "team2_players": team2,
        "selected_map": draft.get("map") or base["default_map"],
        "error": error,
        "nav_active": "scrim",
    }
    return render(request, "competition/manage/scrim.html", context)


def _apply_mix_post(request, base: dict, draft: dict, variant: str = "mix") -> tuple[dict, str]:
    spec = MIX_VARIANTS[variant]
    team_size = spec["team_size"]
    team1_name = " ".join((request.POST.get("team1_name") or draft.get("team1_name") or "").split())[:40] or "Team A"
    team2_name = " ".join((request.POST.get("team2_name") or draft.get("team2_name") or "").split())[:40] or "Team B"
    map_name = (request.POST.get("map") or draft.get("map") or base["default_map"]).strip()
    new_players = []
    for item in draft["players"]:
        sid = item["steam_id64"]
        side_raw = (request.POST.get(f"team_{sid}") or str(item.get("team", 1))).strip()
        side = 1 if side_raw == "1" else 2 if side_raw == "2" else int(item.get("team", 1))
        new_players.append({**item, "team": side})
    t1_count = sum(1 for p in new_players if p["team"] == 1)
    t2_count = sum(1 for p in new_players if p["team"] == 2)
    if t1_count != team_size or t2_count != team_size:
        return draft, f"Нужно по {team_size} игроков в каждой команде (сейчас {t1_count} и {t2_count})."
    if not _validate_map(map_name, base["maps"]):
        return draft, "Выберите карту из списка."
    if team1_name.casefold() == team2_name.casefold():
        return draft, "Названия команд должны различаться."
    return {
        **draft,
        "team1_name": team1_name,
        "team2_name": team2_name,
        "map": map_name,
        "format": spec["format"],
        "team_size": team_size,
        "players": new_players,
    }, ""


@login_required
@permission_required("server.start_scrim", raise_exception=True)
@require_http_methods(["GET", "POST"])
def manage_scrim(request):
    base = _scrim_base_context(request)
    variant = (request.POST.get("variant") or request.GET.get("mode") or "teams").strip()
    if variant not in ("teams", "mix", "mix2"):
        variant = "teams"
    action = (request.POST.get("action") or "").strip()

    if request.method == "GET":
        if variant in MIX_VARIANTS:
            if request.GET.get("new") == "1":
                request.session.pop(MIX_DRAFT_KEYS[variant], None)
            draft = _get_mix_draft(request, variant)
            if draft:
                return _render_mix_preview(request, base, draft, variant=variant)
            return _render_mix_select(request, base, variant=variant)
        return _render_teams_step1(request, base)

    # ---- teams ----
    if action == "prepare_teams":
        team_a = _find_team(request.POST.get("team_a_id"))
        team_b = _find_team(request.POST.get("team_b_id"))
        map_name = (request.POST.get("map") or "").strip()
        if not team_a or not team_b:
            return _render_teams_step1(request, base, error="Выберите две одобренные команды.")
        if team_a.pk == team_b.pk:
            return _render_teams_step1(
                request, base, error="Команда A и Команда B должны быть разными.", selected_a=team_a.pk, selected_b=team_b.pk, selected_map=map_name
            )
        if not _validate_map(map_name, base["maps"]):
            return _render_teams_step1(
                request, base, error="Выберите карту из списка.", selected_a=team_a.pk, selected_b=team_b.pk, selected_map=map_name
            )
        return _render_teams_step2(request, base, team_a, team_b, map_name)

    if action == "launch_teams":
        team_a = _find_team(request.POST.get("team_a_id"))
        team_b = _find_team(request.POST.get("team_b_id"))
        map_name = (request.POST.get("map") or "").strip()
        selected_a = [(x or "").strip() for x in request.POST.getlist("team_a_players") if (x or "").strip()]
        selected_b = [(x or "").strip() for x in request.POST.getlist("team_b_players") if (x or "").strip()]
        if not team_a or not team_b or team_a.pk == team_b.pk:
            return _render_teams_step1(request, base, error="Выберите две разные одобренные команды.")
        if not _validate_map(map_name, base["maps"]):
            return _render_teams_step2(request, base, team_a, team_b, map_name, selected_a, selected_b, error="Некорректная карта.")
        members_a = {m.steam_id64: m for m in team_a.members.all()}
        members_b = {m.steam_id64: m for m in team_b.members.all()}
        error = ""
        if len(selected_a) != 5 or any(sid not in members_a for sid in selected_a):
            error = "В составе команды A должно быть выбрано ровно 5 игроков из её ростера."
        elif len(selected_b) != 5 or any(sid not in members_b for sid in selected_b):
            error = "В составе команды B должно быть выбрано ровно 5 игроков из её ростера."
        if error:
            return _render_teams_step2(request, base, team_a, team_b, map_name, selected_a, selected_b, error=error)
        confirm_switch = (request.POST.get("confirm_switch") or "").lower() in {"1", "on", "true", "yes"}
        if base["needs_switch"] and not confirm_switch:
            return _render_teams_step2(
                request,
                base,
                team_a,
                team_b,
                map_name,
                selected_a,
                selected_b,
                error="Сервер не в режиме скрима — отметьте подтверждение переключения в scrim.",
            )
        roster_a = [{"steam_id64": sid, "name": members_a[sid].nickname} for sid in selected_a]
        roster_b = [{"steam_id64": sid, "name": members_b[sid].nickname} for sid in selected_b]
        season = base["active_season"]
        match = create_pending_match(
            match_type=Match.MatchType.TEAM,
            team1=team_a,
            team2=team_b,
            team1_name=team_a.name,
            team2_name=team_b.name,
            season=season,
            in_standings=True,
            map_name=map_name,
            user=request.user,
        )
        try:
            config = build_match_config(
                match,
                team_a.name,
                team_b.name,
                roster_a,
                roster_b,
                map_name,
                knife_round=base["knife_round"],
                team1_id=team_a.slug,
                team2_id=team_b.slug,
            )
            launch_match(match, config, confirm_switch=confirm_switch)
        except ScrimError as exc:
            cleanup_pending_match(match)
            log_action(request, "scrim.launch", target=f"match:{match.pk}", detail=f"{team_a.name} vs {team_b.name}: {exc}", success=False)
            return _render_teams_step2(
                request, base, team_a, team_b, map_name, selected_a, selected_b, error=str(exc)
            )
        log_action(
            request,
            "scrim.launch",
            target=f"match:{match.pk}",
            detail=f"type=team; {team_a.name} vs {team_b.name}; map={map_name}; matchzy_id={match.matchzy_match_id}; season={season.pk if season else 'none'}",
        )
        messages.success(
            request,
            "Матч загружен в MatchZy. Игрокам нужно подключиться, зайти в свою команду и написать .ready.",
        )
        return redirect("stats_match", pk=match.pk)

    # ---- mix (5×5 or 2×2) ----
    if variant not in MIX_VARIANTS:
        variant = "mix"
    mix_spec = MIX_VARIANTS[variant]
    if action == "mix_build":
        map_name = (request.POST.get("map") or base["default_map"]).strip()
        manual_text = request.POST.get("manual_players") or ""
        selected_ids = [(x or "").strip() for x in request.POST.getlist("players") if (x or "").strip()]
        selected_players = []
        seen = set()
        for sid in selected_ids:
            if sid in seen:
                continue
            seen.add(sid)
            nick = (request.POST.get(f"nick_{sid}") or "").strip()[:64]
            selected_players.append({"steam_id64": sid, "name": nick or f"Player {sid[-4:]}"})
        try:
            manual_players = parse_manual_players(manual_text)
        except ScrimError as exc:
            online, online_error = _online_players_safe()
            return _render_mix_select(
                request, base, error=str(exc), online_players=online, online_error=online_error, selected_ids=selected_ids, manual_text=manual_text, selected_map=map_name, variant=variant
            )
        for item in manual_players:
            if item["steam_id64"] in seen:
                online, online_error = _online_players_safe()
                return _render_mix_select(
                    request,
                    base,
                    error=f"Игрок {item['steam_id64']} указан дважды.",
                    online_players=online,
                    online_error=online_error,
                    selected_ids=selected_ids,
                    manual_text=manual_text,
                    selected_map=map_name,
                    variant=variant,
                )
            seen.add(item["steam_id64"])
            selected_players.append(item)
        if not _validate_map(map_name, base["maps"]):
            online, online_error = _online_players_safe()
            return _render_mix_select(
                request, base, error="Выберите карту из списка.", online_players=online, online_error=online_error, selected_ids=selected_ids, manual_text=manual_text, selected_map=map_name, variant=variant
            )
        try:
            players = validate_mix_players(selected_players, team_size=mix_spec["team_size"])
        except ScrimError as exc:
            online, online_error = _online_players_safe()
            return _render_mix_select(
                request, base, error=str(exc), online_players=online, online_error=online_error, selected_ids=selected_ids, manual_text=manual_text, selected_map=map_name, variant=variant
            )
        team1, team2 = balance_players(players)
        draft_players = []
        for side, roster in ((1, team1), (2, team2)):
            for item in roster:
                draft_players.append(
                    {
                        "steam_id64": item["steam_id64"],
                        "name": item["name"],
                        "team": side,
                        "rating": item.get("rating", 50.0),
                    }
                )
        draft = {
            "team1_name": "Team A",
            "team2_name": "Team B",
            "players": draft_players,
            "map": map_name,
            "format": mix_spec["format"],
            "team_size": mix_spec["team_size"],
        }
        _save_mix_draft(request, draft, variant)
        return redirect(reverse("manage_scrim") + f"?mode={variant}")

    draft = _get_mix_draft(request, variant)
    if action in ("mix_apply", "mix_balance", "mix_shuffle", "mix_launch", "mix_reset"):
        if not draft:
            messages.error(request, "Черновик микса не найден — соберите состав заново.")
            return redirect(reverse("manage_scrim") + f"?mode={variant}&new=1")
        if action == "mix_reset":
            request.session.pop(MIX_DRAFT_KEYS[variant], None)
            return redirect(reverse("manage_scrim") + f"?mode={variant}&new=1")
        if action == "mix_apply":
            draft, error = _apply_mix_post(request, base, draft, variant)
            if error:
                return _render_mix_preview(request, base, draft, error=error, variant=variant)
            _save_mix_draft(request, draft, variant)
            return redirect(reverse("manage_scrim") + f"?mode={variant}")
        if action in ("mix_balance", "mix_shuffle"):
            players = [{"steam_id64": p["steam_id64"], "name": p["name"]} for p in draft["players"]]
            if action == "mix_balance":
                t1, t2 = balance_players(players)
            else:
                t1, t2 = shuffle_players(players)
            draft_players = []
            for side, roster in ((1, t1), (2, t2)):
                for item in roster:
                    draft_players.append(
                        {
                            "steam_id64": item["steam_id64"],
                            "name": item["name"],
                            "team": side,
                            "rating": item.get("rating", 50.0),
                        }
                    )
            draft = {**draft, "players": draft_players}
            _save_mix_draft(request, draft, variant)
            return redirect(reverse("manage_scrim") + f"?mode={variant}")
        if action == "mix_launch":
            confirm_switch = (request.POST.get("confirm_switch") or "").lower() in {"1", "on", "true", "yes"}
            draft, edit_error = _apply_mix_post(request, base, draft, variant)
            if edit_error:
                return _render_mix_preview(request, base, draft, error=edit_error, variant=variant)
            _save_mix_draft(request, draft, variant)
            team1_players = _draft_team_players(draft, 1)
            team2_players = _draft_team_players(draft, 2)
            team1_name = draft.get("team1_name") or "Team A"
            team2_name = draft.get("team2_name") or "Team B"
            map_name = draft.get("map") or base["default_map"]
            try:
                validate_mix_players(draft["players"], team_size=mix_spec["team_size"])
            except ScrimError as exc:
                return _render_mix_preview(request, base, draft, error=str(exc), variant=variant)
            if len(team1_players) != mix_spec["team_size"] or len(team2_players) != mix_spec["team_size"]:
                return _render_mix_preview(
                    request, base, draft, error=f"Нужно по {mix_spec['team_size']} игроков в каждой команде.", variant=variant
                )
            if not _validate_map(map_name, base["maps"]):
                return _render_mix_preview(request, base, draft, error="Некорректная карта.", variant=variant)
            target_mode = _target_mode_for_variant(variant)
            if base["current_mode"] != target_mode and not confirm_switch:
                return _render_mix_preview(
                    request,
                    base,
                    draft,
                    error=f"Сервер не в режиме {target_mode} — отметьте подтверждение переключения в {target_mode}.",
                    variant=variant,
                )
            # Preserve the exact team split chosen in the preview.
            roster_a = [{"steam_id64": p["steam_id64"], "name": p["name"]} for p in team1_players]
            roster_b = [{"steam_id64": p["steam_id64"], "name": p["name"]} for p in team2_players]
            season = base["active_season"]
            match = create_pending_match(
                match_type=Match.MatchType.MIX,
                team1=None,
                team2=None,
                team1_name=team1_name,
                team2_name=team2_name,
                season=season,
                in_standings=False,
                map_name=map_name,
                format=mix_spec["format"],
                user=request.user,
            )
            try:
                config = build_match_config(
                    match,
                    team1_name,
                    team2_name,
                    roster_a,
                    roster_b,
                    map_name,
                    knife_round=base["knife_round"],
                    team1_id="mix-a",
                    team2_id="mix-b",
                    team_size=mix_spec["team_size"],
                )
                launch_match(match, config, confirm_switch=confirm_switch)
            except ScrimError as exc:
                cleanup_pending_match(match)
                log_action(request, "scrim.launch", target=f"match:{match.pk}", detail=f"mix {mix_spec['label']}: {exc}", success=False)
                return _render_mix_preview(request, base, draft, error=str(exc), variant=variant)
            log_action(
                request,
                "scrim.launch",
                target=f"match:{match.pk}",
                detail=f"type=mix; format={mix_spec['format']}; {team1_name} vs {team2_name}; map={map_name}; matchzy_id={match.matchzy_match_id}; season={season.pk if season else 'none'}",
            )
            request.session.pop(MIX_DRAFT_KEYS[variant], None)
            messages.success(
                request,
                f"Микс {mix_spec['label']} загружен в MatchZy. Игрокам нужно подключиться, зайти в свою команду и написать .ready.",
            )
            return redirect("stats_match", pk=match.pk)

    # Unknown POST action: back to current step.
    if variant in MIX_VARIANTS:
        draft = _get_mix_draft(request, variant)
        if draft:
            return _render_mix_preview(request, base, draft, variant=variant)
        return _render_mix_select(request, base, variant=variant)
    return _render_teams_step1(request, base)


# ---------------------------------------------------------------------------
# manual sync trigger
# ---------------------------------------------------------------------------

@login_required
@permission_required("server.manage_competition", raise_exception=True)
@require_POST
def manage_sync(request):
    result = sync_matchzy(force=True, raise_errors=False)
    if result.get("error"):
        messages.error(request, f"Синхронизация не удалась: {result['error']}")
        log_action(request, "stats.sync", target="matchzy", detail=str(result.get("error"))[:1000], success=False)
    elif result.get("baseline_created"):
        messages.info(
            request,
            f"Первый запуск синхронизации: зафиксирована точка отсчёта ({result.get('baseline_count', 0)} старых матчей пропущено). "
            "Новые матчи будут импортироваться автоматически.",
        )
        log_action(request, "stats.sync", target="matchzy", detail=f"baseline={result.get('baseline_count', 0)}")
    else:
        messages.success(
            request,
            f"Синхронизация завершена: новых матчей — {result.get('imported', 0)}, обновлено — {result.get('updated', 0)}.",
        )
        log_action(request, "stats.sync", target="matchzy", detail=f"imported={result.get('imported', 0)}; updated={result.get('updated', 0)}")
    next_url = (request.POST.get("next") or "").strip()
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(next_url)
    return redirect("stats_overview")

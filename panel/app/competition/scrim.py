from __future__ import annotations

import random
import re

from django.db import transaction

from server.services import HelperError, helper_call, switch_mode

from .models import Match, MatchMap, MatchPlayerStat, Season, Team
from .stats import rating_for_steam_ids
from .sync import MATCHZY_ID_BASE, PANEL_MATCH_ID_MAX

SCRIM_MODE = "scrim"
WINGMAN_MODE = "wingman"
MATCH_MODES = (SCRIM_MODE, WINGMAN_MODE)
MAP_RE = re.compile(r"^(de|cs)_[a-z0-9_]+$")
STEAM_RE = re.compile(r"^[0-9]{17}$")
FALLBACK_MAPS = [
    "de_ancient",
    "de_anubis",
    "de_dust2",
    "de_inferno",
    "de_mirage",
    "de_nuke",
    "de_overpass",
    "de_train",
    "de_vertigo",
]
SNAKE_PATTERN = "1221122112"


class ScrimError(Exception):
    pass


def current_mode_safe() -> str:
    try:
        return str(helper_call("status", timeout=6).get("mode") or "")
    except Exception:  # noqa: BLE001
        return ""


def scrim_overview() -> dict:
    result = {
        "maps": list(FALLBACK_MAPS),
        "default_map": "de_dust2",
        "knife_round": True,
        "ready_required": 10,
        "error": "",
    }
    try:
        data = helper_call("settings.overview", timeout=15)
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        return result
    maps = [str(m) for m in (data.get("maps") or []) if str(m)]
    if maps:
        result["maps"] = maps
    mode_maps = data.get("mode_maps") or {}
    default_map = mode_maps.get("scrim") or (maps[0] if maps else "de_dust2")
    result["default_map"] = default_map
    scrim = data.get("scrim") or {}
    result["knife_round"] = bool(scrim.get("knife_round", True))
    try:
        result["ready_required"] = int(scrim.get("ready_required", 10) or 10)
    except (TypeError, ValueError):
        result["ready_required"] = 10
    return result


def scrim_status_safe() -> dict:
    try:
        data = helper_call("scrim.status", timeout=15)
        if isinstance(data, dict):
            return {
                "mode": data.get("mode") or current_mode_safe(),
                "status": data.get("status"),
                "error": data.get("error") or "",
                "raw": data.get("raw") or "",
            }
    except Exception as exc:  # noqa: BLE001
        return {"mode": "", "status": None, "error": str(exc), "raw": ""}
    return {"mode": "", "status": None, "error": "нет данных", "raw": ""}


def fetch_online_players() -> list[dict]:
    try:
        data = helper_call("players.online", timeout=15)
    except HelperError as exc:
        raise ScrimError(f"Не удалось получить список игроков на сервере: {exc}") from exc
    players = data.get("players") if isinstance(data, dict) else None
    if not isinstance(players, list):
        return []
    result = []
    seen = set()
    for item in players:
        if not isinstance(item, dict):
            continue
        steam_id = str(item.get("steam_id64") or "").strip()
        if not STEAM_RE.fullmatch(steam_id) or steam_id in seen:
            continue
        seen.add(steam_id)
        result.append({"steam_id64": steam_id, "name": str(item.get("name") or "").strip()[:64] or f"Player {steam_id[-4:]}"})
    return result


def _clean_name(value: str, fallback: str, max_len: int = 40) -> str:
    # MatchZy strips every character outside letters/digits/space/_/- (RemoveSpecialCharacters).
    text = " ".join((value or "").split())
    text = re.sub(r"[^\w \-]", "", text, flags=re.UNICODE)[:max_len].strip()
    return text or fallback


def balance_players(players: list[dict]) -> tuple[list[dict], list[dict]]:
    """Snake-draft split by composite Player Score (highest vs next, then reverse)."""
    ratings = rating_for_steam_ids([p["steam_id64"] for p in players])
    enriched = []
    for item in players:
        row = dict(item)
        row["rating"] = ratings.get(row["steam_id64"], 50.0)
        enriched.append(row)
    enriched.sort(key=lambda p: (-p["rating"], p["name"].lower(), p["steam_id64"]))
    team1: list[dict] = []
    team2: list[dict] = []
    for index, item in enumerate(enriched):
        pattern = SNAKE_PATTERN[index % len(SNAKE_PATTERN)]
        (team1 if pattern == "1" else team2).append(item)
    return team1, team2


def shuffle_players(players: list[dict]) -> tuple[list[dict], list[dict]]:
    pool = [dict(p) for p in players]
    random.SystemRandom().shuffle(pool)
    half = len(pool) // 2
    return pool[:half], pool[half:]


def validate_mix_players(players: list[dict], team_size: int = 5) -> list[dict]:
    expected = team_size * 2
    seen = set()
    result = []
    for item in players:
        steam_id = str((item or {}).get("steam_id64") or "").strip()
        name = str((item or {}).get("name") or "").strip()[:64]
        if not STEAM_RE.fullmatch(steam_id):
            raise ScrimError("Некорректный SteamID64 в составе микса.")
        if steam_id in seen:
            raise ScrimError("Игрок указан дважды.")
        seen.add(steam_id)
        if not name:
            name = f"Player {steam_id[-4:]}"
        result.append({"steam_id64": steam_id, "name": name, "rating": item.get("rating", 50.0)})
    if len(result) != expected:
        raise ScrimError(
            f"Для микса {team_size}×{team_size} нужно ровно {expected} игроков (выбрано {len(result)})."
        )
    return result


def parse_manual_players(text: str) -> list[dict]:
    players = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = re.split(r"[\s,;|]+", line, maxsplit=1)
        steam_id = parts[0].strip()
        if not STEAM_RE.fullmatch(steam_id):
            raise ScrimError(f"Некорректный SteamID64: «{steam_id[:30]}». Формат: 17 цифр и ник.")
        name = parts[1].strip() if len(parts) > 1 else ""
        if not name:
            raise ScrimError(f"Для SteamID {steam_id} укажите ник в той же строке.")
        players.append({"steam_id64": steam_id, "name": name[:64]})
    return players


def build_match_config(
    match: Match,
    team1_name: str,
    team2_name: str,
    team1_players: list[dict],
    team2_players: list[dict],
    map_name: str,
    knife_round: bool = True,
    team1_id: str = "",
    team2_id: str = "",
    team_size: int = 5,
) -> dict:
    if not match.matchzy_match_id:
        raise ScrimError("У матча не назначен MatchZy ID.")
    if team_size not in (2, 5):
        raise ScrimError("Поддерживаются только форматы 5×5 и 2×2.")
    if not MAP_RE.fullmatch(map_name or ""):
        raise ScrimError("Некорректная карта.")
    t1_name = _clean_name(team1_name, "Team A")
    t2_name = _clean_name(team2_name, "Team B")
    if t1_name.upper() in {"COUNTER-TERRORISTS", "TERRORISTS"} or t2_name.upper() in {"COUNTER-TERRORISTS", "TERRORISTS"}:
        raise ScrimError("Название команды не должно совпадать со стандартным CT/T (иначе MatchZy его заменит).")
    if t1_name.casefold() == t2_name.casefold():
        raise ScrimError("Названия команд должны различаться.")
    for label, roster in (("Team A", team1_players), ("Team B", team2_players)):
        if len(roster) != team_size:
            raise ScrimError(f"В составе {label} должно быть ровно {team_size} игроков (сейчас {len(roster)}).")
    all_ids = [str(p.get("steam_id64") or "") for p in [*team1_players, *team2_players]]
    if any(not STEAM_RE.fullmatch(sid) for sid in all_ids):
        raise ScrimError("В составе есть некорректный SteamID64.")
    if len(set(all_ids)) != len(all_ids):
        raise ScrimError("Один SteamID64 не может играть за обе команды.")

    def roster_map(roster: list[dict]) -> dict[str, str]:
        return {
            str(p["steam_id64"]): (str(p.get("name") or "").strip()[:64] or f"Player {str(p['steam_id64'])[-4:]}")
            for p in roster
        }

    is_wingman = team_size == 2
    config = {
        "matchid": int(match.matchzy_match_id),
        "maplist": [map_name],
        "maps_pool": [map_name],
        "num_maps": 1,
        "skip_veto": True,
        "players_per_team": team_size,
        "min_players_to_ready": team_size,
        "team1": {
            "id": team1_id or "team1",
            "name": t1_name,
            "players": roster_map(team1_players),
        },
        "team2": {
            "id": team2_id or "team2",
            "name": t2_name,
            "players": roster_map(team2_players),
        },
        "side_type": "standard",
        "map_sides": ["knife"] if knife_round else ["team1_ct"],
        "clinch_series": True,
        "wingman": is_wingman,
    }
    if not is_wingman:
        config["cvars"] = {
            "mp_overtime_enable": "1",
            "mp_overtime_maxrounds": "6",
            "mp_overtime_startmoney": "10000",
            "mp_maxrounds": "24",
            "mp_match_can_clinch": "1",
        }
    return config


@transaction.atomic
def create_pending_match(
    *,
    match_type: str,
    team1: Team | None,
    team2: Team | None,
    team1_name: str,
    team2_name: str,
    season: Season | None,
    in_standings: bool,
    map_name: str,
    format: str = Match.MatchFormat.FIVE_V5,
    user=None,
) -> Match:
    match = Match.objects.create(
        source=Match.Origin.PANEL,
        match_type=match_type,
        format=format,
        team1=team1,
        team2=team2,
        team1_name=_clean_name(team1_name, "Team A", 120),
        team2_name=_clean_name(team2_name, "Team B", 120),
        season=season,
        in_standings=bool(in_standings and season is not None and team1 is not None and team2 is not None),
        launch_map=map_name[:64],
        launched_by=user if getattr(user, "is_authenticated", False) else None,
    )
    match.matchzy_match_id = MATCHZY_ID_BASE + match.pk
    if match.matchzy_match_id > PANEL_MATCH_ID_MAX:
        raise ScrimError("Слишком много матчей для резервирования MatchZy ID.")
    match.save(update_fields=["matchzy_match_id"])
    return match


def cleanup_pending_match(match: Match) -> None:
    if match is None or match.source != Match.Origin.PANEL:
        return
    if MatchMap.objects.filter(match=match).exists() or MatchPlayerStat.objects.filter(match=match).exists():
        return
    match.delete()


def launch_match(match: Match, config: dict, confirm_switch: bool = False) -> dict:
    target_mode = WINGMAN_MODE if match.format == Match.MatchFormat.TWO_V2 else SCRIM_MODE
    mode = current_mode_safe()
    if mode != target_mode:
        if not confirm_switch:
            raise ScrimError(
                f"Сервер не в режиме {target_mode}. Подтвердите переключение в {target_mode} — это перезапустит сервер (~30–40 секунд)."
            )
        try:
            switch_mode(target_mode)
        except Exception as exc:  # noqa: BLE001
            raise ScrimError(f"Не удалось переключить сервер в {target_mode}: {exc}") from exc
    filename = f"MatchZy/cc-{match.pk}.json"
    try:
        result = helper_call(
            "scrim.loadmatch",
            {"filename": filename, "config": config},
            timeout=95,
        )
    except Exception as exc:  # noqa: BLE001
        raise ScrimError(f"Не удалось загрузить матч в MatchZy: {exc}") from exc
    if not isinstance(result, dict) or not result.get("loaded"):
        detail = ""
        if isinstance(result, dict):
            detail = str(result.get("error") or "") or str(result.get("output") or "")[-300:]
        raise ScrimError(f"MatchZy не подтвердил загрузку матча. {detail}".strip())
    return result

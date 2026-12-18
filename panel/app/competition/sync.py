from __future__ import annotations

import base64
import os
import sqlite3
import tempfile
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from server.services import HelperError, helper_call

from .models import (
    Match,
    MatchMap,
    MatchPlayerStat,
    MatchZySyncState,
    Player,
    Season,
)

MATCHZY_ID_BASE = 1_000_000_000
PANEL_MATCH_ID_MAX = 2_000_000_000


class SyncError(Exception):
    pass


def _parse_ts(value) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if timezone.is_naive(parsed):
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed


def _int(row, key: str, default: int = 0) -> int:
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text(row, key: str, default: str = "") -> str:
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    if value is None:
        return default
    return str(value).strip()


def _norm_name(value: str) -> str:
    return (value or "").strip().casefold()


def _resolve_side(winner: str, team1_names: list[str], team2_names: list[str]) -> int:
    needle = _norm_name(winner)
    if not needle or needle in {"draw", "none", "0", "tie"}:
        return 0
    if any(needle == _norm_name(name) for name in team1_names if name):
        return 1
    if any(needle == _norm_name(name) for name in team2_names if name):
        return 2
    return 0


def _load_snapshot() -> tuple[dict[int, dict], dict[int, list], dict[int, list]]:
    try:
        data = helper_call("stats.matchzy_snapshot", {}, timeout=30)
    except HelperError as exc:
        raise SyncError(f"host-helper: {exc}") from exc
    raw_b64 = data.get("snapshot_b64") if isinstance(data, dict) else None
    if not raw_b64:
        raise SyncError("helper did not return a MatchZy snapshot")
    try:
        blob = base64.b64decode(raw_b64)
    except Exception as exc:  # noqa: BLE001
        raise SyncError("invalid MatchZy snapshot encoding") from exc
    if len(blob) > 64 * 1024 * 1024:
        raise SyncError("MatchZy snapshot is too large")

    fd, tmp_name = tempfile.mkstemp(prefix="matchzy-sync-", suffix=".db")
    os.close(fd)
    try:
        with open(tmp_name, "wb") as fh:
            fh.write(blob)
        try:
            con = sqlite3.connect(tmp_name)
            con.row_factory = sqlite3.Row
        except sqlite3.Error as exc:
            raise SyncError(f"cannot open MatchZy snapshot: {exc}") from exc
        try:
            try:
                matches_rows = con.execute("SELECT * FROM matchzy_stats_matches").fetchall()
                maps_rows = con.execute("SELECT * FROM matchzy_stats_maps ORDER BY matchid, mapnumber").fetchall()
                players_rows = con.execute(
                    "SELECT * FROM matchzy_stats_players ORDER BY matchid, mapnumber, damage DESC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise SyncError(f"cannot read MatchZy stats tables: {exc}") from exc
        finally:
            con.close()
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass

    matches: dict[int, dict] = {}
    for row in matches_rows:
        match_id = _int(row, "matchid", -1)
        if match_id <= 0:
            continue
        matches[match_id] = dict(row)
    maps: dict[int, list] = {}
    for row in maps_rows:
        match_id = _int(row, "matchid", -1)
        if match_id in matches:
            maps.setdefault(match_id, []).append(dict(row))
    players: dict[int, list] = {}
    for row in players_rows:
        match_id = _int(row, "matchid", -1)
        if match_id in matches:
            players.setdefault(match_id, []).append(dict(row))
    return matches, maps, players


_STAT_FIELDS = [
    "kills",
    "deaths",
    "damage",
    "assists",
    "enemy5ks",
    "enemy4ks",
    "enemy3ks",
    "enemy2ks",
    "utility_count",
    "utility_damage",
    "utility_successes",
    "utility_enemies",
    "flash_count",
    "flash_successes",
    "shots_fired_total",
    "shots_on_target_total",
    "v1_count",
    "v1_wins",
    "v2_count",
    "v2_wins",
    "entry_count",
    "entry_wins",
    "equipment_value",
    "money_saved",
    "kill_reward",
    "live_time",
    "head_shot_kills",
    "cash_earned",
    "enemies_flashed",
]


_STAT_FIELD_MAP = {"head_shot_kills": "headshot_kills"}


def _stat_kwargs(row: dict) -> dict:
    kwargs = {}
    for field in _STAT_FIELDS:
        model_field = _STAT_FIELD_MAP.get(field, field)
        kwargs[model_field] = max(0, int(row.get(field) or 0))
    return kwargs


def _ensure_player(steam_id64: str, nickname: str, seen_at, cache: dict[str, Player]) -> Player | None:
    if steam_id64 in cache:
        player = cache[steam_id64]
        changed = False
        old_nick = player.nickname
        old_aliases = list(player.aliases or [])
        player.remember_nickname(nickname)
        if player.nickname != old_nick or player.aliases != old_aliases:
            changed = True
        if seen_at and (player.last_seen_at is None or seen_at > player.last_seen_at):
            player.last_seen_at = seen_at
            changed = True
        if changed:
            player.save(update_fields=["nickname", "aliases", "last_seen_at"])
        return player
    if not steam_id64.isdigit() or len(steam_id64) != 17:
        return None
    player, created = Player.objects.get_or_create(
        steam_id64=steam_id64,
        defaults={"nickname": (nickname or f"Player {steam_id64[-4:]}")[:64], "last_seen_at": seen_at},
    )
    changed = False
    old_nick = player.nickname
    old_aliases = list(player.aliases or [])
    old_seen = player.last_seen_at
    if not created:
        player.remember_nickname(nickname)
    if player.nickname != old_nick or player.aliases != old_aliases:
        changed = True
    if seen_at and (player.last_seen_at is None or seen_at > player.last_seen_at):
        player.last_seen_at = seen_at
        changed = True
    if changed and not created:
        player.save(update_fields=["nickname", "aliases", "last_seen_at"])
    cache[steam_id64] = player
    return player


def _import_match(existing: Match | None, row: dict, map_rows: list, player_rows: list, player_cache: dict) -> tuple[Match, bool]:
    matchid = _int(row, "matchid", -1)
    raw_t1 = _text(row, "team1_name")
    raw_t2 = _text(row, "team2_name")
    started_at = _parse_ts(row.get("start_time"))
    ended_at = _parse_ts(row.get("end_time"))
    winner_raw = _text(row, "winner")
    series_t1 = max(0, _int(row, "team1_score"))
    series_t2 = max(0, _int(row, "team2_score"))
    # For a single-map series show the round score (e.g. 13:8); for multi-map series show maps won.
    if len(map_rows) == 1:
        t1_score = max(0, int(map_rows[0].get("team1_score") or 0))
        t2_score = max(0, int(map_rows[0].get("team2_score") or 0))
    elif len(map_rows) > 1:
        t1_score, t2_score = series_t1, series_t2
    else:
        t1_score, t2_score = 0, 0
    alias_t1 = [raw_t1] + ([existing.team1.name] if existing and existing.team1_id else [])
    alias_t2 = [raw_t2] + ([existing.team2.name] if existing and existing.team2_id else [])
    winner_side = _resolve_side(winner_raw, alias_t1, alias_t2)

    created = False
    was_ended = bool(existing is not None and existing.ended_at is not None)
    if existing is None:
        active = Season.objects.filter(is_active=True).first()
        sides: dict[int, set[str]] = {1: set(), 2: set()}
        for stat_row in player_rows:
            side = _resolve_side(str(stat_row.get("team") or "").strip(), alias_t1, alias_t2)
            if side in (1, 2):
                sid = str(stat_row.get("steamid64") or "").strip()
                if sid:
                    sides[side].add(sid)
        inferred_format = (
            Match.MatchFormat.TWO_V2
            if len(sides[1]) == 2 and len(sides[2]) == 2
            else Match.MatchFormat.FIVE_V5
        )
        match = Match.objects.create(
            matchzy_match_id=matchid,
            source=Match.Origin.MATCHZY,
            match_type=Match.MatchType.MANUAL,
            format=inferred_format,
            season=active,
            team1_name=raw_t1,
            team2_name=raw_t2,
            team1_score=t1_score,
            team2_score=t2_score,
            winner_side=winner_side,
            started_at=started_at,
            ended_at=ended_at,
            in_standings=False,
        )
        created = True
    else:
        match = existing
        if not match.manual_edited:
            match.team1_name = raw_t1
            match.team2_name = raw_t2
            match.team1_score = t1_score
            match.team2_score = t2_score
            match.winner_side = winner_side
            match.started_at = started_at
            match.ended_at = ended_at
            match.save(
                update_fields=[
                    "team1_name",
                    "team2_name",
                    "team1_score",
                    "team2_score",
                    "winner_side",
                    "started_at",
                    "ended_at",
                    "updated_at",
                ]
            )

    existing_map_numbers = sorted(match.maps.values_list("map_number", flat=True))
    new_map_numbers = sorted(_int(m, "mapnumber", 0) for m in map_rows)
    existing_stat_count = MatchPlayerStat.objects.filter(match=match).count()
    needs_stats_refresh = (
        created
        or not was_ended
        or existing_map_numbers != new_map_numbers
        or existing_stat_count != len(player_rows)
    )
    if needs_stats_refresh:
        match.maps.all().delete()
        map_by_number: dict[int, MatchMap] = {}
        for map_row in map_rows:
            map_number = _int(map_row, "mapnumber", 0)
            map_name = _text(map_row, "mapname")
            map_t1 = max(0, _int(map_row, "team1_score"))
            map_t2 = max(0, _int(map_row, "team2_score"))
            map_winner = _resolve_side(_text(map_row, "winner"), alias_t1, alias_t2)
            map_obj = MatchMap.objects.create(
                match=match,
                map_number=map_number,
                map_name=map_name,
                team1_score=map_t1,
                team2_score=map_t2,
                winner_side=map_winner,
                started_at=_parse_ts(map_row.get("start_time")),
                ended_at=_parse_ts(map_row.get("end_time")),
            )
            map_by_number[map_number] = map_obj

        for stat_row in player_rows:
            map_number = int(stat_row.get("mapnumber") or 0)
            map_obj = map_by_number.get(map_number)
            if map_obj is None:
                continue
            steam_id = str(stat_row.get("steamid64") or "").strip()
            nickname = str(stat_row.get("name") or "").strip()[:64] or f"Player {steam_id[-4:]}"
            team_name = str(stat_row.get("team") or "").strip()[:120]
            player = _ensure_player(steam_id, nickname, ended_at or started_at, player_cache)
            if not steam_id.isdigit():
                continue
            team_side = _resolve_side(team_name, alias_t1, alias_t2)
            MatchPlayerStat.objects.create(
                match=match,
                map=map_obj,
                player=player,
                steam_id64=steam_id[:17],
                nickname=nickname,
                team_name=team_name,
                team_side=team_side,
                rounds=map_obj.rounds,
                **_stat_kwargs(stat_row),
            )
    return match, created


def sync_matchzy(force: bool = False, raise_errors: bool = False) -> dict:
    state = MatchZySyncState.load()
    now = timezone.now()
    min_interval = int(getattr(settings, "COMPETITION_SYNC_MIN_INTERVAL", 60))
    if (
        not force
        and state.initialized
        and state.last_sync_at is not None
        and (now - state.last_sync_at).total_seconds() < min_interval
    ):
        return {"skipped": True, "initialized": True, "imported": 0, "updated": 0}

    summary = {
        "skipped": False,
        "baseline_created": False,
        "imported": 0,
        "updated": 0,
        "baseline_count": 0,
        "error": "",
    }
    try:
        matches, maps, players = _load_snapshot()
    except Exception as exc:  # noqa: BLE001
        state.last_error = str(exc)[:500]
        state.save(update_fields=["last_error", "updated_at"])
        if raise_errors:
            raise
        return {**summary, "error": str(exc)}

    if not state.initialized:
        # Panel-created matches use reserved IDs and must not be swallowed by the baseline.
        panel_ids = set(
            Match.objects.filter(
                source=Match.Origin.PANEL,
                matchzy_match_id__in=list(matches.keys()),
            ).values_list("matchzy_match_id", flat=True)
        )
        baseline = sorted(mid for mid in matches.keys() if mid not in panel_ids)
        state.initialized = True
        state.baseline_matchids = baseline
        state.last_sync_at = now
        state.last_error = ""
        state.last_imported_count = 0
        state.save()
        summary["baseline_created"] = True
        summary["baseline_count"] = len(baseline)
        if not panel_ids:
            return summary

    baseline_set = {int(x) for x in (state.baseline_matchids or [])}
    player_cache: dict[str, Player] = {}
    for match_id in sorted(matches.keys()):
        if match_id in baseline_set:
            continue
        row = matches[match_id]
        end_raw = row.get("end_time")
        if end_raw is None or str(end_raw).strip() in {"", "None"}:
            continue
        map_rows = maps.get(match_id, [])
        player_rows = players.get(match_id, [])
        try:
            with transaction.atomic():
                existing = Match.objects.select_for_update().filter(matchzy_match_id=match_id).first()
                _match, created = _import_match(existing, row, map_rows, player_rows, player_cache)
                if created:
                    summary["imported"] += 1
                else:
                    summary["updated"] += 1
        except Exception as exc:  # noqa: BLE001
            state.last_error = f"match {match_id}: {exc}"[:500]
            state.last_sync_at = now
            state.save(update_fields=["last_sync_at", "last_error", "updated_at"])
            if raise_errors:
                raise
            summary["error"] = state.last_error
            return summary

    state.last_sync_at = now
    state.last_error = ""
    state.last_imported_count = summary["imported"]
    state.save(update_fields=["last_sync_at", "last_error", "last_imported_count", "updated_at"])
    return summary


def maybe_sync_matchzy() -> None:
    """Best-effort sync called from stats pages; never breaks rendering."""
    try:
        if not getattr(settings, "COMPETITION_AUTO_SYNC", True):
            return
        sync_matchzy(force=False, raise_errors=False)
    except Exception:  # noqa: BLE001
        pass

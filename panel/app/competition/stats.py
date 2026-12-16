from __future__ import annotations

from collections import defaultdict

from django.db.models import F, Q
from django.utils import timezone

from .models import Match, MatchMap, MatchPlayerStat, Player, Season, Team, TeamMember


def _is_decided(match: Match) -> bool:
    return match.winner_side in (Match.WinnerSide.TEAM1, Match.WinnerSide.TEAM2)


def _player_score_from_stats(matches: int, kills: int, deaths: int, damage: int, rounds: int, headshots: int, wins: int, decided: int) -> float:
    if matches <= 0 or rounds <= 0:
        return 50.0
    kd = (kills / deaths) if deaths else float(kills)
    adr = damage / rounds
    hs_pct = (headshots / kills * 100.0) if kills else 0.0
    winrate = (wins / decided * 100.0) if decided else 50.0
    adr_norm = max(0.0, min(100.0, adr / 120.0 * 100.0))
    kd_norm = max(0.0, min(100.0, kd / 2.0 * 100.0))
    hs_norm = max(0.0, min(100.0, hs_pct / 60.0 * 100.0))
    return round(0.35 * adr_norm + 0.30 * kd_norm + 0.15 * hs_norm + 0.20 * winrate, 1)


def rating_for_steam_ids(steam_ids: list[str]) -> dict[str, float]:
    """Composite Player Score for mix balancing. Unknown players get 50.0."""
    wanted = [sid for sid in set(steam_ids) if sid]
    if not wanted:
        return {}
    rows = (
        MatchPlayerStat.objects.filter(steam_id64__in=wanted)
        .select_related("match")
        .values("steam_id64", "kills", "deaths", "damage", "rounds", "headshot_kills", "match_id", "team_side", "match__winner_side")
    )
    acc: dict[str, dict] = {
        sid: {"matches": set(), "kills": 0, "deaths": 0, "damage": 0, "rounds": 0, "headshots": 0, "wins": 0, "decided": 0}
        for sid in wanted
    }
    for row in rows:
        item = acc[row["steam_id64"]]
        item["matches"].add(row["match_id"])
        item["kills"] += row["kills"] or 0
        item["deaths"] += row["deaths"] or 0
        item["damage"] += row["damage"] or 0
        item["rounds"] += row["rounds"] or 0
        item["headshots"] += row["headshot_kills"] or 0
        side = row["team_side"]
        winner = row["match__winner_side"]
        if side in (1, 2) and winner in (1, 2):
            item["decided"] += 1
            if side == winner:
                item["wins"] += 1
    result = {}
    for sid in wanted:
        item = acc[sid]
        result[sid] = _player_score_from_stats(
            len(item["matches"]),
            item["kills"],
            item["deaths"],
            item["damage"],
            item["rounds"],
            item["headshots"],
            item["wins"],
            item["decided"],
        )
    return result


def _numbered_steam_map() -> dict[str, Team]:
    mapping: dict[str, Team] = {}
    for member in TeamMember.objects.filter(team__status=Team.Status.APPROVED).select_related("team"):
        mapping.setdefault(member.steam_id64, member.team)
    return mapping


def _new_accumulator(player: Player) -> dict:
    return {
        "player": player,
        "steam_id64": player.steam_id64,
        "public_id": player.public_id,
        "nickname": player.nickname,
        "matches": {},
        "map_stats": {},
        "kills": 0,
        "deaths": 0,
        "assists": 0,
        "damage": 0,
        "rounds": 0,
        "headshot_kills": 0,
        "utility_damage": 0,
        "enemies_flashed": 0,
        "flash_successes": 0,
        "entry_count": 0,
        "entry_wins": 0,
        "v1_count": 0,
        "v1_wins": 0,
        "v2_count": 0,
        "v2_wins": 0,
        "enemy2ks": 0,
        "enemy3ks": 0,
        "enemy4ks": 0,
        "enemy5ks": 0,
        "live_time": 0,
        "wins": 0,
        "decided": 0,
        "won_matches": 0,
        "loss_matches": 0,
        "last_seen": None,
        "aliases": list(player.aliases or []),
    }


def _finalize_player(acc: dict, team_map: dict[str, Team]) -> dict:
    kills = acc["kills"]
    deaths = acc["deaths"]
    rounds = acc["rounds"]
    matches_count = len(acc["matches"])
    decided = acc["decided"]
    wins = acc["wins"]
    kd = (kills / deaths) if deaths else float(kills)
    adr = (acc["damage"] / rounds) if rounds else 0.0
    hs_pct = (acc["headshot_kills"] / kills * 100.0) if kills else 0.0
    winrate = (wins / decided * 100.0) if decided else 0.0
    rating = _player_score_from_stats(matches_count, kills, deaths, acc["damage"], rounds, acc["headshot_kills"], wins, decided)
    aliases = []
    for nick in [acc["nickname"], *acc["aliases"]]:
        if nick and nick not in aliases:
            aliases.append(nick)

    recent = []
    for info in sorted(acc["matches"].values(), key=lambda x: (x["sort_dt"] or timezone.now(), x["match"].pk), reverse=True):
        m = info["match"]
        m_kills = info["kills"]
        m_deaths = info["deaths"]
        m_rounds = info["rounds"]
        side = info["side"]
        if side == 1:
            opponent = m.display_team2_name
            own_name = m.display_team1_name
            score_own, score_opp = m.team1_score, m.team2_score
        elif side == 2:
            opponent = m.display_team1_name
            own_name = m.display_team2_name
            score_own, score_opp = m.team2_score, m.team1_score
        else:
            opponent = "—"
            own_name = "—"
            score_own, score_opp = 0, 0
        won = None
        if side in (1, 2) and _is_decided(m):
            won = side == m.winner_side
        recent.append(
            {
                "match": m,
                "date": m.ended_at or m.started_at,
                "opponent": opponent,
                "own_team": own_name,
                "won": won,
                "score_own": score_own,
                "score_opp": score_opp,
                "map_names": info["map_names"],
                "kills": m_kills,
                "deaths": m_deaths,
                "assists": info["assists"],
                "kd": (m_kills / m_deaths) if m_deaths else float(m_kills),
                "adr": (info["damage"] / m_rounds) if m_rounds else 0.0,
                "hs_pct": (info["headshot_kills"] / m_kills * 100.0) if m_kills else 0.0,
            }
        )

    map_rows = []
    for map_name, item in acc["map_stats"].items():
        m_rounds = item["rounds"]
        m_kills = item["kills"]
        m_deaths = item["deaths"]
        map_rows.append(
            {
                "map_name": map_name or "—",
                "matches": len(item["matches"]),
                "rounds": m_rounds,
                "kills": m_kills,
                "deaths": m_deaths,
                "assists": item["assists"],
                "kd": (m_kills / m_deaths) if m_deaths else float(m_kills),
                "adr": (item["damage"] / m_rounds) if m_rounds else 0.0,
                "hs_pct": (item["headshot_kills"] / m_kills * 100.0) if m_kills else 0.0,
                "winrate": (item["wins"] / item["decided"] * 100.0) if item["decided"] else 0.0,
            }
        )
    map_rows.sort(key=lambda r: (-r["matches"], -r["adr"], r["map_name"]))

    # Inline SVG sparkline: ADR of the last up to 10 matches (chronological).
    chart_items = sorted(recent, key=lambda r: (r["date"] or timezone.now()))[:10]
    values = [item["adr"] for item in chart_items]
    points = ""
    chart_min = 0.0
    chart_max = 0.0
    if len(values) >= 2:
        chart_min = min(values)
        chart_max = max(values)
        span = max(1.0, chart_max - chart_min)
        coords = []
        width, height, pad = 180.0, 44.0, 5.0
        for index, value in enumerate(values):
            x = pad + index * (width - 2 * pad) / (len(values) - 1)
            y = height - pad - ((value - chart_min) / span) * (height - 2 * pad)
            coords.append((x, y))
        points = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)

    return {
        "player": acc["player"],
        "steam_id64": acc["steam_id64"],
        "public_id": acc["public_id"],
        "nickname": acc["nickname"],
        "team": team_map.get(acc["steam_id64"]),
        "team_member": None,
        "matches": matches_count,
        "wins": wins,
        "losses": decided - wins,
        "decided": decided,
        "winrate": winrate,
        "kills": kills,
        "deaths": deaths,
        "assists": acc["assists"],
        "kd": kd,
        "adr": adr,
        "hs_pct": hs_pct,
        "rating": rating,
        "rounds": rounds,
        "hours": round(acc["live_time"] / 3600.0, 1) if acc["live_time"] else 0.0,
        "utility_damage": acc["utility_damage"],
        "enemies_flashed": acc["enemies_flashed"],
        "entry_count": acc["entry_count"],
        "entry_wins": acc["entry_wins"],
        "v1_wins": acc["v1_wins"],
        "v2_wins": acc["v2_wins"],
        "clutches": acc["v1_wins"] + acc["v2_wins"],
        "multikills": acc["enemy2ks"] + acc["enemy3ks"] + acc["enemy4ks"] + acc["enemy5ks"],
        "aliases": aliases,
        "last_seen": acc["last_seen"],
        "maps": map_rows,
        "recent_matches": recent[:20],
        "sparkline_points": points,
        "sparkline_min": round(chart_min, 1),
        "sparkline_max": round(chart_max, 1),
        "sparkline_values": values,
    }


def build_player_summaries(season: Season | None = None) -> list[dict]:
    qs = MatchPlayerStat.objects.filter(player__isnull=False).select_related("match", "map", "player")
    if season is not None:
        qs = qs.filter(match__season=season)
    team_map = _numbered_steam_map()
    accs: dict[int, dict] = {}
    for row in qs.iterator(chunk_size=1000):
        player = row.player
        acc = accs.get(player.pk)
        if acc is None:
            acc = _new_accumulator(player)
            accs[player.pk] = acc
        match = row.match
        acc["kills"] += row.kills
        acc["deaths"] += row.deaths
        acc["assists"] += row.assists
        acc["damage"] += row.damage
        acc["rounds"] += row.rounds
        acc["headshot_kills"] += row.headshot_kills
        acc["utility_damage"] += row.utility_damage
        acc["enemies_flashed"] += row.enemies_flashed
        acc["flash_successes"] += row.flash_successes
        acc["entry_count"] += row.entry_count
        acc["entry_wins"] += row.entry_wins
        acc["v1_count"] += row.v1_count
        acc["v1_wins"] += row.v1_wins
        acc["v2_count"] += row.v2_count
        acc["v2_wins"] += row.v2_wins
        acc["enemy2ks"] += row.enemy2ks
        acc["enemy3ks"] += row.enemy3ks
        acc["enemy4ks"] += row.enemy4ks
        acc["enemy5ks"] += row.enemy5ks
        acc["live_time"] += row.live_time
        side = row.team_side
        decided = side in (1, 2) and _is_decided(match)
        won = decided and side == match.winner_side
        if decided:
            acc["decided"] += 1
            if won:
                acc["wins"] += 1
        when = match.ended_at or match.started_at
        if when is not None and (acc["last_seen"] is None or when > acc["last_seen"]):
            acc["last_seen"] = when
        if row.nickname and row.nickname not in acc["aliases"] and row.nickname != acc["nickname"]:
            acc["aliases"].append(row.nickname)

        info = acc["matches"].get(match.pk)
        if info is None:
            info = {
                "match": match,
                "sort_dt": when,
                "kills": 0,
                "deaths": 0,
                "assists": 0,
                "damage": 0,
                "rounds": 0,
                "headshot_kills": 0,
                "side": side,
                "map_names": [],
            }
            acc["matches"][match.pk] = info
        info["kills"] += row.kills
        info["deaths"] += row.deaths
        info["assists"] += row.assists
        info["damage"] += row.damage
        info["rounds"] += row.rounds
        info["headshot_kills"] += row.headshot_kills
        if side in (1, 2):
            info["side"] = side
        map_name = row.map.map_name if row.map_id else ""
        if map_name and map_name not in info["map_names"]:
            info["map_names"].append(map_name)

        map_item = acc["map_stats"].get(map_name)
        if map_item is None:
            map_item = {
                "matches": set(),
                "rounds": 0,
                "kills": 0,
                "deaths": 0,
                "assists": 0,
                "damage": 0,
                "headshot_kills": 0,
                "wins": 0,
                "decided": 0,
            }
            acc["map_stats"][map_name] = map_item
        map_item["matches"].add(match.pk)
        map_item["rounds"] += row.rounds
        map_item["kills"] += row.kills
        map_item["deaths"] += row.deaths
        map_item["assists"] += row.assists
        map_item["damage"] += row.damage
        map_item["headshot_kills"] += row.headshot_kills
        if decided:
            map_item["decided"] += 1
            if won:
                map_item["wins"] += 1

    summaries = [_finalize_player(acc, team_map) for acc in accs.values()]
    summaries.sort(key=lambda s: (-s["rating"], -s["adr"], -s["kd"], s["nickname"].lower()))
    return summaries


def player_summary_for(player: Player, season: Season | None = None) -> dict:
    rows = (
        MatchPlayerStat.objects.filter(player=player)
        .select_related("match", "map", "player")
    )
    if season is not None:
        rows = rows.filter(match__season=season)
    team_map = _numbered_steam_map()
    acc = _new_accumulator(player)
    # Reuse the same aggregation code path by filtering one player (small datasets).
    for row in rows:
        match = row.match
        acc["kills"] += row.kills
        acc["deaths"] += row.deaths
        acc["assists"] += row.assists
        acc["damage"] += row.damage
        acc["rounds"] += row.rounds
        acc["headshot_kills"] += row.headshot_kills
        acc["utility_damage"] += row.utility_damage
        acc["enemies_flashed"] += row.enemies_flashed
        acc["flash_successes"] += row.flash_successes
        acc["entry_count"] += row.entry_count
        acc["entry_wins"] += row.entry_wins
        acc["v1_count"] += row.v1_count
        acc["v1_wins"] += row.v1_wins
        acc["v2_count"] += row.v2_count
        acc["v2_wins"] += row.v2_wins
        acc["enemy2ks"] += row.enemy2ks
        acc["enemy3ks"] += row.enemy3ks
        acc["enemy4ks"] += row.enemy4ks
        acc["enemy5ks"] += row.enemy5ks
        acc["live_time"] += row.live_time
        side = row.team_side
        decided = side in (1, 2) and _is_decided(match)
        won = decided and side == match.winner_side
        if decided:
            acc["decided"] += 1
            if won:
                acc["wins"] += 1
        when = match.ended_at or match.started_at
        if when is not None and (acc["last_seen"] is None or when > acc["last_seen"]):
            acc["last_seen"] = when
        if row.nickname and row.nickname not in acc["aliases"] and row.nickname != acc["nickname"]:
            acc["aliases"].append(row.nickname)
        info = acc["matches"].get(match.pk)
        if info is None:
            info = {
                "match": match,
                "sort_dt": when,
                "kills": 0,
                "deaths": 0,
                "assists": 0,
                "damage": 0,
                "rounds": 0,
                "headshot_kills": 0,
                "side": side,
                "map_names": [],
            }
            acc["matches"][match.pk] = info
        info["kills"] += row.kills
        info["deaths"] += row.deaths
        info["assists"] += row.assists
        info["damage"] += row.damage
        info["rounds"] += row.rounds
        info["headshot_kills"] += row.headshot_kills
        if side in (1, 2):
            info["side"] = side
        map_name = row.map.map_name if row.map_id else ""
        if map_name and map_name not in info["map_names"]:
            info["map_names"].append(map_name)
        map_item = acc["map_stats"].get(map_name)
        if map_item is None:
            map_item = {
                "matches": set(),
                "rounds": 0,
                "kills": 0,
                "deaths": 0,
                "assists": 0,
                "damage": 0,
                "headshot_kills": 0,
                "wins": 0,
                "decided": 0,
            }
            acc["map_stats"][map_name] = map_item
        map_item["matches"].add(match.pk)
        map_item["rounds"] += row.rounds
        map_item["kills"] += row.kills
        map_item["deaths"] += row.deaths
        map_item["assists"] += row.assists
        map_item["damage"] += row.damage
        map_item["headshot_kills"] += row.headshot_kills
        if decided:
            map_item["decided"] += 1
            if won:
                map_item["wins"] += 1
    summary = _finalize_player(acc, team_map)
    summary["team_member"] = (
        TeamMember.objects.filter(steam_id64=player.steam_id64, team__status=Team.Status.APPROVED)
        .select_related("team")
        .first()
    )
    return summary


def build_standings(season: Season | None) -> list[dict]:
    if season is None:
        return []
    stats: dict[int, dict] = {}

    def ensure_team(team: Team) -> dict:
        row = stats.get(team.pk)
        if row is None:
            row = {
                "team": team,
                "played": 0,
                "wins": 0,
                "losses": 0,
                "points": 0,
                "rounds_for": 0,
                "rounds_against": 0,
                "round_diff": 0,
                "winrate": 0.0,
                "form": [],
                "elo": 1000.0,
                "h2h": defaultdict(int),
            }
            stats[team.pk] = row
        return row

    for team in Team.objects.filter(status=Team.Status.APPROVED):
        ensure_team(team)

    matches = list(
        Match.objects.filter(
            season=season,
            in_standings=True,
            winner_side__in=[Match.WinnerSide.TEAM1, Match.WinnerSide.TEAM2],
            ended_at__isnull=False,
            team1__isnull=False,
            team2__isnull=False,
        )
        .exclude(team1_id=F("team2_id"))
        .select_related("team1", "team2")
        .prefetch_related("maps")
        .order_by("ended_at", "started_at", "id")
    )
    elo: dict[int, float] = defaultdict(lambda: 1000.0)
    for match in matches:
        t1, t2 = match.team1, match.team2
        if t1.pk == t2.pk:
            continue
        row1 = ensure_team(t1)
        row2 = ensure_team(t2)
        maps = list(match.maps.all())
        r1 = sum(mp.team1_score for mp in maps)
        r2 = sum(mp.team2_score for mp in maps)
        row1["played"] += 1
        row2["played"] += 1
        row1["rounds_for"] += r1
        row1["rounds_against"] += r2
        row2["rounds_for"] += r2
        row2["rounds_against"] += r1
        winner_side = match.winner_side
        if winner_side == Match.WinnerSide.TEAM1:
            row1["wins"] += 1
            row1["points"] += 1
            row2["losses"] += 1
            row1["form"].append("W")
            row2["form"].append("L")
            row1["h2h"][t2.pk] += 1
        else:
            row2["wins"] += 1
            row2["points"] += 1
            row1["losses"] += 1
            row1["form"].append("L")
            row2["form"].append("W")
            row2["h2h"][t1.pk] += 1
        e1 = elo[t1.pk]
        e2 = elo[t2.pk]
        exp1 = 1.0 / (1.0 + 10 ** ((e2 - e1) / 400.0))
        if winner_side == Match.WinnerSide.TEAM1:
            elo[t1.pk] = e1 + 32.0 * (1.0 - exp1)
            elo[t2.pk] = e2 - 32.0 * (1.0 - exp1)
        else:
            elo[t1.pk] = e1 - 32.0 * exp1
            elo[t2.pk] = e2 + 32.0 * exp1

    rows = []
    for row in stats.values():
        row["round_diff"] = row["rounds_for"] - row["rounds_against"]
        row["winrate"] = (row["wins"] / row["played"] * 100.0) if row["played"] else 0.0
        row["form_display"] = list(reversed(row["form"][-5:]))
        row["elo"] = round(elo.get(row["team"].pk, 1000.0), 1)
    for row in stats.values():
        tied_ids = {
            other["team"].pk
            for other in stats.values()
            if other["team"].pk != row["team"].pk
            and other["points"] == row["points"]
            and other["round_diff"] == row["round_diff"]
            and other["rounds_for"] == row["rounds_for"]
        }
        row["h2h_tied"] = sum(wins for opp_id, wins in row["h2h"].items() if opp_id in tied_ids)
        row["points_label"] = row["points"]
        rows.append(row)
    rows.sort(
        key=lambda r: (
            -r["points"],
            -r["round_diff"],
            -r["rounds_for"],
            -r["h2h_tied"],
            -r["wins"],
            r["team"].name.lower(),
        )
    )
    for index, row in enumerate(rows, start=1):
        row["place"] = index
    return rows


def standing_row(standings: list[dict], team: Team) -> dict | None:
    for row in standings:
        if row["team"].pk == team.pk:
            return row
    return None


def team_map_stats(team: Team, season: Season | None) -> list[dict]:
    qs = Match.objects.filter(
        Q(team1=team) | Q(team2=team),
        in_standings=True,
        winner_side__in=[Match.WinnerSide.TEAM1, Match.WinnerSide.TEAM2],
        ended_at__isnull=False,
    ).select_related("team1", "team2").prefetch_related("maps")
    if season is not None:
        qs = qs.filter(season=season)
    acc: dict[str, dict] = {}
    for match in qs:
        is_team1 = match.team1_id == team.pk
        for mp in match.maps.all():
            if not mp.map_name:
                continue
            item = acc.setdefault(
                mp.map_name,
                {"map_name": mp.map_name, "matches": 0, "wins": 0, "rounds_for": 0, "rounds_against": 0},
            )
            item["matches"] += 1
            rf = mp.team1_score if is_team1 else mp.team2_score
            ra = mp.team2_score if is_team1 else mp.team1_score
            item["rounds_for"] += rf
            item["rounds_against"] += ra
            if mp.winner_side in (1, 2):
                won = (mp.winner_side == 1 and is_team1) or (mp.winner_side == 2 and not is_team1)
                if won:
                    item["wins"] += 1
    rows = list(acc.values())
    for row in rows:
        row["winrate"] = (row["wins"] / row["matches"] * 100.0) if row["matches"] else 0.0
        row["round_diff"] = row["rounds_for"] - row["rounds_against"]
    rows.sort(key=lambda r: (-r["matches"], -r["winrate"], r["map_name"]))
    return rows


def team_recent_matches(team: Team, season: Season | None, limit: int = 12) -> list[dict]:
    qs = Match.objects.filter(Q(team1=team) | Q(team2=team)).select_related("team1", "team2", "season").prefetch_related("maps")
    if season is not None:
        qs = qs.filter(season=season)
    qs = qs.order_by("-ended_at", "-started_at", "-id")[:limit]
    return list(qs)


def match_filters_data() -> dict:
    return {
        "maps": sorted(
            {name for name in MatchMap.objects.values_list("map_name", flat=True).distinct() if name}
        ),
    }


def prepare_match_detail(match: Match) -> list[dict]:
    result = []
    maps = list(match.maps.prefetch_related("player_stats").all())
    for mp in maps:
        stats = list(mp.player_stats.all())
        stats.sort(key=lambda s: (-s.kills, -s.damage, s.deaths, s.nickname.lower()))
        result.append(
            {
                "map": mp,
                "team1_stats": [s for s in stats if s.team_side == Match.WinnerSide.TEAM1],
                "team2_stats": [s for s in stats if s.team_side == Match.WinnerSide.TEAM2],
                "other_stats": [s for s in stats if s.team_side not in (1, 2)],
            }
        )
    return result

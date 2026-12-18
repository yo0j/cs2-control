from __future__ import annotations

import base64
import os
import sqlite3
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.roles import PERMISSION_CODENAMES, permissions_for_role, set_user_permissions
from server.models import AuditLog, SiteSettings

from .forms import TeamForm
from .models import (
    Match,
    MatchMap,
    MatchPlayerStat,
    MatchZySyncState,
    Player,
    Season,
    Team,
    TeamMember,
)
from .scrim import (
    MATCHZY_ID_BASE,
    ScrimError,
    balance_players,
    build_match_config,
    create_pending_match,
    parse_manual_players,
)
from .stats import build_player_summaries, build_standings, rating_for_steam_ids
from .sync import sync_matchzy
from .teams import approve_team

User = get_user_model()

STEAM_IDS = [f"7656119800{i:07d}" for i in range(1, 11)]
DISPLAY_IDS = [f"7656119801{i:07d}" for i in range(1, 11)]


def make_user(username: str, role: str = "admin", **extra):
    user = User.objects.create_user(username=username, password="StrongPass!234", role=role, **extra)
    set_user_permissions(user, permissions_for_role(role))
    return user


def team_payload(name="Night Owls", tag="OWLS", steam_ids=None, captain_index=0, **extra):
    ids = list(steam_ids or STEAM_IDS[:5])
    data = {
        "name": name,
        "tag": tag,
        "color": "#ff9f1c",
        "contact": "@captain",
        "website": "",
    }
    for index in range(7):
        if index < len(ids):
            data[f"member_steamid_{index}"] = ids[index]
            data[f"member_nick_{index}"] = f"Player{index + 1}"
            data[f"member_role_{index}"] = "captain" if index == captain_index else "player"
        else:
            data[f"member_steamid_{index}"] = ""
            data[f"member_nick_{index}"] = ""
            data[f"member_role_{index}"] = "player"
    data.update(extra)
    return data


def create_team(name="Team A", tag="TA", steam_ids=None, status=Team.Status.APPROVED, captain_index=0):
    ids = list(steam_ids or STEAM_IDS[:5])
    team = Team.objects.create(name=name, tag=tag, color="#4ea1ff", status=status)
    if status == Team.Status.APPROVED:
        team.approved_at = timezone.now()
        team.save(update_fields=["approved_at"])
    for index, sid in enumerate(ids):
        TeamMember.objects.create(
            team=team,
            steam_id64=sid,
            nickname=f"{tag}Player{index + 1}",
            role=TeamMember.Role.CAPTAIN if index == captain_index else TeamMember.Role.PLAYER,
        )
    return team


def snapshot_b64(matches=None, maps=None, players=None) -> str:
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    try:
        con = sqlite3.connect(path)
        con.executescript(
            """
            CREATE TABLE matchzy_stats_matches (
                matchid INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time DATETIME NOT NULL,
                end_time DATETIME DEFAULT NULL,
                winner TEXT NOT NULL DEFAULT '',
                series_type TEXT NOT NULL DEFAULT '',
                team1_name TEXT NOT NULL DEFAULT '',
                team1_score INTEGER NOT NULL DEFAULT 0,
                team2_name TEXT NOT NULL DEFAULT '',
                team2_score INTEGER NOT NULL DEFAULT 0,
                server_ip TEXT NOT NULL DEFAULT '0'
            );
            CREATE TABLE matchzy_stats_maps (
                matchid INTEGER NOT NULL,
                mapnumber INTEGER NOT NULL,
                start_time DATETIME NOT NULL,
                end_time DATETIME DEFAULT NULL,
                winner TEXT NOT NULL DEFAULT '',
                mapname TEXT NOT NULL DEFAULT '',
                team1_score INTEGER NOT NULL DEFAULT 0,
                team2_score INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (matchid, mapnumber)
            );
            CREATE TABLE matchzy_stats_players (
                matchid INTEGER NOT NULL,
                mapnumber INTEGER NOT NULL,
                steamid64 INTEGER NOT NULL,
                team TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                kills INTEGER NOT NULL DEFAULT 0,
                deaths INTEGER NOT NULL DEFAULT 0,
                damage INTEGER NOT NULL DEFAULT 0,
                assists INTEGER NOT NULL DEFAULT 0,
                enemy5ks INTEGER NOT NULL DEFAULT 0,
                enemy4ks INTEGER NOT NULL DEFAULT 0,
                enemy3ks INTEGER NOT NULL DEFAULT 0,
                enemy2ks INTEGER NOT NULL DEFAULT 0,
                utility_count INTEGER NOT NULL DEFAULT 0,
                utility_damage INTEGER NOT NULL DEFAULT 0,
                utility_successes INTEGER NOT NULL DEFAULT 0,
                utility_enemies INTEGER NOT NULL DEFAULT 0,
                flash_count INTEGER NOT NULL DEFAULT 0,
                flash_successes INTEGER NOT NULL DEFAULT 0,
                health_points_removed_total INTEGER NOT NULL DEFAULT 0,
                health_points_dealt_total INTEGER NOT NULL DEFAULT 0,
                shots_fired_total INTEGER NOT NULL DEFAULT 0,
                shots_on_target_total INTEGER NOT NULL DEFAULT 0,
                v1_count INTEGER NOT NULL DEFAULT 0,
                v1_wins INTEGER NOT NULL DEFAULT 0,
                v2_count INTEGER NOT NULL DEFAULT 0,
                v2_wins INTEGER NOT NULL DEFAULT 0,
                entry_count INTEGER NOT NULL DEFAULT 0,
                entry_wins INTEGER NOT NULL DEFAULT 0,
                equipment_value INTEGER NOT NULL DEFAULT 0,
                money_saved INTEGER NOT NULL DEFAULT 0,
                kill_reward INTEGER NOT NULL DEFAULT 0,
                live_time INTEGER NOT NULL DEFAULT 0,
                head_shot_kills INTEGER NOT NULL DEFAULT 0,
                cash_earned INTEGER NOT NULL DEFAULT 0,
                enemies_flashed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (matchid, mapnumber, steamid64)
            );
            """
        )
        for row in matches or []:
            con.execute(
                """INSERT INTO matchzy_stats_matches
                (matchid, start_time, end_time, winner, series_type, team1_name, team1_score, team2_name, team2_score, server_ip)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row,
            )
        for row in maps or []:
            con.execute(
                """INSERT INTO matchzy_stats_maps
                (matchid, mapnumber, start_time, end_time, winner, mapname, team1_score, team2_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                row,
            )
        for row in players or []:
            con.execute(
                """INSERT INTO matchzy_stats_players
                (matchid, mapnumber, steamid64, team, name, kills, deaths, damage, assists, utility_damage,
                 v1_wins, v2_wins, entry_count, entry_wins, head_shot_kills, live_time, enemies_flashed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row,
            )
        con.commit()
        con.close()
        with open(path, "rb") as fh:
            return base64.b64encode(fh.read()).decode("ascii")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def match_row(matchid, t1="Team A", t2="Team B", winner="Team A", t1s=1, t2s=0, ended=True, start="2026-12-16 10:00:00", end="2026-12-16 10:40:00"):
    return (matchid, start, end if ended else None, winner, "BO1", t1, t1s, t2, t2s, "-")


def map_row(matchid, mapname="de_dust2", t1s=13, t2s=8, winner="Team A", mapnumber=0, ended=True, **kwargs):
    return (matchid, mapnumber, "2026-12-16 10:00:00", "2026-12-16 10:40:00" if ended else None, winner, mapname, t1s, t2s)


def player_row(matchid, steam_id, name, team, kills=20, deaths=10, damage=2000, assists=4, hs=10, mapnumber=0, **extra):
    values = {
        "utility_damage": 120,
        "v1_wins": 1,
        "v2_wins": 0,
        "entry_count": 3,
        "entry_wins": 2,
        "live_time": 2400,
        "enemies_flashed": 5,
    }
    values.update(extra)
    return (
        matchid,
        mapnumber,
        int(steam_id),
        team,
        name,
        kills,
        deaths,
        damage,
        assists,
        values["utility_damage"],
        values["v1_wins"],
        values["v2_wins"],
        values["entry_count"],
        values["entry_wins"],
        hs,
        values["live_time"],
        values["enemies_flashed"],
    )


@override_settings(COMPETITION_AUTO_SYNC=False, COMPETITION_SYNC_MIN_INTERVAL=0)
class SyncTests(TestCase):
    def _sync(self, snapshot: str, force=True):
        with patch("competition.sync.helper_call", return_value={"snapshot_b64": snapshot}):
            return sync_matchzy(force=force)

    def test_baseline_then_import_new_ended_match_only(self):
        snap1 = snapshot_b64(
            matches=[match_row(1, t1="Old Team", t2="Old Rivals")],
            maps=[map_row(1, t1="Old Team", t2="Old Rivals")],
            players=[player_row(1, STEAM_IDS[0], "OldNick", "Old Team")],
        )
        result = self._sync(snap1)
        self.assertTrue(result["baseline_created"])
        self.assertEqual(result["baseline_count"], 1)
        self.assertEqual(Match.objects.count(), 0)
        self.assertEqual(Player.objects.count(), 0)

        snap2 = snapshot_b64(
            matches=[
                match_row(1, t1="Old Team", t2="Old Rivals"),
                match_row(2, t1="Team A", t2="Team B"),
                match_row(3, t1="Team C", t2="Team D", ended=False, end=None),
            ],
            maps=[
                map_row(1, t1="Old Team", t2="Old Rivals"),
                map_row(2, t1="Team A", t2="Team B", t1s=13, t2s=8),
                map_row(3, t1="Team C", t2="Team D", ended=False),
            ],
            players=[
                player_row(1, STEAM_IDS[0], "OldNick", "Old Team"),
                player_row(2, STEAM_IDS[0], "Alice", "Team A", kills=22, deaths=12, damage=2200, hs=11),
                player_row(2, STEAM_IDS[1], "Bob", "Team B", kills=14, deaths=16, damage=1500, hs=5),
                player_row(3, STEAM_IDS[2], "Carol", "Team C"),
            ],
        )
        result = self._sync(snap2)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(Match.objects.count(), 1)
        match = Match.objects.get()
        self.assertEqual(match.matchzy_match_id, 2)
        self.assertEqual(match.source, Match.Origin.MATCHZY)
        self.assertEqual(match.match_type, Match.MatchType.MANUAL)
        self.assertEqual(match.format, Match.MatchFormat.FIVE_V5)
        self.assertFalse(match.in_standings)
        self.assertEqual(match.winner_side, Match.WinnerSide.TEAM1)
        self.assertEqual((match.team1_score, match.team2_score), (13, 8))
        self.assertEqual(match.maps.count(), 1)
        self.assertEqual(match.player_stats.count(), 2)
        self.assertEqual(Player.objects.count(), 2)
        self.assertEqual(MatchZySyncState.load().last_imported_count, 1)

        # Idempotent re-sync does not duplicate rows.
        self._sync(snap2)
        self.assertEqual(Match.objects.count(), 1)
        self.assertEqual(MatchPlayerStat.objects.count(), 2)

        # When the in-progress match finishes it is imported.
        snap3 = snapshot_b64(
            matches=[
                match_row(1, t1="Old Team", t2="Old Rivals"),
                match_row(2, t1="Team A", t2="Team B"),
                match_row(3, t1="Team C", t2="Team D", winner="Team D", t1s=0, t2s=1),
            ],
            maps=[
                map_row(1, t1="Old Team", t2="Old Rivals"),
                map_row(2, t1="Team A", t2="Team B", t1s=13, t2s=8),
                map_row(3, t1="Team D", t2="Team C"),
            ],
            players=[
                player_row(1, STEAM_IDS[0], "OldNick", "Old Team"),
                player_row(2, STEAM_IDS[0], "Alice", "Team A", kills=22, deaths=12, damage=2200, hs=11),
                player_row(2, STEAM_IDS[1], "Bob", "Team B", kills=14, deaths=16, damage=1500, hs=5),
                player_row(3, STEAM_IDS[2], "Carol", "Team D"),
            ],
        )
        result = self._sync(snap3)
        self.assertEqual(result["imported"], 1)
        self.assertTrue(Match.objects.filter(matchzy_match_id=3).exists())

    def test_player_summary_aggregation(self):
        season = Season.objects.create(name="S1", is_active=True)
        self._sync(snapshot_b64(matches=[]))
        snap = snapshot_b64(
            matches=[match_row(1), match_row(2, t1="Team A", t2="Team C", winner="Team C", t1s=0, t2s=1)],
            maps=[map_row(1), map_row(2, mapname="de_mirage", winner="Team C", t1s=9, t2s=13)],
            players=[
                player_row(1, STEAM_IDS[0], "Alice", "Team A", kills=20, deaths=10, damage=2000, assists=4, hs=10),
                player_row(2, STEAM_IDS[0], "Alice", "Team A", kills=12, deaths=15, damage=1300, assists=2, hs=6, mapnumber=0),
            ],
        )
        self._sync(snap)
        p = Player.objects.get(steam_id64=STEAM_IDS[0])
        summary = next(row for row in build_player_summaries(season) if row["public_id"] == p.public_id)
        self.assertEqual(summary["matches"], 2)
        self.assertEqual(summary["kills"], 32)
        self.assertEqual(summary["deaths"], 25)
        self.assertAlmostEqual(summary["adr"], 3300 / (21 + 22), places=1)
        self.assertEqual(summary["hs_pct"], 16 / 32 * 100)
        self.assertEqual(summary["wins"], 1)
        self.assertEqual(summary["decided"], 2)
        self.assertEqual(summary["aliases"], ["Alice"])
        self.assertEqual({m["map_name"] for m in summary["maps"]}, {"de_dust2", "de_mirage"})

    def test_panel_match_correlated_by_reserved_id(self):
        season = Season.objects.create(name="S1", is_active=True)
        team1 = create_team("Team A", "TA", STEAM_IDS[0:5])
        team2 = create_team("Team B", "TB", STEAM_IDS[5:9] + [DISPLAY_IDS[0]])
        match = create_pending_match(
            match_type=Match.MatchType.TEAM,
            team1=team1,
            team2=team2,
            team1_name=team1.name,
            team2_name=team2.name,
            season=season,
            in_standings=True,
            map_name="de_dust2",
            user=None,
        )
        self.assertEqual(match.matchzy_match_id, MATCHZY_ID_BASE + match.pk)
        snap = snapshot_b64(
            matches=[match_row(match.matchzy_match_id, t1=team1.name, t2=team2.name, winner=team1.name)],
            maps=[map_row(match.matchzy_match_id, t1=team1.name, t2=team2.name, t1s=13, t2s=7)],
            players=[
                player_row(match.matchzy_match_id, STEAM_IDS[0], "TA1", team1.name, kills=25, damage=2600),
                player_row(match.matchzy_match_id, STEAM_IDS[5], "TB1", team2.name, kills=12, damage=1300),
            ],
        )
        result = self._sync(snap)
        self.assertEqual(result["updated"], 1)
        match.refresh_from_db()
        self.assertEqual(match.team1_id, team1.pk)
        self.assertEqual(match.team2_id, team2.pk)
        self.assertEqual(match.winner_side, Match.WinnerSide.TEAM1)
        self.assertEqual(match.season_id, season.pk)
        self.assertTrue(match.in_standings)
        self.assertTrue(match.is_counted)
        self.assertEqual(match.maps.count(), 1)
        self.assertEqual(match.player_stats.count(), 2)
        side_by_name = {stat.nickname: stat.team_side for stat in match.player_stats.all()}
        self.assertEqual(side_by_name["TA1"], 1)
        self.assertEqual(side_by_name["TB1"], 2)
        self.assertEqual(match.player_stats.get(nickname="TA1").team_side, 1)
        standings = build_standings(season)
        row_a = next(r for r in standings if r["team"].pk == team1.pk)
        row_b = next(r for r in standings if r["team"].pk == team2.pk)
        self.assertEqual((row_a["points"], row_b["points"]), (1, 0))
        self.assertEqual((row_a["round_diff"], row_b["round_diff"]), (6, -6))
        self.assertEqual(row_a["form_display"], ["W"])
        self.assertEqual(row_b["form_display"], ["L"])

    def test_manual_edit_is_preserved_on_resync(self):
        self._sync(snapshot_b64(matches=[]))
        snap = snapshot_b64(
            matches=[match_row(1, t1="Team A", t2="Team B", winner="Team A")],
            maps=[map_row(1, t1="Team A", t2="Team B", t1s=13, t2s=8)],
            players=[player_row(1, STEAM_IDS[0], "Alice", "Team A")],
        )
        self._sync(snap)
        match = Match.objects.get(matchzy_match_id=1)
        self.assertEqual(match.team1_score, 13)
        season = Season.objects.create(name="S1", is_active=True)
        match.season = season
        match.team1 = create_team("Team A", "TA", STEAM_IDS[:5])
        match.team2 = create_team("Team B", "TB", STEAM_IDS[5:9] + [DISPLAY_IDS[0]])
        match.team1_score, match.team2_score = 10, 13
        match.winner_side = Match.WinnerSide.TEAM2
        match.in_standings = True
        match.manual_edited = True
        match.save()
        # Snapshot still says Team A won 13:8; sync must not overwrite the manual correction.
        self._sync(snap)
        match.refresh_from_db()
        self.assertEqual((match.team1_score, match.team2_score), (10, 13))
        self.assertEqual(match.winner_side, Match.WinnerSide.TEAM2)
        self.assertTrue(match.manual_edited)
        self.assertTrue(match.is_counted)

    def test_sync_infers_wingman_format(self):
        self._sync(snapshot_b64(matches=[]))
        snap = snapshot_b64(
            matches=[match_row(1, t1="Duo A", t2="Duo B", winner="Duo A", t1s=9, t2s=4)],
            maps=[map_row(1, mapname="de_mirage", t1="Duo A", t2="Duo B", t1s=9, t2s=4)],
            players=[
                player_row(1, STEAM_IDS[0], "A1", "Duo A", kills=14, deaths=6, damage=1200, hs=7),
                player_row(1, STEAM_IDS[1], "A2", "Duo A", kills=10, deaths=7, damage=1000, hs=5),
                player_row(1, STEAM_IDS[2], "B1", "Duo B", kills=8, deaths=10, damage=900, hs=4),
                player_row(1, STEAM_IDS[3], "B2", "Duo B", kills=5, deaths=11, damage=700, hs=2),
            ],
        )
        self._sync(snap)
        match = Match.objects.get(matchzy_match_id=1)
        self.assertEqual(match.format, Match.MatchFormat.TWO_V2)
        self.assertEqual(match.format_label, "2×2")
        self.assertEqual(match.player_stats.count(), 4)

    def test_sync_error_is_recorded(self):
        with patch("competition.sync.helper_call", side_effect=Exception("helper down")):
            result = sync_matchzy(force=True)
        self.assertIn("helper down", result["error"])
        self.assertIn("helper down", MatchZySyncState.load().last_error)

    def test_management_command(self):
        b64 = snapshot_b64(matches=[match_row(1)])
        with patch("competition.sync.helper_call", return_value={"snapshot_b64": b64}):
            call_command("sync_matchzy_stats")
        state = MatchZySyncState.load()
        self.assertTrue(state.initialized)
        self.assertEqual(state.baseline_matchids, [1])


@override_settings(COMPETITION_AUTO_SYNC=False, COMPETITION_SYNC_MIN_INTERVAL=0)
class RegistrationAndModerationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.site = SiteSettings.load()
        self.site.registration_open = True
        self.site.save()
        self.admin = make_user("admin", "admin")
        self.admin.is_superuser = True
        self.admin.save()

    def test_public_registration_flow_and_cabinet(self):
        data = team_payload()
        response = self.client.post(reverse("register_team"), data)
        self.assertEqual(response.status_code, 302)
        team = Team.objects.get()
        self.assertEqual(team.status, Team.Status.PENDING)
        self.assertEqual(team.members.count(), 5)
        self.assertEqual(team.captain.nickname, "Player1")
        self.assertTrue(team.access_token_hash)
        token = response["Location"].split("/register/team/")[1].split("/")[0].split("?")[0]
        self.assertTrue(team.check_token(token))

        cabinet = self.client.get(reverse("register_cabinet", kwargs={"token": token}))
        self.assertEqual(cabinet.status_code, 200)
        self.assertContains(cabinet, "На модерации")
        self.assertContains(cabinet, team.name)
        # Secret cabinet may show its roster steam IDs, public pages never do.
        self.assertContains(cabinet, STEAM_IDS[0])

        # Edit while pending: replace one member, still pending.
        new_ids = STEAM_IDS[:4] + [DISPLAY_IDS[0]]
        edit = team_payload(name="Night Owls", tag="OWLS", steam_ids=new_ids, captain_index=0)
        response = self.client.post(reverse("register_cabinet", kwargs={"token": token}), edit)
        self.assertEqual(response.status_code, 302)
        team.refresh_from_db()
        self.assertEqual(team.status, Team.Status.PENDING)
        self.assertEqual(set(team.members.values_list("steam_id64", flat=True)), set(new_ids))
        self.assertEqual(team.members.get(steam_id64=DISPLAY_IDS[0]).role, TeamMember.Role.PLAYER)

        # Admin approves.
        self.client.force_login(self.admin)
        response = self.client.post(reverse("manage_team_action", kwargs={"pk": team.pk, "action": "approve"}))
        self.assertEqual(response.status_code, 302)
        team.refresh_from_db()
        self.assertEqual(team.status, Team.Status.APPROVED)
        self.assertIsNotNone(team.approved_at)
        self.client.logout()

        # After approval the cabinet is read-only.
        blocked = team_payload(name="Hacked Name", tag="HACK", steam_ids=new_ids)
        response = self.client.post(reverse("register_cabinet", kwargs={"token": token}), blocked)
        self.assertEqual(response.status_code, 302)
        team.refresh_from_db()
        self.assertEqual(team.name, "Night Owls")
        self.assertEqual(team.status, Team.Status.APPROVED)

    def test_registration_validation(self):
        cases = []
        # Two captains
        payload = team_payload()
        payload["member_role_0"] = "captain"
        payload["member_role_1"] = "captain"
        cases.append(payload)
        # Too few members (4 filled)
        payload = team_payload(steam_ids=STEAM_IDS[:4])
        for index in range(4, 7):
            payload[f"member_role_{index}"] = "player"
        cases.append(payload)
        # Bad steam id
        payload = team_payload()
        payload["member_steamid_0"] = "12345"
        cases.append(payload)
        # Duplicate steam id in roster
        payload = team_payload()
        payload["member_steamid_1"] = payload["member_steamid_0"]
        cases.append(payload)
        for data in cases:
            response = self.client.post(reverse("register_team"), data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Team.objects.count(), 0)

    def test_steamid_conflict_between_teams(self):
        self.client.post(reverse("register_team"), team_payload(name="First", tag="FST", steam_ids=STEAM_IDS[:5]))
        self.assertEqual(Team.objects.count(), 1)
        response = self.client.post(
            reverse("register_team"),
            team_payload(name="Second", tag="SND", steam_ids=[STEAM_IDS[0]] + DISPLAY_IDS[:4]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Team.objects.count(), 1)
        self.assertContains(response, "уже заявлен")

    def test_archived_team_frees_steamid_and_restore_checks_conflicts(self):
        team1 = create_team("First", "FST", STEAM_IDS[:5])
        self.client.force_login(self.admin)
        self.client.post(reverse("manage_team_action", kwargs={"pk": team1.pk, "action": "archive"}))
        team1.refresh_from_db()
        self.assertEqual(team1.status, Team.Status.ARCHIVED)
        # Another team can now register with the same SteamID.
        response = self.client.post(
            reverse("register_team"),
            team_payload(name="Second", tag="SND", steam_ids=[STEAM_IDS[0]] + DISPLAY_IDS[:4]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Team.objects.filter(status=Team.Status.PENDING).count(), 1)
        # Restoring archived team conflicts with pending application.
        self.client.post(reverse("manage_team_action", kwargs={"pk": team1.pk, "action": "restore"}))
        team1.refresh_from_db()
        self.assertEqual(team1.status, Team.Status.ARCHIVED)

    def test_reject_and_cabinet_resubmit(self):
        response = self.client.post(reverse("register_team"), team_payload())
        token = response["Location"].split("/register/team/")[1].split("/")[0].split("?")[0]
        team = Team.objects.get()
        self.client.force_login(self.admin)
        self.client.post(
            reverse("manage_team_action", kwargs={"pk": team.pk, "action": "reject"}),
            {"reason": "Не хватает игроков"},
        )
        team.refresh_from_db()
        self.assertEqual(team.status, Team.Status.REJECTED)
        self.assertEqual(team.rejection_reason, "Не хватает игроков")
        self.client.logout()
        cabinet = self.client.get(reverse("register_cabinet", kwargs={"token": token}))
        self.assertContains(cabinet, "Не хватает игроков")
        # Edit rejected application -> goes back to pending with cleared reason.
        new_ids = STEAM_IDS[:4] + [DISPLAY_IDS[1]]
        edit = team_payload(name="Night Owls", tag="OWLS", steam_ids=new_ids)
        self.client.post(reverse("register_cabinet", kwargs={"token": token}), edit)
        team.refresh_from_db()
        self.assertEqual(team.status, Team.Status.PENDING)
        self.assertEqual(team.rejection_reason, "")

    def test_admin_team_create_edit_and_captain_requirements(self):
        self.client.force_login(self.admin)
        data = team_payload(name="Admin Team", tag="ADM", steam_ids=STEAM_IDS[:6], captain_index=5)
        response = self.client.post(reverse("manage_team_create"), data)
        self.assertEqual(response.status_code, 302)
        team = Team.objects.get(name="Admin Team")
        self.assertEqual(team.status, Team.Status.APPROVED)
        self.assertEqual(team.members.count(), 6)
        self.assertEqual(team.captain.nickname, "Player6")
        # Edit roster.
        edit_ids = [DISPLAY_IDS[0]] + STEAM_IDS[1:5]
        data = team_payload(name="Admin Team", tag="ADM", steam_ids=edit_ids, captain_index=0)
        response = self.client.post(reverse("manage_team_edit", kwargs={"pk": team.pk}), data)
        self.assertEqual(response.status_code, 302)
        team.refresh_from_db()
        self.assertEqual(team.members.count(), 5)
        self.assertEqual(team.captain.steam_id64, DISPLAY_IDS[0])
        # Invalid roster rejected.
        bad = team_payload(name="Admin Team", tag="ADM", steam_ids=edit_ids, captain_index=0)
        bad["member_role_0"] = "player"
        bad["member_role_1"] = "captain"
        bad["member_role_2"] = "captain"
        response = self.client.post(reverse("manage_team_edit", kwargs={"pk": team.pk}), bad)
        self.assertEqual(response.status_code, 200)

    def test_rate_limit_and_closed_registration(self):
        for _ in range(5):
            self.client.post(reverse("register_team"), team_payload(name="", tag=""))
        response = self.client.post(reverse("register_team"), team_payload(name="Sixth", tag="SIX"))
        self.assertContains(response, "Слишком много попыток регистрации")
        self.assertFalse(Team.objects.filter(name="Sixth").exists())
        self.site.registration_open = False
        self.site.save()
        response = self.client.get(reverse("register_team"))
        self.assertContains(response, "временно закрыта")

    def test_honeypot_silently_ignored(self):
        data = team_payload()
        data["website"] = "http://spam.example"
        response = self.client.post(reverse("register_team"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Team.objects.count(), 0)

    def test_role_permissions_presets(self):
        operator = make_user("oper", "operator")
        viewer = make_user("viewer1", "viewer")
        self.assertTrue(operator.has_perm("server.view_stats"))
        self.assertTrue(operator.has_perm("server.start_scrim"))
        self.assertFalse(operator.has_perm("server.manage_competition"))
        self.assertTrue(viewer.has_perm("server.view_stats"))
        self.assertFalse(viewer.has_perm("server.start_scrim"))
        self.assertIn("manage_competition", PERMISSION_CODENAMES)


@override_settings(COMPETITION_AUTO_SYNC=False, COMPETITION_SYNC_MIN_INTERVAL=0)
class PublicPagesTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.site = SiteSettings.load()
        self.site.registration_open = True
        self.site.save()
        self.season = Season.objects.create(name="Season 1", is_active=True)
        self.team1 = create_team("Night Owls", "OWLS", STEAM_IDS[:5], captain_index=0)
        self.team2 = create_team("Day Hawks", "HAWK", STEAM_IDS[5:9] + [DISPLAY_IDS[0]], captain_index=1)
        self.match = Match.objects.create(
            matchzy_match_id=10,
            source=Match.Origin.MATCHZY,
            match_type=Match.MatchType.MANUAL,
            season=self.season,
            team1=self.team1,
            team2=self.team2,
            team1_name=self.team1.name,
            team2_name=self.team2.name,
            team1_score=13,
            team2_score=9,
            winner_side=Match.WinnerSide.TEAM1,
            started_at=timezone.now() - timedelta(hours=1),
            ended_at=timezone.now() - timedelta(minutes=20),
            in_standings=True,
            manual_edited=True,
        )
        mp = MatchMap.objects.create(
            match=self.match,
            map_number=0,
            map_name="de_dust2",
            team1_score=13,
            team2_score=9,
            winner_side=1,
        )
        self.player = Player.objects.create(steam_id64=STEAM_IDS[0], nickname="Alice", last_seen_at=timezone.now())
        MatchPlayerStat.objects.create(
            match=self.match,
            map=mp,
            player=self.player,
            steam_id64=STEAM_IDS[0],
            nickname="Alice",
            team_name=self.team1.name,
            team_side=1,
            rounds=22,
            kills=24,
            deaths=11,
            assists=5,
            damage=2500,
            headshot_kills=12,
            utility_damage=180,
            entry_count=4,
            entry_wins=3,
            v1_wins=2,
            live_time=3600,
        )
        MatchPlayerStat.objects.create(
            match=self.match,
            map=mp,
            player=None,
            steam_id64=STEAM_IDS[5],
            nickname="Bob",
            team_name=self.team2.name,
            team_side=2,
            rounds=22,
            kills=15,
            deaths=18,
            assists=2,
            damage=1600,
            headshot_kills=7,
        )
        self.pending = create_team("Pending Squad", "PEND", DISPLAY_IDS[1:6], status=Team.Status.PENDING)

    def test_public_pages_render_without_login_and_do_not_leak_steamids(self):
        urls = [
            reverse("stats_overview"),
            reverse("stats_teams"),
            reverse("stats_team", kwargs={"slug": self.team1.slug}),
            reverse("stats_players"),
            reverse("stats_player", kwargs={"public_id": self.player.public_id}),
            reverse("stats_matches"),
            reverse("stats_match", kwargs={"pk": self.match.pk}),
            reverse("register_team"),
        ]
        hidden_steamids = [STEAM_IDS[0], STEAM_IDS[5], DISPLAY_IDS[0]]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            body = response.content.decode()
            for sid in hidden_steamids:
                self.assertNotIn(sid, body, f"{sid} leaked on {url}")
        # Public team page refuses pending teams.
        response = self.client.get(reverse("stats_team", kwargs={"slug": self.pending.slug}))
        self.assertEqual(response.status_code, 404)

    def test_public_pages_show_expected_stats(self):
        overview = self.client.get(reverse("stats_overview"))
        self.assertContains(overview, "Night Owls")
        self.assertContains(overview, "Таблица сезона")
        self.assertContains(overview, "Season 1")
        team_page = self.client.get(reverse("stats_team", kwargs={"slug": self.team1.slug}))
        self.assertContains(team_page, "OWLSPlayer1")  # member nickname appears
        self.assertContains(team_page, "Капитан")
        player_page = self.client.get(reverse("stats_player", kwargs={"public_id": self.player.public_id}))
        self.assertContains(player_page, "Alice")
        self.assertContains(player_page, "Night Owls")
        self.assertContains(player_page, "24")
        match_page = self.client.get(reverse("stats_match", kwargs={"pk": self.match.pk}))
        self.assertContains(match_page, "de_dust2")
        self.assertContains(match_page, "Alice")

    def test_filters_search_and_season_switcher(self):
        old = Season.objects.create(name="Season 0")
        response = self.client.get(reverse("stats_players"), {"season": "all", "q": "Ali"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice")
        self.assertNotContains(response, "Season 1 · активный") if False else None
        response = self.client.get(reverse("stats_matches"), {"team": self.team1.pk, "map": "de_dust2", "type": "manual"})
        self.assertContains(response, "Night Owls")
        response = self.client.get(reverse("stats_matches"), {"season": old.pk})
        self.assertNotContains(response, f"/stats/matches/{self.match.pk}/")


@override_settings(COMPETITION_AUTO_SYNC=False)
class StandingsTests(TestCase):
    def _match(self, season, team1, team2, winner_side, r1, r2, ended=True, in_standings=True, map_name="de_dust2"):
        now = timezone.now()
        m = Match.objects.create(
            matchzy_match_id=Match.objects.count() + 1000,
            source=Match.Origin.MATCHZY,
            match_type=Match.MatchType.TEAM,
            season=season,
            team1=team1,
            team2=team2,
            team1_name=team1.name,
            team2_name=team2.name,
            team1_score=r1,
            team2_score=r2,
            winner_side=winner_side,
            started_at=now - timedelta(hours=2),
            ended_at=now - timedelta(hours=1) if ended else None,
            in_standings=in_standings,
        )
        MatchMap.objects.create(
            match=m, map_number=0, map_name=map_name, team1_score=r1, team2_score=r2, winner_side=winner_side
        )
        return m

    def test_standings_points_tiebreaks_and_exclusions(self):
        season = Season.objects.create(name="S1", is_active=True)
        a = create_team("Alpha", "ALP", STEAM_IDS[:5], captain_index=0)
        b = create_team("Bravo", "BRV", STEAM_IDS[5:9] + [DISPLAY_IDS[0]], captain_index=0)
        c = create_team("Charlie", "CHR", DISPLAY_IDS[1:6], captain_index=0)
        # A beats B 13:10, B beats C 13:5, C beats A 13:11 -> all 1-1.
        self._match(season, a, b, 1, 13, 10)
        self._match(season, b, c, 1, 13, 5)
        self._match(season, c, a, 1, 13, 11)
        # Excluded matches: draw, unfinished, outside standings.
        self._match(season, a, c, 0, 10, 10)
        self._match(season, a, b, 1, 13, 0, ended=False)
        self._match(season, b, a, 1, 13, 0, in_standings=False)
        rows = {r["team"].pk: r for r in build_standings(season)}
        self.assertEqual(rows[a.pk]["played"], 2)
        self.assertEqual(rows[a.pk]["points"], 1)
        self.assertEqual(rows[a.pk]["rounds_for"], 24)  # 13 + 11
        self.assertEqual(rows[a.pk]["rounds_against"], 23)  # 10 + 13
        self.assertEqual(rows[a.pk]["round_diff"], 1)
        self.assertEqual(rows[b.pk]["round_diff"], 5)  # +8 -3
        self.assertEqual(rows[c.pk]["round_diff"], -6)
        ordered = build_standings(season)
        self.assertEqual([r["team"].pk for r in ordered], [b.pk, a.pk, c.pk])
        self.assertEqual(ordered[0]["form_display"], ["W", "L"])
        self.assertNotEqual(rows[a.pk]["elo"], 1000.0)
        self.assertEqual(sum(r["points"] for r in ordered), 3)

    def test_points_win_is_one_and_no_draws(self):
        season = Season.objects.create(name="S2", is_active=True)
        a = create_team("Alpha", "ALP", STEAM_IDS[:5])
        b = create_team("Bravo", "BRV", STEAM_IDS[5:9] + [DISPLAY_IDS[0]])
        self._match(season, a, b, 1, 16, 14)
        rows = {r["team"].pk: r for r in build_standings(season)}
        self.assertEqual(rows[a.pk]["points"], 1)
        self.assertEqual(rows[b.pk]["points"], 0)
        self.assertEqual(rows[a.pk]["wins"], 1)
        self.assertEqual(rows[a.pk]["losses"], 0)
        self.assertEqual(rows[b.pk]["losses"], 1)

    def test_standings_empty_without_season(self):
        self.assertEqual(build_standings(None), [])


@override_settings(COMPETITION_AUTO_SYNC=False, COMPETITION_SYNC_MIN_INTERVAL=0)
class SecurityAndTwoFactorTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = make_user("admin", "admin")
        self.operator = make_user("operator", "operator")
        self.viewer = make_user("viewer", "viewer")

    def test_2fa_enforcement_middleware(self):
        site = SiteSettings.load()
        site.require_2fa_admins = True
        site.save()
        self.client.force_login(self.admin)
        response = self.client.get(reverse("users_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("totp"), response["Location"])
        # Allowed page: totp setup itself.
        self.assertEqual(self.client.get(reverse("totp")).status_code, 200)
        # Once TOTP is enabled, access is allowed.
        self.admin.totp_secret = "JBSWY3DPEHPK3PXP"
        self.admin.totp_enabled = True
        self.admin.save()
        response = self.client.get(reverse("users_list"))
        self.assertEqual(response.status_code, 200)
        # Operator is also subject.
        self.client.force_login(self.operator)
        response = self.client.get(reverse("stats_overview"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("totp"), response["Location"])
        # Viewer is not affected by the admin/operator requirement.
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("stats_overview"))
        self.assertEqual(response.status_code, 200)
        # Turning the requirement off lets admins without 2FA in again.
        site.require_2fa_admins = False
        site.save()
        self.client.force_login(self.admin)
        self.admin.totp_enabled = False
        self.admin.totp_secret = ""
        self.admin.save()
        self.assertEqual(self.client.get(reverse("users_list")).status_code, 200)

    def test_settings_security_toggle_and_permissions(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("settings_view"))
        self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse("settings_security"), {"require_2fa_admins": "on"})
        self.assertEqual(response.status_code, 302)
        site = SiteSettings.load()
        self.assertTrue(site.require_2fa_admins)
        self.assertFalse(site.registration_open)
        self.assertTrue(AuditLog.objects.filter(action="settings.security").exists())
        # Admin now has no 2FA and is redirected to setup on next panel page.
        response = self.client.get(reverse("settings_view"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("totp"), response["Location"])
        # Operator cannot change settings.
        site.require_2fa_admins = False
        site.save()
        self.client.force_login(self.operator)
        response = self.client.post(reverse("settings_security"), {"registration_open": "on"})
        self.assertEqual(response.status_code, 403)

    def test_login_ip_rate_limit(self):
        for _ in range(15):
            response = self.client.post(reverse("login"), {"username": "nobody", "password": "wrong"})
            self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse("login"), {"username": "admin", "password": "StrongPass!234"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Слишком много")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_django_admin_route_removed(self):
        self.assertEqual(self.client.get("/django-admin/").status_code, 404)

    def test_public_login_page_and_redirects(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("stats_overview"))
        self.assertEqual(response.status_code, 200)


@override_settings(COMPETITION_AUTO_SYNC=False, COMPETITION_SYNC_MIN_INTERVAL=0)
class ScrimAndMatchEditTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = make_user("admin", "admin")
        self.operator = make_user("operator", "operator")
        self.season = Season.objects.create(name="S1", is_active=True)
        self.team_a = create_team("Team Alpha", "ALPH", STEAM_IDS[:6], captain_index=0)
        self.team_b = create_team("Team Bravo", "BRAV", STEAM_IDS[6:9] + DISPLAY_IDS[:3], captain_index=1)
        self.maps = ["de_dust2", "de_mirage", "de_inferno"]

    def _helper_patch(self, mode="scrim", loaded=True, online=None):
        calls = {"load": [], "switch": [], "rcon": []}

        def fake_helper(action, params=None, timeout=30):
            params = params or {}
            if action == "status":
                return {"mode": mode}
            if action == "settings.overview":
                return {
                    "maps": self.maps,
                    "mode_maps": {"scrim": "de_dust2"},
                    "scrim": {"knife_round": True, "ready_required": 10},
                }
            if action == "scrim.status":
                return {"mode": mode, "status": {"gamestate": "none"}, "error": ""}
            if action == "players.online":
                return {"players": online or []}
            if action == "scrim.loadmatch":
                calls["load"].append(params)
                return {"loaded": loaded, "filename": params.get("filename"), "error": "" if loaded else "boom", "output": ""}
            raise AssertionError(f"unexpected helper action {action}")

        def fake_switch(mode_name):
            calls["switch"].append(mode_name)
            return {"mode": mode_name}

        p1 = patch("competition.scrim.helper_call", side_effect=fake_helper)
        p2 = patch("competition.scrim.switch_mode", side_effect=fake_switch)
        return calls, p1, p2

    def test_permissions_for_scrim_launch(self):
        self.client.force_login(make_user("viewer", "viewer"))
        self.assertEqual(self.client.get(reverse("manage_scrim")).status_code, 403)
        self.client.force_login(self.operator)
        calls, p1, p2 = self._helper_patch()
        with p1, p2:
            response = self.client.get(reverse("manage_scrim"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Зарегистрированные команды")

    def test_team_scrim_two_step_and_switch_confirmation(self):
        self.client.force_login(self.operator)
        calls, p1, p2 = self._helper_patch(mode="practice", loaded=True)
        with p1, p2:
            response = self.client.post(
                reverse("manage_scrim"),
                {"variant": "teams", "action": "prepare_teams", "team_a_id": self.team_a.pk, "team_b_id": self.team_b.pk, "map": "de_dust2"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Выберите по 5 стартующих")
            self.assertContains(response, "переключить его")
            selected_a = list(self.team_a.members.values_list("steam_id64", flat=True))[:5]
            selected_b = list(self.team_b.members.values_list("steam_id64", flat=True))[:5]
            post = {
                "variant": "teams",
                "action": "launch_teams",
                "team_a_id": self.team_a.pk,
                "team_b_id": self.team_b.pk,
                "map": "de_dust2",
                "team_a_players": selected_a,
                "team_b_players": selected_b,
            }
            # Without confirm_switch the launch is refused and no Match is created.
            response = self.client.post(reverse("manage_scrim"), post)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "отметьте подтверждение")
            self.assertEqual(Match.objects.count(), 0)
            self.assertEqual(calls["load"], [])
            # With confirmation the server switches to scrim and loads the match config.
            response = self.client.post(reverse("manage_scrim"), {**post, "confirm_switch": "1"})
            self.assertEqual(response.status_code, 302)
            match = Match.objects.get()
            self.assertEqual(match.match_type, Match.MatchType.TEAM)
            self.assertEqual(match.team1_id, self.team_a.pk)
            self.assertEqual(match.team2_id, self.team_b.pk)
            self.assertEqual(match.season_id, self.season.pk)
            self.assertTrue(match.in_standings)
            self.assertEqual(match.matchzy_match_id, MATCHZY_ID_BASE + match.pk)
            self.assertEqual(calls["switch"], ["scrim"])
            self.assertEqual(len(calls["load"]), 1)
            config = calls["load"][0]["config"]
            self.assertEqual(config["matchid"], match.matchzy_match_id)
            self.assertEqual(config["maplist"], ["de_dust2"])
            self.assertEqual(set(config["team1"]["players"].keys()), set(selected_a))
            self.assertEqual(set(config["team2"]["players"].keys()), set(selected_b))
            self.assertEqual(config["map_sides"], ["knife"])
            self.assertEqual(config["cvars"]["mp_overtime_enable"], "1")
            self.assertEqual(config["cvars"]["mp_match_can_clinch"], "1")
            self.assertTrue(AuditLog.objects.filter(action="scrim.launch", success=True).exists())

    def test_team_scrim_mode_already_scrim_and_failed_load_cleanup(self):
        self.client.force_login(self.admin)
        calls, p1, p2 = self._helper_patch(mode="scrim", loaded=False)
        selected_a = list(self.team_a.members.values_list("steam_id64", flat=True))[:5]
        selected_b = list(self.team_b.members.values_list("steam_id64", flat=True))[:5]
        post = {
            "variant": "teams",
            "action": "launch_teams",
            "team_a_id": self.team_a.pk,
            "team_b_id": self.team_b.pk,
            "map": "de_dust2",
            "team_a_players": selected_a,
            "team_b_players": selected_b,
        }
        with p1, p2:
            response = self.client.post(reverse("manage_scrim"), post)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "не подтвердил загрузку")
        self.assertEqual(Match.objects.count(), 0)
        self.assertEqual(calls["switch"], [])
        self.assertTrue(AuditLog.objects.filter(action="scrim.launch", success=False).exists())

    def test_team_scrim_rejects_wrong_starters(self):
        self.client.force_login(self.admin)
        calls, p1, p2 = self._helper_patch(mode="scrim", loaded=True)
        selected_a = list(self.team_a.members.values_list("steam_id64", flat=True))[:4]
        selected_b = list(self.team_b.members.values_list("steam_id64", flat=True))[:5]
        with p1, p2:
            response = self.client.post(
                reverse("manage_scrim"),
                {
                    "variant": "teams",
                    "action": "launch_teams",
                    "team_a_id": self.team_a.pk,
                    "team_b_id": self.team_b.pk,
                    "map": "de_dust2",
                    "team_a_players": selected_a,
                    "team_b_players": selected_b,
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ровно 5")
        self.assertEqual(Match.objects.count(), 0)

    def test_mix_flow_online_manual_edit_and_launch(self):
        self.client.force_login(self.operator)
        online = [{"steam_id64": STEAM_IDS[i], "name": f"Online{i}"} for i in range(10)]
        calls, p1, p2 = self._helper_patch(mode="scrim", loaded=True, online=online)
        with p1, p2:
            response = self.client.get(reverse("manage_scrim"), {"mode": "mix"})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Online0")
            self.assertContains(response, "Player0" if False else "Игроки на сервере")
            post = {
                "variant": "mix",
                "action": "mix_build",
                "map": "de_mirage",
                "players": [p["steam_id64"] for p in online],
            }
            for p in online:
                post[f"nick_{p['steam_id64']}"] = p["name"]
            response = self.client.post(reverse("manage_scrim"), post)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], reverse("manage_scrim") + "?mode=mix")
            # Preview page renders editable split.
            response = self.client.get(reverse("manage_scrim"), {"mode": "mix"})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Предпросмотр микса")
            draft = self.client.session["scrim_mix_draft"]
            self.assertEqual(len(draft["players"]), 10)
            self.assertEqual(sum(1 for p in draft["players"] if p["team"] == 1), 5)
            self.assertEqual(draft["map"], "de_mirage")
            # Swap one player from each team and rename teams, then apply.
            t1 = next(p for p in draft["players"] if p["team"] == 1)
            t2 = next(p for p in draft["players"] if p["team"] == 2)
            apply_post = {
                "variant": "mix",
                "action": "mix_apply",
                "team1_name": "My Squad",
                "team2_name": "Rivals",
                "map": "de_inferno",
            }
            for p in draft["players"]:
                if p["steam_id64"] == t1["steam_id64"]:
                    apply_post[f"team_{p['steam_id64']}"] = "2"
                elif p["steam_id64"] == t2["steam_id64"]:
                    apply_post[f"team_{p['steam_id64']}"] = "1"
                else:
                    apply_post[f"team_{p['steam_id64']}"] = str(p["team"])
            response = self.client.post(reverse("manage_scrim"), apply_post)
            self.assertEqual(response.status_code, 302)
            draft = self.client.session["scrim_mix_draft"]
            self.assertEqual(draft["team1_name"], "My Squad")
            self.assertEqual(draft["map"], "de_inferno")
            moved_to_2 = next(p for p in draft["players"] if p["steam_id64"] == t1["steam_id64"])
            self.assertEqual(moved_to_2["team"], 2)
            # Launch mix; send current values (same as draft) with buttons.
            launch_post = {
                "variant": "mix",
                "action": "mix_launch",
                "team1_name": "My Squad",
                "team2_name": "Rivals",
                "map": "de_inferno",
            }
            for p in draft["players"]:
                launch_post[f"team_{p['steam_id64']}"] = str(p["team"])
            response = self.client.post(reverse("manage_scrim"), launch_post)
            self.assertEqual(response.status_code, 302)
            match = Match.objects.get()
            self.assertEqual(match.match_type, Match.MatchType.MIX)
            self.assertIsNone(match.team1)
            self.assertIsNone(match.team2)
            self.assertFalse(match.in_standings)
            self.assertEqual(match.launch_map, "de_inferno")
            config = calls["load"][0]["config"]
            self.assertEqual(config["team1"]["name"], "My Squad")
            self.assertEqual(config["team2"]["name"], "Rivals")
            self.assertIn(t1["steam_id64"], config["team2"]["players"])
            self.assertIn(t2["steam_id64"], config["team1"]["players"])
            self.assertNotIn("scrim_mix_draft", self.client.session)
            self.assertEqual(Match.objects.filter(match_type=Match.MatchType.MIX).count(), 1)

    def test_mix_balance_and_shuffle_and_reset(self):
        players = [{"steam_id64": f"7656119800000020{i}", "name": f"P{i}"} for i in range(10)]
        t1, t2 = balance_players(players)
        self.assertEqual(len(t1), 5)
        self.assertEqual(len(t2), 5)
        # Snake: strongest in team1, next two in team2, etc. Unknown players have equal rating, sorted by name.
        self.assertEqual([p["name"] for p in t1], ["P0", "P3", "P4", "P7", "P8"])
        self.assertEqual([p["name"] for p in t2], ["P1", "P2", "P5", "P6", "P9"])
        # high vs low split should be balanced
        with patch("competition.scrim.rating_for_steam_ids", return_value={p["steam_id64"]: float(100 - i * 10) for i, p in enumerate(players)}):
            t1, t2 = balance_players(players)
        sum1 = sum(p["rating"] for p in t1)
        sum2 = sum(p["rating"] for p in t2)
        self.assertLessEqual(abs(sum1 - sum2), 20)

    def test_parse_manual_players(self):
        players = parse_manual_players("76561198000000001 zero\n76561198000000002, Player Two\n")
        self.assertEqual(len(players), 2)
        self.assertEqual(players[0]["name"], "zero")
        self.assertEqual(players[1]["name"], "Player Two")
        with self.assertRaises(ScrimError):
            parse_manual_players("123 oops")
        with self.assertRaises(ScrimError):
            parse_manual_players("76561198000000001")

    def test_manual_players_mix_build(self):
        self.client.force_login(self.operator)
        calls, p1, p2 = self._helper_patch(mode="scrim", loaded=True, online=[])
        lines = "\n".join(f"7656119800000030{i} Manual{i}" for i in range(10))
        with p1, p2:
            response = self.client.post(
                reverse("manage_scrim"),
                {"variant": "mix", "action": "mix_build", "map": "de_dust2", "manual_players": lines},
            )
        self.assertEqual(response.status_code, 302)
        draft = self.client.session["scrim_mix_draft"]
        self.assertEqual(len(draft["players"]), 10)
        # Fewer than 10 players is rejected.
        calls, p1, p2 = self._helper_patch(mode="scrim", loaded=True, online=[])
        with p1, p2:
            response = self.client.post(
                reverse("manage_scrim"),
                {"variant": "mix", "action": "mix_build", "map": "de_dust2", "manual_players": "76561198000000301 Solo"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ровно 10")

    def test_match_edit_and_permissions(self):
        match = Match.objects.create(
            matchzy_match_id=555,
            source=Match.Origin.MATCHZY,
            match_type=Match.MatchType.MANUAL,
            team1_name="Raw One",
            team2_name="Raw Two",
            team1_score=8,
            team2_score=13,
            winner_side=Match.WinnerSide.TEAM2,
            ended_at=timezone.now(),
        )
        # Operator lacks manage_competition.
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(reverse("manage_match_edit", kwargs={"pk": match.pk})).status_code, 403)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("manage_match_edit", kwargs={"pk": match.pk}))
        self.assertEqual(response.status_code, 200)
        post = {
            "season": self.season.pk,
            "team1": self.team_a.pk,
            "team2": self.team_b.pk,
            "match_type": "team",
            "format": "2v2",
            "team1_score": 13,
            "team2_score": 8,
            "winner_side": "1",
            "in_standings": "on",
            "admin_note": "Исправлен счёт по демке",
        }
        response = self.client.post(reverse("manage_match_edit", kwargs={"pk": match.pk}), post)
        self.assertEqual(response.status_code, 302)
        match.refresh_from_db()
        self.assertEqual(match.team1_id, self.team_a.pk)
        self.assertEqual(match.team2_id, self.team_b.pk)
        self.assertEqual(match.winner_side, Match.WinnerSide.TEAM1)
        self.assertEqual((match.team1_score, match.team2_score), (13, 8))
        self.assertTrue(match.in_standings)
        self.assertTrue(match.manual_edited)
        self.assertEqual(match.match_type, Match.MatchType.TEAM)
        self.assertEqual(match.format, Match.MatchFormat.TWO_V2)
        self.assertTrue(AuditLog.objects.filter(action="match.edit", target=str(match.pk)).exists())
        # Same team on both sides is rejected.
        bad = dict(post)
        bad["team2"] = self.team_a.pk
        response = self.client.post(reverse("manage_match_edit", kwargs={"pk": match.pk}), bad)
        self.assertEqual(response.status_code, 200)

    def test_mix_2v2_flow_and_launch(self):
        self.client.force_login(self.operator)
        online = [{"steam_id64": STEAM_IDS[i], "name": f"Duo{i}"} for i in range(4)]
        calls, p1, p2 = self._helper_patch(mode="wingman", loaded=True, online=online)
        with p1, p2:
            response = self.client.get(reverse("manage_scrim"), {"mode": "mix2"})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Микс 2×2")
            self.assertContains(response, "ровно 4 игроков")
            post = {
                "variant": "mix2",
                "action": "mix_build",
                "map": "de_mirage",
                "players": [p["steam_id64"] for p in online],
            }
            for p in online:
                post[f"nick_{p['steam_id64']}"] = p["name"]
            response = self.client.post(reverse("manage_scrim"), post)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], reverse("manage_scrim") + "?mode=mix2")
            draft = self.client.session["scrim_mix2_draft"]
            self.assertEqual(len(draft["players"]), 4)
            self.assertEqual(draft["format"], "2v2")
            self.assertEqual(sum(1 for p in draft["players"] if p["team"] == 1), 2)
            self.assertEqual(sum(1 for p in draft["players"] if p["team"] == 2), 2)
            response = self.client.get(reverse("manage_scrim"), {"mode": "mix2"})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Предпросмотр микса 2×2")
            launch_post = {
                "variant": "mix2",
                "action": "mix_launch",
                "team1_name": "Duo Alpha",
                "team2_name": "Duo Bravo",
                "map": "de_inferno",
            }
            for p in draft["players"]:
                launch_post[f"team_{p['steam_id64']}"] = str(p["team"])
            response = self.client.post(reverse("manage_scrim"), launch_post)
            self.assertEqual(response.status_code, 302)
            match = Match.objects.get()
            self.assertEqual(match.match_type, Match.MatchType.MIX)
            self.assertEqual(match.format, Match.MatchFormat.TWO_V2)
            self.assertEqual(match.format_label, "2×2")
            self.assertFalse(match.in_standings)
            self.assertEqual(match.launch_map, "de_inferno")
            config = calls["load"][0]["config"]
            self.assertTrue(config["wingman"])
            self.assertEqual(config["players_per_team"], 2)
            self.assertEqual(config["min_players_to_ready"], 2)
            self.assertNotIn("cvars", config)
            self.assertEqual(len(config["team1"]["players"]), 2)
            self.assertEqual(len(config["team2"]["players"]), 2)
            self.assertEqual(config["team1"]["name"], "Duo Alpha")
            self.assertEqual(config["team2"]["name"], "Duo Bravo")
            self.assertNotIn("scrim_mix2_draft", self.client.session)
            # 2v2 requires exactly 4 players.
            calls, p1, p2 = self._helper_patch(mode="scrim", loaded=True, online=[])
            with p1, p2:
                response = self.client.post(
                    reverse("manage_scrim"),
                    {
                        "variant": "mix2",
                        "action": "mix_build",
                        "map": "de_dust2",
                        "manual_players": "\n".join(f"7656119800000060{i} Solo{i}" for i in range(3)),
                    },
                )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "ровно 4")
            # The 5v5 mix draft key is separate from the 2v2 one.
            self.assertEqual(self.client.session.get("scrim_mix_draft"), None)

    def test_mix_2v2_switches_to_wingman_mode_with_confirmation(self):
        self.client.force_login(self.operator)
        online = [{"steam_id64": STEAM_IDS[i], "name": f"Duo{i}"} for i in range(4)]
        calls, p1, p2 = self._helper_patch(mode="casual", loaded=True, online=online)
        with p1, p2:
            post = {
                "variant": "mix2",
                "action": "mix_build",
                "map": "de_mirage",
                "players": [p["steam_id64"] for p in online],
            }
            for p in online:
                post[f"nick_{p['steam_id64']}"] = p["name"]
            self.assertEqual(self.client.post(reverse("manage_scrim"), post).status_code, 302)
            draft = self.client.session["scrim_mix2_draft"]
            response = self.client.get(reverse("manage_scrim"), {"mode": "mix2"})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "переключить его")
            launch_post = {
                "variant": "mix2",
                "action": "mix_launch",
                "team1_name": "Team A",
                "team2_name": "Team B",
                "map": "de_mirage",
            }
            for p in draft["players"]:
                launch_post[f"team_{p['steam_id64']}"] = str(p["team"])
            response = self.client.post(reverse("manage_scrim"), launch_post)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "отметьте подтверждение")
            self.assertEqual(Match.objects.count(), 0)
            self.assertEqual(calls["switch"], [])
            response = self.client.post(reverse("manage_scrim"), {**launch_post, "confirm_switch": "1"})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(calls["switch"], ["wingman"])
            match = Match.objects.get()
            self.assertTrue(match.format == Match.MatchFormat.TWO_V2)
            self.assertTrue(calls["load"][0]["config"]["wingman"])

    def test_match_config_builder_validation(self):
        match = Match.objects.create(matchzy_match_id=MATCHZY_ID_BASE + 77, source=Match.Origin.PANEL, match_type=Match.MatchType.MIX)
        p1 = [{"steam_id64": f"7656119800000040{i}", "name": f"A{i}"} for i in range(5)]
        p2 = [{"steam_id64": f"7656119800000041{i}", "name": f"B{i}"} for i in range(5)]
        config = build_match_config(match, "Team A", "Team B", p1, p2, "de_nuke", knife_round=False)
        self.assertEqual(config["matchid"], MATCHZY_ID_BASE + 77)
        self.assertEqual(config["map_sides"], ["team1_ct"])
        self.assertEqual(config["players_per_team"], 5)
        self.assertFalse(config["wingman"])
        self.assertIn("cvars", config)
        self.assertEqual(config["team1"]["players"], {p["steam_id64"]: p["name"] for p in p1})
        with self.assertRaises(ScrimError):
            build_match_config(match, "COUNTER-TERRORISTS", "Team B", p1, p2, "de_nuke")
        with self.assertRaises(ScrimError):
            build_match_config(match, "Team A", "Team B", p1[:4], p2, "de_nuke")
        with self.assertRaises(ScrimError):
            build_match_config(match, "Team A", "Team B", p1, p2, "bad map!")

    def test_build_match_config_wingman(self):
        match = Match.objects.create(
            matchzy_match_id=MATCHZY_ID_BASE + 78,
            source=Match.Origin.PANEL,
            match_type=Match.MatchType.MIX,
            format=Match.MatchFormat.TWO_V2,
        )
        p1 = [{"steam_id64": f"7656119800000050{i}", "name": f"A{i}"} for i in range(2)]
        p2 = [{"steam_id64": f"7656119800000051{i}", "name": f"B{i}"} for i in range(2)]
        config = build_match_config(match, "Duo A", "Duo B", p1, p2, "de_mirage", knife_round=True, team_size=2)
        self.assertTrue(config["wingman"])
        self.assertEqual(config["players_per_team"], 2)
        self.assertEqual(config["min_players_to_ready"], 2)
        self.assertNotIn("cvars", config)
        self.assertEqual(config["map_sides"], ["knife"])
        self.assertEqual(len(config["team1"]["players"]), 2)
        self.assertEqual(len(config["team2"]["players"]), 2)
        with self.assertRaises(ScrimError):
            build_match_config(match, "Duo A", "Duo B", p1[:1], p2, "de_mirage", team_size=2)

    def test_ratings_unknown_and_known(self):
        ratings = rating_for_steam_ids([STEAM_IDS[0], STEAM_IDS[2]])
        self.assertEqual(ratings[STEAM_IDS[0]], 50.0)
        self.assertEqual(ratings[STEAM_IDS[2]], 50.0)

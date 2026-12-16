from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .models import Team, TeamMember


def replace_members(team: Team, members: list[dict]) -> None:
    team.members.all().delete()
    TeamMember.objects.bulk_create(
        [
            TeamMember(
                team=team,
                steam_id64=item["steam_id64"],
                nickname=item["nickname"],
                role=item["role"],
            )
            for item in members
        ]
    )


def roster_conflicts(team: Team, statuses=(Team.Status.PENDING, Team.Status.APPROVED)) -> list[TeamMember]:
    steam_ids = list(team.members.values_list("steam_id64", flat=True))
    if not steam_ids:
        return []
    return list(
        TeamMember.objects.filter(steam_id64__in=steam_ids, team__status__in=statuses)
        .exclude(team=team)
        .select_related("team")
    )


def apply_team_form(team: Team, cleaned: dict, save: bool = True) -> Team:
    team.name = cleaned["name"]
    team.tag = cleaned["tag"]
    team.color = cleaned["color"]
    team.contact = cleaned.get("contact", "")
    if save:
        team.save()
        replace_members(team, cleaned["members"])
    return team


@transaction.atomic
def register_public_team(cleaned: dict) -> tuple[Team, str]:
    team = Team(
        name=cleaned["name"],
        tag=cleaned["tag"],
        color=cleaned["color"],
        contact=cleaned.get("contact", ""),
        status=Team.Status.PENDING,
    )
    raw_token = team.issue_token()
    team.save()
    replace_members(team, cleaned["members"])
    return team, raw_token


@transaction.atomic
def update_public_team(team: Team, cleaned: dict) -> None:
    apply_team_form(team, cleaned, save=False)
    if team.status == Team.Status.REJECTED:
        team.status = Team.Status.PENDING
        team.rejection_reason = ""
        team.approved_at = None
    team.save()
    replace_members(team, cleaned["members"])


@transaction.atomic
def admin_save_team(team: Team | None, cleaned: dict) -> Team:
    if team is None:
        team = Team(status=Team.Status.APPROVED, approved_at=timezone.now())
    apply_team_form(team, cleaned, save=True)
    if team.status == Team.Status.APPROVED and team.approved_at is None:
        team.approved_at = timezone.now()
        team.save(update_fields=["approved_at"])
    return team


def approve_team(team: Team) -> list[TeamMember]:
    conflicts = roster_conflicts(team, statuses=(Team.Status.PENDING, Team.Status.APPROVED))
    if conflicts:
        return conflicts
    team.status = Team.Status.APPROVED
    team.rejection_reason = ""
    team.approved_at = timezone.now()
    team.save(update_fields=["status", "rejection_reason", "approved_at", "updated_at"])
    return []


def reject_team(team: Team, reason: str) -> None:
    team.status = Team.Status.REJECTED
    team.rejection_reason = (reason or "").strip()[:1000]
    team.approved_at = None
    team.save(update_fields=["status", "rejection_reason", "approved_at", "updated_at"])


def archive_team(team: Team) -> None:
    team.status = Team.Status.ARCHIVED
    team.save(update_fields=["status", "updated_at"])


def restore_team(team: Team) -> list[TeamMember]:
    conflicts = roster_conflicts(team, statuses=(Team.Status.PENDING, Team.Status.APPROVED))
    if conflicts:
        return conflicts
    team.status = Team.Status.APPROVED
    if team.approved_at is None:
        team.approved_at = timezone.now()
    team.save(update_fields=["status", "approved_at", "updated_at"])
    return []

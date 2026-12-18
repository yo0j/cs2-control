from __future__ import annotations

import hashlib
import re
import secrets

from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.text import slugify

STEAM_ID_RE = re.compile(r"^[0-9]{17}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
TAG_RE = re.compile(r"^[A-Za-z0-9А-Яа-яЁё_-]{2,5}$")
PUBLIC_TEAM_COLORS = [
    "#ff9f1c",
    "#4ea1ff",
    "#3ddc84",
    "#b085ff",
    "#ff5c6c",
    "#48d6e8",
    "#f4d35e",
    "#f78c6b",
]


def generate_public_id() -> str:
    return secrets.token_hex(8)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class Season(models.Model):
    name = models.CharField(max_length=120, unique=True)
    starts_at = models.DateField(null=True, blank=True)
    ends_at = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-is_active", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_active"],
                condition=models.Q(is_active=True),
                name="single_active_season",
            )
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        self.name = " ".join((self.name or "").split())
        with transaction.atomic():
            if self.is_active:
                Season.objects.filter(is_active=True).exclude(pk=self.pk).update(
                    is_active=False,
                    closed_at=timezone.now(),
                )
                self.closed_at = None
            super().save(*args, **kwargs)

    def activate(self) -> None:
        self.is_active = True
        self.closed_at = None
        self.save()

    def close(self) -> None:
        self.is_active = False
        self.closed_at = timezone.now()
        self.save(update_fields=["is_active", "closed_at"])

    @property
    def status_label(self) -> str:
        return "Активен" if self.is_active else "Закрыт"


class Team(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "На модерации"
        APPROVED = "approved", "Одобрена"
        REJECTED = "rejected", "Отклонена"
        ARCHIVED = "archived", "В архиве"

    name = models.CharField(max_length=60)
    tag = models.CharField(
        max_length=5,
        validators=[RegexValidator(TAG_RE, "Тег: 2–5 символов, буквы, цифры, «_» или «-».")],
    )
    slug = models.SlugField(max_length=80, unique=True, blank=True)
    color = models.CharField(max_length=7, default="#ff9f1c")
    contact = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    rejection_reason = models.TextField(blank=True, default="")
    admin_note = models.CharField(max_length=200, blank=True, default="")
    access_token_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="uniq_team_name_ci"),
            models.UniqueConstraint(Lower("tag"), name="uniq_team_tag_ci"),
        ]

    def __str__(self) -> str:
        return f"{self.name} [{self.tag}]"

    def save(self, *args, **kwargs):
        self.name = " ".join((self.name or "").split())
        self.tag = (self.tag or "").strip()
        if not COLOR_RE.fullmatch(self.color or ""):
            self.color = "#ff9f1c"
        if not self.slug:
            base = slugify(self.name)[:48] or slugify(self.tag)[:48] or "team"
            candidate = base
            counter = 2
            while Team.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base}-{counter}"
                counter += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    def issue_token(self) -> str:
        raw = secrets.token_urlsafe(32)
        self.access_token_hash = hash_token(raw)
        return raw

    def check_token(self, raw: str) -> bool:
        if not raw or not self.access_token_hash:
            return False
        return secrets.compare_digest(self.access_token_hash, hash_token(raw))

    @property
    def status_label(self) -> str:
        return self.get_status_display()

    @property
    def initials(self) -> str:
        text = (self.tag or self.name or "?").strip()
        return text[:2].upper()

    @property
    def captain(self):
        members = list(self.members.all()) if self.pk else []
        for member in members:
            if member.role == TeamMember.Role.CAPTAIN:
                return member
        return members[0] if members else None

    @property
    def is_public(self) -> bool:
        return self.status == self.Status.APPROVED

    @classmethod
    def token_hash(cls, raw: str) -> str:
        return hash_token(raw)


class TeamMember(models.Model):
    class Role(models.TextChoices):
        CAPTAIN = "captain", "Капитан"
        PLAYER = "player", "Игрок"

    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    steam_id64 = models.CharField(max_length=17, db_index=True)
    nickname = models.CharField(max_length=64)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.PLAYER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["team", "steam_id64"], name="uniq_team_member"),
        ]

    def __str__(self) -> str:
        return f"{self.nickname} ({self.steam_id64}) — {self.team.tag}"

    @property
    def is_captain(self) -> bool:
        return self.role == self.Role.CAPTAIN


class Player(models.Model):
    steam_id64 = models.CharField(max_length=17, unique=True)
    nickname = models.CharField(max_length=64)
    aliases = models.JSONField(default=list, blank=True)
    public_id = models.CharField(max_length=32, unique=True, default=generate_public_id, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["nickname"]

    def __str__(self) -> str:
        return f"{self.nickname} ({self.steam_id64})"

    def remember_nickname(self, nickname: str) -> None:
        nickname = (nickname or "").strip()[:64]
        if not nickname:
            return
        aliases = list(self.aliases or [])
        if self.nickname and self.nickname != nickname and self.nickname not in aliases:
            aliases.append(self.nickname)
        if nickname not in aliases and nickname != self.nickname:
            aliases.append(nickname)
        self.aliases = aliases[-20:]
        self.nickname = nickname


class Match(models.Model):
    class Origin(models.TextChoices):
        PANEL = "panel", "Из панели"
        MATCHZY = "matchzy", "MatchZy (вручную)"

    class MatchType(models.TextChoices):
        TEAM = "team", "Матч команд"
        MIX = "mix", "Микс"
        MANUAL = "manual", "Вне зачёта"

    class MatchFormat(models.TextChoices):
        FIVE_V5 = "5v5", "5×5"
        TWO_V2 = "2v2", "2×2"

    class WinnerSide(models.IntegerChoices):
        NONE = 0, "Не определён"
        TEAM1 = 1, "Команда 1"
        TEAM2 = 2, "Команда 2"

    matchzy_match_id = models.BigIntegerField(unique=True, null=True, blank=True, db_index=True)
    source = models.CharField(max_length=16, choices=Origin.choices, default=Origin.MATCHZY)
    match_type = models.CharField(max_length=16, choices=MatchType.choices, default=MatchType.MANUAL)
    format = models.CharField(max_length=8, choices=MatchFormat.choices, default=MatchFormat.FIVE_V5)
    season = models.ForeignKey(Season, null=True, blank=True, on_delete=models.SET_NULL, related_name="matches")
    team1 = models.ForeignKey(
        Team, null=True, blank=True, on_delete=models.SET_NULL, related_name="matches_as_team1"
    )
    team2 = models.ForeignKey(
        Team, null=True, blank=True, on_delete=models.SET_NULL, related_name="matches_as_team2"
    )
    team1_name = models.CharField(max_length=120, blank=True, default="")
    team2_name = models.CharField(max_length=120, blank=True, default="")
    team1_score = models.PositiveSmallIntegerField(default=0)
    team2_score = models.PositiveSmallIntegerField(default=0)
    winner_side = models.PositiveSmallIntegerField(choices=WinnerSide.choices, default=WinnerSide.NONE)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    in_standings = models.BooleanField(default=False)
    manual_edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Optional launch metadata for panel-created matches.
    launch_map = models.CharField(max_length=64, blank=True, default="")
    launched_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="launched_matches",
    )

    class Meta:
        ordering = ["-ended_at", "-started_at", "-id"]

    def __str__(self) -> str:
        return f"Match #{self.pk} ({self.display_team1_name} vs {self.display_team2_name})"

    @property
    def display_team1_name(self) -> str:
        if self.team1_id and self.team1:
            return self.team1.name
        return self.team1_name or "Команда 1"

    @property
    def display_team2_name(self) -> str:
        if self.team2_id and self.team2:
            return self.team2.name
        return self.team2_name or "Команда 2"

    @property
    def is_pending(self) -> bool:
        return self.ended_at is None and not self.maps.exists()

    @property
    def has_winner(self) -> bool:
        return self.winner_side in (self.WinnerSide.TEAM1, self.WinnerSide.TEAM2)

    @property
    def is_counted(self) -> bool:
        return bool(
            self.in_standings
            and self.season_id
            and self.team1_id
            and self.team2_id
            and self.team1_id != self.team2_id
            and self.has_winner
            and self.ended_at is not None
        )

    @property
    def winner_team(self):
        if self.winner_side == self.WinnerSide.TEAM1:
            return self.team1
        if self.winner_side == self.WinnerSide.TEAM2:
            return self.team2
        return None

    @property
    def type_label(self) -> str:
        return self.get_match_type_display()

    @property
    def format_label(self) -> str:
        return self.get_format_display()

    @property
    def status_badges(self) -> list[str]:
        badges = []
        if self.is_pending:
            badges.append("Ожидает старта")
        if self.is_counted:
            badges.append("В зачёте")
        elif self.source == self.Origin.PANEL and self.match_type == self.MatchType.TEAM:
            badges.append("Вне зачёта")
        elif self.source == self.Origin.MATCHZY:
            badges.append("Вне зачёта")
        return badges


class MatchMap(models.Model):
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="maps")
    map_number = models.PositiveSmallIntegerField(default=0)
    map_name = models.CharField(max_length=64, blank=True, default="")
    team1_score = models.PositiveSmallIntegerField(default=0)
    team2_score = models.PositiveSmallIntegerField(default=0)
    winner_side = models.PositiveSmallIntegerField(choices=Match.WinnerSide.choices, default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["map_number", "id"]
        constraints = [
            models.UniqueConstraint(fields=["match", "map_number"], name="uniq_match_map_number"),
        ]

    def __str__(self) -> str:
        return f"#{self.match_id} map{self.map_number} {self.map_name} {self.team1_score}:{self.team2_score}"

    @property
    def rounds(self) -> int:
        return int(self.team1_score) + int(self.team2_score)


class MatchPlayerStat(models.Model):
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="player_stats")
    map = models.ForeignKey(MatchMap, on_delete=models.CASCADE, related_name="player_stats")
    player = models.ForeignKey(Player, null=True, blank=True, on_delete=models.SET_NULL, related_name="match_stats")
    steam_id64 = models.CharField(max_length=17, db_index=True)
    nickname = models.CharField(max_length=64)
    team_name = models.CharField(max_length=120, blank=True, default="")
    team_side = models.PositiveSmallIntegerField(default=0)
    rounds = models.PositiveSmallIntegerField(default=0)

    kills = models.PositiveIntegerField(default=0)
    deaths = models.PositiveIntegerField(default=0)
    assists = models.PositiveIntegerField(default=0)
    damage = models.PositiveIntegerField(default=0)
    headshot_kills = models.PositiveIntegerField(default=0)
    enemy2ks = models.PositiveIntegerField(default=0)
    enemy3ks = models.PositiveIntegerField(default=0)
    enemy4ks = models.PositiveIntegerField(default=0)
    enemy5ks = models.PositiveIntegerField(default=0)
    utility_count = models.PositiveIntegerField(default=0)
    utility_damage = models.PositiveIntegerField(default=0)
    utility_successes = models.PositiveIntegerField(default=0)
    utility_enemies = models.PositiveIntegerField(default=0)
    flash_count = models.PositiveIntegerField(default=0)
    flash_successes = models.PositiveIntegerField(default=0)
    enemies_flashed = models.PositiveIntegerField(default=0)
    entry_count = models.PositiveIntegerField(default=0)
    entry_wins = models.PositiveIntegerField(default=0)
    v1_count = models.PositiveIntegerField(default=0)
    v1_wins = models.PositiveIntegerField(default=0)
    v2_count = models.PositiveIntegerField(default=0)
    v2_wins = models.PositiveIntegerField(default=0)
    live_time = models.PositiveIntegerField(default=0)
    shots_fired_total = models.PositiveIntegerField(default=0)
    shots_on_target_total = models.PositiveIntegerField(default=0)
    equipment_value = models.PositiveIntegerField(default=0)
    money_saved = models.PositiveIntegerField(default=0)
    kill_reward = models.PositiveIntegerField(default=0)
    cash_earned = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-damage", "-kills", "id"]
        constraints = [
            models.UniqueConstraint(fields=["match", "map", "steam_id64"], name="uniq_match_map_player"),
        ]

    def __str__(self) -> str:
        return f"{self.nickname} {self.kills}/{self.deaths}/{self.assists}"

    @property
    def kd(self) -> float:
        return self.kills / self.deaths if self.deaths else float(self.kills)

    @property
    def adr(self) -> float:
        return (self.damage / self.rounds) if self.rounds else 0.0

    @property
    def hs_pct(self) -> float:
        return (self.headshot_kills / self.kills * 100.0) if self.kills else 0.0

    @property
    def kills_label(self):
        return self.kills


class MatchZySyncState(models.Model):
    singleton_id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    initialized = models.BooleanField(default=False)
    baseline_matchids = models.JSONField(default=list, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True, default="")
    last_imported_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "MatchZy sync state"
        verbose_name_plural = "MatchZy sync state"

    @classmethod
    def load(cls) -> "MatchZySyncState":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

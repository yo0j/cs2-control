from __future__ import annotations

from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_entries",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    action = models.CharField(max_length=64)
    target = models.CharField(max_length=160, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    success = models.BooleanField(default=True)
    ip = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("view_dashboard", "Can view dashboard"),
            ("switch_mode", "Can switch server mode"),
            ("use_rcon", "Can use RCON console"),
            ("manage_players", "Can kick/ban players and send announcements"),
            ("view_lineups", "Can view lineup catalog"),
            ("view_logs", "Can view server logs"),
            ("view_demos", "Can view demos"),
            ("view_backups", "Can view backups"),
            ("view_audit", "Can view audit log"),
            ("manage_users", "Can manage users and permissions"),
            ("manage_settings", "Can change server settings (map, scrim rules, bots)"),
            ("view_stats", "Can view competitive stats in the panel"),
            ("start_scrim", "Can launch scrims from the panel"),
            ("manage_competition", "Can moderate teams, seasons and matches"),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.target}"


class SiteSettings(models.Model):
    """Singleton with panel-wide switches (security and public registration)."""

    singleton_id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    registration_open = models.BooleanField(default=True)
    require_2fa_admins = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Site settings"
        verbose_name_plural = "Site settings"

    @classmethod
    def load(cls) -> "SiteSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return "Site settings"


class RateLimitBucket(models.Model):
    """Tiny DB-backed fixed-window counter used for login/registration throttling."""

    key = models.CharField(max_length=200, primary_key=True)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.key} ({self.count})"

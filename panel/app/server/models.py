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
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.target}"

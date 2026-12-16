from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.db import models

from .roles import ROLE_CHOICES, ROLE_LABELS


class User(AbstractUser):
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default="viewer")
    must_change_password = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=64, blank=True, default="")
    totp_enabled = models.BooleanField(default=False)
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def totp_active(self) -> bool:
        return bool(self.totp_enabled and self.totp_secret)
